"""Resolve shot evidence independently of proposed visual labels."""
from __future__ import annotations

import json
import math
import subprocess
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=128)
def _streams(path: str, identity: tuple) -> frozenset[str]:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries", "stream=codec_type",
         "-of", "csv=p=0", path], capture_output=True, text=True, timeout=15,
    )
    return frozenset(result.stdout.splitlines()) if not result.returncode else frozenset()


def evidence_path(record: dict) -> str:
    for key in ("real_media_path", "resolved_path", "asset_path", "media_path", "path"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def has_media(record: dict, medium: str = "") -> bool:
    name = evidence_path(record)
    if not name:
        return False
    try:
        path = Path(name).resolve()
        stat = path.stat()
        if not path.is_file() or not stat.st_size:
            return False
        streams = _streams(str(path), (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
        return "video" in streams or (medium in ("", "real_audio_waveform") and "audio" in streams)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return False


CAPTURES = {"real_browser_recording": "real_screencast", "real_camera_footage": "real_camera_footage"}
# A critical gap of unknown purpose must not silently fall back to "any playable file".
NON_OPERATION_GAPS = {"ai_video_generation", "ai_image_generation", "diagram", "illustration",
                      "reference_document", "audio_sample", "screen_capture", "result_replay"}


def critical(gap: dict) -> bool:
    return str(gap.get("priority") or "P0").strip().upper() not in {"P1", "P2", "P3", "P4"}


def requires_capture(gap: dict) -> bool:
    purpose = str(gap.get("gap_type") or "")
    return bool(gap.get("requires_capture") or gap.get("requires_recording") or purpose in CAPTURES
                or (critical(gap) and purpose not in NON_OPERATION_GAPS))


def recording(shot: dict, asset: dict, *provenance: dict) -> bool:
    """Check a declared capture, including contrary provenance on a manifest entry.

    Stream inspection alone cannot establish what happened on screen. The
    project workflow separately binds permission and observed source intervals.
    """
    for record in (shot, asset, *provenance):
        if record.get("is_mock_ui") or record.get("source_kind", "capture") != "capture":
            return False
        if record.get("visual_medium", "real_screencast") not in {"real_screencast", "real_camera_footage"}:
            return False
    if shot.get("visual_medium") not in {"real_screencast", "real_camera_footage"}:
        return False
    if not has_media(asset, "real_screencast"):
        return False
    path = Path(evidence_path(asset)).resolve()
    try:
        stat = path.stat()
        return _moving_video(str(path), (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


@lru_cache(maxsize=128)
def _moving_video(path: str, identity: tuple) -> bool:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "v:0",
         "-read_intervals", "%+#8", "-count_frames", "-show_entries", "stream=nb_read_frames:format_tags=comment",
         "-of", "json", path], capture_output=True, text=True, timeout=15, check=True)
    data = json.loads(probe.stdout)
    tag = data.get("format", {}).get("tags", {}).get("comment", "")
    return (not tag.startswith("ocs-cut-v1:preview:") and bool(data.get("streams"))
            and int(data["streams"][0].get("nb_read_frames", 0)) > 1)


def resolve_assets(shotlist: dict, manifest: dict | None, *, workbench=False) -> tuple:
    """External confirmations close tasks. Only measured assets count as real time."""
    manifest = (shotlist.get("asset_manifest") or {}) if manifest is None else manifest
    if not isinstance(manifest, dict) or not isinstance(manifest.get("fulfilled_gap_ids", []), list):
        raise ValueError("Expected an asset manifest with a list of fulfilled gap IDs")
    ids = {str(k).strip() for k in manifest.get("fulfilled_gap_ids", []) if str(k).strip()}
    source = manifest.get("assets") or {}
    if isinstance(source, list):
        source = {r.get("gap_id") or r.get("shot_id"): r for r in source if isinstance(r, dict)}
    records = {key: (value if isinstance(value, dict) else {"path": value})
               for key, value in source.items()}
    shots = {s.get("shot_id"): s for s in shotlist.get("shots", [])}
    bound = {}
    for sid, shot in shots.items():
        entry = records.get(sid, {})
        if entry.get("shot_id", sid) == sid and evidence_path(entry):
            bound[sid] = entry
        elif evidence_path(shot):
            bound[sid] = shot

    pending, seen = [], set()
    gaps = list(shotlist.get("asset_gap_list") or []) + list(shotlist.get("unfulfilled_p0_asset_gaps") or [])
    for raw in gaps:
        gap = raw if isinstance(raw, dict) else {"gap_id": str(raw)}
        gid = gap.get("gap_id") or gap.get("id")
        sid = gap.get("shot_id")
        entry = records.get(gid) or records.get(sid) or {}
        if sid and entry.get("shot_id", sid) != sid:
            entry = {}
        if evidence_path(entry):
            item = entry
        elif evidence_path(gap):
            item = gap
        else:
            item = bound.get(sid, {})
        medium = shots.get(sid, {}).get("visual_medium", "")
        purpose = str(gap.get("gap_type") or "")
        needs_capture = workbench and requires_capture(gap)
        if needs_capture:
            shot = shots.get(sid, {})
            # Retain the explicit recording contract of older shot lists. An
            # unspecified obligation also needs a positive source declaration.
            declared = (purpose in CAPTURES or shot.get("source_kind") == "capture"
                        or item.get("source_kind") == "capture")
            resolved = (declared and medium == CAPTURES.get(purpose, medium)
                        and recording(shot, item, gap, entry))
        elif workbench and purpose == "screen_capture":
            resolved = (medium == "real_webpage_capture" and has_media(item, medium)
                        and all(r.get("source_kind", "capture") == "capture" for r in (shots[sid], item, gap)))
        else:
            resolved = has_media(item, medium)
        if resolved and sid in shots:
            bound[sid] = item
        if not needs_capture and not evidence_path(item) and not gap.get("requires_media"):
            resolved = (gid or sid) in ids
        key = gid or sid or str(gap)
        blocking = critical(gap) if workbench else str(gap.get("priority", "P0")).upper() == "P0"
        if not resolved and blocking and key not in seen:
            pending.append(gap)
            seen.add(key)
    return bound, pending


def shot_duration(shot: dict, previous: float) -> tuple[float, float, bool]:
    """Return elapsed time from endpoints only. Reject stale derived fields."""
    try:
        start, end = shot["t_start"], shot["t_end"]
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in (start, end)):
            raise ValueError
        if not 0 <= start < end:
            raise ValueError
        duration = end - start
        derived = shot.get("duration_sec", duration)
        ok = (abs(start - previous) <= 0.001 and type(derived) in (float, int)
              and math.isclose(duration, derived, abs_tol=0.001))
        return duration, end, ok
    except (KeyError, TypeError, ValueError, OverflowError):
        return 0.0, previous, False


def duplicated_images(shots: list, bound: dict) -> list[str]:
    seen, duplicates = {}, []
    for idx, shot in enumerate(shots):
        sid = shot.get("shot_id") or f"S{idx + 1:02d}"
        if shot.get("reusable_reference") is True:
            continue
        medium = str(shot.get("visual_medium", "")).lower()
        generated = (medium in {"real_ai_image", "ai_image", "generated_image", "generated_static_image", "generated_still", "ai_generated_image"}
                     or shot.get("visual_kind") in {"generated_image", "generated_static_image"}
                     or shot.get("is_generated_image") is True
                     or shot.get("asset_type") in {"ai_image_generation", "generated_image", "generated_static_image"}
                     or isinstance(shot.get("generated_image"), dict))
        nested = shot.get("generated_image") or {}
        keys = set()
        for kind in ("path", "id"):
            values = [shot.get(f"generated_image_{kind}"), shot.get(f"generated_static_image_{kind}")]
            if isinstance(nested, dict):
                values.append(nested.get(kind))
            elif kind == "path":
                values.append(nested)
            if generated:
                for item in (shot, bound.get(sid, {})):
                    values.extend([item.get(f"image_{kind}"), item.get(f"asset_{kind}"),
                                   evidence_path(item) if kind == "path" else item.get("media_id")])
            for raw in values:
                if raw is not None and str(raw).strip():
                    value = str(raw).strip()
                    keys.add((kind, str(Path(value).resolve()) if kind == "path" else value))
        if any(key in seen for key in keys):
            duplicates.append(sid)
        for key in keys:
            seen[key] = sid
    return duplicates
