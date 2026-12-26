"""Profile-driven video editing gates: concise subtitles, theme tokens, cover audit, master plan & delivery."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engines.video_director.src.director import evaluate_media_gate

from .master_checks import contact_pages, media_duration, verify_master
from .fx_engine import (
    compute_safe_zone,
    load_shotcraft_library,
    match_shotcraft_card,
    select_local_recipe,
    render_budget,
    validate_canvas_spec,
)

ENGINE_ROOT = Path(__file__).resolve().parents[1]
LOCALES_DIR = ENGINE_ROOT / "presets" / "locales"
URL_RE = re.compile(r"https?://[^\s，。！？；：、（）【】\"'<>]+", re.IGNORECASE)


def _load_locale_rules(language: Optional[str]) -> Dict[str, Any]:
    if not language:
        return {"filler_tokens": [], "dangling_link_lead_regex": "", "broken_word_endings": [], "labels": {}}
    lang = str(language).strip()
    candidates = [LOCALES_DIR / f"{lang}.json"]
    if lang.lower().startswith("zh") or lang.lower() == "bilingual":
        candidates.append(LOCALES_DIR / "zh-CN.json")
    elif lang.lower().startswith("en"):
        candidates.append(LOCALES_DIR / "en-US.json")
    for fp in candidates:
        if fp.is_file():
            return json.loads(fp.read_text(encoding="utf-8"))
    return {"filler_tokens": [], "dangling_link_lead_regex": "", "broken_word_endings": [], "labels": {}}


def _display_char_len(text: str, unit: str = "cjk_equiv") -> int:
    """Count display width: 'cjk_equiv' (ASCII=0.5, non-ASCII=1.0) or 'chars' (raw stripped length)."""
    if unit == "chars":
        return len(text.strip())
    units = 0.0
    for ch in text:
        if ch.isspace():
            continue
        if ord(ch) < 128:
            units += 0.5
        else:
            units += 1.0
    return int(math.ceil(units - 1e-9))


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def _load_profile(profile_dir: Path) -> Dict[str, Any]:
    pub = _resolve_public_dir(profile_dir)
    return {
        "profile": json.loads((pub / "profile.json").read_text(encoding="utf-8")),
        "brand_visual": json.loads((pub / "brand_visual.json").read_text(encoding="utf-8")),
        "edit_grammar": json.loads((pub / "edit_grammar.json").read_text(encoding="utf-8")),
        "channel_dna": json.loads((pub / "channel_dna.json").read_text(encoding="utf-8")),
    }


def _platform_entry(ch: Dict[str, Any], plat: str) -> Dict[str, Any]:
    plat_l = plat.lower()
    for p in ch.get("platforms") or []:
        if isinstance(p, dict) and str(p.get("platform") or "").lower() == plat_l:
            return p
    return {}


def _platform_gate(ch: Dict[str, Any], plat: str) -> Dict[str, Any]:
    pcg = ch.get("platform_compliance_gates") if isinstance(ch.get("platform_compliance_gates"), dict) else {}
    per_plat = pcg.get("per_platform") if isinstance(pcg.get("per_platform"), dict) else {}
    p_gate = per_plat.get(plat.lower()) if isinstance(per_plat.get(plat.lower()), dict) else {}
    p_entry = _platform_entry(ch, plat)

    global_terms = [str(w).strip() for w in (pcg.get("global_banned_terms") or []) if str(w).strip()]
    tr = ch.get("title_rules") if isinstance(ch.get("title_rules"), dict) else {}
    avoid_words = [str(w).strip() for w in (tr.get("avoid_words") or []) if str(w).strip()]
    strict_zero = [str(w).strip() for w in (p_gate.get("strict_zero_terms") or []) if str(w).strip()]
    merged_terms = list(dict.fromkeys(global_terms + avoid_words + strict_zero))

    is_clean = bool(
        p_gate.get("forbid_external_urls")
        if "forbid_external_urls" in p_gate
        else (str(p_entry.get("compliance_profile") or "") == "clean_no_external_links")
    )
    publish_notes = str(p_gate.get("publish_notes") or p_entry.get("publish_notes") or "").strip()
    return {
        "platform": plat.lower(),
        "preferred_aspect": str(p_entry.get("preferred_aspect") or ""),
        "forbid_external_urls": is_clean,
        "banned_terms": merged_terms,
        "global_banned_terms": list(dict.fromkeys(global_terms + avoid_words)),
        "publish_notes": publish_notes,
        "require_dedicated_sanitized_assets": bool(p_gate.get("require_dedicated_sanitized_assets", False)),
    }


def _normalize_spacing_keep_latin(text: str) -> str:
    """Collapse extra whitespace while preserving a single space between Latin/digit tokens."""
    t = re.sub(r"\s+", " ", text).strip()
    t = re.sub(r"(?<![A-Za-z0-9]) +| +(?![A-Za-z0-9])", "", t)
    return t


def _strip_fillers(text: str, filler_tokens: List[str]) -> str:
    out = re.sub(r"【[^】]*】", "", text)
    for filler in sorted(filler_tokens, key=len, reverse=True):
        if filler:
            out = out.replace(filler, "")
    out = re.sub(r"[，,。！？!?；;、]+", "", out)
    return _normalize_spacing_keep_latin(out)


def _fmt_srt_time(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000.0))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms_rem = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms_rem:03d}"


def subtitle_lint_and_emit(
    manifest_or_lines: Any,
    profile_dir: Optional[Path] = None,
    double_bottom_caption: bool = False,
    auto_clean: bool = False,
    out_srt: Optional[Path] = None,
    out_qa: Optional[Path] = None,
    min_chars: Optional[int] = None,
    max_chars: Optional[int] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    if isinstance(manifest_or_lines, dict):
        rows = manifest_or_lines.get("beats")
        entries = rows if isinstance(rows, list) else []
    elif isinstance(manifest_or_lines, list):
        entries = list(manifest_or_lines)
    else:
        raise ValueError("subtitle-lint input must be a JSON list or an object with a 'beats' list.")

    eff_min = min_chars
    eff_max = max_chars
    eff_lang = language
    sub_mode = "concise_semantic"
    unit = "cjk_equiv"
    if profile_dir is not None:
        ctx = _load_profile(profile_dir)
        eff_lang = eff_lang or str(ctx["profile"].get("language") or "")
        sub = ctx["brand_visual"].get("subtitle_style") or {}
        if eff_min is None and "min_chars_per_line" in sub:
            eff_min = int(sub["min_chars_per_line"])
        if eff_max is None and "max_chars_per_line" in sub:
            eff_max = int(sub["max_chars_per_line"])
        sub_mode = str(sub.get("mode") or sub_mode)
        if sub.get("unit"):
            unit = str(sub["unit"])
        elif eff_lang.lower().startswith("en"):
            unit = "chars"

    loc = _load_locale_rules(eff_lang)
    filler_tokens: List[str] = list(loc.get("filler_tokens") or []) if sub_mode == "concise_semantic" else []
    broken_endings: Tuple[str, ...] = tuple(str(x) for x in (loc.get("broken_word_endings") or []) if str(x))

    issues: List[Dict[str, Any]] = []
    if double_bottom_caption:
        issues.append({"index": 0, "code": "E_DOUBLE_BOTTOM_CAPTION", "detail": "Double bottom caption track forbidden"})

    srt_blocks: List[str] = []
    cleaned_entries: List[Dict[str, Any]] = []
    previous_end = 0.0
    for idx, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            issues.append({"index": idx, "code": "E_SUBTITLE_ENTRY", "detail": "Expected a timed text entry"})
            continue
        value = entry.get("text") or entry.get("display_text")
        raw_text = value.strip() if isinstance(value, str) else ""
        start_s = entry.get("start_s", entry.get("start_sec"))
        end_s = entry.get("end_s", entry.get("end_sec"))
        if (not all(type(t) in (int, float) and math.isfinite(t) for t in (start_s, end_s))
                or start_s < previous_end or round(end_s * 1000) <= round(start_s * 1000)):
            issues.append({"index": idx, "code": "E_SUBTITLE_TIME", "detail": "Invalid or overlapping subtitle interval"})
            continue
        previous_end = end_s
        is_exempt_short = bool(
            entry.get("exempt_short") or entry.get("is_heading") or entry.get("is_title") or raw_text.endswith(("!", "！"))
        )
        if not raw_text:
            issues.append({"index": idx, "code": "E_EMPTY_SUBTITLE", "detail": "Missing subtitle text"})
            continue

        matched_fillers = [f for f in filler_tokens if f in raw_text]
        for filler in matched_fillers:
            if auto_clean:
                issues.append({"index": idx, "code": "W_FILLER_CLEANED", "detail": f"Auto-stripped filler '{filler}'"})
            else:
                issues.append({"index": idx, "code": "E_FILLER_RESIDUE", "detail": f"Filler residue '{filler}' detected; trim or enable --auto-clean"})

        final_line = _strip_fillers(raw_text, filler_tokens) if (auto_clean and matched_fillers) else _normalize_spacing_keep_latin(re.sub(r"【[^】]*】", "", raw_text))
        metric_line = _strip_fillers(raw_text, filler_tokens) if auto_clean else _normalize_spacing_keep_latin(re.sub(r"[，,。！？!?；;、]+", "", re.sub(r"【[^】]*】", "", raw_text)))
        clean_len = _display_char_len(metric_line, unit=unit)

        if not final_line or not metric_line:
            issues.append({"index": idx, "code": "E_EMPTY_SUBTITLE", "detail": "Empty subtitle after cleaning"})
            continue
        if clean_len <= 1:
            issues.append({"index": idx, "code": "E_SINGLE_CHAR_ORPHAN", "detail": f"Single-char orphan line: {raw_text!r}"})
        elif eff_min is not None and clean_len < eff_min and not is_exempt_short:
            issues.append({"index": idx, "code": "E_LINE_TOO_SHORT", "detail": f"Length {clean_len} < min {eff_min}"})
        if eff_max is not None and clean_len > eff_max:
            issues.append({"index": idx, "code": "E_LINE_TOO_LONG", "detail": f"Length {clean_len} > max {eff_max}"})
        if broken_endings and raw_text.endswith(broken_endings):
            issues.append({"index": idx, "code": "E_BROKEN_WORD_END", "detail": f"Line ends with dangling particle: {raw_text!r}"})

        srt_blocks.append(f"{idx}\n{_fmt_srt_time(start_s)} --> {_fmt_srt_time(end_s)}\n{final_line}\n")
        cleaned_entries.append({"index": idx, "start_s": start_s, "end_s": end_s, "text": final_line, "char_count": clean_len})

    if not cleaned_entries:
        issues.append({"index": 0, "code": "E_NO_SUBTITLES", "detail": "At least one timed subtitle is required"})
    hard_errors = [x for x in issues if x["code"].startswith("E_")]
    qa = {
        "ok": len(hard_errors) == 0,
        "entry_count": len(cleaned_entries),
        "char_range_rule": [eff_min, eff_max] if (eff_min is not None or eff_max is not None) else None,
        "subtitle_mode": sub_mode,
        "unit": unit,
        "single_track_only": not double_bottom_caption,
        "auto_clean": auto_clean,
        "error_count": len(hard_errors),
        "warning_count": len(issues) - len(hard_errors),
        "issues": issues,
    }

    if out_srt is not None and qa["ok"]:
        out_srt = out_srt.resolve()
        out_srt.parent.mkdir(parents=True, exist_ok=True)
        out_srt.write_text("\n".join(srt_blocks), encoding="utf-8")
    if out_qa is not None:
        out_qa = out_qa.resolve()
        out_qa.parent.mkdir(parents=True, exist_ok=True)
        out_qa.write_text(json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {"ok": qa["ok"], "qa": qa, "srt_text": "\n".join(srt_blocks)}


def _strip_source_comments(src_text: str) -> str:
    return re.sub(r"/\*[\s\S]*?\*/|//[^\n]*|\{/\*[\s\S]*?\*/\}", "", src_text)


def _extract_media_policies(
    dna: Optional[Dict[str, Any]] = None,
    profile_dir: Optional[Path] = None,
    shotlist: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    eg: Dict[str, Any] = {}
    has_explicit_dna_source = False
    if profile_dir is not None:
        has_explicit_dna_source = True
        ctx = _load_profile(profile_dir)
        eg = dict(ctx.get("edit_grammar") or {})
    if isinstance(dna, dict):
        has_explicit_dna_source = True
        if isinstance(dna.get("edit_grammar"), dict):
            eg.update(dna["edit_grammar"])
        if isinstance(dna.get("visual_authenticity_policy"), dict):
            eg["visual_authenticity_policy"] = dna["visual_authenticity_policy"]
        if isinstance(dna.get("bespoke_motion_policy"), dict):
            eg["bespoke_motion_policy"] = dna["bespoke_motion_policy"]
    if not has_explicit_dna_source and isinstance(shotlist, dict):
        if isinstance(shotlist.get("visual_authenticity_policy"), dict):
            eg["visual_authenticity_policy"] = shotlist["visual_authenticity_policy"]
        if isinstance(shotlist.get("bespoke_motion_policy"), dict):
            eg["bespoke_motion_policy"] = shotlist["bespoke_motion_policy"]

    vis_auth = dict(eg["visual_authenticity_policy"]) if isinstance(eg.get("visual_authenticity_policy"), dict) else {}
    bespoke = dict(eg["bespoke_motion_policy"]) if isinstance(eg.get("bespoke_motion_policy"), dict) else {}
    return vis_auth, bespoke


def _enforce_unfulfilled_p0_gap_block(
    eg: Dict[str, Any],
    shotlist: Optional[Dict[str, Any]],
    asset_manifest: Optional[Dict[str, Any]] = None,
) -> None:
    policy = eg.get("visual_authenticity_policy") or {}
    if not shotlist and not policy.get("block_render_on_unfulfilled_p0_gaps"):
        return
    if not shotlist or not shotlist.get("shots"):
        raise ValueError("[E_MISSING_SHOTLIST] Rendering requires a shotlist under this profile")
    gate = audit_real_media_and_variety_gate(shotlist, dna=eg, asset_manifest=asset_manifest)
    if not gate["ok"]:
        codes = ", ".join(v["code"] for v in gate["violations"])
        raise ValueError(f"Render blocked by media gate: {codes}")


def audit_real_media_and_variety_gate(
    shotlist: Dict[str, Any],
    *,
    dna: Optional[Dict[str, Any]] = None,
    profile_dir: Optional[Path] = None,
    asset_manifest: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Opt-In real-media authenticity, medium variety, bespoke brief, and P0 gap render-block gate."""
    vis_auth, bespoke = _extract_media_policies(dna=dna, profile_dir=profile_dir, shotlist=shotlist)
    policy_source = (_load_profile(profile_dir)["edit_grammar"] if profile_dir is not None
                     else ((dna or {}).get("edit_grammar", dna) if dna is not None else shotlist))
    present = isinstance(policy_source.get("bespoke_motion_policy"), dict)
    return evaluate_media_gate(shotlist, vis_auth, bespoke, asset_manifest, bespoke_enabled=present)


def audit_source_visual_gates(
    source_dir: Path,
    dna: Optional[Dict[str, Any]] = None,
    profile_dir: Optional[Path] = None,
    shotlist: Optional[Dict[str, Any]] = None,
    asset_manifest: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Opt-in DNA-driven static source visual gates: only enforces rules explicitly declared in Creator DNA."""
    src_root = source_dir.resolve()
    if not src_root.exists() or not src_root.is_dir():
        raise FileNotFoundError(f"source_dir not found: {src_root}")

    bv: Dict[str, Any] = {}
    eg: Dict[str, Any] = {}
    if profile_dir is not None:
        ctx = _load_profile(profile_dir)
        bv = dict(ctx.get("brand_visual") or {})
        eg = dict(ctx.get("edit_grammar") or {})
    if isinstance(dna, dict):
        if isinstance(dna.get("brand_visual"), dict):
            bv.update(dna["brand_visual"])
        if isinstance(dna.get("edit_grammar"), dict):
            eg.update(dna["edit_grammar"])
        if isinstance(dna.get("card_surface_style"), dict):
            bv["card_surface_style"] = dna["card_surface_style"]
        if isinstance(dna.get("layout_grammar"), dict):
            eg["layout_grammar"] = dna["layout_grammar"]

    card_style = bv.get("card_surface_style") if isinstance(bv.get("card_surface_style"), dict) else {}
    layout = eg.get("layout_grammar") if isinstance(eg.get("layout_grammar"), dict) else {}

    forbid_left_stripe = bool(card_style.get("forbid_left_accent_stripe", False))
    has_zoom_rule = "max_zoom_scale" in layout
    max_zoom_limit = float(layout["max_zoom_scale"]) if has_zoom_rule else None
    media_fit_mode = str(layout["media_fit_mode"]) if "media_fit_mode" in layout else None
    enforce_contain = media_fit_mode == "contain"
    gate_3c_enforced = has_zoom_rule or enforce_contain

    has_slider_travel = isinstance(layout.get("slider_full_travel_pct"), list) and len(layout["slider_full_travel_pct"]) == 2
    has_slider_gutter = "slider_center_gutter_min_px" in layout
    slider_enforced = has_slider_travel or has_slider_gutter
    req_travel = layout.get("slider_full_travel_pct") if has_slider_travel else None
    req_gutter_min = int(layout["slider_center_gutter_min_px"]) if has_slider_gutter else None

    border_left_hits: List[str] = []
    thin_stripe_hits: List[str] = []
    zoom_violations: List[str] = []
    cover_fit_hits: List[str] = []
    slider_violations: List[str] = []
    observed_max_scale = 1.0
    files_scanned = 0

    source_exts = {".ts", ".tsx", ".js", ".jsx", ".css", ".html"}
    for fp in sorted(src_root.rglob("*")):
        if not fp.is_file() or fp.suffix.lower() not in source_exts:
            continue
        files_scanned += 1
        rel = fp.relative_to(src_root).as_posix()
        clean = _strip_source_comments(fp.read_text(encoding="utf-8", errors="ignore"))

        for lineno, line in enumerate(clean.splitlines(), start=1):
            if re.search(r"\bborderLeft\b|border-left", line):
                border_left_hits.append(f"{rel}:{lineno}: {line.strip()[:120]}")
            if (
                re.search(r"left\s*:\s*0\b", line)
                and re.search(r"width\s*:\s*([3-9]|10)\b", line)
                and re.search(r"(?:bottom\s*:\s*0|height\s*:\s*(?:[4-9]\d|\d{3,}|['\"]100%['\"]))", line)
            ):
                thin_stripe_hits.append(f"{rel}:{lineno}: {line.strip()[:120]}")
            if re.search(r"objectFit\s*:\s*['\"]cover['\"]|object-fit\s*:\s*cover", line):
                cover_fit_hits.append(f"{rel}:{lineno}: {line.strip()[:120]}")

        for m in re.finditer(
            r"(?:\b(?:zoomTo|maxScale|MAX_V13_SCALE|MAX_ZOOM_SCALE|zoomScale)\s*[=:]\s*\{?\s*|scale\(\s*)([0-9]+(?:\.[0-9]+)?)",
            clean,
        ):
            val = float(m.group(1))
            if 0.1 <= val <= 10.0:
                observed_max_scale = max(observed_max_scale, val)
                if max_zoom_limit is not None and val > max_zoom_limit + 1e-9:
                    zoom_violations.append(f"{rel}: {m.group(0).strip()} (> {max_zoom_limit})")

        if slider_enforced and re.search(r"BeforeAfterSlider|sliderMinPct|sliderMaxPct|centerGutterPx", clean):
            if req_travel is not None:
                m_min = re.search(r"\bsliderMinPct\s*[=:]\s*\{?\s*([0-9]+(?:\.[0-9]+)?)", clean)
                m_max = re.search(r"\bsliderMaxPct\s*[=:]\s*\{?\s*([0-9]+(?:\.[0-9]+)?)", clean)
                if m_min and float(m_min.group(1)) > float(req_travel[0]) + 1e-6:
                    slider_violations.append(f"{rel}: sliderMinPct={m_min.group(1)} > DNA min {req_travel[0]}")
                if m_max and float(m_max.group(1)) < float(req_travel[1]) - 1e-6:
                    slider_violations.append(f"{rel}: sliderMaxPct={m_max.group(1)} < DNA max {req_travel[1]}")
            if req_gutter_min is not None:
                m_gut = re.search(r"\b(?:centerGutterPx|sliderCenterGutterPx)\s*[=:]\s*\{?\s*([0-9]+)", clean)
                if m_gut and int(m_gut.group(1)) < req_gutter_min:
                    slider_violations.append(f"{rel}: centerGutterPx={m_gut.group(1)} < DNA min {req_gutter_min}")

    gate_3b_hits = len(border_left_hits) + len(thin_stripe_hits)
    gate_3b_passed = (not forbid_left_stripe) or (gate_3b_hits == 0)

    gate_3c_passed = (not gate_3c_enforced) or ((len(zoom_violations) == 0) and ((not enforce_contain) or len(cover_fit_hits) == 0))
    slider_passed = (not slider_enforced) or (len(slider_violations) == 0)

    rm_gate: Optional[Dict[str, Any]] = None
    rm_ok = True
    if shotlist is not None:
        rm_gate = audit_real_media_and_variety_gate(
            shotlist,
            dna=dna,
            profile_dir=profile_dir,
            asset_manifest=asset_manifest,
        )
        rm_ok = bool(rm_gate["ok"])

    res: Dict[str, Any] = {
        "ok": gate_3b_passed and gate_3c_passed and slider_passed and rm_ok,
        "files_scanned": files_scanned,
        "gate_3b": {
            "enforced": forbid_left_stripe,
            "skipped": not forbid_left_stripe,
            "passed": gate_3b_passed,
            "code": "SKIPPED_NOT_IN_DNA" if not forbid_left_stripe else ("PASS" if gate_3b_passed else "E_LEFT_STRIPE_CARD_FOUND"),
            "border_left_hits_count": len(border_left_hits),
            "thin_stripe_div_hits_count": len(thin_stripe_hits),
            "border_left_hits": border_left_hits,
            "thin_stripe_hits": thin_stripe_hits,
        },
        "gate_3c": {
            "enforced": gate_3c_enforced,
            "skipped": not gate_3c_enforced,
            "passed": gate_3c_passed,
            "code": (
                "SKIPPED_NOT_IN_DNA"
                if not gate_3c_enforced
                else ("PASS" if gate_3c_passed else ("E_OBJECT_FIT_COVER_FORBIDDEN" if (enforce_contain and cover_fit_hits) else "E_ZOOM_OVER_LIMIT"))
            ),
            "max_zoom_limit": max_zoom_limit,
            "observed_max_scale": round(observed_max_scale, 4),
            "media_fit_mode": media_fit_mode,
            "object_fit_cover_count": len(cover_fit_hits),
            "zoom_violations": zoom_violations,
            "cover_fit_hits": cover_fit_hits,
        },
        "slider_gate": {
            "enforced": slider_enforced,
            "skipped": not slider_enforced,
            "passed": slider_passed,
            "code": "SKIPPED_NOT_IN_DNA" if not slider_enforced else ("PASS" if slider_passed else "E_SLIDER_TRAVEL_OR_GUTTER_VIOLATION"),
            "expected_travel_pct": req_travel,
            "expected_center_gutter_min_px": req_gutter_min,
            "violations": slider_violations,
        },
    }
    if rm_gate is not None:
        res["real_media_and_variety_gate"] = rm_gate
    return res


def build_theme_tokens(profile_dir: Path, out_json: Optional[Path] = None, out_css: Optional[Path] = None) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    pal = bv["palette"]
    typo = bv["typography"]
    ul_range = eg["focus_overlays"]["underline_offset_px_range"]

    motion_fx = dict(eg["motion_fx_profile"]) if isinstance(eg.get("motion_fx_profile"), dict) else None
    card_surface = dict(bv["card_surface_style"]) if isinstance(bv.get("card_surface_style"), dict) else None
    layout_grammar = dict(eg["layout_grammar"]) if isinstance(eg.get("layout_grammar"), dict) else None
    vertical_sub = dict(bv["vertical_subtitle_policy"]) if isinstance(bv.get("vertical_subtitle_policy"), dict) else None
    audio_distinction = dict(bv["audio_playback_distinction"]) if isinstance(bv.get("audio_playback_distinction"), dict) else None

    aspect_safe_zones: Dict[str, Any] = {}
    if isinstance(eg.get("aspect_safe_zones"), dict):
        aspect_safe_zones.update(eg["aspect_safe_zones"])
    if vertical_sub is not None and "9:16" not in aspect_safe_zones:
        sz916: Dict[str, Any] = {}
        if "safe_right_max_pct" in vertical_sub:
            sz916["right_edge_max_pct"] = float(vertical_sub["safe_right_max_pct"])
        if "safe_bottom_min_pct" in vertical_sub:
            sz916["safe_bottom_min_pct"] = float(vertical_sub["safe_bottom_min_pct"])
        if sz916:
            aspect_safe_zones["9:16"] = sz916

    tokens: Dict[str, Any] = {
        "schema_version": "1.2.1",
        "profile_id": ctx["profile"]["profile_id"],
        "theme_name": bv["theme_name"],
        "polarity": bv["polarity"],
        "palette": pal,
        "typography": typo,
        "underline_pixel_rule": {
            "offset_px_range": ul_range,
            "min_clearance_px": 2,
            "require_bbox_measurement": True,
            "zero_strikethrough_overlap": True,
        },
        "aspect_safe_zones": aspect_safe_zones,
    }
    if motion_fx is not None:
        tokens["motion_fx_profile"] = motion_fx
    if card_surface is not None:
        tokens["card_surface_style"] = card_surface
    if layout_grammar is not None:
        tokens["layout_grammar"] = layout_grammar
    if vertical_sub is not None:
        tokens["vertical_subtitle_policy"] = vertical_sub
    if audio_distinction is not None:
        tokens["audio_playback_distinction"] = audio_distinction

    css_lines = [
        ":root {",
        f"  --ocs-bg: {pal['bg']};",
        f"  --ocs-surface: {pal['surface']};",
        f"  --ocs-text: {pal['text_primary']};",
        f"  --ocs-muted: {pal['text_secondary']};",
        f"  --ocs-accent: {pal['accent']};",
        f"  --ocs-accent-soft: {pal['accent_soft']};",
        f"  --ocs-border: {pal['border']};",
        f"  --ocs-underline-offset: {ul_range[0]}px;",
    ]
    for ext_key in ("bg_primary", "bg_secondary", "accent_bright", "highlight", "focus_ring", "status_good", "status_bad", "dark_bg"):
        if ext_key in pal:
            css_lines.append(f"  --ocs-{ext_key.replace('_', '-')}: {pal[ext_key]};")
    if motion_fx is not None:
        if "fx_family" in motion_fx:
            css_lines.append(f"  --ocs-fx-family: {motion_fx['fx_family']};")
        if "fx_density_ratio" in motion_fx:
            css_lines.append(f"  --ocs-fx-density: {motion_fx['fx_density_ratio']};")
        if "highlight_style" in motion_fx:
            css_lines.append(f"  --ocs-highlight-style: {motion_fx['highlight_style']};")
        if "transition_style" in motion_fx:
            css_lines.append(f"  --ocs-transition-style: {motion_fx['transition_style']};")
        if "subtitle_motion" in motion_fx:
            css_lines.append(f"  --ocs-subtitle-motion: {motion_fx['subtitle_motion']};")
        if "bgm_energy" in motion_fx:
            css_lines.append(f"  --ocs-bgm-energy: {motion_fx['bgm_energy']};")
    if card_surface is not None:
        if "design_language" in card_surface:
            css_lines.append(f"  --ocs-card-language: {card_surface['design_language']};")
        if "corner_radius_px" in card_surface:
            css_lines.append(f"  --ocs-card-radius: {card_surface['corner_radius_px']}px;")
    if layout_grammar is not None:
        if "max_zoom_scale" in layout_grammar:
            css_lines.append(f"  --ocs-max-zoom-scale: {layout_grammar['max_zoom_scale']};")
        if "split_left_ratio" in layout_grammar:
            css_lines.append(f"  --ocs-split-left-ratio: {layout_grammar['split_left_ratio']};")
        if "split_right_ratio" in layout_grammar:
            css_lines.append(f"  --ocs-split-right-ratio: {layout_grammar['split_right_ratio']};")
    if vertical_sub is not None and "font_size_px" in vertical_sub:
        css_lines.append(f"  --ocs-vertical-sub-size: {vertical_sub['font_size_px']}px;")
    css_lines.append("}")
    css = "\n".join(css_lines) + "\n"

    if out_json is not None:
        out_json = out_json.resolve()
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(tokens, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if out_css is not None:
        out_css = out_css.resolve()
        out_css.parent.mkdir(parents=True, exist_ok=True)
        out_css.write_text(css, encoding="utf-8")
    return {"ok": True, "tokens": tokens, "css": css}


def build_fx_plan(
    profile_dir: Path,
    shotlist: Dict[str, Any],
    out_path: Optional[Path] = None,
    max_ratio_drift: Optional[float] = None,
    shotcraft_lib: Optional[Path] = None,
    canvas_width: int = 1920,
    canvas_height: int = 1080,
    asset_manifest: Optional[Dict[str, Any]] = None,
    fps: int = 25,
) -> Dict[str, Any]:
    """Generate DNA-driven per-shot motion/FX recipes, Shotcraft matches, safe zones & density check."""
    canvas_width, canvas_height = validate_canvas_spec(canvas_width, canvas_height)
    ctx = _load_profile(profile_dir)
    eg = ctx["edit_grammar"]
    _enforce_unfulfilled_p0_gap_block(eg, shotlist, asset_manifest=asset_manifest)
    bv = ctx["brand_visual"]
    polarity = str(bv.get("polarity") or "light")
    motion_fx = dict(eg["motion_fx_profile"]) if isinstance(eg.get("motion_fx_profile"), dict) else {}
    has_motion_fx = bool(motion_fx)
    fx_family = str(motion_fx.get("fx_family") or "neutral")
    target_ratio = float(motion_fx["fx_density_ratio"]) if "fx_density_ratio" in motion_fx else None
    eff_max_drift = float(
        max_ratio_drift
        if max_ratio_drift is not None
        else motion_fx.get("max_density_drift", 0.25)
    )
    tag_map = dict(motion_fx.get("cue_tag_map") or {})
    avatar_policy = eg.get("avatar_policy") if isinstance(eg.get("avatar_policy"), dict) else None
    subtitle_style = bv.get("subtitle_style") if isinstance(bv.get("subtitle_style"), dict) else None

    shotcraft_cards = load_shotcraft_library(shotcraft_lib) if shotcraft_lib is not None else []
    used_sc_names: set = set()

    shots = list(shotlist.get("shots") or [])
    if not shots:
        raise ValueError("shotlist.shots must be non-empty for fx-plan.")

    items: List[Dict[str, Any]] = []
    fx_on_count = 0
    for s in shots:
        sid = str(s.get("shot_id") or "")
        fx_tag = str(s.get("fx_tag") or "step")
        fx_enabled = bool(s.get("fx_enabled", False))
        avatar_role = str(s.get("avatar_role") or "none")
        has_avatar_circle = bool(s.get("has_avatar_circle", avatar_role == "round_corner"))
        if fx_enabled:
            fx_on_count += 1
        recipe_hint = str(s.get("fx_recipe") or (tag_map.get(fx_tag, "clean_hold") if fx_enabled else "none"))
        if fx_enabled:
            local_rec = select_local_recipe(fx_tag, recipe_hint, fx_family, polarity=polarity)
            recipe_card_id = local_rec["recipe_card_id"]
            sfx_cue = str(s.get("sfx_cue") or local_rec["sfx_cue"])
            tb = s.get("target_box")
            if tb is not None:
                from .fx_engine import check_safe_zone_box
                ok_tb, viols_tb = check_safe_zone_box(
                    tb, width=canvas_width, height=canvas_height, has_avatar_circle=has_avatar_circle,
                    avatar_policy=avatar_policy, subtitle_style=subtitle_style,
                )
                if not ok_tb:
                    raise ValueError(f"Shot {sid} target_box violates safe zone: {viols_tb}")
                safe_zone = {
                    "x": int(round(float(tb["x"]))),
                    "y": int(round(float(tb["y"]))),
                    "w": int(round(float(tb["w"]))),
                    "h": int(round(float(tb["h"]))),
                    "canvas_width": canvas_width,
                    "canvas_height": canvas_height,
                    "avoids_bottom_caption": True,
                    "avoids_avatar_circle": True,
                }
            else:
                safe_zone = compute_safe_zone(
                    local_rec["box_norm"],
                    width=canvas_width,
                    height=canvas_height,
                    has_avatar_circle=has_avatar_circle,
                    avatar_policy=avatar_policy,
                    subtitle_style=subtitle_style,
                )
            sc_match = (
                match_shotcraft_card(
                    shotcraft_cards, fx_tag, recipe_card_id, fx_family,
                    polarity=polarity, used_names=used_sc_names,
                )
                if shotcraft_cards
                else None
            )
        else:
            recipe_card_id = "none"
            sfx_cue = "none"
            safe_zone = None
            sc_match = None

        items.append({
            "shot_id": sid,
            "t_start": s.get("t_start", 0.0),
            "t_end": s.get("t_end", 0.0),
            "fx_tag": fx_tag,
            "fx_enabled": fx_enabled,
            "fx_family": fx_family,
            "fx_recipe": recipe_hint if fx_enabled else "none",
            "recipe_card_id": recipe_card_id,
            "shotcraft_match": sc_match,
            "sfx_cue": sfx_cue,
            "has_avatar_circle": has_avatar_circle,
            "safe_zone": safe_zone,
            "highlight_style": str(motion_fx.get("highlight_style") or "none") if fx_enabled else "none",
            "transition": str(s.get("transition") or motion_fx.get("transition_style") or "clean_cut"),
            "subtitle_motion": motion_fx.get("subtitle_motion"),
            "bgm_energy": motion_fx.get("bgm_energy"),
        })

    actual_ratio = round(fx_on_count / max(1, len(shots)), 3)
    drift = round(abs(actual_ratio - target_ratio), 3) if target_ratio is not None else 0.0
    warnings: List[str] = []
    if target_ratio is not None and drift > eff_max_drift:
        warnings.append(
            f"W_FX_RATIO_DRIFT: actual_fx_ratio={actual_ratio:.3f} deviates from DNA target={target_ratio:.3f} by {drift:.3f} (> {eff_max_drift:.2f})"
        )

    plan = {
        "schema_version": "1.2",
        "profile_id": ctx["profile"]["profile_id"],
        "motion_fx_configured": has_motion_fx,
        "fx_family": fx_family,
        "shotcraft_library_loaded": bool(shotcraft_cards),
        "shotcraft_card_count": len(shotcraft_cards),
        "target_fx_density_ratio": target_ratio,
        "actual_fx_ratio": actual_ratio,
        "fx_ratio_drift": drift,
        "highlight_style": motion_fx.get("highlight_style"),
        "transition_style": motion_fx.get("transition_style"),
        "subtitle_motion": motion_fx.get("subtitle_motion"),
        "bgm_energy": motion_fx.get("bgm_energy"),
        "warnings": warnings,
        "shot_count": len(items),
        "fx_enabled_count": fx_on_count,
        "render_budget": render_budget(items, canvas_width, canvas_height, fps),
        "shots": items,
    }
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "plan": plan, "out_path": str(out_path) if out_path else None}


def audit_cover(spec: Dict[str, Any], profile_dir: Path, platform: Optional[str] = None) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    ch = ctx["channel_dna"]
    cover_grammar = bv.get("cover_grammar") if isinstance(bv.get("cover_grammar"), dict) else {}
    cover_policy = bv.get("cover_policy") if isinstance(bv.get("cover_policy"), dict) else {}
    errors: List[Dict[str, str]] = []

    def fail(code: str, detail: str) -> None:
        errors.append({"code": code, "detail": detail})

    subject_ratio = float(spec.get("subject_area_ratio", 0.0))
    if "focal_area_ratio" in cover_grammar:
        min_focal = float(cover_grammar["focal_area_ratio"])
        if subject_ratio < min_focal:
            fail("E_COVER_SUBJECT_TOO_SMALL", f"subject_area_ratio={subject_ratio:.2f} < DNA focal_area_ratio {min_focal:.2f}")

    if eg["avatar_policy"]["mode"] == "none" and bool(spec.get("has_face", False)):
        fail("E_COVER_FACE_FORBIDDEN", "avatar_policy.mode == 'none' requires has_face == false")

    if bool(cover_policy.get("forbid_owner_face", False)):
        is_virtual = bool(spec.get("is_virtual_avatar", False))
        allow_virtual = bool(cover_policy.get("virtual_avatar_when_concept_needed", False))
        if bool(spec.get("has_owner_face", False)) or (bool(spec.get("has_face", False)) and not (allow_virtual and is_virtual)):
            fail("E_COVER_OWNER_FACE_FORBIDDEN", "cover_policy.forbid_owner_face forbids creator face on cover")

    if bool(cover_policy.get("forbid_wireframe_and_crosshair", False)):
        if bool(spec.get("has_wireframe", False)) or bool(spec.get("has_crosshair", False)):
            fail("E_COVER_WIREFRAME_FORBIDDEN", "cover_policy.forbid_wireframe_and_crosshair forbids wireframes/crosshair lines")

    headline = str(spec.get("headline") or "").strip()
    max_headline_chars: Optional[int] = None
    if "max_headline_chars" in cover_policy:
        max_headline_chars = int(cover_policy["max_headline_chars"])
    elif "max_words" in cover_grammar:
        max_headline_chars = int(cover_grammar["max_words"])
    if max_headline_chars is not None and len(headline) > max_headline_chars:
        fail("E_COVER_HEADLINE_TOO_LONG", f"headline length {len(headline)} > {max_headline_chars}")

    if spec.get("text_layers") is not None and "max_text_layers" in cover_policy:
        max_layers = int(cover_policy["max_text_layers"])
        if int(spec["text_layers"]) > max_layers:
            fail("E_COVER_TOO_MANY_TEXT_LAYERS", f"text_layers={int(spec['text_layers'])} > {max_layers}")

    contrast = float(spec.get("contrast_ratio_160px", 0.0))
    min_contrast = float(cover_policy.get("min_contrast_ratio", 4.5))
    if contrast < min_contrast:
        fail("E_COVER_LOW_CONTRAST_160PX", f"contrast_ratio_160px={contrast:.2f} < {min_contrast:.1f}")

    if bool(cover_grammar.get("highlight_model_or_topic_keyword", True)):
        tr = ch.get("title_rules") if isinstance(ch.get("title_rules"), dict) else {}
        must_any = [str(k) for k in (tr.get("must_include_any_keywords") or ch.get("title_keywords") or []) if str(k).strip()]
        if must_any and not any(k.lower() in headline.lower() for k in must_any):
            fail("E_COVER_MISSING_KEYWORD", f"headline missing required keyword from {must_any[:5]}")

    plat_key = platform or (ch["platforms"][0]["platform"] if ch.get("platforms") else "")
    gate = _platform_gate(ch, plat_key)
    banned_terms = gate["banned_terms"] if platform else gate["global_banned_terms"]
    for ew in banned_terms:
        matched = (ew.lower() in headline.lower()) if ew.isascii() else (ew in headline)
        if matched:
            fail("E_COVER_EXTREME_WORD", f"headline contains banned term '{ew}'")

    return {"ok": len(errors) == 0, "error_count": len(errors), "errors": errors}


def build_master_plan(
    profile_dir: Path,
    base_video: Path,
    voice_wav: Path,
    bgm_wav: Optional[Path],
    out_dir: Path,
    platform: Optional[str] = None,
    target_lufs: Optional[float] = None,
    true_peak_dbtp: Optional[float] = None,
    shotlist: Optional[Dict[str, Any]] = None,
    asset_manifest: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    ch = ctx["channel_dna"]
    _enforce_unfulfilled_p0_gap_block(eg, shotlist, asset_manifest=asset_manifest)
    bgm_prof = bv["bgm_profile"]
    motion_fx = dict(eg["motion_fx_profile"]) if isinstance(eg.get("motion_fx_profile"), dict) else {}
    vertical_sub = dict(bv["vertical_subtitle_policy"]) if isinstance(bv.get("vertical_subtitle_policy"), dict) else None
    audio_dist = dict(bv["audio_playback_distinction"]) if isinstance(bv.get("audio_playback_distinction"), dict) else None
    qa_pol = eg.get("qa_and_delivery_policy") if isinstance(eg.get("qa_and_delivery_policy"), dict) else {}

    eff_lufs = float(
        target_lufs
        if target_lufs is not None
        else (
            audio_dist["target_lufs_video_master"]
            if (audio_dist and "target_lufs_video_master" in audio_dist)
            else bgm_prof["target_lufs_narration"]
        )
    )
    eff_tp = float(
        true_peak_dbtp
        if true_peak_dbtp is not None
        else (
            audio_dist["video_master_true_peak_max_dbtp"]
            if (audio_dist and "video_master_true_peak_max_dbtp" in audio_dist)
            else bgm_prof["true_peak_dbtp"]
        )
    )
    ducking_db = float(bgm_prof["ducking_under_voice_db"])

    out_dir = out_dir.resolve()
    plat = (platform or (ch["platforms"][0]["platform"] if ch.get("platforms") else "default")).lower()
    gate = _platform_gate(ch, plat)
    is_clean = gate["forbid_external_urls"]

    with_bgm_mp4 = out_dir / f"master_{plat}_with_bgm.mp4"
    no_bgm_mp4 = out_dir / f"master_{plat}_no_bgm.mp4"

    dual = ch.get("publish_defaults", {}).get("dual_bgm_export") is not False
    duration = media_duration(base_video, "v:0") if base_video.is_file() else None
    audio_duration = media_duration(voice_wav, "a:0") if voice_wav.is_file() else None
    if duration and audio_duration and abs(audio_duration - duration) > 0.08:
        raise ValueError("E_MASTER_DURATION: align video with the entire narration before mastering")
    if not (-70 <= eff_lufs <= -5 and -9 <= eff_tp <= 0 and math.isfinite(ducking_db)):
        raise ValueError("Invalid loudness, peak or ducking target")
    # Leave headroom for the AAC encoder. Both variants start with the original voice.
    norm = f"loudnorm=I={eff_lufs}:TP={eff_tp - 1.5}:LRA=11,aresample=48000"
    if audio_duration:
        norm += f",apad,atrim=duration={audio_duration:.9f}"
    source = ["ffmpeg", "-y", "-i", str(base_video.resolve()), "-i", str(voice_wav.resolve())]
    encode = ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    cmd_no_bgm = [*source, "-map", "0:v:0", "-map", "1:a:0", "-af", norm, *encode, str(no_bgm_mp4)]
    requires_bgm_wav = bgm_wav is None
    cmd_with_bgm: Optional[List[str]] = None
    if bgm_wav is not None:
        cmd_with_bgm = [
            *source, "-i", str(bgm_wav.resolve()), "-filter_complex",
            f"[2:a]volume={ducking_db:.1f}dB[b];[1:a][b]amix=inputs=2:duration=first:normalize=0,{norm}[aout]",
            "-map", "0:v:0", "-map", "[aout]", *encode, str(with_bgm_mp4),
        ]

    qa_fps = float(qa_pol.get("qa_contact_sheet_fps", 0.5))
    qa_tile = str(qa_pol.get("qa_contact_sheet_tile", "4x3"))
    qa_max_kb = int(qa_pol.get("qa_max_single_jpg_kb", 300))
    qa_source_mp4 = with_bgm_mp4 if bgm_wav is not None else no_bgm_mp4 if dual else None
    template = str(out_dir / "review_contact_sheet_%03d.jpg")
    pages = contact_pages(template, duration or 0, qa_fps, qa_tile)
    qa_contact_sheet_cmd = [
        "ffmpeg", "-y", "-i", str(qa_source_mp4),
        "-vf", f"fps={qa_fps}:round=up,scale=320:-1,tile={qa_tile}",
        "-fps_mode", "passthrough", "-q:v", "5", template,
    ] if qa_source_mp4 else None

    vertical_9x16_recipe: Optional[Dict[str, Any]] = None
    if gate["preferred_aspect"] == "9:16" and vertical_sub is not None:
        src_mode = str(vertical_sub.get("source_mode", "nosub_master_burn_dedicated"))
        vertical_9x16_recipe = {
            "aspect": "9:16",
            "source_mode": src_mode,
            "requires_nosub_master": src_mode == "nosub_master_burn_dedicated",
            "zero_double_subtitle": True,
            "subtitle_font_size_px": vertical_sub.get("font_size_px"),
            "safe_bottom_min_pct": vertical_sub.get("safe_bottom_min_pct"),
            "safe_right_max_pct": vertical_sub.get("safe_right_max_pct"),
            "endcard_hold_sec": vertical_sub.get("endcard_hold_sec"),
            "endcard_bgm_fadeout_sec": vertical_sub.get("endcard_bgm_fadeout_sec"),
            "endcard_theme_bg": bv["palette"]["bg"],
        }

    plan = {
        "schema_version": "1.2.1",
        "profile_id": ctx["profile"]["profile_id"],
        "platform": plat,
        "preferred_aspect": gate["preferred_aspect"] or None,
        "clean_no_external_links": is_clean,
        "requires_bgm_wav": requires_bgm_wav,
        "sources": {"base_video": str(base_video.resolve()), "voice_wav": str(voice_wav.resolve())},
        "loudness_target": {"lufs": eff_lufs, "true_peak_dbtp": eff_tp, "bgm_ducking_db": ducking_db},
        "audio_playback_distinction": audio_dist,
        "vertical_9x16_recipe": vertical_9x16_recipe,
        "bgm_mix_profile": {
            "bgm_energy": motion_fx.get("bgm_energy"),
            "fx_family": motion_fx.get("fx_family"),
            "subtitle_motion": motion_fx.get("subtitle_motion"),
        },
        "dual_version_outputs": {
            "with_bgm": str(with_bgm_mp4) if bgm_wav is not None else None,
            **({"no_bgm": str(no_bgm_mp4)} if dual else {}),
            "same_video_stream_copy": True,
        },
        "qa_pack_24mb_guard": {
            "contact_sheet": template,
            "pages": pages,
            "fps": qa_fps,
            "tile": qa_tile,
            "max_single_jpg_kb": qa_max_kb,
        },
        "commands": {
            **({"no_bgm": cmd_no_bgm} if dual else {}),
            "with_bgm": cmd_with_bgm,
            "qa_contact_sheet": qa_contact_sheet_cmd,
        },
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    plan_fp = out_dir / "master_plan.json"
    plan_fp.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "plan_path": str(plan_fp), "plan": plan}


def _sanitize_copy(
    text: str,
    strip_urls: bool,
    banned_terms: List[str],
    dangling_lead_re: Optional[re.Pattern[str]] = None,
) -> Tuple[str, List[str]]:
    out = text
    warnings: List[str] = []
    if strip_urls and URL_RE.search(out):
        out = URL_RE.sub("", out)
        if dangling_lead_re is not None:
            out = dangling_lead_re.sub("", out)
        warnings.append("removed_external_url")
    for ew in banned_terms:
        if not ew:
            continue
        if ew.isascii():
            pat = re.compile(re.escape(ew), re.IGNORECASE)
            if pat.search(out):
                out = pat.sub("", out)
                warnings.append(f"removed_banned_term:{ew}")
        else:
            if ew in out:
                out = out.replace(ew, "")
                warnings.append(f"removed_banned_term:{ew}")
    return re.sub(r"\s{2,}", " ", out).strip(), warnings


def package_delivery(
    profile_dir: Path,
    title: str,
    chapters: List[Dict[str, str]],
    summary: str,
    out_dir: Path,
    artifacts: Optional[List[str]] = None,
    master_plan: Optional[Dict[str, Any]] = None,
    dedicated_assets: Optional[Dict[str, List[str]]] = None,
) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    ch_dna = ctx["channel_dna"]
    motion_fx = dict(ctx["edit_grammar"]["motion_fx_profile"]) if isinstance(ctx["edit_grammar"].get("motion_fx_profile"), dict) else {}
    loc = _load_locale_rules(str(ctx["profile"].get("language") or ""))
    labels = loc.get("labels") or {}
    dangling_raw = str(loc.get("dangling_link_lead_regex") or "").strip()
    dangling_re = re.compile(dangling_raw, re.IGNORECASE) if dangling_raw else None

    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    platforms = [p["platform"] for p in ch_dna["platforms"]]
    all_warnings: List[str] = []
    measured = verify_master(master_plan) if master_plan is not None else None
    if measured:
        if measured["profile_id"] != ctx["profile"]["profile_id"] or not measured["ok"]:
            raise ValueError(f"Master verification failed: {measured['errors']}")
        artifacts = list(artifacts or []) + [v["path"] for v in measured["masters"].values()]
    elif any(Path(a).suffix.lower() == ".mp4" for a in artifacts or []):
        raise ValueError("Encoded masters require a verified master plan")

    def clean(value: str, gate: dict, field: str) -> str:
        # Deleting a term can join its neighbors into another forbidden expression.
        text = " ".join(value.split())
        while True:
            result, warnings = _sanitize_copy(text, gate["forbid_external_urls"], gate["banned_terms"], dangling_re)
            all_warnings.extend(f"{gate['platform']}:{field}:{x}" for x in warnings)
            if not warnings:
                return result
            if result == text:
                raise ValueError(f"Unable to sanitize {field} for {gate['platform']}")
            text = result

    def prepare(gate: dict) -> dict:
        items = []
        for index, chapter in enumerate(chapters):
            stamp = chapter["time"]
            if not re.fullmatch(r"(?:\d+:)?\d+:[0-5]\d", stamp):
                raise ValueError(f"Invalid chapter time at index {index}")
            label = clean(chapter["label"], gate, f"chapters[{index}]")
            if label:
                items.append({"time": stamp, "label": label})
        return {"title": clean(title, gate, "title"), "summary": clean(summary, gate, "summary"), "chapters": items}

    gates = [_platform_gate(ch_dna, plat) for plat in platforms]
    common = prepare({"platform": "shared", "forbid_external_urls": any(g["forbid_external_urls"] for g in gates),
                      "banned_terms": list(dict.fromkeys(word for g in gates for word in g["banned_terms"]))})
    h_pack = labels.get("publish_copy_heading", "Publish Copy Pack")
    h_title = labels.get("title", "Title")
    h_summary = labels.get("summary", "Summary")
    h_chapters = labels.get("chapters", "Chapters")

    copy_lines = [f"# {h_pack} · {common['title']}", ""]
    platform_copies, asset_status, notes = {}, {}, {}
    for plat, gate in zip(platforms, gates):
        prepared = prepare(gate)
        platform_copies[plat] = prepared
        notes[plat] = gate["publish_notes"]
        if gate["require_dedicated_sanitized_assets"]:
            files = (dedicated_assets or {}).get(plat, [])
            if not isinstance(files, list):
                raise ValueError(f"Expected an asset list for {plat}")
            present = files and all(Path(p).is_file() and Path(p).stat().st_size for p in files)
            asset_status[plat] = {"status": "provided" if present else "pending", "paths": files}
        copy_lines.extend([
            f"## {plat}",
            f"- **{h_title}**：{prepared['title']}",
            f"- **{h_summary}**：{prepared['summary']}",
            f"- **{h_chapters}**：",
        ])
        for ch_item in prepared["chapters"]:
            copy_lines.append(f"  - `{ch_item['time']}` {ch_item['label']}")
        copy_lines.append("")

    copy_fp = out_dir / "publish_copy.md"
    copy_fp.write_text("\n".join(copy_lines), encoding="utf-8")

    manifest = {
        "schema_version": "1.2",
        "profile_id": ctx["profile"]["profile_id"],
        "title": common["title"],
        "platforms": platforms,
        "chapters": common["chapters"],
        "platform_copies": platform_copies,
        "dedicated_assets": asset_status,
        "publish_notes": notes,
        "master_verification": measured,
        "ready_for_delivery": bool(measured) and all(v["status"] == "provided" for v in asset_status.values()),
        "motion_fx_summary": {
            "fx_family": motion_fx.get("fx_family"),
            "fx_density_ratio": motion_fx.get("fx_density_ratio"),
            "highlight_style": motion_fx.get("highlight_style"),
            "bgm_energy": motion_fx.get("bgm_energy"),
        },
        "artifacts": artifacts or [],
        "compliance_warnings": sorted(set(all_warnings)),
        "publish_copy_path": str(copy_fp),
    }
    mf_fp = out_dir / "delivery_manifest.json"
    mf_fp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "manifest_path": str(mf_fp),
        "publish_copy_path": str(copy_fp),
        "compliance_warnings": manifest["compliance_warnings"],
    }
