"""Profile-driven video editing gates: concise subtitles, theme tokens, cover audit, master plan & delivery."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

FILLER_TOKENS: Tuple[str, ...] = (
    "就是说", "基本来说", "的一个", "进行一个", "然后呢", "在这样的场景", "呃", "呢", "嘛", "啊",
)
EXTREME_WORDS: Tuple[str, ...] = ("最好", "最强", "第一", "唯一", "100%", "彻底", "零穿帮", "史诗级")
CLEAN_PLATFORMS = {"xiaohongshu", "douyin"}
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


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


def _clean_line_text(text: str) -> str:
    out = re.sub(r"【[^】]*】", "", text)
    for filler in sorted(FILLER_TOKENS, key=len, reverse=True):
        out = out.replace(filler, "")
    out = re.sub(r"[，,。！？!?；;、\s]+", "", out)
    return out


def _fmt_srt_time(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000.0))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms_rem = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms_rem:03d}"


def subtitle_lint_and_emit(
    manifest_or_lines: List[Dict[str, Any]],
    profile_dir: Optional[Path] = None,
    double_bottom_caption: bool = False,
    out_srt: Optional[Path] = None,
    out_qa: Optional[Path] = None,
) -> Dict[str, Any]:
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
    for idx, entry in enumerate(manifest_or_lines, start=1):
        raw_text = str(entry.get("text") or "").strip()
        start_s = float(entry.get("start_s", (idx - 1) * 2.5))
        end_s = float(entry.get("end_s", start_s + 2.5))
        if not raw_text:
            continue

        for filler in FILLER_TOKENS:
            if filler in raw_text:
                issues.append({"index": idx, "code": "W_FILLER_FOUND", "detail": f"命中口水垫话 '{filler}'，已提示精简"})
        clean_len = len(_clean_line_text(raw_text))
        if clean_len <= 1:
            issues.append({"index": idx, "code": "E_SINGLE_CHAR_ORPHAN", "detail": f"单字孤条: {raw_text!r}"})
        if clean_len > max_chars:
            issues.append({"index": idx, "code": "E_LINE_TOO_LONG", "detail": f"精简后 {clean_len} 字 > 上限 {max_chars} 字"})
        if raw_text.endswith(("的", "了", "和", "与", "在", "把")):
            issues.append({"index": idx, "code": "E_BROKEN_WORD_END", "detail": f"疑似跨条腰斩断词: {raw_text!r}"})

        final_line = _clean_line_text(raw_text) if any(f in raw_text for f in FILLER_TOKENS) else raw_text.replace(" ", "")
        srt_blocks.append(f"{idx}\n{_fmt_srt_time(start_s)} --> {_fmt_srt_time(end_s)}\n{final_line}\n")
        cleaned_entries.append({"index": idx, "start_s": start_s, "end_s": end_s, "text": final_line, "char_count": len(final_line)})

    hard_errors = [x for x in issues if x["code"].startswith("E_")]
    qa = {
        "ok": len(hard_errors) == 0,
        "entry_count": len(cleaned_entries),
        "char_range_rule": [min_chars, max_chars],
        "single_track_only": not double_bottom_caption,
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


def build_theme_tokens(profile_dir: Path, out_json: Optional[Path] = None, out_css: Optional[Path] = None) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    pal = bv["palette"]
    typo = bv["typography"]
    ul_range = eg["focus_overlays"]["underline_offset_px_range"]

    tokens = {
        "schema_version": "1.0",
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
    out_dir = out_dir.resolve()
    plat = platform.lower()
    is_clean = plat in CLEAN_PLATFORMS

    with_bgm_mp4 = out_dir / f"master_{plat}_with_bgm.mp4"
    no_bgm_mp4 = out_dir / f"master_{plat}_no_bgm.mp4"

    # Same-source video stream (-c:v copy) dual-track export + moov faststart
    cmd_no_bgm = [
        "ffmpeg", "-y", "-i", str(base_video), "-i", str(voice_wav),
        "-c:v", "copy", "-af", f"loudnorm=I={target_lufs}:TP={true_peak_dbtp}:LRA=11",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(no_bgm_mp4),
    ]
    cmd_with_bgm = [
        "ffmpeg", "-y", "-i", str(no_bgm_mp4), "-i", str(bgm_wav or "<BGM_WAV>"),
        "-filter_complex", "[2:a]volume=-12.5dB[b];[1:a][b]amix=inputs=2:duration=first[aout]",
        "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(with_bgm_mp4),
    ]
    qa_contact_sheet_cmd = [
        "ffmpeg", "-y", "-i", str(with_bgm_mp4),
        "-vf", "fps=0.5,scale=320:-1,tile=4x3",
        "-q:v", "5", str(out_dir / "review_contact_sheet.jpg"),
    ]

    plan = {
        "schema_version": "1.0",
        "profile_id": ctx["profile"]["profile_id"],
        "platform": plat,
        "clean_no_external_links": is_clean,
        "loudness_target": {"lufs": target_lufs, "true_peak_dbtp": true_peak_dbtp},
        "dual_version_outputs": {
            "with_bgm": str(with_bgm_mp4),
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


def package_delivery(
    profile_dir: Path,
    title: str,
    chapters: List[Dict[str, str]],
    summary: str,
    out_dir: Path,
    artifacts: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ctx = _load_profile(profile_dir)
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    platforms = [p["platform"] for p in ctx["channel_dna"]["platforms"]]
    clean_summary = URL_RE.sub("", summary).strip()
    for ew in EXTREME_WORDS:
        clean_summary = clean_summary.replace(ew, "")

    copy_lines = [f"# 发布文案包 · {title}", ""]
    for plat in platforms:
        body = clean_summary if plat in CLEAN_PLATFORMS else summary
        copy_lines.extend([
            f"## {plat}",
            f"- **标题**：{title}",
            f"- **简介**：{body}",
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
        "schema_version": "1.0",
        "profile_id": ctx["profile"]["profile_id"],
        "title": title,
        "platforms": platforms,
        "chapters": chapters,
        "artifacts": artifacts or [],
        "publish_copy_path": str(copy_fp),
    }
    mf_fp = out_dir / "delivery_manifest.json"
    mf_fp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "manifest_path": str(mf_fp), "publish_copy_path": str(copy_fp)}
