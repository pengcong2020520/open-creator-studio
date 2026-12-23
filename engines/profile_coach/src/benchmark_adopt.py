"""Adopt structured public creator methodology into a creator-dna/v1 profile.

Computes ALL candidate updates purely in memory, runs full single-document and
cross-field schema validation, and writes atomically (.tmp -> os.replace) ONLY
when every check passes. Rejects media, biometric, credential, cookie, or
local-path fields.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Set

from .validator import PUBLIC_FILES, resolve_public_dir, validate_cross_fields, validate_document, validate_profile

FORBIDDEN_KEYS: Set[str] = {
    "avatar_image", "face_image", "face_embedding", "portrait_path",
    "voice_sample", "voice_clone", "audio_file", "audio_url",
    "raw_video", "video_file", "video_url", "weight_path", "checkpoint",
    "cookie", "cookies", "auth_token", "api_key", "local_path", "private",
    "transcript_raw", "biometric", "speaker_embedding",
}

ALLOWED_TOP_KEYS: Set[str] = {
    "label", "category", "narrative_logic", "pacing_pattern",
    "visual_structure", "data_patterns", "growth_direction",
    "edit_rhythm_hints", "channel_keywords", "benchmark_feed_notes",
}

ALLOWED_RHYTHM_KEYS: Set[str] = {
    "avg_shot_sec", "title_hold_sec", "montage_ratio_target", "default_format",
}


def _scan_forbidden_keys(obj: Any, trail: str, hits: List[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if kl in FORBIDDEN_KEYS:
                hits.append(f"{trail}.{k}" if trail else str(k))
            _scan_forbidden_keys(v, f"{trail}.{k}" if trail else str(k), hits)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _scan_forbidden_keys(item, f"{trail}[{i}]", hits)


def _atomic_write_json(target: Path, data: Dict[str, Any]) -> None:
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)


def adopt_benchmark(profile_dir: Path, methodology_path: Path) -> Dict[str, Any]:
    public_dir = resolve_public_dir(profile_dir)
    if not methodology_path.exists():
        raise FileNotFoundError(f"Methodology JSON not found: {methodology_path}")

    payload = json.loads(methodology_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Methodology JSON must be an object.")

    forbidden_hits: List[str] = []
    _scan_forbidden_keys(payload, "", forbidden_hits)
    if forbidden_hits:
        raise ValueError(f"Rejected non-methodology fields: {forbidden_hits}")

    unknown_top = sorted(k for k in payload.keys() if k not in ALLOWED_TOP_KEYS)
    if unknown_top:
        raise ValueError(f"Unsupported top-level fields in methodology JSON: {unknown_top}")

    for req in ("label", "narrative_logic", "pacing_pattern", "data_patterns", "growth_direction"):
        if req not in payload or not payload[req]:
            raise ValueError(f"Missing required methodology field: {req}")

    # Load all existing public documents into memory first
    docs: Dict[str, Dict[str, Any]] = {}
    schema_map = dict(PUBLIC_FILES)
    for fname, _ in PUBLIC_FILES:
        fp = public_dir / fname
        if not fp.exists():
            raise FileNotFoundError(f"Missing required profile file: {fp}")
        docs[fname] = json.loads(fp.read_text(encoding="utf-8"))

    today = dt.date.today().isoformat()
    insight: Dict[str, Any] = {
        "label": str(payload["label"])[:64],
        "narrative_logic": [str(x)[:160] for x in list(payload["narrative_logic"])[:12]],
        "pacing_pattern": str(payload["pacing_pattern"])[:240],
        "data_patterns": [str(x)[:160] for x in list(payload["data_patterns"])[:10]],
        "growth_direction": str(payload["growth_direction"])[:240],
        "adopted_at": today,
    }
    if payload.get("category"):
        insight["category"] = str(payload["category"])[:40]
    if payload.get("visual_structure"):
        insight["visual_structure"] = [str(x)[:160] for x in list(payload["visual_structure"])[:10]]

    # 1. Stage style_dna.json update in memory
    style_new = copy.deepcopy(docs["style_dna.json"])
    existing = [
        item for item in style_new.get("benchmark_insights", [])
        if item.get("label") != insight["label"]
    ]
    existing.append(insight)
    style_new["benchmark_insights"] = existing[-20:]
    docs["style_dna.json"] = style_new
    pending_writes: Dict[str, Dict[str, Any]] = {"style_dna.json": style_new}

    # 2. Optional edit_rhythm_hints -> edit_grammar.json (in memory)
    rhythm = payload.get("edit_rhythm_hints")
    if isinstance(rhythm, dict) and rhythm:
        bad_r = sorted(k for k in rhythm.keys() if k not in ALLOWED_RHYTHM_KEYS)
        if bad_r:
            raise ValueError(f"Unsupported edit_rhythm_hints keys: {bad_r}")
        eg_new = copy.deepcopy(docs["edit_grammar.json"])
        if "avg_shot_sec" in rhythm:
            eg_new["shot_rhythm"]["avg_shot_sec"] = float(rhythm["avg_shot_sec"])
        if "title_hold_sec" in rhythm:
            eg_new["cold_open"]["title_hold_sec"] = float(rhythm["title_hold_sec"])
        if "montage_ratio_target" in rhythm:
            eg_new["cold_open"]["montage_ratio_target"] = float(rhythm["montage_ratio_target"])
        if "default_format" in rhythm:
            eg_new["default_format"] = str(rhythm["default_format"])
        docs["edit_grammar.json"] = eg_new
        pending_writes["edit_grammar.json"] = eg_new

    # 3. Optional channel_keywords / benchmark_feed_notes -> channel_dna.json (in memory)
    ch_kw = payload.get("channel_keywords")
    feed_notes = payload.get("benchmark_feed_notes")
    if ch_kw or feed_notes:
        ch_new = copy.deepcopy(docs["channel_dna.json"])
        if isinstance(ch_kw, list):
            seen = list(ch_new.get("title_keywords", []))
            for kw in ch_kw:
                kws = str(kw).strip()[:40]
                if kws and kws not in seen:
                    seen.append(kws)
            ch_new["title_keywords"] = seen[:24]
        if isinstance(feed_notes, list):
            bms = list(ch_new.get("rss_benchmarks", []))
            for note in feed_notes:
                focus = str(note).strip()[:80]
                if focus and len(bms) < 30:
                    bms.append({
                        "label": insight["label"][:64],
                        "feed_type": "manual_notes",
                        "topic_focus": focus,
                    })
            ch_new["rss_benchmarks"] = bms
        docs["channel_dna.json"] = ch_new
        pending_writes["channel_dna.json"] = ch_new

    # Validate EVERY candidate file + cross-field invariants BEFORE touching disk
    all_errors: List[str] = []
    for fname, candidate in pending_writes.items():
        for err in validate_document(candidate, schema_map[fname]):
            all_errors.append(f"{fname}: {err}")
    all_errors.extend(validate_cross_fields(docs))
    if all_errors:
        raise ValueError(f"Benchmark adoption validation failed (no files written): {all_errors}")

    # Atomic writes (.tmp -> os.replace)
    updated_files = sorted(pending_writes.keys())
    for fname in updated_files:
        _atomic_write_json(public_dir / fname, pending_writes[fname])

    validation = validate_profile(profile_dir)
    return {
        "ok": validation["ok"],
        "adopted_label": insight["label"],
        "updated_files": updated_files,
        "validation": validation,
    }
