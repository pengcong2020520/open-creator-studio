"""Verify the actual encoded masters and every page of the review pack."""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path


def media_duration(path: Path, stream: str) -> float:
    if not path.is_file():
        raise ValueError(f"Missing media: {path}")
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", "stream=duration",
         "-of", "json", str(path.resolve())], capture_output=True, text=True, check=True,
    )
    rows = json.loads(probe.stdout)["streams"]
    duration = float(rows[0].get("duration", 0)) if rows else 0
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError(f"Missing or empty {stream} in {path}")
    return duration


def measure_mix(path: Path) -> dict:
    # Measure the decoded AAC, including any additional peaks introduced by the codec.
    probe = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", str(path.resolve()),
         "-map", "0:a:0", "-af", "loudnorm=print_format=json", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    block = re.search(r'\{\s*"input_i".*?\}', probe.stderr, re.S)
    if not block:
        raise ValueError(f"No loudness measurement for {path}")
    values = json.loads(block.group())
    result = {}
    for key, dst in (("input_i", "lufs"), ("input_tp", "true_peak_dbtp")):
        value = float(values[key])
        if not math.isfinite(value):
            raise ValueError(f"Silent or unmeasurable master: {path}")
        result[dst] = value
    return result


def contact_pages(template: str, duration: float, fps: float, tile: str) -> list[dict]:
    columns, rows = (int(n) for n in tile.split("x"))
    if min(rows, columns) < 1 or rows * columns > 256 or not 0.05 <= fps <= 10:
        raise ValueError("Invalid contact sheet tile or sample rate")
    per_page = rows * columns / fps
    count = math.ceil(duration / per_page - 1e-9)
    return [{"path": template.replace("%03d", f"{i + 1:03d}"), "start_s": round(i * per_page, 6),
             "end_s": round(min(duration, (i + 1) * per_page), 6)} for i in range(count)]


def verify_master(plan: dict) -> dict:
    """Read declared artifacts only. Never execute shell commands supplied in a plan."""
    outputs = plan["dual_version_outputs"]
    guard = plan["qa_pack_24mb_guard"]
    limit = float(plan["loudness_target"]["true_peak_dbtp"])
    if not math.isfinite(limit):
        raise ValueError("Invalid peak target")
    expected_audio = media_duration(Path(plan["sources"]["voice_wav"]), "a:0")
    expected_video = media_duration(Path(plan["sources"]["base_video"]), "v:0")
    errors = []
    masters = {}
    if "delivery_variant" in plan:
        variant = plan["delivery_variant"]
        if variant not in ("with_bgm", "no_bgm") or set(outputs) & {"with_bgm", "no_bgm"} != {variant}:
            raise ValueError("Expected exactly the selected mix")
    elif not outputs.get("with_bgm"):
        errors.append("E_MISSING_BGM_MASTER")
    for variant in ("with_bgm", "no_bgm"):
        if variant not in outputs:
            continue
        if not outputs[variant]:
            errors.append(f"E_MISSING_MASTER:{variant}")
            continue
        path = Path(outputs[variant])
        video, audio = media_duration(path, "v:0"), media_duration(path, "a:0")
        mix = measure_mix(path)
        masters[variant] = dict(mix, audio_duration_s=audio, video_duration_s=video, path=str(path))
        if max(abs(video - expected_video), abs(audio - expected_audio), abs(audio - video)) > 0.08:
            errors.append(f"E_MASTER_DURATION:{variant}")
        if mix["true_peak_dbtp"] > limit:
            errors.append(f"E_MASTER_TRUE_PEAK:{variant}")

    pages = contact_pages(guard["contact_sheet"], expected_video, guard["fps"], guard["tile"])
    total = 0
    for page in pages:
        path = Path(page["path"])
        size = path.stat().st_size if path.is_file() else 0
        total += size
        page["size_bytes"] = size
        if size <= 0 or size > guard["max_single_jpg_kb"] * 1024:
            errors.append(f"E_CONTACT_SHEET_SIZE:{path.name}")
    if total > 24 * 1024 * 1024:
        errors.append("E_QA_PACK_LIMIT")
    return {"ok": not errors, "errors": errors, "masters": masters, "pages": pages,
            "total_bytes": total, "profile_id": plan["profile_id"]}
