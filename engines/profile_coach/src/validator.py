"""Strict pure-Python validator for creator-dna/v1 public profiles."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

SCHEMA_VERSION = "creator-dna/v1"

PUBLIC_FILES: List[Tuple[str, str]] = [
    ("profile.json", "profile.schema.json"),
    ("style_dna.json", "style_dna.schema.json"),
    ("brand_visual.json", "brand_visual.schema.json"),
    ("edit_grammar.json", "edit_grammar.schema.json"),
    ("channel_dna.json", "channel_dna.schema.json"),
    ("voice_lexicon.json", "voice_lexicon.schema.json"),
]

OPTIONAL_PUBLIC_FILES: Tuple[str, ...] = ("growth_roadmap.md",)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SCHEMA_DIR = REPO_ROOT / "spec" / "creator-dna-v1"


def _is_number(val: Any) -> bool:
    return _is_integer(val) or (isinstance(val, float) and math.isfinite(val))


def _is_integer(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _validate_node(value: Any, schema: Dict[str, Any], path: str, errors: List[str]) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        errors.append(f"{path}: expected a finite number")
        return
    if "const" in schema:
        if value != schema["const"] or type(value) is not type(schema["const"]):
            errors.append(f"{path}: expected const {schema['const']!r}, got {value!r}")
        return

    if "enum" in schema:
        if value not in schema["enum"]:
            errors.append(f"{path}: value {value!r} not in enum {schema['enum']!r}")
            return

    expected_type = schema.get("type")
    if expected_type == "object":
        if not isinstance(value, dict):
            errors.append(f"{path}: expected object, got {type(value).__name__}")
            return
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{path}.{req}: missing required field")
        ap_extra = schema.get("additionalProperties")
        if ap_extra is False:
            extra = sorted(k for k in value.keys() if k not in props)
            for k in extra:
                errors.append(f"{path}.{k}: unexpected field (additionalProperties=false)")
        elif isinstance(ap_extra, dict):
            for k, v in value.items():
                if k not in props:
                    _validate_node(v, ap_extra, f"{path}.{k}", errors)
        for k, sub_schema in props.items():
            if k in value:
                _validate_node(value[k], sub_schema, f"{path}.{k}", errors)
        return

    if expected_type == "array":
        if not isinstance(value, list):
            errors.append(f"{path}: expected array, got {type(value).__name__}")
            return
        min_items = schema.get("minItems")
        max_items = schema.get("maxItems")
        if min_items is not None and len(value) < min_items:
            errors.append(f"{path}: array length {len(value)} < minItems {min_items}")
        if max_items is not None and len(value) > max_items:
            errors.append(f"{path}: array length {len(value)} > maxItems {max_items}")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, elem in enumerate(value):
                _validate_node(elem, item_schema, f"{path}[{idx}]", errors)
        return

    if expected_type == "string":
        if not isinstance(value, str):
            errors.append(f"{path}: expected string, got {type(value).__name__}")
            return
        min_len = schema.get("minLength")
        max_len = schema.get("maxLength")
        if min_len is not None and len(value) < min_len:
            errors.append(f"{path}: string length {len(value)} < minLength {min_len}")
        if max_len is not None and len(value) > max_len:
            errors.append(f"{path}: string length {len(value)} > maxLength {max_len}")
        pat = schema.get("pattern")
        if pat is not None and re.search(pat, value) is None:
            errors.append(f"{path}: string {value!r} does not match pattern {pat!r}")
        return

    if expected_type == "integer":
        if not _is_integer(value):
            errors.append(f"{path}: expected integer, got {type(value).__name__}")
            return
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if minimum is not None and value < minimum:
            errors.append(f"{path}: {value} < minimum {minimum}")
        if maximum is not None and value > maximum:
            errors.append(f"{path}: {value} > maximum {maximum}")
        return

    if expected_type == "number":
        if not _is_number(value):
            errors.append(f"{path}: expected number, got {type(value).__name__}")
            return
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        if minimum is not None and value < minimum:
            errors.append(f"{path}: {value} < minimum {minimum}")
        if maximum is not None and value > maximum:
            errors.append(f"{path}: {value} > maximum {maximum}")
        return

    if expected_type == "boolean":
        if not isinstance(value, bool):
            errors.append(f"{path}: expected boolean, got {type(value).__name__}")
        return


def resolve_public_dir(profile_or_public_dir: Path) -> Path:
    p = profile_or_public_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    pub = p / "public"
    if pub.is_dir():
        return pub
    return p


def validate_document(doc: Dict[str, Any], schema_filename: str, schema_dir: Path = DEFAULT_SCHEMA_DIR) -> List[str]:
    schema_path = schema_dir / schema_filename
    if not schema_path.exists():
        return [f"missing schema file: {schema_path.name}"]
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    errors: List[str] = []
    _validate_node(doc, schema, "$", errors)
    return errors


def validate_cross_fields(docs: Dict[str, Dict[str, Any]]) -> List[str]:
    """Validate logical cross-field invariants inside creator-dna/v1 documents."""
    errors: List[str] = []

    def object_at(doc: dict, key: str) -> dict:
        value = doc.get(key)
        return value if isinstance(value, dict) else {}

    sd = docs.get("style_dna.json")
    if isinstance(sd, dict):
        pacing = object_at(sd, "pacing")
        ss = pacing.get("sweet_spot_beat_chars")
        mb = pacing.get("max_beat_chars")
        if isinstance(ss, list) and len(ss) == 2 and _is_integer(ss[0]) and _is_integer(ss[1]):
            if ss[0] > ss[1]:
                errors.append("style_dna.json: pacing.sweet_spot_beat_chars[0] > [1]")
            if _is_integer(mb) and ss[1] > mb:
                errors.append("style_dna.json: pacing.sweet_spot_beat_chars[1] > max_beat_chars")
        sp = object_at(sd, "sentence_profile")
        p50 = sp.get("p50_len_chars")
        p90 = sp.get("p90_len_chars")
        if _is_number(p50) and _is_number(p90) and p50 > p90:
            errors.append("style_dna.json: sentence_profile.p50_len_chars > p90_len_chars")

    eg = docs.get("edit_grammar.json")
    if isinstance(eg, dict):
        ap = object_at(eg, "avatar_policy")
        if _is_number(ap.get("target_ratio")) and _is_number(ap.get("max_ratio")):
            if ap["target_ratio"] > ap["max_ratio"]:
                errors.append("edit_grammar.json: avatar_policy.target_ratio > max_ratio")
        if _is_number(ap.get("fullscreen_open_sec")) and _is_number(ap.get("fullscreen_open_max_sec")):
            if ap["fullscreen_open_sec"] > ap["fullscreen_open_max_sec"]:
                errors.append("edit_grammar.json: avatar_policy.fullscreen_open_sec > fullscreen_open_max_sec")
        co = object_at(eg, "cold_open")
        if _is_number(co.get("title_hold_sec")) and _is_number(co.get("max_title_hold_sec")):
            if co["title_hold_sec"] > co["max_title_hold_sec"]:
                errors.append("edit_grammar.json: cold_open.title_hold_sec > max_title_hold_sec")
        fo = object_at(eg, "focus_overlays")
        ul = fo.get("underline_offset_px_range")
        if isinstance(ul, list) and len(ul) == 2 and _is_integer(ul[0]) and _is_integer(ul[1]):
            if ul[0] > ul[1]:
                errors.append("edit_grammar.json: focus_overlays.underline_offset_px_range[0] > [1]")
        lg = eg.get("layout_grammar")
        if isinstance(lg, dict):
            slr = lg.get("split_left_ratio")
            srr = lg.get("split_right_ratio")
            if _is_number(slr) and _is_number(srr):
                total_split = float(slr) + float(srr)
                if abs(total_split - 1.0) > 0.02:
                    errors.append(
                        f"edit_grammar.json: layout_grammar.split_left_ratio + split_right_ratio = {total_split:.4f} (must be 1.0 +/- 0.02)"
                    )
            stp = lg.get("slider_full_travel_pct")
            if isinstance(stp, list) and len(stp) == 2 and _is_number(stp[0]) and _is_number(stp[1]):
                if float(stp[0]) >= float(stp[1]):
                    errors.append("edit_grammar.json: layout_grammar.slider_full_travel_pct[0] >= [1]")

    bv = docs.get("brand_visual.json")
    if isinstance(bv, dict):
        sub = object_at(bv, "subtitle_style")
        if _is_integer(sub.get("min_chars_per_line")) and _is_integer(sub.get("max_chars_per_line")):
            if sub["min_chars_per_line"] >= sub["max_chars_per_line"]:
                errors.append("brand_visual.json: subtitle_style.min_chars_per_line >= max_chars_per_line")
        apd = bv.get("audio_playback_distinction")
        if isinstance(apd, dict):
            pnf = apd.get("playback_noise_floor_target_dbfs")
            if isinstance(pnf, list) and len(pnf) == 2 and _is_number(pnf[0]) and _is_number(pnf[1]):
                if float(pnf[0]) > float(pnf[1]):
                    errors.append("brand_visual.json: audio_playback_distinction.playback_noise_floor_target_dbfs[0] > [1]")

    ch = docs.get("channel_dna.json")
    if isinstance(ch, dict):
        platforms = ch.get("platforms")
        for idx, plat in enumerate(platforms if isinstance(platforms, list) else []):
            if not isinstance(plat, dict):
                continue
            td = plat.get("target_duration_sec")
            if isinstance(td, list) and len(td) == 2 and _is_integer(td[0]) and _is_integer(td[1]):
                if td[0] > td[1]:
                    errors.append(f"channel_dna.json: platforms[{idx}].target_duration_sec[0] > [1]")
        tw = ch.get("topic_weights")
        if isinstance(tw, dict):
            vals = [v for v in tw.values() if _is_number(v)]
            if len(vals) == 4:
                total = sum(vals)
                if not (0.95 <= total <= 1.05):
                    errors.append(f"channel_dna.json: topic_weights sum {total:.4f} outside [0.95, 1.05]")
        vg = ch.get("viral_genes")
        if isinstance(vg, dict):
            for field in ("optimal_duration_sec", "effective_fx_density_range", "effective_avatar_ratio_range"):
                arr = vg.get(field)
                if isinstance(arr, list) and len(arr) == 2 and _is_number(arr[0]) and _is_number(arr[1]):
                    if arr[0] > arr[1]:
                        errors.append(f"channel_dna.json: viral_genes.{field}[0] > [1]")
        tg = ch.get("title_grammar")
        if isinstance(tg, dict):
            pcr = tg.get("preferred_char_range")
            if isinstance(pcr, list) and len(pcr) == 2 and _is_integer(pcr[0]) and _is_integer(pcr[1]):
                if pcr[0] > pcr[1]:
                    errors.append("channel_dna.json: title_grammar.preferred_char_range[0] > [1]")
        pcg = ch.get("platform_compliance_gates")
        if isinstance(pcg, dict):
            per_plat = pcg.get("per_platform")
            if isinstance(per_plat, dict):
                for plat_slug, gate in per_plat.items():
                    if not isinstance(gate, dict):
                        continue
                    hd = gate.get("highlight_duration_sec")
                    if isinstance(hd, list) and len(hd) == 2 and _is_integer(hd[0]) and _is_integer(hd[1]):
                        if hd[0] > hd[1]:
                            errors.append(
                                f"channel_dna.json: platform_compliance_gates.per_platform.{plat_slug}.highlight_duration_sec[0] > [1]"
                            )

    return errors


def candidate_errors(docs: Dict[str, Any], schema_dir: Path = DEFAULT_SCHEMA_DIR) -> List[str]:
    """Validate complete profiles. Never run semantic checks on malformed branches."""
    errors: List[str] = []
    for name, schema in PUBLIC_FILES:
        if name not in docs:
            errors.append(f"{name}: missing required public file")
            continue
        issues = validate_document(docs[name], schema, schema_dir)
        errors.extend(f"{name}: {message}" for message in issues)
    return errors + validate_cross_fields(docs)


def validate_profile(profile_or_public_dir: Path, schema_dir: Path = DEFAULT_SCHEMA_DIR) -> Dict[str, Any]:
    public_dir = resolve_public_dir(profile_or_public_dir)
    errors: List[str] = []
    checked_files: List[str] = []
    loaded_docs: Dict[str, Dict[str, Any]] = {}

    if not public_dir.exists() or not public_dir.is_dir():
        return {
            "ok": False,
            "public_dir": str(public_dir),
            "checked_files": [],
            "errors": [f"public directory not found: {public_dir.name}"],
        }

    if (public_dir / "private").exists():
        errors.append("public/private: private directory must stay sibling to public/, never inside public/")

    for data_file, schema_file in PUBLIC_FILES:
        fp = public_dir / data_file
        if not fp.exists():
            continue
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{data_file}: invalid JSON ({exc})")
            loaded_docs[data_file] = None
            continue
        loaded_docs[data_file] = doc
        checked_files.append(data_file)

    for opt_file in OPTIONAL_PUBLIC_FILES:
        if (public_dir / opt_file).exists():
            checked_files.append(opt_file)

    errors.extend(candidate_errors(loaded_docs, schema_dir))

    return {
        "ok": len(errors) == 0,
        "schema_version": SCHEMA_VERSION,
        "public_dir": str(public_dir),
        "checked_files": checked_files,
        "errors": errors,
    }
