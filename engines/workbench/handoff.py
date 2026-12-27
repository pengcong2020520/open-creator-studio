"""Bind independent review and a single-platform handoff to one measured version."""
from __future__ import annotations

import math
import subprocess

from . import casting, direction, edit, receipts
from .assets import intervals
from .storage import Project, digest, encode, local, name, save


def documented(project: Project, folder: str, record: dict, *, write=False):
    raw = encode(record)
    key = digest(raw)
    relative = f"{folder}/{key}.json"
    file = local(project.folder, relative)
    if write and not file.exists():
        save(file, raw)
    if not file.is_file() or file.read_bytes() != raw:
        raise ValueError("复核或交付记录缺失或已手调，保留现有文件")
    return {"file": relative, "digest": key}


def measured(project: Project, row: dict, note: dict):
    edit.need_confirmation(project, row)
    item = project.data["delivery"]
    if not item or item.get("confirmed") != project.data["confirmed"]:
        raise ValueError("需要当前修订的正式输出")
    if project.data.get("repairs") or note.get("repair_base") or item.get("repair"):
        from . import finishing
        return finishing.saved(project, note, row)
    return receipts.saved(project, note, row["probe"], "final")


def union(spans, duration):
    """Validate each reported interval before merging overlaps, repeats and adjoining ranges."""
    if not isinstance(spans, list):
        raise ValueError("看听范围应为成片毫秒区间列表")
    for span in spans:
        intervals([span], duration)
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def review_windows(report, plan):
    """Include both sides of edits and the full mapped action, clipped to this output."""
    duration = report["duration_ms"]
    checks = report["checks"]
    anchors = checks["anchors"]
    frames = checks["output"]["frames"]
    audio_windows = [a["audio_window_ms"] for a in anchors]
    if (type(frames) is not int or frames <= 0 or not audio_windows
            or any(type(ms) is not int or not 0 < ms <= duration for ms in audio_windows)):
        raise ValueError("缺少有效的帧数或声音检查区间，无法确定复核范围")
    # Allow time for a preceding, current and following frame on slow recordings.
    # At higher frame rates retain at least the audio comparison window on each side.
    context = max(math.ceil(3 * duration / frames), max(audio_windows))
    windows = {p: [max(0, p - context), min(duration, p + 1 + context)] for p in plan["review_ms"]}
    mapped = {a["source_ms"]: a["output_ms"] for a in anchors}
    for start, end in plan["operations"]:
        first, last = mapped[start], mapped[end - 1]
        windows[first] = windows[last] = [windows[first][0], windows[last][1]]
    for start, end in report.get("repair_windows_ms", []):
        intervals([[start, end]], duration)
        for point in (start, end - 1):
            before, after = windows.get(point, [start, end])
            windows[point] = [max(0, min(start - context, before)), min(duration, max(end + context, after))]
    return windows


def coverage(report, watched, heard, plan, *, frames=(), mode=None, issues=()):
    duration = report["duration_ms"]
    windows = review_windows(report, plan)
    if (not isinstance(frames, (list, tuple))
            or any(type(t) is not int or not 0 <= t < duration for t in frames)):
        raise ValueError("抽帧时点应为成片内的整数毫秒列表")
    if not watched and not heard and not frames:
        raise ValueError("请提供实际看听范围或抽帧时点")
    actual = ("mixed" if watched else "frames") if frames else ("continuous" if watched else "none")
    if mode is not None and mode != actual:
        raise ValueError("观察方式与连续观看区间、抽帧时点不符")
    result = {"visual_mode": actual, "frames_ms": sorted(set(frames))}
    for key, spans in (("watched", watched), ("heard", heard)):
        spans = union(spans, duration)
        result[key] = spans
        result[key + "_ms"] = sum(end - start for start, end in spans)
        result[key + "_missed"] = [p for p, span in windows.items() if not edit.contains(spans, span)]
    if any(edit.contains(result["watched"], [p, p + 1]) for p in frames):
        raise ValueError("仅抽帧的时点不能同时登记为连续观看")
    if not isinstance(issues, (list, tuple)):
        raise ValueError("请逐项记录待修问题")
    for issue in issues:
        if (not isinstance(issue, dict) or set(issue) != {"channel", "at_ms", "note"}
                or type(issue["at_ms"]) is not int or issue["channel"] not in ("audio", "video")):
            raise ValueError("请填写问题所在音画通道、成片时点和问题")
        name(issue["note"])
        point = issue["at_ms"]
        visual = issue["channel"] == "video"
        if not ((visual and point in frames)
                or edit.contains(result["watched" if visual else "heard"], [point, point + 1])):
            raise ValueError("反馈的问题不在该通道实际观察范围内")
    result["open_issues"] = list(issues)
    result["scope"] = "full" if result["watched_ms"] == result["heard_ms"] == duration else "sample"
    return result


def incomplete(observed):
    return bool(observed["watched_missed"] or observed["heard_missed"])


def basis(project, report):
    return {"basis": "human_report", "mode": "final", "sha256": report["output_sha256"],
            **({"story_sha256": project.data["arrangement"]["digest"]} if project.data.get("arrangement") else {}),
            "project": project.data["id"], "confirmed": project.data["confirmed"],
            "plan": project.data["plan"]["digest"], "report_sha256": project.data["delivery"]["report_sha256"]}


def review(project: Project, verdict, watched, heard, note, *, frames=(), mode=None, issues=()):
    _, row, plan = edit.active(project, use="final")
    report = measured(project, row, plan)
    observed = coverage(report, watched, heard, plan, frames=frames, mode=mode, issues=issues)
    if verdict == "reviewed" and issues:
        raise ValueError("仍有待修问题，不能通过复核")
    if verdict == "reviewed" and incomplete(observed):
        raise ValueError("看听范围未覆盖连续复核区间，请按 partial 登记或补充复核")
    record = {**basis(project, report), "state": verdict, **observed, "note": name(note),
              "base": project.base}
    pointer = documented(project, "复核", record, write=True)
    return project.commit(reason="review", delivery={**project.data["delivery"], "review": {**record, **pointer}},
                          package=None)


def checked_review(project, report, plan):
    record = dict(project.data["delivery"]["review"])
    pointer = {k: record.pop(k) for k in ("file", "digest")}
    verdict = record["state"]
    observed = coverage(report, record["watched"], record["heard"], plan, frames=record.get("frames_ms", []),
                        mode=record.get("visual_mode"), issues=record.get("open_issues", []))
    expected = {**basis(project, report), **{k: observed[k] for k in ("scope", "watched_ms", "heard_ms")}}
    if (verdict not in ("reviewed", "needs_changes", "partial") or pointer != documented(project, "复核", record)
            or (verdict == "reviewed" and (incomplete(record) or observed["open_issues"]))
            or any(record.get(k) != v for k, v in expected.items())):
        raise ValueError("复核记录与当前成片不符")
    if verdict == "reviewed" and incomplete(observed):
        # Point-only records remain historical. Allow a replacement review without re-encoding.
        return {"state": "partial", **observed, "note": record["note"], "historical_record": pointer["file"]}
    return {**record, **observed, **pointer}


def manifest(project, note, report):
    item = project.data["delivery"]
    if item["review"]["state"] != "reviewed" or checked_review(project, report, note)["state"] != "reviewed":
        raise ValueError("当前成片待复核或需返修")
    return {"format": 1, "project": note["project"], "title": project.data["title"],
            "platforms": [note["platform"]], "files": [item["file"]], "sha256": report["output_sha256"],
            "duration_ms": report["duration_ms"], "technical_report": item["report"],
            "plan": project.data["plan"], "review": item["review"], "published": None,
            "removed": report["removed"], "removed_ms": report["removed_ms"], "cut_notice": note["cut_notice"],
            **({"repair": item["repair"]} if item.get("repair") else {})}


def package(project: Project):
    _, row, note = edit.active(project, use="final")
    report = measured(project, row, note)
    data = manifest(project, note, report)
    old = project.data.get("package")
    pointer = documented(project, "交付/清单", data, write=not old)
    if old and old != pointer:
        raise ValueError("交付清单版本冲突")
    result = project.status() if old else project.commit(package=pointer)
    return {**result, "status": "reused" if old else "packaged", "ready_for_delivery": True}


def status(project: Project, *, line=None):
    # Never present a historical pass as the current one after an external edit.
    data = {**project.status(), "document_confirmed": False, "ready_for_delivery": False}
    if line or any(k in project.data for k in ("voice", "portrait")):
        data["takes"] = casting.observed(project, line)
    try:
        if data.get("arrangement"):
            current = data["arrangement"]
            data["arrangement"] = {**current, "approvals": {}, "shots": {}}
            actual = project.script_bytes(checked=False)
            if actual is not None and digest(actual) != current.get("page_digest", current["digest"]):
                data["manual_digest"] = digest(actual)
            data["arrangement"] = direction.status(project)
        if data.get("repairs"):
            if not edit.capabilities()["available"]["media_cli"]:
                raise ValueError("缺少局改验证端，暂不复用候选")
            from . import revision
            revision.current(project, final=bool(data["confirmed"] or data["delivery"]))
        if not any(data.get(k) for k in ("preview", "confirmed", "delivery", "package")):
            return data
        formal = bool(data["confirmed"] or data["delivery"] or data.get("package"))
        _, row, note = edit.active(project, use="final" if formal else "preview")
        if formal:
            edit.need_confirmation(project, row)
            data["document_confirmed"] = True
        if data["delivery"] or data.get("package"):
            report = measured(project, row, note)
            windows = review_windows(report, note)
            data["delivery"] = {**data["delivery"],
                                "review_prompts": ["短断音或尾音缺失", "字幕或窗口遮挡", "操作与来源及口播是否一致"],
                                "review_windows_ms": union(list(windows.values()), report["duration_ms"])}
            if data["delivery"]["review"]["state"] != "pending":
                current = checked_review(project, report, note)
                data["delivery"]["review"] = current
                if "historical_record" in current:
                    data.update(package=None, review_blocked="旧记录未覆盖连续复核区间，请补充看听")
                    return data
            if data.get("package"):
                pointer = documented(project, "交付/清单", manifest(project, note, report))
                if data["package"] != pointer:
                    raise ValueError("交付清单与当前项目不符")
                data["ready_for_delivery"] = True
    except (ValueError, KeyError, OSError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        data.update(document_confirmed=False, confirmed=None, package=None, delivery=None, preview=None,
                    repairs=None,
                    blocked=str(exc) if isinstance(exc, ValueError) else "原件、检查记录或复核版本失效")
    return data
