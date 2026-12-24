"""Profile-driven video editing gates: concise subtitles, theme tokens, cover audit, master plan & delivery."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .fx_engine import (
    compute_safe_zone,
    load_shotcraft_library,
    match_shotcraft_card,
    select_local_recipe,
    validate_canvas_spec,
)

FILLER_TOKENS: Tuple[str, ...] = (
    "就是说", "基本来说", "的一个", "进行一个", "然后呢", "在这样的场景", "呃", "呢", "嘛", "啊",
)
EXTREME_WORDS: Tuple[str, ...] = ("最好", "最强", "第一", "唯一", "100%", "彻底", "零穿帮", "史诗级")
CLEAN_PLATFORMS = {"xiaohongshu", "douyin"}
URL_RE = re.compile(r"https?://[^\s，。！？；：、（）【】\"'<>]+", re.IGNORECASE)
DANGLING_LINK_LEAD_RE = re.compile(r"[；;，,、\s]*(?:仓库地址|项目地址|开源地址|链接地址|地址|链接)[：:\s]*$")


def _display_char_len(text: str) -> int:
    """Count display width in CJK-equivalent characters (ASCII letter/digit = 0.5, spaces ignored)."""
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


def _normalize_spacing_keep_latin(text: str) -> str:
    """Collapse extra whitespace while preserving a single space between Latin/digit tokens."""
    t = re.sub(r"\s+", " ", text).strip()
    t = re.sub(r"(?<![A-Za-z0-9]) +| +(?![A-Za-z0-9])", "", t)
    return t


def _clean_line_text(text: str) -> str:
    out = re.sub(r"【[^】]*】", "", text)
    for filler in sorted(FILLER_TOKENS, key=len, reverse=True):
        out = out.replace(filler, "")
    out = re.sub(r"[，,。！？!?；;、]+", "", out)
    return _normalize_spacing_keep_latin(out)


def _strip_fillers_keep_punct(text: str) -> str:
    out = re.sub(r"【[^】]*】", "", text)
    for filler in sorted(FILLER_TOKENS, key=len, reverse=True):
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
) -> Dict[str, Any]:
    if isinstance(manifest_or_lines, dict):
        entries = list(manifest_or_lines.get("beats") or [])
    elif isinstance(manifest_or_lines, list):
        entries = list(manifest_or_lines)
    else:
        raise ValueError("subtitle-lint input must be a JSON list or an object with a 'beats' list.")

    min_chars = 6
    max_chars = 14
    if profile_dir is not None:
        sub = _load_profile(profile_dir)["brand_visual"].get("subtitle_style") or {}
        min_chars = int(sub.get("min_chars_per_line", min_chars))
        max_chars = int(sub.get("max_chars_per_line", max_chars))

    issues: List[Dict[str, Any]] = []
    if double_bottom_caption:
        issues.append({"index": 0, "code": "E_DOUBLE_BOTTOM_CAPTION", "detail": "屏幕底部禁止双字幕叠字"})

    srt_blocks: List[str] = []
    cleaned_entries: List[Dict[str, Any]] = []
    for idx, entry in enumerate(entries, start=1):
        raw_text = str(entry.get("text") or entry.get("display_text") or "").strip()
        start_s = float(entry.get("start_s", (idx - 1) * 2.5))
        end_s = float(entry.get("end_s", start_s + 2.5))
        is_exempt_short = bool(entry.get("exempt_short") or entry.get("is_heading") or entry.get("is_title") or raw_text.endswith(("!", "！")))
        if not raw_text:
            continue

        matched_fillers = [f for f in FILLER_TOKENS if f in raw_text]
        for filler in matched_fillers:
            if auto_clean:
                issues.append({"index": idx, "code": "W_FILLER_CLEANED", "detail": f"已自动移除口水垫话 '{filler}'"})
            else:
                issues.append({"index": idx, "code": "E_FILLER_RESIDUE", "detail": f"命中口水垫话残留 '{filler}'，请精简或启用 --auto-clean"})

        final_line = _strip_fillers_keep_punct(raw_text) if (auto_clean and matched_fillers) else _normalize_spacing_keep_latin(re.sub(r"【[^】]*】", "", raw_text))
        metric_line = _clean_line_text(raw_text) if auto_clean else _normalize_spacing_keep_latin(re.sub(r"[，,。！？!?；;、]+", "", re.sub(r"【[^】]*】", "", raw_text)))
        clean_len = _display_char_len(metric_line)

        if clean_len <= 1:
            issues.append({"index": idx, "code": "E_SINGLE_CHAR_ORPHAN", "detail": f"单字孤条: {raw_text!r}"})
        elif clean_len < min_chars and not is_exempt_short:
            issues.append({"index": idx, "code": "E_LINE_TOO_SHORT", "detail": f"精简后 {clean_len} 字 < 下限 {min_chars} 字"})
        if clean_len > max_chars:
            issues.append({"index": idx, "code": "E_LINE_TOO_LONG", "detail": f"精简后 {clean_len} 字 > 上限 {max_chars} 字"})
        if raw_text.endswith(("的", "了", "和", "与", "在", "把")):
            issues.append({"index": idx, "code": "E_BROKEN_WORD_END", "detail": f"疑似跨条腰斩断词: {raw_text!r}"})

        srt_blocks.append(f"{idx}\n{_fmt_srt_time(start_s)} --> {_fmt_srt_time(end_s)}\n{final_line}\n")
        cleaned_entries.append({"index": idx, "start_s": start_s, "end_s": end_s, "text": final_line, "char_count": clean_len})

    hard_errors = [x for x in issues if x["code"].startswith("E_")]
    qa = {
        "ok": len(hard_errors) == 0,
        "entry_count": len(cleaned_entries),
        "char_range_rule": [min_chars, max_chars],
        "single_track_only": not double_bottom_caption,
        "auto_clean": auto_clean,
        "error_count": len(hard_errors),
        "warning_count": len(issues) - len(hard_errors),
        "issues": issues,
    }

    if out_srt is not None:
        out_srt = out_srt.resolve()
        out_srt.parent.mkdir(parents=True, exist_ok=True)
        out_srt.write_text("\n".join(srt_blocks), encoding="utf-8")
    if out_qa is not None:
        out_qa = out_qa.resolve()
        out_qa.parent.mkdir(parents=True, exist_ok=True)
        out_qa.write_text(json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {"ok": qa["ok"], "qa": qa, "srt_text": "\n".join(srt_blocks)}


DEFAULT_MOTION_FX: Dict[str, Any] = {
    "fx_family": "editorial_paper_glide",
    "fx_density_ratio": 0.40,
    "highlight_style": "warm_accent_pill",
    "transition_style": "clean_cut",
    "subtitle_motion": "steady_fade",
    "bgm_energy": "warm_lo_fi",
    "cue_tag_map": {},
}


def _resolve_motion_fx(eg: Dict[str, Any]) -> Dict[str, Any]:
    raw = eg.get("motion_fx_profile")
    if not isinstance(raw, dict):
        return dict(DEFAULT_MOTION_FX)
    out = dict(DEFAULT_MOTION_FX)
    out.update(raw)
    return out


def build_theme_tokens(profile_dir: Path, out_json: Optional[Path] = None, out_css: Optional[Path] = None) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    pal = bv["palette"]
    typo = bv["typography"]
    ul_range = eg["focus_overlays"]["underline_offset_px_range"]
    motion_fx = _resolve_motion_fx(eg)

    tokens = {
        "schema_version": "1.1",
        "profile_id": ctx["profile"]["profile_id"],
        "theme_name": bv["theme_name"],
        "polarity": bv["polarity"],
        "palette": pal,
        "typography": typo,
        "motion_fx_profile": motion_fx,
        "underline_pixel_rule": {
            "offset_px_range": ul_range,
            "min_clearance_px": 2,
            "require_bbox_measurement": True,
            "zero_strikethrough_overlap": True,
        },
        "aspect_safe_zones": {
            "16:9": {"right_margin_pct": 4, "bottom_caption_pct": 8},
            "3:4": {"side_margin_pct": 15, "bottom_caption_pct": 10},
            "9:16": {"right_edge_max_pct": 81.94, "main_visual_bottom_max_pct": 68.5, "caption_y_pct": [70.94, 74.53]},
        },
    }
    css = (
        f":root {{\n"
        f"  --ocs-bg: {pal['bg']};\n"
        f"  --ocs-surface: {pal['surface']};\n"
        f"  --ocs-text: {pal['text_primary']};\n"
        f"  --ocs-muted: {pal['text_secondary']};\n"
        f"  --ocs-accent: {pal['accent']};\n"
        f"  --ocs-accent-soft: {pal['accent_soft']};\n"
        f"  --ocs-border: {pal['border']};\n"
        f"  --ocs-underline-offset: {ul_range[0]}px;\n"
        f"  --ocs-fx-family: {motion_fx['fx_family']};\n"
        f"  --ocs-fx-density: {motion_fx['fx_density_ratio']};\n"
        f"  --ocs-highlight-style: {motion_fx['highlight_style']};\n"
        f"  --ocs-transition-style: {motion_fx['transition_style']};\n"
        f"  --ocs-subtitle-motion: {motion_fx['subtitle_motion']};\n"
        f"  --ocs-bgm-energy: {motion_fx['bgm_energy']};\n"
        f"}}\n"
    )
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
    max_ratio_drift: float = 0.25,
    shotcraft_lib: Optional[Path] = None,
    canvas_width: int = 1920,
    canvas_height: int = 1080,
) -> Dict[str, Any]:
    """Generate DNA-driven per-shot motion/FX recipes, Shotcraft matches, safe zones & density check."""
    canvas_width, canvas_height = validate_canvas_spec(canvas_width, canvas_height)
    ctx = _load_profile(profile_dir)
    eg = ctx["edit_grammar"]
    bv = ctx["brand_visual"]
    polarity = str(bv.get("polarity") or "light")
    motion_fx = _resolve_motion_fx(eg)
    target_ratio = float(motion_fx["fx_density_ratio"])
    tag_map = dict(motion_fx.get("cue_tag_map") or {})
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
            local_rec = select_local_recipe(fx_tag, recipe_hint, motion_fx["fx_family"], polarity=polarity)
            recipe_card_id = local_rec["recipe_card_id"]
            sfx_cue = str(s.get("sfx_cue") or local_rec["sfx_cue"])
            tb = s.get("target_box")
            if tb is not None:
                from .fx_engine import check_safe_zone_box  # local import avoids cycle
                ok_tb, viols_tb = check_safe_zone_box(tb, width=canvas_width, height=canvas_height, has_avatar_circle=has_avatar_circle)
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
                )
            sc_match = (
                match_shotcraft_card(
                    shotcraft_cards, fx_tag, recipe_card_id, motion_fx["fx_family"],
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
            "fx_family": motion_fx["fx_family"],
            "fx_recipe": recipe_hint if fx_enabled else "none",
            "recipe_card_id": recipe_card_id,
            "shotcraft_match": sc_match,
            "sfx_cue": sfx_cue,
            "has_avatar_circle": has_avatar_circle,
            "safe_zone": safe_zone,
            "highlight_style": motion_fx["highlight_style"] if fx_enabled else "none",
            "transition": str(s.get("transition") or motion_fx["transition_style"]),
            "subtitle_motion": motion_fx["subtitle_motion"],
            "bgm_energy": motion_fx["bgm_energy"],
        })

    actual_ratio = round(fx_on_count / max(1, len(shots)), 3)
    drift = round(abs(actual_ratio - target_ratio), 3)
    warnings: List[str] = []
    if drift > max_ratio_drift:
        warnings.append(
            f"W_FX_RATIO_DRIFT: actual_fx_ratio={actual_ratio:.3f} deviates from DNA target={target_ratio:.3f} by {drift:.3f} (> {max_ratio_drift:.2f})"
        )

    plan = {
        "schema_version": "1.1",
        "profile_id": ctx["profile"]["profile_id"],
        "fx_family": motion_fx["fx_family"],
        "shotcraft_library_loaded": bool(shotcraft_cards),
        "shotcraft_card_count": len(shotcraft_cards),
        "target_fx_density_ratio": target_ratio,
        "actual_fx_ratio": actual_ratio,
        "fx_ratio_drift": drift,
        "highlight_style": motion_fx["highlight_style"],
        "transition_style": motion_fx["transition_style"],
        "subtitle_motion": motion_fx["subtitle_motion"],
        "bgm_energy": motion_fx["bgm_energy"],
        "warnings": warnings,
        "shot_count": len(items),
        "fx_enabled_count": fx_on_count,
        "shots": items,
    }
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "plan": plan, "out_path": str(out_path) if out_path else None}


def audit_cover(spec: Dict[str, Any], profile_dir: Path) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    eg = ctx["edit_grammar"]
    ch = ctx["channel_dna"]
    errors: List[Dict[str, str]] = []

    def fail(code: str, detail: str) -> None:
        errors.append({"code": code, "detail": detail})

    subject_ratio = float(spec.get("subject_area_ratio", 0.0))
    if subject_ratio < 0.45:
        fail("E_COVER_SUBJECT_TOO_SMALL", f"subject_area_ratio={subject_ratio:.2f} < 0.45")

    if eg["avatar_policy"]["mode"] == "none" and bool(spec.get("has_face", False)):
        fail("E_COVER_FACE_FORBIDDEN", "avatar_policy.mode == 'none' requires has_face == false")

    headline = str(spec.get("headline") or "").strip()
    if len(headline) > 20:
        fail("E_COVER_HEADLINE_TOO_LONG", f"headline length {len(headline)} > 20")

    contrast = float(spec.get("contrast_ratio_160px", 0.0))
    if contrast < 4.5:
        fail("E_COVER_LOW_CONTRAST_160PX", f"contrast_ratio_160px={contrast:.2f} < 4.5")

    tr = ch.get("title_rules") if isinstance(ch.get("title_rules"), dict) else {}
    must_any = [str(k) for k in (tr.get("must_include_any_keywords") or ch.get("title_keywords") or []) if str(k).strip()]
    if must_any and not any(k.lower() in headline.lower() for k in must_any):
        fail("E_COVER_MISSING_KEYWORD", f"headline missing required keyword from {must_any[:5]}")

    for ew in EXTREME_WORDS:
        if ew in headline:
            fail("E_COVER_EXTREME_WORD", f"headline contains banned word '{ew}'")

    return {"ok": len(errors) == 0, "error_count": len(errors), "errors": errors}


def build_master_plan(
    profile_dir: Path,
    base_video: Path,
    voice_wav: Path,
    bgm_wav: Optional[Path],
    out_dir: Path,
    platform: str = "bilibili",
    target_lufs: float = -11.0,
    true_peak_dbtp: float = -1.0,
) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    motion_fx = _resolve_motion_fx(ctx["edit_grammar"])
    out_dir = out_dir.resolve()
    plat = platform.lower()
    is_clean = plat in CLEAN_PLATFORMS

    with_bgm_mp4 = out_dir / f"master_{plat}_with_bgm.mp4"
    no_bgm_mp4 = out_dir / f"master_{plat}_no_bgm.mp4"

    # Same-source video stream (-c:v copy) dual-track export + moov faststart
    cmd_no_bgm = [
        "ffmpeg", "-y", "-i", str(base_video), "-i", str(voice_wav),
        "-map", "0:v:0", "-map", "1:a:0", "-shortest",
        "-c:v", "copy", "-af", f"loudnorm=I={target_lufs}:TP={true_peak_dbtp}:LRA=11",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(no_bgm_mp4),
    ]
    requires_bgm_wav = bgm_wav is None
    cmd_with_bgm: Optional[List[str]] = None
    if bgm_wav is not None:
        cmd_with_bgm = [
            "ffmpeg", "-y", "-i", str(no_bgm_mp4), "-i", str(bgm_wav),
            "-filter_complex", "[1:a]volume=-12.5dB[b];[0:a][b]amix=inputs=2:duration=first:normalize=0[aout]",
            "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(with_bgm_mp4),
        ]
    qa_source_mp4 = with_bgm_mp4 if bgm_wav is not None else no_bgm_mp4
    qa_contact_sheet_cmd = [
        "ffmpeg", "-y", "-i", str(qa_source_mp4),
        "-vf", "fps=0.5,scale=320:-1,tile=4x3",
        "-q:v", "5", str(out_dir / "review_contact_sheet.jpg"),
    ]

    plan = {
        "schema_version": "1.0",
        "profile_id": ctx["profile"]["profile_id"],
        "platform": plat,
        "clean_no_external_links": is_clean,
        "requires_bgm_wav": requires_bgm_wav,
        "loudness_target": {"lufs": target_lufs, "true_peak_dbtp": true_peak_dbtp},
        "bgm_mix_profile": {
            "bgm_energy": motion_fx["bgm_energy"],
            "fx_family": motion_fx["fx_family"],
            "subtitle_motion": motion_fx["subtitle_motion"],
        },
        "dual_version_outputs": {
            "with_bgm": str(with_bgm_mp4) if bgm_wav is not None else None,
            "no_bgm": str(no_bgm_mp4),
            "same_video_stream_copy": True,
        },
        "qa_pack_24mb_guard": {
            "contact_sheet": str(out_dir / "review_contact_sheet.jpg"),
            "max_single_jpg_kb": 300,
        },
        "commands": {
            "no_bgm": cmd_no_bgm,
            "with_bgm": cmd_with_bgm,
            "qa_contact_sheet": qa_contact_sheet_cmd,
        },
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    plan_fp = out_dir / "master_plan.json"
    plan_fp.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "plan_path": str(plan_fp), "plan": plan}


def _sanitize_copy(text: str, strip_urls: bool) -> Tuple[str, List[str]]:
    out = text
    warnings: List[str] = []
    if strip_urls and URL_RE.search(out):
        out = URL_RE.sub("", out)
        out = DANGLING_LINK_LEAD_RE.sub("", out)
        warnings.append("removed_external_url")
    for ew in EXTREME_WORDS:
        if ew in out:
            out = out.replace(ew, "")
            warnings.append(f"removed_extreme_word:{ew}")
    return re.sub(r"\s{2,}", " ", out).strip(), warnings


def package_delivery(
    profile_dir: Path,
    title: str,
    chapters: List[Dict[str, str]],
    summary: str,
    out_dir: Path,
    artifacts: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    motion_fx = _resolve_motion_fx(ctx["edit_grammar"])
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    platforms = [p["platform"] for p in ctx["channel_dna"]["platforms"]]
    all_warnings: List[str] = []
    safe_default_title, w_def_t = _sanitize_copy(title, strip_urls=False)
    all_warnings.extend(w_def_t)
    safe_default_summary, w_def_s = _sanitize_copy(summary, strip_urls=False)
    all_warnings.extend(w_def_s)

    copy_lines = [f"# 发布文案包 · {safe_default_title}", ""]
    for plat in platforms:
        is_clean = plat in CLEAN_PLATFORMS
        plat_title, wt = _sanitize_copy(title, strip_urls=is_clean)
        plat_summary, ws = _sanitize_copy(summary, strip_urls=is_clean)
        all_warnings.extend(f"{plat}:title:{x}" for x in wt)
        all_warnings.extend(f"{plat}:summary:{x}" for x in ws)
        copy_lines.extend([
            f"## {plat}",
            f"- **标题**：{plat_title}",
            f"- **简介**：{plat_summary}",
            "- **章节**：",
        ])
        for ch in chapters:
            copy_lines.append(f"  - `{ch['time']}` {ch['label']}")
        if plat == "xiaohongshu":
            copy_lines.append("- **提醒**：发布时勾选平台 AI 辅助创作声明。")
        copy_lines.append("")

    copy_fp = out_dir / "publish_copy.md"
    copy_fp.write_text("\n".join(copy_lines), encoding="utf-8")

    manifest = {
        "schema_version": "1.1",
        "profile_id": ctx["profile"]["profile_id"],
        "title": safe_default_title,
        "platforms": platforms,
        "chapters": chapters,
        "motion_fx_summary": {
            "fx_family": motion_fx["fx_family"],
            "fx_density_ratio": motion_fx["fx_density_ratio"],
            "highlight_style": motion_fx["highlight_style"],
            "bgm_energy": motion_fx["bgm_energy"],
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
