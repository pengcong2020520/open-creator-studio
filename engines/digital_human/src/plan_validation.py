"""One avatar plan contract for planning, packing, and acceptance."""
from __future__ import annotations

import math
from pathlib import Path

from engines.profile_coach.src.validator import validate_document


def number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def require_positive(name, value):
    if not number(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")


def validate_avatar_plan(plan: dict) -> None:
    schema_dir = Path(__file__).resolve().parents[1] / "schema"
    errors = validate_document(plan, "avatar_plan.schema.json", schema_dir)
    if errors:
        raise ValueError("Invalid avatar plan: " + ", ".join(errors))
    total = plan["total_duration_sec"]
    require_positive("total_duration_sec", total)
    mode = plan["avatar_mode"]
    elapsed = previous = 0.0
    ids = set()
    for s in plan["segments"]:
        sid = s["id"]
        if sid.casefold() in ids:
            raise ValueError(f"Duplicate avatar segment ID: {sid}")
        ids.add(sid.casefold())
        start, end, duration = s["t_start"], s["t_end"], s["duration_sec"]
        if not previous <= start < end <= total or abs(end - start - duration) > 0.0001:
            raise ValueError(f"Invalid avatar interval for {sid}")
        if mode == "none" or (mode == "circle_only" and s["role"] == "full_open"):
            raise ValueError(f"Avatar mode {mode} does not allow {sid}")
        if s["role"] == "silent_listen" and not plan["silent_listen_enabled"]:
            raise ValueError(f"Silent listening not enabled for {sid}")
        pad, trim = s.get("pad_to_frames"), s.get("trim_back_sec")
        if pad is not None and (type(pad) is not int or pad <= 0):
            raise ValueError(f"Invalid frame padding for {sid}")
        if trim is not None:
            require_positive(f"{sid}.trim_back_sec", trim)
        previous = end
        elapsed += duration
    ratio = elapsed / total
    if (abs(elapsed - plan["avatar_duration_sec"]) > 0.0001 or ratio > plan["max_ratio"] + 1e-8
            or abs(ratio - plan["avatar_ratio"]) > 0.000051 or plan["avatar_ratio"] > plan["max_ratio"] + 1e-8):
        raise ValueError("[E_AVATAR_RATIO_TOO_HIGH] Avatar durations or ratios do not match the timeline")
