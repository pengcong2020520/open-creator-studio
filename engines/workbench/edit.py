"""Single-source edits, immutable handoffs and measured review receipts."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from engines.video_director.src.director import evaluate_media_gate

from . import direction, receipts
from .assets import intervals, resolve
from .storage import REPO, Project, digest, encode, local, save

MEDIA_TOOL = REPO / "engines/video_editing/src/workbench_media.py"


def capabilities():
    tools = {key: bool(shutil.which(key)) for key in ("ffmpeg", "ffprobe")}
    tools["media_cli"] = MEDIA_TOOL.is_file() and not MEDIA_TOOL.is_symlink()
    return {"available": tools, "render": all(tools.values()), "native_editor": "plan_only"}


def timeline(ref: str, segments: list) -> list:
    cursor, shots = 0, []
    for start, end in segments:
        total = cursor + end - start
        shots.append({"shot_id": "S" + digest(encode([ref, start, end]))[:12], "track_id": "main",
                      "source_id": ref, "source_in_ms": start, "source_out_ms": end,
                      "t_start": cursor / 1000, "t_end": total / 1000,
                      "layout_mode": "full_frame", "audio": "original"})
        cursor = total
    return shots


def contains(spans, target):
    # Adjacent cuts preserve an operation across a shot boundary.
    cursor = target[0]
    for start, end in spans:
        if start > cursor:
            return False
        cursor = max(cursor, end)
        if cursor >= target[1]:
            return True
    return False


def evidence(project, asset, segments, operations, *, use="preview", grant_sha256=None):
    source, row, *_ = resolve(project, asset, use=use, grant_sha256=grant_sha256)
    grant = row["grant"]
    duration = row["probe"]["duration_ms"]
    intervals(segments, duration)
    if not isinstance(operations, list):
        raise ValueError("操作证据应为区间列表")
    if operations:
        intervals(operations, duration)
    shots = timeline(asset, segments)
    issues = []
    # The single-source cutter keeps the original audio. A silent video remains usable as picture.
    probe = row["probe"]
    count = probe.get("audio_tracks", 0 if not probe["audio"] else 1 if "clock" in probe else None)
    if count != 1:
        if count == 0:
            code, reason = "original_audio_missing", "没有原声音轨。请换原件，或只用画面并另配已获准的声音"
        elif count is None:
            code, reason = "audio_unverified", "未核实原声音轨数量，请用 ffprobe 重新扫描"
        else:
            code, reason = "audio_track_required", "有多条原声音轨，请先选择一轨并导入获准的单轨副本"
        issues.append({"code": code, "tracks": count, "reason": reason})
    gaps = []
    for i, span in enumerate(operations):
        if not contains(grant["proof"], span) or not contains(segments, span):
            issues.append({"operation": span, "reason": "未登记完整证据或剪点切断操作"})
            continue
        shot = next(s for s, (start, end) in zip(shots, segments) if start <= span[0] < end)
        gaps.append({"gap_id": f"op-{i}", "shot_id": shot["shot_id"], "requires_media": True,
                     "priority": "P0", "gap_type": "real_browser_recording"})
    # Only this transient object can contain an absolute path.
    medium = "real_screencast" if grant["kind"] == "capture" else grant["kind"]
    live = [dict(s, visual_medium=medium, source_kind=grant["kind"], asset_path=str(source)) for s in shots]
    report = evaluate_media_gate({"shots": live, "asset_gap_list": gaps}, {}, {}, workbench=True)
    issues.extend({"reason": v["code"]} for v in report["violations"])
    return source, row, shots, issues


def timing(shots, segments, duration, operations, points) -> dict:
    if (len(segments) > 128 or not isinstance(points, list)
            or any(type(p) is not int for p in points)):
        raise ValueError("选段过多或动作点不是整数毫秒")
    # Check both edges of continuous claims. A cut-through claim is a plan gap,
    # so leave it visible instead of sending an invalid action point downstream.
    actions = set(points)
    for start, end in operations:
        if contains(segments, [start, end]):
            actions.update([start, end - 1])
    if len(actions) > 64 or any(not any(s <= p < e for s, e in segments) for p in actions):
        raise ValueError("动作点超过 64 个或落在删去的区间")
    cuts = [round(s["t_end"] * 1000) for s in shots]
    mapping, removed = [], []
    previous = cursor = 0
    for (start, end), cut in zip(segments, cuts, strict=True):
        if previous != start:
            removed.append({"source_ms": [previous, start], "at_ms": cursor})
        mapping.append({"source_ms": [start, end], "output_ms": [cursor, cut]})
        previous, cursor = end, cut
    if previous != duration:
        removed.append({"source_ms": [previous, duration], "at_ms": cursor})
    omitted = duration - cursor
    clock = {"mapping": mapping, "segments": segments, "action_points_ms": sorted(actions)}
    targets = [out for _, out in receipts.anchors(clock)]
    return {**clock, "duration_ms": cursor, "removed": removed,
            "omitted_ms": [r["source_ms"] for r in removed], "removed_ms": omitted,
            "time_compressed": bool(removed),
            "cut_notice": f"共省略 {omitted} 毫秒，原始耗时请按源时间核对。" if omitted else "未删时。",
            "review_ms": sorted({cursor // 2, *cuts[:-1], *targets})}


def plan(project: Project, asset: str, segments: list, operations: list, points: list, lines=None, *, repair_base=False):
    if repair_base and (lines or not project.data.get("arrangement")):
        raise ValueError("局改底片需本期编排稿，不与原声句选择混用")
    if repair_base:
        _, draft = direction.current(project)
        direction.handoff(project, [item["id"] for item in draft["lines"]], "edit")
    linked = None if repair_base else direction.original_cut(project, lines, asset, segments)
    if linked:
        if not isinstance(operations, list):
            raise ValueError("操作证据应为区间列表")
        operations = operations or linked["operations"]
        if any(span not in operations for span in linked["operations"]):
            raise ValueError("不能省略编排中的操作证据")
    _, row, shots, gaps = evidence(project, asset, segments, operations)
    note = {"project": project.data["id"], "platform": project.data["platform"],
            "base": project.base, "source": asset, "sha256": row["sha256"],
            "grant": digest(encode(row["grant"])), "operations": operations,
            "shots": shots, "gaps": gaps, "editor": "plan_only",
            **timing(shots, segments, row["probe"]["duration_ms"], operations, points)}
    if linked:
        note["arrangement"] = linked
    if repair_base:
        note["repair_base"] = True
    details = {k: note[k] for k in ("review_ms", "removed_ms", "cut_notice", "gaps")}
    tools = capabilities()
    details["missing_dependencies"] = [k for k, available in tools["available"].items() if not available]
    previous = project.data["plan"]
    if previous:
        before = local(project.folder, previous["file"]).read_bytes()
        if digest(before) != previous["digest"]:
            raise ValueError("旧剪辑单已手调，保留文件并停止")
        old = json.loads(before)
        if old == {**note, "base": old["base"]}:
            return {**project.status(), "status": "reused", **details}
    raw = encode(note)
    key = digest(raw)
    path = local(project.folder, f"剪辑/{key}.json")
    if not path.exists():
        save(path, raw)
    if path.read_bytes() != raw:
        raise ValueError("剪辑单已被手动修改，已保留原件")
    status = project.commit(plan={"file": str(path.relative_to(project.folder)), "digest": key,
                                  "asset": asset}, confirmed=None, preview=None, delivery=None, package=None,
                            **({"repairs": None} if project.data.get("repairs") else {}))
    return {**status, "status": "plan_only", **details}


def active(project: Project, *, use="preview"):
    pointer = project.data["plan"]
    if not pointer:
        raise ValueError("需要本期剪辑单")
    raw = local(project.folder, pointer["file"]).read_bytes()
    note = json.loads(raw)
    if (digest(raw) != pointer["digest"] or note["project"] != project.data["id"]
            or note["platform"] != project.data["platform"] or note["source"] != pointer["asset"]):
        raise ValueError("剪辑单指纹、项目或平台已变化")
    source, row, shots, gaps = evidence(project, note["source"], note["segments"], note["operations"],
                                       use=use, grant_sha256=note["grant"])
    linked = note.get("arrangement")
    keys = [row["id"] for row in linked["lines"]] if linked else None
    if note.get("repair_base"):
        if linked or not project.data.get("arrangement"):
            raise ValueError("缺少局改底片对应的编排")
    elif linked != direction.original_cut(project, keys, note["source"], note["segments"]):
        raise ValueError("编排、镜头或确认范围已变化")
    if shots != note["shots"] or row["sha256"] != note["sha256"]:
        raise ValueError("素材或许可已变，请重新制定剪辑单")
    if gaps or note["gaps"]:
        for issue in gaps + note["gaps"]:
            if "tracks" in issue:
                raise ValueError(issue["reason"])
        raise ValueError("关键操作证据不完整，请补证或调整剪点")
    if "action_points_ms" not in note:
        raise ValueError("请重新生成带时间映射的剪辑单")
    clock = timing(shots, note["segments"], row["probe"]["duration_ms"], note["operations"], note["action_points_ms"])
    if encode(clock) != encode({k: note[k] for k in clock}):
        raise ValueError("剪辑单时间映射不符")
    if project.data["preview"]:
        receipts.saved(project, note, row["probe"], "preview")
    return source, row, note


def approval(project):
    values = [project.data[k] for k in ("id", "title", "platform", "profile", "plan", "preview")]
    if project.data.get("repairs"):
        values.extend([project.data["repairs"], project.data.get("arrangement")])
    return digest(encode(values + [project.body]))


def confirm(project):
    _, _, note = active(project, use="final")
    if not note.get("arrangement", {}).get("full", True):
        raise ValueError("已选局部仅供预览，整片需确认所有句子")
    if note.get("repair_base") or project.data.get("repairs"):
        from . import revision
        revision.current(project, final=True)
    token = approval(project)
    if token == project.data["confirmed"]:
        return {**project.status(), "status": "reused"}
    return project.commit(confirmed=token, delivery=None, package=None)


def need_confirmation(project, row):
    if row["grant"]["use"] != "final" or project.data["confirmed"] != approval(project):
        raise ValueError("需要当前内容的确认和正式输出许可")


def encode_original(source, note, mode, scratch, out):
    request = scratch / "request.json"
    save(request, encode({"source": str(source), "segments": note["segments"], "mode": mode,
                          "source_sha256": note["sha256"], "action_points_ms": note["action_points_ms"]}))
    result = subprocess.run([sys.executable, "-B", MEDIA_TOOL, "--request", request, "--output-dir", out],
                            cwd=scratch, text=True, capture_output=True, timeout=3600,
                            env={"PATH": os.environ["PATH"], "HOME": str(scratch), "TMPDIR": str(scratch),
                                 "PYTHONUTF8": "1"})
    response = json.loads(result.stdout)
    if result.returncode:
        response["ok"] = False
    return response


def same_cut(project, source, note, mode, prior, report):
    """Verify the original cutter's versioned path and the marker in the actual clip.

    Only called after active() and saved() have checked the live sources, permissions,
    project binding and bytes of the clip and the report. A file found on disk alone
    never qualifies. Unknown writer versions must go through the full media CLI.
    """
    from engines.path_checks import protect_inputs
    from engines.video_editing.src import workbench_media as media

    clip = local(project.folder, prior["file"])
    receipt = local(project.folder, prior["report"])
    protect_inputs([clip, receipt], [source])
    info = report["checks"]["source"]
    output = report["checks"]["output"]
    actions = note["action_points_ms"]
    mapping, removed, duration = media.edit_list(note["segments"], info["duration_ms"], actions)
    size = media.dimensions(info, 960 if mode == "preview" else None)
    if (mapping != report["mapping"] or removed != report["removed"] or duration != report["duration_ms"]
            or (output["width"], output["height"]) != size
            or report["downscaled"] is not (max(size) < max(info["width"], info["height"]))):
        raise ValueError("已核验媒体的时间或画幅与当前剪辑单不符")
    # Recreate the v1 writer's key using its original mapping key order, not the
    # alphabetized project JSON. A different writer or toolchain means a cache miss.
    versions = [media.run([tool, "-version"]).splitlines()[0].decode() for tool in ("ffmpeg", "ffprobe")]
    dependencies = [media.digest(MEDIA_TOOL), versions, note["sha256"], mode, mapping, actions, size]
    key = digest(json.dumps(dependencies).encode())
    if clip.parent.name != f"{mode}-{key}":
        return False
    marker = media.probe(clip, "format_tags=comment")["format"].get("tags", {}).get("comment")
    if marker != f"{media.MARK}:{mode}:{key}":
        raise ValueError("成片内的版本标记不符，已保留原文件")
    return True


def render(project: Project, mode: str) -> dict:
    caps = capabilities()
    if not caps["render"] and project.data["plan"]:
        return {"ok": False, "error": "缺少媒体端或依赖，保留剪辑单", "status": "plan_only",
                "plan": project.data["plan"], **caps}
    source, row, note = active(project, use=mode)
    if mode == "preview" and note.get("repair_base"):
        _, draft = direction.current(project)
        direction.handoff(project, [item["id"] for item in draft["lines"]], "edit")
    target = "delivery" if mode == "final" else "preview"
    prior = project.data[target]
    if mode == "final":
        need_confirmation(project, row)
        if note.get("repair_base") or project.data.get("repairs"):
            from . import finishing
            return finishing.render(project, source, row, note)
    started = time.monotonic()
    if prior and not note.get("repair_base") and not project.data.get("repairs"):
        report = receipts.saved(project, note, row["probe"], mode)
        if same_cut(project, source, note, mode, prior, report):
            # External file managers need not respect the workbench lock.
            active(project, use=mode)
            if mode == "final":
                receipts.saved(project, note, row["probe"], mode)
            project.unchanged()
            return {**project.status(), "status": "reused", "reused": True, "render_ms": 0,
                    "validation": "verified_files", "elapsed_ms": round((time.monotonic() - started) * 1000)}
    root = receipts.output_root(project, mode)
    # New results stay staged until the media report, original and project all agree.
    # Without a current matching receipt the media CLI always decodes and verifies.
    with tempfile.TemporaryDirectory(dir=project.folder, prefix=".render-") as d:
        scratch = Path(d)
        out = root if root.exists() else scratch / "out"
        response = encode_original(source, note, mode, scratch, out)
        if response.get("ok") is not True:
            return {"ok": False, "status": "plan_only", "plan": project.data["plan"],
                    "error": response.get("error", "媒体处理失败")}
        if out.is_symlink() or (response.get("reused") and out != root):
            raise ValueError("媒体端输出目录或复用状态不符")
        relative, report, report_hash = receipts.validate_output(response, out, mode, note, row["probe"])
        active(project, use=mode)
        project.unchanged()
        if out != root:
            root.parent.mkdir(exist_ok=True)
            out.rename(root)
        path = (root / relative).relative_to(project.folder)
        stats = {"reused": response["reused"], "render_ms": response["render_ms"],
                 "elapsed_ms": round((time.monotonic() - started) * 1000)}
        if prior and response["reused"]:
            if prior["file"] != str(path) or prior["report_sha256"] != report_hash:
                raise ValueError("已存媒体版本与本次回读不符")
            return {**project.status(), "status": "reused", **stats}
        item = {**receipts.binding(project, note, mode, report), "file": str(path), "sha256": report["output_sha256"],
                "report": str(path.with_name("report.json")), "report_sha256": report_hash,
                "based_on": project.base, "review": {"state": "pending"}, **stats}
        changes = {target: item, "package": None}
        if mode == "preview":
            changes.update(confirmed=None, delivery=None)
        else:
            item["confirmed"] = project.data["confirmed"]
        return {**project.commit(**changes), "status": "exported", **stats}
