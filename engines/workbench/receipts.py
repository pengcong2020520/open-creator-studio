"""Validate the media process response against the edit list and files on disk."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .storage import Project, digest, encode, fingerprint, local


def output_root(project: Project, mode: str) -> Path:
    section = "预览" if mode == "preview" else "交付"
    return local(project.folder, f"{section}/{project.data['plan']['digest']}")


def files(root: Path, mode: str, relative: Path):
    if not re.fullmatch(mode + r"-[a-f0-9]{64}/clip\.mp4", str(relative)):
        raise ValueError("输出位置或版本不符")
    clip = local(root, str(relative))
    report = local(root, str(relative.with_name("report.json")))
    if not clip.is_file() or not report.is_file():
        raise ValueError("已生成的媒体或检查记录缺失")
    return clip, report


def anchors(note: dict) -> list:
    points = {note["segments"][0][0], note["segments"][-1][1] - 1, *note["action_points_ms"]}
    result = []
    for row in note["mapping"]:
        start, end = row["source_ms"]
        for point in sorted(points):
            if start <= point < end:
                result.append([point, point - start + row["output_ms"][0]])
    return result


def check_report(report: dict, mode: str, note: dict, probe: dict):
    expected = {"schema_version": 1, "mode": mode, "source_sha256": note["sha256"],
                **{key: note[key] for key in ("mapping", "removed", "removed_ms", "duration_ms", "time_compressed")}}
    if encode({k: report.get(k) for k in expected}) != encode(expected):
        raise ValueError("原件、选段、时间映射或删时不匹配")
    checks = report["checks"]
    source, output = checks["source"], checks["output"]
    if (checks.get("ok") is not True or checks.get("independent_review") != "pending"
            or source["duration_ms"] != note["duration_ms"] + note["removed_ms"]
            or [source["width"], source["height"]] != probe["size"]
            or ("clock" in probe and encode(probe["clock"]) != encode(source))
            or output["video_codec"] != "h264" or output["audio_codec"] != "aac"
            or output["channels"] != source["channels"] or output["sample_rate"] != 48000
            or not 0 <= checks["max_frame_drift_us"] <= 1
            or any(abs(output[k] - note["duration_ms"]) > 1 for k in ("audio_duration_ms", "duration_ms"))
            or any(abs(output[k]) > 1000 for k in ("audio_start_us", "video_start_us"))
            or not {"black_ms", "silence_ms", "sample_peak_dbfs", "clipping_risk"} <= checks["scan"].keys()):
        raise ValueError("技术检查缺失或不一致")
    measured = [[a["source_ms"], a["output_ms"]] for a in checks["anchors"]]
    if (encode(measured) != encode(anchors(note))
            or any(not 0 <= a["mean_rgb_error"] <= 24 or
                   (a["audio_correlation"] is not None and a["audio_correlation"] < 0.7)
                   for a in checks["anchors"])):
        raise ValueError("关键动作的音画或时间点不符")


def validate_output(response: dict, out: Path, mode: str, note: dict, probe: dict):
    # The adapter is optional for planning. Import it only on the live render path.
    from engines.video_editing.src.workbench_media import MARK, dimensions, inspect_media

    if (response.get("ok") is not True or response.get("source_pinned") is not True
            or type(response.get("reused")) is not bool or type(response.get("render_ms")) is not int
            or response["render_ms"] < 0 or (response["reused"] and response["render_ms"] != 0)):
        raise ValueError("媒体端未核对原件或复用状态不完整")
    path = Path(response["output"])
    if path.is_absolute() and not path.is_relative_to(out):
        raise ValueError("媒体端返回了输出目录外的文件")
    relative = path.relative_to(out) if path.is_absolute() else path
    clip, receipt = files(out, mode, relative)
    raw = receipt.read_bytes()
    report = json.loads(raw)
    if encode(report) != encode({k: response[k] for k in report}) or fingerprint(clip) != report["output_sha256"]:
        raise ValueError("成片或检查记录与媒体端回执不同")
    check_report(report, mode, note, probe)
    info, _, marker = inspect_media(clip)
    source = report["checks"]["source"]
    size = dimensions(source, 960 if mode == "preview" else None)
    key = relative.parent.name.removeprefix(mode + "-")
    if (marker != f"{MARK}:{mode}:{key}" or encode(info) != encode(report["checks"]["output"])
            or (info["width"], info["height"]) != size
            or report["downscaled"] is not (max(size) < max(source["width"], source["height"]))):
        raise ValueError("回读的画面、音轨或版本不符")
    return relative, report, digest(raw)


def binding(project: Project, note: dict, mode: str, report: dict):
    video = report["checks"]["output"]
    return {"mode": mode, "platform": note["platform"], "plan": project.data["plan"]["digest"],
            "asset": note["source"], "source_sha256": note["sha256"], "grant": note["grant"],
            "action_points_ms": note["action_points_ms"], "review_ms": note["review_ms"], "source_pinned": True,
            "removed_ms": report["removed_ms"], "cut_notice": note["cut_notice"],
            "technical": {"size": [video["width"], video["height"]], "duration_ms": report["duration_ms"],
                          "audio": bool(video["channels"]), "max_frame_drift_us": report["checks"]["max_frame_drift_us"]}}


def saved(project: Project, note: dict, probe: dict, mode: str):
    """Resolve a versioned project pointer. A changed file is never silently regenerated."""
    item = project.data["delivery" if mode == "final" else "preview"]
    root = output_root(project, mode)
    if not item or not local(project.folder, item["file"]).is_relative_to(root):
        raise ValueError("缺少对应的已核验媒体")
    relative = Path(item["file"]).relative_to(root.relative_to(project.folder))
    clip, receipt = files(root, mode, relative)
    raw = receipt.read_bytes()
    report = json.loads(raw)
    if (receipt != local(project.folder, item["report"]) or digest(raw) != item["report_sha256"]
            or fingerprint(clip) != item["sha256"] or report["output_sha256"] != item["sha256"]):
        raise ValueError("输出或检查记录已被修改，保留文件并停止")
    check_report(report, mode, note, probe)
    expected = binding(project, note, mode, report)
    if encode({k: item.get(k) for k in expected}) != encode(expected):
        raise ValueError("媒体版本与当前剪辑单不符")
    return report
