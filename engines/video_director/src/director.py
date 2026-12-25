"""Shotlist planner, 5-gate validator, TREATMENT.md writer, and offline HTML storyboard renderer."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VALID_VISUAL_KINDS = {
    "motion_card", "screencast", "pagecam_evidence", "before_after",
    "terminal_gate", "audio_wave_stage", "outro_card", "avatar_full_open",
}
STATIC_KINDS = {"static_text_card", "still_image"}
ALLOWED_KINDS = VALID_VISUAL_KINDS | STATIC_KINDS
BAD_OPENINGS = ("之前我录过一期", "上期回顾", "大家好欢迎来到", "大家好今天分享")
_CUE_RE = re.compile(r"【[^】]*】")


_YAML_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]+[ \t]*:")
_YAML_CONT_RE = re.compile(r"^[ \t]+(?:-\s|\S)")
_HR_RE = re.compile(r"^[-*_]{3,}$")


def _strip_yaml_frontmatter(text: str) -> str:
    """Strictly strip leading YAML frontmatter only when all inner non-empty/comment lines are valid YAML."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n").rstrip(" \t") != "---":
        return text
    close_idx: Optional[int] = None
    saw_key = False
    has_content = False
    for idx in range(1, len(lines)):
        raw = lines[idx].rstrip("\r\n")
        stripped_end = raw.rstrip(" \t")
        if stripped_end in ("---", "..."):
            close_idx = idx
            break
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        has_content = True
        if _YAML_KEY_RE.match(raw):
            saw_key = True
        elif _YAML_CONT_RE.match(raw):
            continue
        else:
            # Encountered plain prose before closing delimiter — NOT frontmatter!
            return text
    if close_idx is None:
        return text
    if has_content and not saw_key:
        return text
    return "".join(lines[close_idx + 1 :])


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def _load_profile(profile_dir: Path) -> Dict[str, Any]:
    pub = _resolve_public_dir(profile_dir)
    bv = json.loads((pub / "brand_visual.json").read_text(encoding="utf-8"))
    eg = json.loads((pub / "edit_grammar.json").read_text(encoding="utf-8"))
    sd = json.loads((pub / "style_dna.json").read_text(encoding="utf-8"))
    prof = json.loads((pub / "profile.json").read_text(encoding="utf-8"))
    ch_fp = pub / "channel_dna.json"
    ch = json.loads(ch_fp.read_text(encoding="utf-8")) if ch_fp.exists() else {}
    return {"profile": prof, "brand_visual": bv, "edit_grammar": eg, "style_dna": sd, "channel_dna": ch}


LOOP_KEYWORDS: Tuple[str, ...] = ("自循环", "闭环", "飞轮", "反哺", "双循环", "内循环", "外循环")


def validate_title_against_grammar(
    title: str,
    channel_dna: Dict[str, Any],
    platform: str = "bilibili",
) -> Dict[str, Any]:
    """Check candidate title against channel_dna.title_grammar (when configured)."""
    tg = channel_dna.get("title_grammar") if isinstance(channel_dna.get("title_grammar"), dict) else {}
    clean = title.strip()
    length = len(clean)
    issues: List[str] = []
    if tg:
        pcr = tg.get("preferred_char_range")
        if isinstance(pcr, list) and len(pcr) == 2:
            if length < int(pcr[0]):
                issues.append(f"title length {length} < preferred_char_range[0] {pcr[0]}")
            if length > int(pcr[1]):
                issues.append(f"title length {length} > preferred_char_range[1] {pcr[1]}")
        pmc = tg.get("platform_max_chars")
        if isinstance(pmc, dict) and platform in pmc:
            cap = int(pmc[platform])
            if length > cap:
                issues.append(f"title length {length} > platform_max_chars[{platform}] {cap}")
    return {
        "ok": len(issues) == 0,
        "title": clean,
        "platform": platform,
        "length": length,
        "issues": issues,
    }


DEFAULT_MOTION_FX: Dict[str, Any] = {
    "fx_family": "editorial_paper_glide",
    "fx_density_ratio": 0.40,
    "highlight_style": "warm_accent_pill",
    "transition_style": "clean_cut",
    "subtitle_motion": "steady_fade",
    "bgm_energy": "warm_lo_fi",
    "cue_tag_map": {
        "hook": "intro_reveal",
        "contrast": "split_compare",
        "step": "step_card",
        "metric": "number_callout",
        "warning": "callout_badge",
        "walkthrough": "focus_highlight",
        "summary": "checklist_fade",
    },
}


def _resolve_motion_fx(eg: Dict[str, Any]) -> Dict[str, Any]:
    raw = eg.get("motion_fx_profile")
    if not isinstance(raw, dict):
        return dict(DEFAULT_MOTION_FX)
    merged = dict(DEFAULT_MOTION_FX)
    merged.update({k: v for k, v in raw.items() if k != "cue_tag_map"})
    tag_map = dict(DEFAULT_MOTION_FX["cue_tag_map"])
    if isinstance(raw.get("cue_tag_map"), dict):
        tag_map.update({str(k): str(v) for k, v in raw["cue_tag_map"].items()})
    merged["cue_tag_map"] = tag_map
    return merged


def _infer_fx_tag(idx: int, total: int, line: str, vkind: str) -> str:
    if idx == 0:
        return "hook"
    if idx == total - 1 or vkind == "outro_card":
        return "summary"
    if vkind == "before_after" or any(k in line for k in ("对比", "之前", "之后", "差异", "反差")):
        return "contrast"
    if any(k in line for k in ("坑", "风险", "注意", "避免", "拦截", "报错", "警告")):
        return "warning"
    if any(k in line for k in ("%", "秒", "帧", "分", "倍", "指标", "数据", "比例", "成本")):
        return "metric"
    if vkind in {"screencast", "pagecam_evidence", "terminal_gate"} or any(k in line for k in ("实操", "命令", "终端", "网页", "录屏")):
        return "walkthrough"
    return "step"


def _choose_visual_kind(
    idx: int,
    total: int,
    line: str,
    has_pause_play: bool,
    avatar_mode: str,
    forbid_code_and_dark_terminal: bool = False,
) -> str:
    if has_pause_play:
        return "audio_wave_stage"
    if idx == 0:
        return "avatar_full_open" if avatar_mode == "hybrid_restrained" else "motion_card"
    if idx == total - 1:
        return "outro_card"
    if any(k in line for k in ("终端", "门禁", "测试", "命令", "CLI", "脚本")):
        return "screencast" if forbid_code_and_dark_terminal else "terminal_gate"
    if any(k in line for k in ("对比", "之前", "之后", "差异", "效果")):
        return "before_after"
    if any(k in line for k in ("网页", "文档", "页面", "实测")):
        return "pagecam_evidence"
    if any(k in line for k in ("步骤", "流程", "操作", "搭建", "参数")):
        return "screencast"
    return "motion_card"


def build_plan(
    profile_dir: Path,
    script_path: Path,
    audio_manifest_path: Optional[Path] = None,
    cues_path: Optional[Path] = None,
    mode: str = "review",
    open_mode: str = "profile",
    out_dir: Optional[Path] = None,
    title: Optional[str] = None,
    platform: str = "bilibili",
) -> Dict[str, Any]:
    if mode not in {"review", "auto"}:
        raise ValueError(f"Unsupported director mode: {mode} (use review or auto)")
    if open_mode not in {"profile", "hybrid_restrained", "circle_only", "none"}:
        raise ValueError(f"Unsupported open_mode: {open_mode} (use profile|hybrid_restrained|circle_only|none)")

    ctx = _load_profile(profile_dir)
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    sd = ctx["style_dna"]
    prof = ctx["profile"]
    ch = ctx.get("channel_dna") or {}

    ap = dict(eg["avatar_policy"])
    motion_fx = _resolve_motion_fx(eg)
    narrative_logic = dict(sd.get("narrative_logic") or {})
    layout_grammar = dict(eg.get("layout_grammar") or {})
    card_surface_style = dict(bv.get("card_surface_style") or {})
    forbid_code_terminal = bool(layout_grammar.get("forbid_code_and_dark_terminal", False))
    split_enabled = bool(layout_grammar.get("split_theory_demo_enabled", False))
    split_ratios = [
        float(layout_grammar.get("split_left_ratio", 0.35)),
        float(layout_grammar.get("split_right_ratio", 0.65)),
    ]
    max_zoom_scale = float(layout_grammar.get("max_zoom_scale", 1.15))
    media_fit_mode = str(layout_grammar.get("media_fit_mode", "contain"))
    require_flywheel = bool(layout_grammar.get("require_circular_flywheel_for_loop", False))
    hud_enabled = bool(layout_grammar.get("skill_scope_hud_enabled", False))
    max_chars_per_card = int(card_surface_style.get("max_chars_per_card", 32))
    card_design_lang = str(card_surface_style.get("design_language", "mac_minimal_solid_block"))
    fx_target_ratio = float(motion_fx["fx_density_ratio"])
    fx_tag_map = dict(motion_fx.get("cue_tag_map") or {})
    profile_avatar_mode = str(ap["mode"])
    if profile_avatar_mode == "none" and open_mode not in {"profile", "none"}:
        raise ValueError("[E_AVATAR_FORBIDDEN_IN_NONE_MODE] edit_grammar.avatar_policy.mode == 'none' forbids avatar override.")
    avatar_mode = profile_avatar_mode if open_mode == "profile" else open_mode
    ap["mode"] = avatar_mode
    target_cps = float(sd["pacing"]["target_chars_per_sec"])

    raw_script = _strip_yaml_frontmatter(script_path.read_text(encoding="utf-8-sig"))
    raw_lines = [
        ln.strip()
        for ln in raw_script.splitlines()
        if ln.strip()
        and not ln.strip().startswith("#")
        and not _HR_RE.fullmatch(ln.strip())
        and _CUE_RE.sub("", ln).strip()
    ]
    if not raw_lines:
        raise ValueError("Script contains no speakable lines.")

    audio_beats: List[Dict[str, Any]] = []
    if audio_manifest_path and audio_manifest_path.exists():
        mf = json.loads(audio_manifest_path.read_text(encoding="utf-8"))
        audio_beats = list(mf.get("beats") or [])

    cues_by_beat: Dict[int, List[Dict[str, Any]]] = {}
    standalone_inserts_after: Dict[int, List[Dict[str, Any]]] = {}
    if cues_path and cues_path.exists():
        cd = json.loads(cues_path.read_text(encoding="utf-8"))
        for c in (cd.get("cues") or []):
            if c.get("standalone") and c.get("action_type") == "audio_insert":
                after_bi = int(c.get("insert_after_beat", c.get("beat_index", 0)))
                standalone_inserts_after.setdefault(after_bi, []).append(c)
            else:
                bi = int(c.get("beat_index", 1))
                cues_by_beat.setdefault(bi, []).append(c)

    shots: List[Dict[str, Any]] = []
    cursor = 0.0
    total_lines = len(raw_lines)
    raw_full_open_sec = float(ap.get("fullscreen_open_sec", 0.0)) if avatar_mode == "hybrid_restrained" else 0.0

    # Reserve total estimated duration first for ~10% restrained avatar placement
    est_durations: List[float] = []
    for idx, raw_line in enumerate(raw_lines):
        clean_line = _CUE_RE.sub("", raw_line).strip()
        if idx < len(audio_beats):
            dur = max(0.8, float(audio_beats[idx]["end_s"]) - float(audio_beats[idx]["start_s"]))
        else:
            dur = max(2.2, round(len(re.sub(r"\s+", "", clean_line)) / max(1.5, target_cps), 2))
        est_durations.append(dur)
    standalone_dur_total = 3.0 * sum(len(v) for v in standalone_inserts_after.values())
    total_est = sum(est_durations) + standalone_dur_total

    # Budget-check full_open up front so build_plan() stays compliant with avatar_budget
    avatar_time_used = 0.0
    avatar_budget = total_est * float(ap.get("max_ratio", 0.0)) if avatar_mode != "none" else 0.0
    full_open_sec = raw_full_open_sec
    if avatar_mode == "hybrid_restrained" and full_open_sec > 0 and avatar_budget > 0:
        if full_open_sec > avatar_budget:
            if avatar_budget >= 1.5:
                full_open_sec = round(avatar_budget, 3)
            else:
                full_open_sec = 0.0

    # Pre-select up to 3 well-spaced circle PIP shot indices for circle_only mode
    circle_target_indices: set[int] = set()
    if avatar_mode == "circle_only" and total_lines >= 4:
        if total_lines >= 12:
            circle_target_indices = {max(1, int(total_lines * 0.22)), max(2, int(total_lines * 0.56)), min(total_lines - 2, int(total_lines * 0.85))}
        elif total_lines >= 7:
            circle_target_indices = {max(1, int(total_lines * 0.32)), min(total_lines - 2, int(total_lines * 0.72))}
        else:
            circle_target_indices = {max(1, total_lines // 2)}
    elif avatar_mode == "hybrid_restrained" and total_lines >= 2:
        circle_target_indices = {max(1, total_lines // 2)}

    def _emit_standalone_inserts(after_beat_num: int) -> None:
        nonlocal cursor
        for ins in standalone_inserts_after.get(after_beat_num, []):
            dur_ins = 3.0
            ts_ins = round(cursor, 3)
            te_ins = round(cursor + dur_ins, 3)
            cursor = te_ins
            shots.append({
                "shot_id": f"S{len(shots) + 1:02d}",
                "phase": "insert",
                "t_start": ts_ins,
                "t_end": te_ins,
                "duration_sec": dur_ins,
                "visual_kind": "audio_wave_stage",
                "is_static": False,
                "narration_excerpt": str(ins.get("text") or "PAUSE_CLICK_PLAY")[:120],
                "viewer_gain": "原音对比插播，纯波形舞台呈现细节",
                "relevance_proof": "standalone_audio_insert_cue",
                "avatar_role": "none",
                "avatar_sec": 0.0,
                "bottom_caption_layers": 0,
                "caption_policy": "pure_listen_zero_caption",
                "is_decorative_waveform": False,
                "fx_tag": "metric",
                "fx_enabled": True,
                "fx_recipe": fx_tag_map.get("metric", "audio_wave_focus"),
                "highlight_style": motion_fx["highlight_style"],
                "transition": motion_fx["transition_style"],
                "bgm_energy": motion_fx["bgm_energy"],
            })

    _emit_standalone_inserts(0)
    # Deterministic FX selection matching DNA motion_fx_profile.fx_density_ratio
    fx_target_count = max(1, min(total_lines, round(total_lines * fx_target_ratio)))
    # Priority order: hook -> warning/contrast/metric/walkthrough -> evenly spaced steps
    scored_fx_priority: List[Tuple[int, int]] = []
    for idx, raw_line in enumerate(raw_lines):
        clean_line = _CUE_RE.sub("", raw_line).strip()
        vkind_est = _choose_visual_kind(
            idx, total_lines, clean_line, "PAUSE_CLICK_PLAY" in raw_line, avatar_mode,
            forbid_code_and_dark_terminal=forbid_code_terminal,
        )
        tag = _infer_fx_tag(idx, total_lines, clean_line, vkind_est)
        prio = {"hook": 100, "contrast": 80, "metric": 75, "warning": 70, "walkthrough": 65, "summary": 60, "step": 30}.get(tag, 20)
        scored_fx_priority.append((-prio, idx))
    scored_fx_priority.sort()
    fx_enabled_indices = {idx for _, idx in scored_fx_priority[:fx_target_count]}

    for idx, raw_line in enumerate(raw_lines):
        clean_line = _CUE_RE.sub("", raw_line).strip()
        beat_cues = cues_by_beat.get(idx + 1, [])
        has_pause_play = ("PAUSE_CLICK_PLAY" in raw_line) or any(c.get("action_type") == "audio_insert" for c in beat_cues)
        dur = round(est_durations[idx], 3)
        t_start = round(cursor, 3)
        t_end = round(cursor + dur, 3)
        cursor = t_end

        vkind = _choose_visual_kind(
            idx, total_lines, clean_line, has_pause_play, avatar_mode,
            forbid_code_and_dark_terminal=forbid_code_terminal,
        )
        phase = "hook" if idx == 0 else ("outro" if idx == total_lines - 1 else "body")
        fx_tag = _infer_fx_tag(idx, total_lines, clean_line, vkind)
        fx_on = (idx in fx_enabled_indices) or has_pause_play
        fx_recipe = fx_tag_map.get(fx_tag, "clean_hold") if fx_on else "none"

        shot_avatar_role = "none"
        if avatar_mode == "hybrid_restrained" and idx == 0 and full_open_sec > 0 and not has_pause_play:
            shot_avatar_role = "full_open"
            avatar_time_used += min(dur, full_open_sec)
        elif avatar_mode in {"hybrid_restrained", "circle_only"} and ap.get("circle_pip_enabled") and not has_pause_play:
            if idx in circle_target_indices and (avatar_time_used + dur <= avatar_budget or (avatar_time_used == 0.0 and dur <= avatar_budget + 0.01)):
                shot_avatar_role = "round_corner"
                avatar_time_used += dur

        if vkind == "avatar_full_open" and shot_avatar_role != "full_open":
            vkind = "motion_card"

        is_demo_shot = vkind in {"screencast", "pagecam_evidence"}
        is_loop_beat = any(kw in clean_line for kw in LOOP_KEYWORDS)
        shot_entry: Dict[str, Any] = {
            "shot_id": f"S{len(shots) + 1:02d}",
            "phase": phase,
            "t_start": t_start,
            "t_end": t_end,
            "duration_sec": dur,
            "visual_kind": vkind,
            "is_static": vkind in STATIC_KINDS,
            "narration_excerpt": clean_line[:120],
            "viewer_gain": f"呈现第 {idx + 1} 拍核心信息与实操证据" if phase != "hook" else "0 秒建立结果反差与观看预期",
            "relevance_proof": "anchored_to_spoken_beat",
            "avatar_role": shot_avatar_role,
            "avatar_sec": round(min(dur, full_open_sec) if shot_avatar_role == "full_open" else (dur if shot_avatar_role == "round_corner" else 0.0), 3),
            "bottom_caption_layers": 0 if has_pause_play else 1,
            "caption_policy": "pure_listen_zero_caption" if has_pause_play else "concise_single_line",
            "is_decorative_waveform": False,
            "fx_tag": fx_tag,
            "fx_enabled": fx_on,
            "fx_recipe": fx_recipe,
            "highlight_style": motion_fx["highlight_style"] if fx_on else "none",
            "transition": motion_fx["transition_style"],
            "bgm_energy": motion_fx["bgm_energy"],
            "layout_mode": "split_theory_demo" if (split_enabled and is_demo_shot) else "full_frame",
            "media_fit_mode": media_fit_mode,
            "max_zoom_scale": max_zoom_scale,
            "card_max_chars": max_chars_per_card,
            "card_design_language": card_design_lang,
        }
        if split_enabled and is_demo_shot:
            shot_entry["split_ratios"] = list(split_ratios)
        if is_loop_beat and require_flywheel:
            shot_entry["loop_visual_hint"] = "circular_flywheel"
        if hud_enabled:
            shot_entry["skill_scope_hud"] = _resolve_skill_label(shot_entry, idx, total_lines)
        shots.append(shot_entry)
        _emit_standalone_inserts(idx + 1)

    fx_enabled_count = sum(1 for s in shots if s.get("fx_enabled"))
    actual_fx_ratio = round(fx_enabled_count / max(1, len(shots)), 3)

    title_check = validate_title_against_grammar(title, ch, platform=platform) if title else None

    shotlist: Dict[str, Any] = {
        "schema_version": "1.0",
        "director_version": "2.4",
        "mode": mode,
        "profile_id": prof["profile_id"],
        "narrative_logic": narrative_logic,
        "motion_fx_profile": motion_fx,
        "layout_grammar": layout_grammar,
        "card_surface_style": card_surface_style,
        "fx_ratio": actual_fx_ratio,
        "theme": {
            "theme_name": bv["theme_name"],
            "polarity": bv["polarity"],
            "palette": bv["palette"],
            "typography": bv["typography"],
        },
        "aspect_profiles": eg["aspect_profiles"],
        "avatar_policy": ap,
        "total_duration_sec": round(cursor, 3),
        "shot_count": len(shots),
        "shots": shots,
    }
    if title:
        shotlist["title"] = title
        shotlist["platform"] = platform
        shotlist["title_check"] = title_check

    report = validate_shotlist(shotlist, profile_dir=profile_dir)
    treatment_lines = [
        f"# 视频导演策划案（TREATMENT） · {prof['display_name']}",
        "",
        f"- **档案 ID**：`{prof['profile_id']}` ｜ **运行模式**：`{mode}`",
        f"- **视觉主题**：{bv['theme_name']}（`{bv['polarity']}`，主色 `{bv['palette']['bg']}` / 强调色 `{bv['palette']['accent']}`）",
        f"- **叙事逻辑**：`{narrative_logic.get('reasoning_pattern', 'default')}` / 钩子 `{narrative_logic.get('hook_style', 'default')}` / 密度 `{narrative_logic.get('density_level', 'balanced')}`",
        f"- **动效风格家族**：`{motion_fx['fx_family']}`（目标比例 `{motion_fx['fx_density_ratio']:.0%}` / 实配 `{actual_fx_ratio:.0%}` / 高亮 `{motion_fx['highlight_style']}` / 转场 `{motion_fx['transition_style']}` / BGM `{motion_fx['bgm_energy']}`）",
        f"- **出镜策略**：`{avatar_mode}`（目标 `{ap['target_ratio']:.0%}` / 上限 `{ap['max_ratio']:.0%}` / 闭口静听 `{ap['silent_listen_enabled']}`）",
        f"- **总时长估算**：`{shotlist['total_duration_sec']:.2f}s` ｜ **镜头数**：`{len(shots)}` ｜ **五门禁结论**：`{'PASS' if report['ok'] else 'FAIL'}`",
        "",
        "## 分镜概览",
        "",
        "| 镜号 | 起止 | 视觉类型 | 特效配方 | 出镜 | 口播摘录 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for s in shots:
        treatment_lines.append(
            f"| `{s['shot_id']}` | `{s['t_start']:.1f}–{s['t_end']:.1f}s` | `{s['visual_kind']}` | `{s['fx_recipe']}` | `{s['avatar_role']}` | {s['narration_excerpt'][:36]} |"
        )
    treatment_md = "\n".join(treatment_lines) + "\n"

    if out_dir is not None:
        out_dir = out_dir.resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "shotlist.json").write_text(json.dumps(shotlist, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_dir / "TREATMENT.md").write_text(treatment_md, encoding="utf-8")
        (out_dir / "lint_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {"ok": report["ok"], "shotlist": shotlist, "report": report, "treatment_md": treatment_md}


def validate_shotlist(shotlist: Dict[str, Any], profile_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Run all 5 executable hard gates on shotlist.json."""
    errors: List[Dict[str, str]] = []

    eg_rhythm = {"max_static_hold_sec": 6.0, "max_still_ratio": 0.15}
    ap_rule = shotlist.get("avatar_policy") or {"mode": "none", "max_ratio": 0.0, "fullscreen_open_max_sec": 0.0, "silent_listen_enabled": False}
    lg_rule = dict(shotlist.get("layout_grammar") or {})
    card_rule = dict(shotlist.get("card_surface_style") or {})
    ch_doc: Dict[str, Any] = {}
    if profile_dir is not None:
        pub = _resolve_public_dir(profile_dir)
        eg_fp = pub / "edit_grammar.json"
        if eg_fp.exists():
            eg = json.loads(eg_fp.read_text(encoding="utf-8"))
            eg_rhythm = dict(eg.get("shot_rhythm") or eg_rhythm)
            ap_rule = dict(eg.get("avatar_policy") or ap_rule)
            if isinstance(eg.get("layout_grammar"), dict):
                lg_rule = dict(eg["layout_grammar"])
        bv_fp = pub / "brand_visual.json"
        if bv_fp.exists():
            bv = json.loads(bv_fp.read_text(encoding="utf-8"))
            if isinstance(bv.get("card_surface_style"), dict):
                card_rule = dict(bv["card_surface_style"])
        ch_fp = pub / "channel_dna.json"
        if ch_fp.exists():
            ch_doc = json.loads(ch_fp.read_text(encoding="utf-8"))

    def fail(gate: str, code: str, detail: str) -> None:
        errors.append({"gate": gate, "code": code, "detail": detail})

    shots = shotlist.get("shots")
    if not isinstance(shots, list) or not shots:
        fail("schema_timeline", "E_EMPTY_SHOTS", "shotlist.shots must be a non-empty list")
        return {"ok": False, "gates_checked": 5, "error_count": len(errors), "errors": errors}

    # Gate 1: Schema & timeline continuity
    prev_end = 0.0
    total_dur = 0.0
    static_dur = 0.0
    avatar_dur = 0.0

    for i, s in enumerate(shots):
        sid = str(s.get("shot_id") or f"S{i + 1:02d}")
        ts = float(s.get("t_start", -1.0))
        te = float(s.get("t_end", -1.0))
        if ts < 0 or te <= ts:
            fail("schema_timeline", "E_BAD_TIME_RANGE", f"{sid}: invalid range {ts}..{te}")
        if i > 0 and abs(ts - prev_end) > 0.05:
            fail("schema_timeline", "E_TIMELINE_GAP_OR_OVERLAP", f"{sid}: starts at {ts}, expected ~{prev_end}")
        prev_end = te
        dur = max(0.0, te - ts)
        total_dur += dur

        vkind = str(s.get("visual_kind") or "")
        if vkind not in ALLOWED_KINDS:
            fail("schema_timeline", "E_INVALID_VISUAL_KIND", f"{sid}: unsupported visual_kind '{vkind}'")

        # Gate 2: Cold open 0-3s hook
        if i == 0:
            if ts > 0.4:
                fail("cold_open_hook", "E_LATE_FIRST_SHOT", f"{sid}: first shot starts at {ts}s (> 0.4s)")
            if s.get("is_static") or vkind in STATIC_KINDS:
                fail("cold_open_hook", "E_STATIC_OPENING", f"{sid}: cold open must not be static text card")
            excerpt = str(s.get("narration_excerpt") or "")
            for bad in BAD_OPENINGS:
                if bad in excerpt:
                    fail("cold_open_hook", "E_SLOW_OPENING_PHRASE", f"{sid}: opening hits recap phrase '{bad}'")

        # Gate 3: Anti-static & rhythm
        if s.get("is_static") or vkind in STATIC_KINDS:
            static_dur += dur
            if dur > float(eg_rhythm.get("max_static_hold_sec", 6.0)):
                fail("anti_static_rhythm", "E_STATIC_HOLD_TOO_LONG", f"{sid}: static hold {dur:.2f}s > limit")

        # Gate 4: Avatar budget
        role = str(s.get("avatar_role") or "none")
        a_sec = float(s.get("avatar_sec", 0.0))
        if ap_rule.get("mode") == "none" and (role != "none" or vkind == "avatar_full_open" or a_sec > 0):
            fail("avatar_budget", "E_AVATAR_FORBIDDEN_IN_NONE_MODE", f"{sid}: avatar role '{role}' not allowed when mode=none")
        if role == "full_open":
            if a_sec > float(ap_rule.get("fullscreen_open_max_sec", 3.5)):
                fail("avatar_budget", "E_FULL_OPEN_TOO_LONG", f"{sid}: full_open {a_sec:.2f}s > max")
        if role == "silent_listen" and not ap_rule.get("silent_listen_enabled", False):
            fail("avatar_budget", "E_SILENT_LISTEN_DISABLED", f"{sid}: silent_listen is disabled by edit_grammar")
        avatar_dur += a_sec

        # Gate 5: Relevance & single bottom caption + v1.2 DNA layout/card/loop guards
        if not str(s.get("viewer_gain") or "").strip():
            fail("relevance_single_caption", "E_MISSING_VIEWER_GAIN", f"{sid}: viewer_gain must be non-empty")
        if s.get("is_decorative_waveform") and vkind != "audio_wave_stage":
            fail("relevance_single_caption", "E_DECORATIVE_WAVEFORM_FILLER", f"{sid}: unrelated decorative waveform disallowed")
        if int(s.get("bottom_caption_layers", 1)) > 1:
            fail("relevance_single_caption", "E_DOUBLE_BOTTOM_CAPTION", f"{sid}: bottom_caption_layers > 1 disallowed")

        if lg_rule:
            if lg_rule.get("forbid_code_and_dark_terminal") and vkind == "terminal_gate":
                fail("relevance_single_caption", "E_TERMINAL_FORBIDDEN_BY_DNA", f"{sid}: terminal_gate disallowed when forbid_code_and_dark_terminal=true")
            if s.get("zoom_scale") is not None and lg_rule.get("max_zoom_scale") is not None:
                if float(s["zoom_scale"]) > float(lg_rule["max_zoom_scale"]) + 1e-9:
                    fail("anti_static_rhythm", "E_ZOOM_SCALE_EXCEEDED", f"{sid}: zoom_scale={s['zoom_scale']} > DNA max {lg_rule['max_zoom_scale']}")
            if lg_rule.get("require_circular_flywheel_for_loop") and s.get("loop_visual_hint") == "static_linear":
                fail("relevance_single_caption", "E_LOOP_REQUIRES_FLYWHEEL", f"{sid}: loop beat must use circular_flywheel, not static_linear")
        if card_rule.get("max_chars_per_card") is not None and s.get("card_text"):
            ct_len = len(str(s["card_text"]).strip())
            if ct_len > int(card_rule["max_chars_per_card"]):
                fail("relevance_single_caption", "E_CARD_TEXT_TOO_DENSE", f"{sid}: card_text length {ct_len} > max_chars_per_card {card_rule['max_chars_per_card']}")

    if shotlist.get("title") and ch_doc:
        tc = validate_title_against_grammar(str(shotlist["title"]), ch_doc, platform=str(shotlist.get("platform") or "bilibili"))
        for iss in tc["issues"]:
            fail("relevance_single_caption", "E_TITLE_GRAMMAR_VIOLATION", iss)

    if total_dur > 0:
        still_ratio = static_dur / total_dur
        if still_ratio > float(eg_rhythm.get("max_still_ratio", 0.15)):
            fail("anti_static_rhythm", "E_STILL_RATIO_TOO_HIGH", f"still_ratio={still_ratio:.3f} > max")
        if ap_rule.get("mode") != "none":
            av_ratio = avatar_dur / total_dur
            max_ratio = float(ap_rule.get("max_ratio", 0.15))
            if av_ratio > max_ratio + 1e-6:
                fail("avatar_budget", "E_AVATAR_RATIO_TOO_HIGH", f"avatar_ratio={av_ratio:.3f} > max {max_ratio:.3f}")

    return {
        "ok": len(errors) == 0,
        "gates_checked": 5,
        "error_count": len(errors),
        "total_duration_sec": round(total_dur, 3),
        "still_ratio": round(static_dur / max(0.001, total_dur), 3),
        "avatar_ratio": round(avatar_dur / max(0.001, total_dur), 3),
        "errors": errors,
    }


# Human-readable Chinese label mappings for the offline storyboard web studio.
_VISUAL_KIND_LABELS: Dict[str, str] = {
    "motion_card": "动态排版卡",
    "screencast": "实操窗口演示",
    "pagecam_evidence": "真实网页取证",
    "before_after": "前后对比分屏",
    "terminal_gate": "检查清单面板",
    "audio_wave_stage": "纯音波形舞台",
    "outro_card": "片尾收束卡",
    "avatar_full_open": "全屏开场出镜",
    "static_text_card": "静态文字卡",
    "still_image": "静态插图",
}

_FX_RECIPE_LABELS: Dict[str, str] = {
    "paper_fold_reveal": "折叠翻页揭示",
    "split_paper_slide": "双卡分屏滑入",
    "editorial_step_card": "阶梯卡片推进",
    "warm_counter_card": "暖色指标弹跳",
    "amber_margin_callout": "批注重点浮现",
    "yellow_highlighter_stroke": "荧光高亮划线",
    "paper_checklist_fade": "清单逐项淡入",
    "intro_reveal": "开场急推揭示",
    "split_compare": "双屏对照滑动",
    "step_card": "步骤卡递进",
    "number_callout": "数字高亮强调",
    "callout_badge": "重点徽标提示",
    "focus_highlight": "聚光聚焦放大",
    "checklist_fade": "核对清单浮现",
    "card_flip_reveal": "3D 立体翻卡",
    "crash_zoom_real": "急推撞镜",
    "steep_tilt_glide": "3D 陡倾角滑行",
    "blinds_slice": "12 叶片百叶窗",
    "type_and_filter": "流式输入筛选",
    "cursor_flyover": "指针飞跃聚焦",
    "bezier_converge_merge": "闭环汇聚飞轮",
    "word_relay_filmstrip": "胶片字幕接力",
    "audio_wave_focus": "波形聚焦呼吸",
    "clean_hold": "稳态呼吸停留",
    "none": "稳态运镜",
}

_TRANSITION_LABELS: Dict[str, str] = {
    "soft_cross_dissolve": "柔和叠化",
    "clean_cut": "干净硬切",
    "slide_push": "平滑推入",
    "whip_pan": "极速甩镜",
    "fade": "柔和淡入",
    "none": "直接切换",
}

_HIGHLIGHT_LABELS: Dict[str, str] = {
    "yellow_marker_underline": "暖黄荧光划线",
    "warm_accent_pill": "暖赭焦点高亮",
    "neon_underline": "高对比亮线",
    "none": "无额外高亮",
}

_BGM_LABELS: Dict[str, str] = {
    "warm_lo_fi": "温暖轻律动",
    "acoustic_pulse": "木质轻节奏",
    "minimal_editorial": "极简编辑底乐",
    "dark_pulse": "低频脉冲底乐",
    "ambient_synth": "氛围合成器",
    "minimal_tech": "克制科技节拍",
    "none": "纯人声无配乐",
}

_AVATAR_ROLE_LABELS: Dict[str, str] = {
    "none": "零出镜",
    "round_corner": "左下圆窗安全位",
    "full_open": "全屏开场",
    "silent_listen": "闭口静听",
}

_AVATAR_POLICY_LABELS: Dict[str, str] = {
    "none": "全程零出镜",
    "circle_only": "克制圆窗模式",
    "hybrid_restrained": "短开场+圆窗",
}

_PHASE_LABELS: Dict[str, str] = {
    "hook": "冷开场钩子",
    "body": "正文推进",
    "insert": "原音对比插播",
    "outro": "片尾收束",
}

_MODE_LABELS: Dict[str, str] = {
    "review": "人工审稿模式",
    "auto": "全自动直通模式",
}

_THEME_NAME_LABELS: Dict[str, str] = {
    "Warm Paper Editorial": "暖白编辑风",
    "Geek Dark Minimal": "极客深炭风",
}

_SKILL_PALETTE_LIGHT: Dict[str, Tuple[str, str, str]] = {
    # (bar_color, pill_bg, pill_fg)
    "04 选题": ("#B45309", "#FEF3C7", "#92400E"),
    "05 写稿": ("#0F766E", "#CCFBF1", "#115E59"),
    "06 分镜": ("#C25E28", "#F9EAE0", "#9A4316"),
    "07 配音": ("#3B5998", "#E7EEFA", "#284173"),
    "08 数字人": ("#8B4A6B", "#F6E7EE", "#6D3551"),
    "09 剪辑动效": ("#4F6F52", "#E6F2E7", "#2F5033"),
    "10 质检": ("#475569", "#E8EDF3", "#334155"),
    "开场钩子": ("#C2410C", "#FFEDD5", "#9A3412"),
    "片尾收束": ("#78716C", "#EFECE8", "#44403C"),
}

_SKILL_PALETTE_DARK: Dict[str, Tuple[str, str, str]] = {
    "04 选题": ("#F59E0B", "rgba(245,158,11,0.16)", "#FCD34D"),
    "05 写稿": ("#2DD4BF", "rgba(45,212,191,0.16)", "#5EEAD4"),
    "06 分镜": ("#38BDF8", "rgba(56,189,248,0.18)", "#7DD3FC"),
    "07 配音": ("#818CF8", "rgba(129,140,248,0.18)", "#A5B4FC"),
    "08 数字人": ("#F472B6", "rgba(244,114,182,0.16)", "#F9A8D4"),
    "09 剪辑动效": ("#34D399", "rgba(52,211,153,0.16)", "#6EE7B7"),
    "10 质检": ("#94A3B8", "rgba(148,163,184,0.18)", "#CBD5E1"),
    "开场钩子": ("#FB923C", "rgba(251,146,60,0.18)", "#FDBA74"),
    "片尾收束": ("#A8A29E", "rgba(168,162,158,0.18)", "#D6D3D1"),
}

_EXPLICIT_SKILL_MAP: Dict[str, str] = {
    "topic": "04 选题",
    "topic_scout": "04 选题",
    "script": "05 写稿",
    "script_style": "05 写稿",
    "director": "06 分镜",
    "video_director": "06 分镜",
    "voice": "07 配音",
    "voice_tts": "07 配音",
    "avatar": "08 数字人",
    "digital_human": "08 数字人",
    "editing": "09 剪辑动效",
    "video_editing": "09 剪辑动效",
    "qa": "10 质检",
    "qa_reviewer": "10 质检",
}


def _fmt_mmss(sec: float) -> str:
    sec = max(0.0, float(sec))
    whole = int(round(sec))
    m, s = divmod(whole, 60)
    return f"{m:02d}:{s:02d}"


def _fmt_mmss_tenth(sec: float) -> str:
    sec = max(0.0, float(sec))
    m = int(sec // 60)
    rem = sec - m * 60
    return f"{m:02d}:{rem:04.1f}"


def _compact_subtitle(text: str, max_len: int = 16) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return "精简字幕安全带"
    parts = [p.strip() for p in re.split(r"[，。！？；：、,.!?;:]", clean) if p.strip()]
    candidate = parts[0] if parts else clean
    if len(candidate) > max_len:
        return candidate[: max_len - 1] + "…"
    return candidate


def _resolve_skill_label(shot: Dict[str, Any], idx: int, total: int) -> str:
    raw_skill = str(shot.get("skill_label") or shot.get("skill_tag") or shot.get("owner_skill") or "").strip()
    if raw_skill:
        if any(ch >= "\u4e00" and ch <= "\u9fff" for ch in raw_skill):
            return raw_skill
        mapped = _EXPLICIT_SKILL_MAP.get(raw_skill.lower())
        if mapped:
            return mapped

    phase = str(shot.get("phase") or "")
    vkind = str(shot.get("visual_kind") or "")
    text = str(shot.get("narration_excerpt") or "")
    role = str(shot.get("avatar_role") or "none")

    if idx == 0 or phase == "hook":
        return "开场钩子"
    if idx == total - 1 or phase == "outro" or vkind == "outro_card":
        return "片尾收束"
    if vkind == "audio_wave_stage" or phase == "insert":
        return "07 配音"
    if role != "none" and any(k in text for k in ("数字人", "出镜", "圆窗", "口型")):
        return "08 数字人"

    if any(k in text for k in ("公开层", "私密层", "规则归规则", "个人风格标准", "风格档案", "DNA")):
        if not any(k in text for k in ("同一副声音", "试听", "写稿", "剪辑", "动效打标", "复盘", "数字人")):
            return "10 质检"

    pipeline_mentions = sum(1 for k in ("选题", "写稿", "分镜", "配音", "数字人", "动效", "剪辑") if k in text)
    if pipeline_mentions >= 3:
        return "06 分镜"

    keyword_rules: List[Tuple[str, Tuple[str, ...]]] = [
        ("08 数字人", ("数字人", "出镜比例", "全屏开场", "圆窗", "口型")),
        ("07 配音", ("配音", "读音", "断句", "合成", "底噪", "气口", "语速", "音色", "音频", "同一副声音", "试听", "声纹")),
        ("09 剪辑动效", ("剪辑", "动效", "特效", "荧光线", "透明动画", "主轴", "双版", "配乐", "成片", "字幕", "快切", "缓推", "卡点")),
        ("06 分镜", ("导演", "分镜", "执行清单", "暖白分镜", "每一镜", "停多久", "画面审美")),
        ("05 写稿", ("写稿", "初稿", "去 AI 味", "改稿", "定稿", "原话", "口吻", "说话逻辑", "观点", "营销腔", "提纲")),
        ("04 选题", ("选题", "候选", "热点", "爆款案例", "爆款基因", "打分", "讲一些什么")),
        ("10 质检", ("质检", "门禁", "打回", "复盘", "归因", "外循环", "内循环", "偏好", "补丁", "备份", "回滚", "教练", "档案", "DNA", "公开层", "私密层", "迭代")),
    ]
    for label, kws in keyword_rules:
        if any(k in text for k in kws):
            return label

    if vkind == "terminal_gate":
        return "10 质检"
    if vkind == "before_after":
        return "09 剪辑动效"
    if vkind == "screencast":
        return "06 分镜"
    return "06 分镜"


def _infer_stage_key(vkind: str) -> str:
    return {
        "screencast": "window",
        "pagecam_evidence": "evidence",
        "before_after": "compare",
        "terminal_gate": "checklist",
        "audio_wave_stage": "wave",
        "outro_card": "outro",
        "avatar_full_open": "card",
    }.get(vkind, "card")


def _safe_json_for_script(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def render_storyboard_html(shotlist: Dict[str, Any], out_html: Path, report: Optional[Dict[str, Any]] = None) -> Path:
    """Render a zero-CDN, studio-grade offline HTML storyboard themed by brand_visual.json."""
    theme = shotlist.get("theme") or {}
    pal = theme.get("palette") or {}
    polarity = str(theme.get("polarity") or "light").lower()
    is_dark = polarity == "dark"

    bg = str(pal.get("bg") or ("#111318" if is_dark else "#FAF7F2"))
    surface = str(pal.get("surface") or ("#1A1F28" if is_dark else "#FFFFFF"))
    text_primary = str(pal.get("text_primary") or ("#F1F5F9" if is_dark else "#231F1D"))
    text_secondary = str(pal.get("text_secondary") or ("#94A3B8" if is_dark else "#6B6258"))
    accent = str(pal.get("accent") or ("#38BDF8" if is_dark else "#C25E28"))
    accent_soft = str(pal.get("accent_soft") or ("#162A3A" if is_dark else "#F6E8DF"))
    border = str(pal.get("border") or ("#2A3342" if is_dark else "#E5DDD0"))

    surface_sub = "#141821" if is_dark else "#F3EEE6"
    surface_hover = "#202735" if is_dark else "#FBF8F3"
    ok_fg = "#34D399" if is_dark else "#15803D"
    ok_bg = "rgba(16,185,129,0.14)" if is_dark else "#EAF6EE"
    ok_border = "rgba(52,211,153,0.34)" if is_dark else "#BBE0C6"
    warn_fg = "#FBBF24" if is_dark else "#B45309"
    warn_bg = "rgba(245,158,11,0.15)" if is_dark else "#FEF3C7"
    warn_border = "rgba(251,191,36,0.38)" if is_dark else "#F6D88C"
    err_fg = "#F87171" if is_dark else "#B91C1C"
    err_bg = "rgba(248,113,113,0.14)" if is_dark else "#FEE2E2"
    stage_bg = "#0C0F16" if is_dark else "#F7F3EC"
    stage_card_bg = "#171C26" if is_dark else "#FFFFFF"
    shadow_soft = "0 1px 2px rgba(0,0,0,0.28), 0 10px 28px -12px rgba(0,0,0,0.52)" if is_dark else "0 1px 2px rgba(35,31,29,0.04), 0 12px 30px -16px rgba(35,31,29,0.12)"
    shadow_card = "0 1px 2px rgba(0,0,0,0.22)" if is_dark else "0 1px 3px rgba(35,31,29,0.04), 0 6px 16px -10px rgba(35,31,29,0.08)"
    highlight_band = "rgba(251,191,36,0.28)" if is_dark else "rgba(250,204,21,0.45)"

    raw_theme_name = str(theme.get("theme_name") or ("Geek Dark Minimal" if is_dark else "Warm Paper Editorial"))
    theme_label = _THEME_NAME_LABELS.get(raw_theme_name, raw_theme_name)
    mode_label = _MODE_LABELS.get(str(shotlist.get("mode") or "review"), "人工审稿模式")
    ap = shotlist.get("avatar_policy") or {}
    ap_mode = str(ap.get("mode") or "none")
    ap_label = _AVATAR_POLICY_LABELS.get(ap_mode, "克制出镜")

    rep = report or validate_shotlist(shotlist)
    errors = rep.get("errors") or []
    error_gates = {str(e.get("gate") or "") for e in errors}
    shots = list(shotlist.get("shots") or [])
    total_dur = float(shotlist.get("total_duration_sec") or rep.get("total_duration_sec") or sum(float(s.get("duration_sec") or max(0.0, float(s.get("t_end", 0)) - float(s.get("t_start", 0)))) for s in shots))
    total_dur = max(0.1, total_dur)
    shot_count = len(shots)
    avg_dur = total_dur / max(1, shot_count)
    fx_on_count = sum(1 for s in shots if s.get("fx_enabled"))
    fx_pct = round(fx_on_count / max(1, shot_count) * 100)
    avatar_pct = round(float(rep.get("avatar_ratio") or 0.0) * 100, 1)
    max_avatar_pct = round(float(ap.get("max_ratio") or 0.0) * 100)

    if ap_mode == "none":
        avatar_gate_label = "零出镜锁定"
    else:
        cap_pct = max_avatar_pct if max_avatar_pct > 0 else 10
        avatar_gate_label = f"出镜≤{cap_pct}%" if avatar_pct <= cap_pct else f"出镜 {avatar_pct}%"

    gate_pills = [
        ("节奏稳定", ("anti_static_rhythm" not in error_gates and "cold_open_hook" not in error_gates)),
        ("画面强相关", "relevance_single_caption" not in error_gates and "schema_timeline" not in error_gates),
        ("底部单字幕", "relevance_single_caption" not in error_gates),
        (avatar_gate_label, "avatar_budget" not in error_gates),
        ("平台合规", bool(rep.get("ok"))),
    ]

    aspect_map = {"16:9": "横屏 16:9", "3:4": "竖屏 3:4", "9:16": "短视频 9:16", "4:3": "封面 4:3"}
    raw_aspects = shotlist.get("aspect_profiles") or ["16:9"]
    aspect_label = " · ".join(aspect_map.get(str(a), str(a)) for a in raw_aspects)

    motion_fx = shotlist.get("motion_fx_profile") or {}
    bgm_label = _BGM_LABELS.get(str(motion_fx.get("bgm_energy") or "warm_lo_fi"), "温暖轻律动")

    skill_palette = _SKILL_PALETTE_DARK if is_dark else _SKILL_PALETTE_LIGHT
    default_skill_colors = ("#38BDF8", "rgba(56,189,248,0.16)", "#7DD3FC") if is_dark else ("#C25E28", "#F9EAE0", "#9A4316")

    # Build sanitized Chinese view-model items (zero raw internal tokens leaked into DOM or inline JS).
    view_shots: List[Dict[str, Any]] = []
    skill_legend_seen: Dict[str, str] = {}
    max_shot_dur = max((max(0.1, float(s.get("t_end", 0)) - float(s.get("t_start", 0))) for s in shots), default=1.0)

    for idx, s in enumerate(shots):
        ts = float(s.get("t_start", 0.0))
        te = float(s.get("t_end", ts))
        dur = max(0.1, te - ts)
        vkind = str(s.get("visual_kind") or "motion_card")
        fx_enabled = bool(s.get("fx_enabled"))
        fx_raw = str(s.get("fx_recipe") or "none") if fx_enabled else "none"
        tr_raw = str(s.get("transition") or "soft_cross_dissolve")
        hl_raw = str(s.get("highlight_style") or "none") if fx_enabled else "none"
        role_raw = str(s.get("avatar_role") or "none")
        phase_raw = str(s.get("phase") or "body")
        excerpt = str(s.get("narration_excerpt") or "").strip()
        gain = str(s.get("viewer_gain") or "清晰呈现当前核心信息").strip()
        cap_layers = int(s.get("bottom_caption_layers", 1))
        cap_text = "纯音试听 · 零字幕" if cap_layers == 0 else _compact_subtitle(excerpt)
        skill_label = _resolve_skill_label(s, idx, shot_count)
        bar_c, pill_bg, pill_fg = skill_palette.get(skill_label, default_skill_colors)
        skill_legend_seen.setdefault(skill_label, bar_c)

        view_shots.append({
            "id": str(s.get("shot_id") or f"S{idx + 1:02d}"),
            "num": f"{idx + 1:02d}",
            "idx": idx,
            "tStart": round(ts, 2),
            "tEnd": round(te, 2),
            "dur": round(dur, 1),
            "durPct": round(dur / total_dur * 100.0, 3),
            "barPct": round(max(16.0, dur / max_shot_dur * 100.0), 1),
            "timeRange": f"{_fmt_mmss(ts)}–{_fmt_mmss(te)}",
            "timeRangeExact": f"{_fmt_mmss_tenth(ts)} – {_fmt_mmss_tenth(te)}",
            "skill": skill_label,
            "skillBar": bar_c,
            "skillBg": pill_bg,
            "skillFg": pill_fg,
            "phaseLabel": _PHASE_LABELS.get(phase_raw, "正文推进"),
            "visualLabel": _VISUAL_KIND_LABELS.get(vkind, "动态排版卡"),
            "stageType": _infer_stage_key(vkind),
            "fxEnabled": fx_enabled,
            "fxLabel": _FX_RECIPE_LABELS.get(fx_raw, "定制动态运镜"),
            "transitionLabel": _TRANSITION_LABELS.get(tr_raw, "柔和叠化"),
            "highlightLabel": _HIGHLIGHT_LABELS.get(hl_raw, "暖黄荧光划线"),
            "bgmLabel": _BGM_LABELS.get(str(s.get("bgm_energy") or motion_fx.get("bgm_energy") or "warm_lo_fi"), bgm_label),
            "avatarOn": role_raw != "none",
            "avatarRoleLabel": _AVATAR_ROLE_LABELS.get(role_raw, "零出镜"),
            "avatarFull": role_raw == "full_open",
            "captionLayers": cap_layers,
            "captionLabel": "纯音试听 · 零字幕" if cap_layers == 0 else "底部单行字幕",
            "captionSample": cap_text,
            "excerpt": excerpt,
            "gain": gain,
            "aspectLabel": aspect_label,
            "isStatic": bool(s.get("is_static")),
        })

    # Pre-render static fallback HTML for instant paint before JS hydrates.
    timeline_segs_html = []
    queue_items_html = []
    for i, item in enumerate(view_shots):
        active_cls = " is-active" if i == 0 else ""
        tip = f'镜头 {item["num"]} · {item["timeRange"]} · {item["skill"]} · {item["fxLabel"]}'
        timeline_segs_html.append(
            f'<button type="button" class="tl-seg{active_cls}" data-idx="{i}" '
            f'style="width:{item["durPct"]:.3f}%;--seg-c:{item["skillBar"]};" '
            f'aria-label="{html.escape(tip)}">'
            f'<span class="tl-num">{item["num"] if item["durPct"] >= 2.2 else ""}</span>'
            f'</button>'
        )
        badges = [f'<span class="q-skill" style="background:{item["skillBg"]};color:{item["skillFg"]};">{html.escape(item["skill"])}</span>']
        if item["fxEnabled"]:
            badges.append('<span class="q-mini q-mini-fx">动效</span>')
        if item["avatarOn"]:
            badges.append('<span class="q-mini q-mini-av">圆窗</span>')
        queue_items_html.append(
            f'<button type="button" class="q-item{active_cls}" data-idx="{i}">'
            f'<span class="q-num">{item["num"]}</span>'
            f'<span class="q-main">'
            f'<span class="q-top">'
            f'<span class="q-time">{item["timeRange"]}</span>'
            f'<span class="q-dur">{item["dur"]:.1f}s</span>'
            f'{"".join(badges)}'
            f'</span>'
            f'<span class="q-text">{html.escape(item["excerpt"])}</span>'
            f'<span class="q-bar-track"><span class="q-bar-fill" style="width:{item["barPct"]}%;background:{item["skillBar"]};"></span></span>'
            f'</span>'
            f'<span class="q-status" data-status-dot="{i}" title="待审"></span>'
            f'</button>'
        )

    gate_pills_html = "".join(
        f'<span class="gate-pill {"is-pass" if ok else "is-fail"}">'
        f'<span class="gate-dot" aria-hidden="true">{"✓" if ok else "!"}</span>{html.escape(label)}</span>'
        for label, ok in gate_pills
    )

    legend_html = "".join(
        f'<span class="tl-leg"><i style="background:{color};"></i>{html.escape(label)}</span>'
        for label, color in skill_legend_seen.items()
    )

    tick_labels = [
        _fmt_mmss(0),
        _fmt_mmss(total_dur * 0.25),
        _fmt_mmss(total_dur * 0.5),
        _fmt_mmss(total_dur * 0.75),
        _fmt_mmss(total_dur),
    ]

    page_title = f"可视化分镜工作台 · {theme_label}"
    data_json = _safe_json_for_script(view_shots)
    total_dur_fmt = _fmt_mmss(total_dur)

    doc = f"""<!doctype html>
<html lang="zh-CN" data-polarity="{html.escape(polarity)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(page_title)}</title>
<style>
  :root {{
    --bg: {bg};
    --surface: {surface};
    --surface-sub: {surface_sub};
    --surface-hover: {surface_hover};
    --text: {text_primary};
    --muted: {text_secondary};
    --accent: {accent};
    --accent-soft: {accent_soft};
    --border: {border};
    --ok: {ok_fg};
    --ok-bg: {ok_bg};
    --ok-border: {ok_border};
    --warn: {warn_fg};
    --warn-bg: {warn_bg};
    --warn-border: {warn_border};
    --err: {err_fg};
    --err-bg: {err_bg};
    --stage-bg: {stage_bg};
    --stage-card: {stage_card_bg};
    --shadow-soft: {shadow_soft};
    --shadow-card: {shadow_card};
    --hl: {highlight_band};
    --font-sans: "PingFang SC", "Hiragino Sans GB", "Noto Sans SC", system-ui, -apple-system, sans-serif;
    --font-mono: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace;
  }}
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; background: var(--bg); color: var(--text); font-family: var(--font-sans); -webkit-font-smoothing: antialiased; }}
  body {{ min-height: 100vh; display: flex; flex-direction: column; overflow-x: hidden; }}
  button {{ font-family: inherit; color: inherit; cursor: pointer; }}
  .tabular {{ font-variant-numeric: tabular-nums; }}

  /* Top studio bar (compact 68px) */
  .studio-header {{
    height: 68px;
    padding: 0 24px;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    position: sticky;
    top: 0;
    z-index: 40;
  }}
  .brand-group {{ display: flex; align-items: center; gap: 12px; min-width: 0; }}
  .brand-mark {{
    width: 36px; height: 36px; border-radius: 10px; flex-shrink: 0;
    background: var(--accent); color: #FFF;
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 4px 12px -4px var(--accent);
  }}
  .brand-titles {{ display: flex; flex-direction: column; min-width: 0; }}
  .brand-row {{ display: flex; align-items: center; gap: 8px; flex-wrap: nowrap; }}
  .brand-title {{ margin: 0; font-size: 16px; font-weight: 700; letter-spacing: -0.01em; white-space: nowrap; }}
  .style-badge {{
    font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px;
    background: var(--accent-soft); color: var(--accent); white-space: nowrap;
  }}
  .brand-meta {{
    font-size: 12px; color: var(--muted); display: flex; align-items: center; gap: 8px;
    margin-top: 2px; white-space: nowrap;
  }}
  .brand-meta .sep {{ opacity: 0.45; }}

  .gates-group {{ display: flex; align-items: center; gap: 7px; flex-wrap: nowrap; }}
  .gate-pill {{
    display: inline-flex; align-items: center; gap: 5px;
    padding: 5px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
    white-space: nowrap; border: 1px solid var(--ok-border);
    background: var(--ok-bg); color: var(--ok);
  }}
  .gate-pill.is-fail {{ background: var(--err-bg); color: var(--err); border-color: var(--err); }}
  .gate-dot {{
    width: 14px; height: 14px; border-radius: 999px; font-size: 10px; font-weight: 800;
    display: inline-flex; align-items: center; justify-content: center;
    background: var(--ok); color: #FFF; line-height: 1;
  }}
  .gate-pill.is-fail .gate-dot {{ background: var(--err); }}
  .review-counter {{
    margin-left: 6px; padding: 5px 11px; border-radius: 999px;
    background: var(--surface-sub); border: 1px solid var(--border);
    font-size: 12px; font-weight: 600; color: var(--muted); white-space: nowrap;
  }}
  .review-counter strong {{ color: var(--text); }}

  /* Shell */
  .studio-shell {{
    flex: 1;
    width: 100%;
    max-width: 1880px;
    margin: 0 auto;
    padding: 14px 22px 22px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }}

  /* Global Timeline Scrub Strip */
  .timeline-panel {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 11px 16px 10px;
    box-shadow: var(--shadow-card);
    position: relative;
  }}
  .tl-head {{
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    margin-bottom: 8px; flex-wrap: wrap;
  }}
  .tl-title-group {{ display: flex; align-items: center; gap: 10px; }}
  .tl-title {{ font-size: 12.5px; font-weight: 700; color: var(--text); letter-spacing: 0.01em; }}
  .tl-playhead {{
    font-family: var(--font-mono); font-size: 11.5px; font-weight: 600;
    color: var(--accent); background: var(--accent-soft); padding: 2px 8px; border-radius: 6px;
  }}
  .tl-legend {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
  .tl-leg {{ font-size: 11px; color: var(--muted); display: inline-flex; align-items: center; gap: 4px; }}
  .tl-leg i {{ width: 8px; height: 8px; border-radius: 3px; display: inline-block; }}

  .tl-track {{
    display: flex; align-items: stretch; gap: 2px; height: 34px; width: 100%;
    position: relative; padding: 2px; border-radius: 9px;
    background: var(--surface-sub); border: 1px solid var(--border);
  }}
  .tl-seg {{
    position: relative; border: 0; border-radius: 5px; padding: 0;
    background: var(--seg-c); opacity: 0.78;
    min-width: 11px; transition: transform 0.14s ease, opacity 0.14s ease, box-shadow 0.14s ease;
    display: flex; align-items: center; justify-content: center; overflow: hidden;
  }}
  .tl-seg:hover {{ opacity: 0.96; transform: translateY(-1px); z-index: 2; }}
  .tl-seg.is-active {{
    opacity: 1; z-index: 3; transform: translateY(-2px);
    box-shadow: 0 0 0 2px var(--surface), 0 0 0 4px var(--accent), 0 6px 12px -4px rgba(0,0,0,0.22);
  }}
  .tl-seg.is-approved::after {{
    content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--ok);
  }}
  .tl-seg.is-rework::after {{
    content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--warn);
  }}
  .tl-num {{ font-family: var(--font-mono); font-size: 10px; font-weight: 700; color: rgba(255,255,255,0.92); }}
  .tl-ruler {{
    display: flex; justify-content: space-between; margin-top: 5px;
    font-family: var(--font-mono); font-size: 10.5px; color: var(--muted);
  }}
  .tl-tooltip {{
    position: fixed; pointer-events: none; z-index: 80;
    max-width: 300px; padding: 8px 11px; border-radius: 10px;
    background: var(--surface); border: 1px solid var(--border);
    box-shadow: var(--shadow-soft); font-size: 12px; color: var(--text);
    opacity: 0; transform: translateY(4px); transition: opacity 0.12s ease, transform 0.12s ease;
  }}
  .tl-tooltip.is-show {{ opacity: 1; transform: translateY(0); }}
  .tl-tooltip-head {{ font-weight: 700; color: var(--accent); margin-bottom: 3px; font-size: 11.5px; }}
  .tl-tooltip-text {{ color: var(--muted); line-height: 1.4; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}

  /* Main Split Workspace (42% Left Queue / 58% Right Storyboard Canvas) */
  .workspace {{
    display: grid;
    grid-template-columns: minmax(420px, 42fr) minmax(560px, 58fr);
    gap: 16px;
    align-items: start;
  }}
  .panel {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    box-shadow: var(--shadow-card);
    overflow: hidden;
    display: flex;
    flex-direction: column;
  }}
  .panel-head {{
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    background: var(--surface);
  }}
  .panel-title-wrap {{ display: flex; align-items: center; gap: 8px; min-width: 0; }}
  .panel-bar {{ width: 4px; height: 15px; border-radius: 2px; background: var(--accent); flex-shrink: 0; }}
  .panel-title {{ margin: 0; font-size: 14px; font-weight: 700; white-space: nowrap; }}
  .panel-sub {{ font-size: 11.5px; color: var(--muted); white-space: nowrap; }}

  /* Filter pills */
  .filter-row {{ display: flex; align-items: center; gap: 5px; flex-wrap: nowrap; }}
  .filter-btn {{
    border: 1px solid var(--border); background: var(--surface-sub); color: var(--muted);
    border-radius: 999px; padding: 3px 9px; font-size: 11.5px; font-weight: 600;
    transition: all 0.14s ease; white-space: nowrap;
  }}
  .filter-btn:hover {{ color: var(--text); border-color: var(--accent); }}
  .filter-btn.is-active {{ background: var(--accent); color: #FFF; border-color: var(--accent); }}

  /* Left Queue List */
  .queue-scroll {{
    max-height: 750px;
    overflow-y: auto;
    padding: 10px;
    display: flex;
    flex-direction: column;
    gap: 7px;
  }}
  .queue-scroll::-webkit-scrollbar {{ width: 6px; }}
  .queue-scroll::-webkit-scrollbar-thumb {{ background: var(--border); border-radius: 99px; }}
  .q-item {{
    width: 100%; text-align: left;
    display: grid; grid-template-columns: 34px 1fr 12px; gap: 10px; align-items: start;
    padding: 10px 12px;
    border-radius: 12px;
    border: 1px solid var(--border);
    border-left: 3.5px solid transparent;
    background: var(--surface);
    transition: background 0.14s ease, border-color 0.14s ease, transform 0.14s ease;
  }}
  .q-item:hover {{ background: var(--surface-hover); border-color: var(--accent); border-left-color: var(--accent); }}
  .q-item.is-active {{
    background: var(--accent-soft);
    border-color: var(--accent);
    border-left: 3.5px solid var(--accent);
    box-shadow: 0 4px 14px -8px var(--accent);
  }}
  .q-item.is-hidden {{ display: none; }}
  .q-num {{
    font-family: var(--font-mono); font-size: 13px; font-weight: 800;
    color: var(--muted); background: var(--surface-sub); border-radius: 8px;
    height: 30px; display: flex; align-items: center; justify-content: center;
  }}
  .q-item.is-active .q-num {{ background: var(--accent); color: #FFF; }}
  .q-main {{ display: flex; flex-direction: column; gap: 5px; min-width: 0; }}
  .q-top {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .q-time {{ font-family: var(--font-mono); font-size: 11.5px; font-weight: 600; color: var(--text); }}
  .q-dur {{ font-family: var(--font-mono); font-size: 10.5px; color: var(--muted); }}
  .q-skill {{
    font-size: 11px; font-weight: 700; padding: 1.5px 7px; border-radius: 999px;
    line-height: 1.4; white-space: nowrap;
  }}
  .q-mini {{
    font-size: 10px; font-weight: 700; padding: 1px 6px; border-radius: 5px;
    border: 1px solid var(--border); background: var(--surface-sub); color: var(--muted);
  }}
  .q-mini-fx {{ color: var(--accent); border-color: transparent; background: var(--accent-soft); }}
  .q-mini-av {{ color: var(--ok); border-color: var(--ok-border); background: var(--ok-bg); }}
  .q-text {{
    font-size: 12.5px; line-height: 1.45; color: var(--text);
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }}
  .q-bar-track {{
    display: block; height: 3px; width: 100%; background: var(--surface-sub); border-radius: 99px; overflow: hidden;
  }}
  .q-bar-fill {{ display: block; height: 100%; border-radius: 99px; opacity: 0.72; }}
  .q-status {{
    width: 9px; height: 9px; border-radius: 999px; margin-top: 6px;
    background: var(--border); justify-self: center;
  }}
  .q-status.is-approved {{ background: var(--ok); box-shadow: 0 0 0 3px var(--ok-bg); }}
  .q-status.is-rework {{ background: var(--warn); box-shadow: 0 0 0 3px var(--warn-bg); }}

  /* Right Storyboard Canvas */
  .canvas-body {{ padding: 14px 16px 16px; display: flex; flex-direction: column; gap: 13px; }}
  .nav-btns {{ display: flex; align-items: center; gap: 6px; }}
  .nav-btn {{
    border: 1px solid var(--border); background: var(--surface-sub); color: var(--text);
    border-radius: 8px; padding: 4px 10px; font-size: 12px; font-weight: 600;
  }}
  .nav-btn:hover {{ border-color: var(--accent); color: var(--accent); }}
  .kbd-hint {{ font-size: 11px; color: var(--muted); margin-right: 4px; }}

  /* 16:9 High-Precision Preview Stage */
  .stage-shell {{
    position: relative;
    width: min(100%, 780px);
    aspect-ratio: 16 / 9;
    margin: 0 auto;
    background: var(--stage-bg);
    border: 1px solid var(--border);
    border-radius: 14px;
    overflow: hidden;
    box-shadow: var(--shadow-soft);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .stage-grid-dots {{
    position: absolute; inset: 0; pointer-events: none; opacity: 0.42;
    background-image: radial-gradient(var(--border) 1px, transparent 1px);
    background-size: 20px 20px;
  }}
  .stage-topbar {{
    position: relative; z-index: 4;
    padding: 12px 14px;
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
  }}
  .stage-chip {{
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 700;
    background: var(--surface); border: 1px solid var(--border);
    box-shadow: 0 2px 8px rgba(0,0,0,0.06);
  }}
  .stage-chip-accent {{ background: var(--accent); color: #FFF; border-color: transparent; }}
  .stage-chip-group {{ display: flex; align-items: center; gap: 6px; flex-wrap: nowrap; }}

  .stage-center {{
    position: relative; z-index: 3;
    flex: 1; padding: 0 28px;
    display: flex; align-items: center; justify-content: center;
  }}

  /* Distinct stage composition blueprints */
  .mock-frame {{
    width: 100%; max-width: 820px; height: 92%;
    background: var(--stage-card);
    border: 1px solid var(--border);
    border-radius: 13px;
    box-shadow: var(--shadow-soft);
    padding: 20px 24px;
    display: flex; flex-direction: column; justify-content: center; gap: 12px;
    position: relative; overflow: hidden;
  }}
  .mock-hero-grid {{
    display: grid; grid-template-columns: 1.38fr 0.82fr; gap: 20px; align-items: center; height: 100%;
  }}
  .mock-hero-left {{ display: flex; flex-direction: column; justify-content: center; gap: 12px; min-width: 0; }}
  .mock-hero-art {{
    height: 88%; border-radius: 12px; background: var(--surface-sub); border: 1px solid var(--border);
    padding: 14px; display: flex; flex-direction: column; justify-content: space-between; gap: 8px;
    position: relative; overflow: hidden;
  }}
  .mock-art-stack {{
    flex: 1; display: flex; flex-direction: column; justify-content: center; gap: 8px;
  }}
  .mock-art-card {{
    background: var(--stage-card); border: 1px solid var(--border); border-radius: 9px;
    padding: 9px 11px; box-shadow: var(--shadow-card); display: flex; align-items: center; gap: 8px;
    font-size: 11.5px; font-weight: 700; color: var(--text);
  }}
  .mock-art-card.is-accent {{ border-color: var(--accent); background: var(--accent-soft); color: var(--accent); }}
  .mock-art-dot {{ width: 8px; height: 8px; border-radius: 99px; background: var(--accent); flex-shrink: 0; }}
  .mock-art-meter {{
    display: flex; align-items: flex-end; gap: 4px; height: 28px; padding-top: 4px;
    border-top: 1px solid var(--border);
  }}
  .mock-art-meter i {{ flex: 1; border-radius: 3px 3px 1px 1px; background: var(--accent); opacity: 0.72; display: block; }}
  .mock-frame::before {{
    content: ""; position: absolute; top: 0; left: 0; right: 0; height: 4px;
    background: linear-gradient(90deg, var(--accent), transparent 72%);
  }}
  .mock-kicker {{
    font-size: 11px; font-weight: 700; color: var(--accent);
    letter-spacing: 0.04em; display: flex; align-items: center; gap: 6px;
  }}
  .mock-headline {{
    font-size: 20px; font-weight: 800; line-height: 1.42; color: var(--text);
    display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
  }}
  .mock-hl {{
    background: linear-gradient(transparent 58%, var(--hl) 58%, var(--hl) 96%, transparent 96%);
    padding: 0 3px; border-radius: 2px;
  }}
  .mock-sub-row {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .mock-pill {{
    font-size: 11.5px; font-weight: 600; padding: 4px 10px; border-radius: 8px;
    background: var(--surface-sub); border: 1px solid var(--border); color: var(--muted);
  }}
  .mock-window-bar {{
    display: flex; align-items: center; justify-content: space-between;
    padding-bottom: 10px; margin-bottom: 4px; border-bottom: 1px solid var(--border);
  }}
  .mock-dots {{ display: flex; gap: 5px; }}
  .mock-dots i {{ width: 8px; height: 8px; border-radius: 999px; background: var(--border); display: block; }}
  .mock-dots i:first-child {{ background: #E87A5F; }}
  .mock-dots i:nth-child(2) {{ background: #E5B95C; }}
  .mock-dots i:nth-child(3) {{ background: #65B27C; }}
  .mock-win-grid {{ display: grid; grid-template-columns: 28% 72%; gap: 12px; flex: 1; align-items: stretch; }}
  .mock-sidebar {{
    background: var(--surface-sub); border-radius: 9px; padding: 10px;
    display: flex; flex-direction: column; gap: 7px;
  }}
  .mock-sline {{ height: 9px; border-radius: 5px; background: var(--border); opacity: 0.78; }}
  .mock-sline.is-on {{ background: var(--accent); opacity: 0.9; width: 78%; }}
  .mock-canvas-box {{
    background: var(--surface-sub); border: 1px solid var(--border); border-radius: 9px;
    padding: 14px; display: flex; flex-direction: column; justify-content: center; gap: 9px;
    position: relative;
  }}
  .mock-focus-ring {{
    border: 2px solid var(--accent); border-radius: 8px; padding: 10px 12px;
    background: var(--stage-card); box-shadow: 0 6px 18px -10px var(--accent);
  }}
  .mock-compare {{
    width: 100%; max-width: 780px; height: 90%;
    display: grid; grid-template-columns: 1fr 44px 1fr; gap: 8px; align-items: stretch;
  }}
  .mock-cmp-card {{
    background: var(--stage-card); border: 1px solid var(--border); border-radius: 13px;
    padding: 16px 18px; display: flex; flex-direction: column; justify-content: center; gap: 9px;
    box-shadow: var(--shadow-card);
  }}
  .mock-cmp-card.is-before {{ opacity: 0.78; }}
  .mock-cmp-card.is-after {{ border-color: var(--accent); box-shadow: 0 10px 26px -12px var(--accent); }}
  .mock-cmp-arrow {{
    align-self: center; justify-self: center;
    width: 34px; height: 34px; border-radius: 999px;
    background: var(--accent); color: #FFF; font-weight: 800; font-size: 16px;
    display: flex; align-items: center; justify-content: center;
  }}
  .mock-check-row {{
    display: flex; align-items: center; justify-content: space-between;
    padding: 8px 12px; border-radius: 9px; background: var(--surface-sub);
    border: 1px solid var(--border); font-size: 12.5px; font-weight: 600;
  }}
  .mock-check-ok {{ color: var(--ok); font-weight: 700; }}
  .mock-waves {{
    display: flex; align-items: center; justify-content: center; gap: 6px; height: 74px;
  }}
  .mock-waves i {{
    width: 7px; border-radius: 99px; background: var(--accent); display: block;
    opacity: 0.85;
  }}
  .mock-outro-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }}
  .mock-outro-item {{
    padding: 10px; border-radius: 10px; background: var(--surface-sub);
    border: 1px solid var(--border); font-size: 12px; font-weight: 700; text-align: center;
  }}

  /* Avatar 10% circle PIP safe-zone badge */
  .avatar-safe[hidden] {{ display: none !important; }}
  .avatar-safe {{
    position: absolute; left: 22px; bottom: 52px; z-index: 6;
    width: 78px; height: 78px; border-radius: 999px;
    border: 2px dashed var(--accent);
    background: var(--surface);
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    box-shadow: 0 8px 20px -8px rgba(0,0,0,0.22);
    text-align: center; padding: 4px;
  }}
  .avatar-safe strong {{ font-size: 11px; color: var(--accent); line-height: 1.15; }}
  .avatar-safe span {{ font-size: 9.5px; color: var(--muted); line-height: 1.2; margin-top: 2px; }}

  /* Single bottom caption safe strip */
  .stage-caption-band {{
    position: relative; z-index: 4;
    padding: 8px 18px 12px;
    display: flex; align-items: center; justify-content: center;
  }}
  .caption-pill {{
    display: inline-flex; align-items: center; gap: 8px;
    padding: 5px 16px; border-radius: 999px;
    background: rgba(24, 21, 18, 0.84); color: #FFFDF9;
    font-size: 13.5px; font-weight: 600; letter-spacing: 0.01em;
    box-shadow: 0 4px 12px rgba(0,0,0,0.16);
    max-width: 82%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }}
  .caption-pill.is-silent {{
    background: var(--surface); color: var(--muted); border: 1px dashed var(--border); box-shadow: none;
  }}
  .caption-tag {{
    font-size: 10px; font-weight: 700; padding: 1px 6px; border-radius: 99px;
    background: rgba(255,255,255,0.16); color: #FDE68A;
  }}

  /* Inspector Card + Review Controls */
  .inspector-card {{
    background: var(--surface-sub);
    border: 1px solid var(--border);
    border-radius: 13px;
    padding: 13px 15px;
    display: flex; flex-direction: column; gap: 11px;
  }}
  .inspector-narration {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 3.5px solid var(--accent);
    border-radius: 10px;
    padding: 10px 13px;
    font-size: 13.5px; line-height: 1.55; color: var(--text);
  }}
  .meta-grid {{
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px;
  }}
  .meta-box {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 8px 11px; display: flex; flex-direction: column; gap: 2px;
  }}
  .meta-label {{ font-size: 11px; font-weight: 600; color: var(--muted); }}
  .meta-val {{ font-size: 12.5px; font-weight: 700; color: var(--text); }}
  .meta-val-ok {{ color: var(--ok); }}

  .review-bar {{
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    padding-top: 2px;
  }}
  .review-btns {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .btn-review {{
    border: 1px solid var(--border); background: var(--surface); color: var(--text);
    padding: 7px 14px; border-radius: 9px; font-size: 12.5px; font-weight: 700;
    transition: all 0.14s ease;
  }}
  .btn-approve:hover, .btn-approve.is-on {{ background: var(--ok); border-color: var(--ok); color: #FFF; }}
  .btn-rework:hover, .btn-rework.is-on {{ background: var(--warn); border-color: var(--warn); color: #FFF; }}
  .btn-reset {{ font-weight: 600; color: var(--muted); padding: 7px 11px; }}
  .btn-reset:hover {{ color: var(--text); }}
  .review-note-wrap {{ flex: 1; min-width: 190px; }}
  .review-note {{
    width: 100%; border: 1px solid var(--border); background: var(--surface); color: var(--text);
    border-radius: 9px; padding: 7px 11px; font-size: 12px; font-family: inherit;
  }}
  .review-note:focus {{ outline: none; border-color: var(--accent); }}

  /* Adjacent 2-column storyboard card grid preview */
  .grid-section-head {{
    display: flex; align-items: center; justify-content: space-between;
    font-size: 12px; font-weight: 700; color: var(--muted); padding: 0 2px;
  }}
  .thumb-grid {{
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px;
  }}
  .thumb-card {{
    text-align: left;
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 10px 12px; display: flex; flex-direction: column; gap: 6px;
    transition: border-color 0.14s ease, box-shadow 0.14s ease, transform 0.14s ease;
  }}
  .thumb-card:hover {{ border-color: var(--accent); transform: translateY(-1px); }}
  .thumb-card.is-active {{
    border-color: var(--accent); background: var(--accent-soft);
    box-shadow: 0 0 0 1px var(--accent);
  }}
  .thumb-top {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .thumb-id-row {{ display: flex; align-items: center; gap: 6px; }}
  .thumb-num {{ font-family: var(--font-mono); font-size: 12px; font-weight: 800; color: var(--accent); }}
  .thumb-time {{ font-family: var(--font-mono); font-size: 10.5px; color: var(--muted); }}
  .thumb-excerpt {{
    font-size: 12px; line-height: 1.42; color: var(--text);
    display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
  }}
  .thumb-foot {{ display: flex; align-items: center; justify-content: space-between; font-size: 11px; color: var(--muted); }}

  /* Responsive */
  @media (max-width: 1180px) {{
    .workspace {{ grid-template-columns: 1fr; }}
    .studio-header {{ height: auto; padding: 12px 16px; flex-wrap: wrap; }}
    .gates-group {{ flex-wrap: wrap; }}
    .queue-scroll {{ max-height: 420px; }}
  }}
</style>
</head>
<body>
  <header class="studio-header">
    <div class="brand-group">
      <div class="brand-mark" aria-hidden="true">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">
          <rect x="3" y="4" width="18" height="16" rx="2.5"></rect>
          <line x1="9" y1="4" x2="9" y2="20"></line>
          <line x1="9" y1="12" x2="21" y2="12"></line>
        </svg>
      </div>
      <div class="brand-titles">
        <div class="brand-row">
          <h1 class="brand-title">可视化分镜工作台</h1>
          <span class="style-badge">{html.escape(theme_label)}</span>
          <span class="style-badge">{html.escape(mode_label)}</span>
        </div>
        <div class="brand-meta tabular">
          <span>总时长 {total_dur_fmt}</span>
          <span class="sep">·</span>
          <span>共 {shot_count} 镜</span>
          <span class="sep">·</span>
          <span>均长 {avg_dur:.1f}s</span>
          <span class="sep">·</span>
          <span>动效占比 {fx_pct}%</span>
          <span class="sep">·</span>
          <span>{html.escape(ap_label)}</span>
        </div>
      </div>
    </div>
    <div class="gates-group">
      {gate_pills_html}
      <span class="review-counter tabular">已过审 <strong id="approved-count">0</strong>/{shot_count}</span>
    </div>
  </header>

  <main class="studio-shell">
    <section class="timeline-panel" aria-label="全局时间轴">
      <div class="tl-head">
        <div class="tl-title-group">
          <span class="tl-title">全局时间轴 · 按时长比例排布</span>
          <span class="tl-playhead tabular" id="tl-playhead">00:00.0 / {total_dur_fmt}</span>
        </div>
        <div class="tl-legend">{legend_html}</div>
      </div>
      <div class="tl-track" id="tl-track">
        {"".join(timeline_segs_html)}
      </div>
      <div class="tl-ruler tabular">
        <span>{tick_labels[0]}</span>
        <span>{tick_labels[1]}</span>
        <span>{tick_labels[2]}</span>
        <span>{tick_labels[3]}</span>
        <span>{tick_labels[4]}</span>
      </div>
    </section>

    <section class="workspace">
      <aside class="panel" aria-label="下游执行清单">
        <div class="panel-head">
          <div class="panel-title-wrap">
            <span class="panel-bar"></span>
            <h2 class="panel-title">下游执行清单</h2>
            <span class="panel-sub tabular" id="queue-count">{shot_count} 镜</span>
          </div>
          <div class="filter-row" id="filter-row">
            <button type="button" class="filter-btn is-active" data-filter="all">全部</button>
            <button type="button" class="filter-btn" data-filter="fx">含动效</button>
            <button type="button" class="filter-btn" data-filter="avatar">含圆窗</button>
            <button type="button" class="filter-btn" data-filter="rework">返修</button>
          </div>
        </div>
        <div class="queue-scroll" id="queue-list">
          {"".join(queue_items_html)}
        </div>
      </aside>

      <section class="panel" aria-label="可视化暖白分镜板">
        <div class="panel-head">
          <div class="panel-title-wrap">
            <span class="panel-bar"></span>
            <h2 class="panel-title">{"可视化分镜预览台" if is_dark else "可视化暖白分镜板"}</h2>
            <span class="panel-sub" id="stage-subtitle">镜头 01 · 构图与安全区预览</span>
          </div>
          <div class="nav-btns">
            <span class="kbd-hint">↑↓ 切镜</span>
            <button type="button" class="nav-btn" id="btn-prev">← 上一镜</button>
            <button type="button" class="nav-btn" id="btn-next">下一镜 →</button>
          </div>
        </div>

        <div class="canvas-body">
          <div class="stage-shell" id="stage-shell">
            <div class="stage-grid-dots" aria-hidden="true"></div>
            <div class="stage-topbar">
              <div class="stage-chip-group">
                <span class="stage-chip stage-chip-accent tabular" id="st-id">镜头 01</span>
                <span class="stage-chip tabular" id="st-time">00:00–00:08</span>
                <span class="stage-chip" id="st-skill">开场钩子</span>
              </div>
              <div class="stage-chip-group">
                <span class="stage-chip" id="st-fx">折叠翻页揭示</span>
                <span class="stage-chip" id="st-trans">柔和叠化</span>
              </div>
            </div>

            <div class="stage-center" id="stage-center"></div>

            <div class="avatar-safe" id="st-avatar-safe" hidden>
              <strong>10% 圆窗</strong>
              <span>左下安全位</span>
            </div>

            <div class="stage-caption-band">
              <div class="caption-pill" id="st-caption-pill">
                <span class="caption-tag" id="st-caption-tag">单行字幕</span>
                <span id="st-caption-text">字幕安全带预览</span>
              </div>
            </div>
          </div>

          <div class="inspector-card">
            <div class="inspector-narration" id="ins-narration"></div>
            <div class="meta-grid">
              <div class="meta-box">
                <span class="meta-label">观众获得</span>
                <span class="meta-val" id="ins-gain"></span>
              </div>
              <div class="meta-box">
                <span class="meta-label">动效与节奏</span>
                <span class="meta-val" id="ins-fx"></span>
              </div>
              <div class="meta-box">
                <span class="meta-label">画面比例与安全区</span>
                <span class="meta-val meta-val-ok" id="ins-aspect"></span>
              </div>
              <div class="meta-box">
                <span class="meta-label">字幕与出镜策略</span>
                <span class="meta-val" id="ins-caption-avatar"></span>
              </div>
            </div>
            <div class="review-bar">
              <div class="review-btns">
                <button type="button" class="btn-review btn-approve" id="btn-approve">✓ 通过本镜</button>
                <button type="button" class="btn-review btn-rework" id="btn-rework">↺ 标为返修</button>
                <button type="button" class="btn-review btn-reset" id="btn-reset">重置</button>
              </div>
              <div class="review-note-wrap">
                <input type="text" class="review-note" id="review-note" placeholder="添加本镜审稿备注（例如：这里多留半秒停顿）">
              </div>
            </div>
          </div>

          <div class="grid-section-head">
            <span>相邻分镜双列预览</span>
            <span class="tabular" id="thumb-range">镜头 01 – 04</span>
          </div>
          <div class="thumb-grid" id="thumb-grid"></div>
        </div>
      </section>
    </section>
  </main>

  <div class="tl-tooltip" id="tl-tooltip" role="tooltip">
    <div class="tl-tooltip-head" id="tl-tip-head"></div>
    <div class="tl-tooltip-text" id="tl-tip-text"></div>
  </div>

<script>
(function() {{
  const SHOTS = {data_json};
  const TOTAL_FMT = {json.dumps(total_dur_fmt, ensure_ascii=False)};
  const state = {{
    active: 0,
    filter: 'all',
    status: {{}},
    notes: {{}}
  }};

  const elPlayhead = document.getElementById('tl-playhead');
  const elStageSub = document.getElementById('stage-subtitle');
  const elStId = document.getElementById('st-id');
  const elStTime = document.getElementById('st-time');
  const elStSkill = document.getElementById('st-skill');
  const elStFx = document.getElementById('st-fx');
  const elStTrans = document.getElementById('st-trans');
  const elStageCenter = document.getElementById('stage-center');
  const elAvatarSafe = document.getElementById('st-avatar-safe');
  const elCapPill = document.getElementById('st-caption-pill');
  const elCapTag = document.getElementById('st-caption-tag');
  const elCapText = document.getElementById('st-caption-text');
  const elInsNarration = document.getElementById('ins-narration');
  const elInsGain = document.getElementById('ins-gain');
  const elInsFx = document.getElementById('ins-fx');
  const elInsAspect = document.getElementById('ins-aspect');
  const elInsCapAv = document.getElementById('ins-caption-avatar');
  const elApprovedCount = document.getElementById('approved-count');
  const elQueueCount = document.getElementById('queue-count');
  const elBtnApprove = document.getElementById('btn-approve');
  const elBtnRework = document.getElementById('btn-rework');
  const elReviewNote = document.getElementById('review-note');
  const elThumbGrid = document.getElementById('thumb-grid');
  const elThumbRange = document.getElementById('thumb-range');
  const elTooltip = document.getElementById('tl-tooltip');
  const elTipHead = document.getElementById('tl-tip-head');
  const elTipText = document.getElementById('tl-tip-text');

  function esc(str) {{
    return String(str || '').replace(/[&<>"']/g, function(ch) {{
      return ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}})[ch];
    }});
  }}

  function buildStageBlueprint(s) {{
    const hlText = esc(s.captionSample);
    const fullText = esc(s.excerpt);
    if (s.stageType === 'compare') {{
      return (
        '<div class="mock-compare">' +
          '<div class="mock-cmp-card is-before">' +
            '<div class="mock-kicker">优化前 · 通用模板</div>' +
            '<div class="mock-sline" style="width:72%;height:12px;"></div>' +
            '<div class="mock-sline" style="width:94%;"></div>' +
            '<div class="mock-sline" style="width:82%;"></div>' +
            '<div class="mock-pill" style="align-self:flex-start;margin-top:6px;">易同质化 · 缺少个人特征</div>' +
          '</div>' +
          '<div class="mock-cmp-arrow">→</div>' +
          '<div class="mock-cmp-card is-after">' +
            '<div class="mock-kicker">优化后 · ' + esc(s.skill) + '</div>' +
            '<div class="mock-headline" style="font-size:15.5px;-webkit-line-clamp:3;"><span class="mock-hl">' + hlText + '</span></div>' +
            '<div class="mock-pill" style="align-self:flex-start;">' + esc(s.fxLabel) + '</div>' +
          '</div>' +
        '</div>'
      );
    }}
    if (s.stageType === 'window' || s.stageType === 'evidence') {{
      const winTitle = s.stageType === 'evidence' ? '真实网页取证视图' : '实操对话与执行视图';
      return (
        '<div class="mock-frame" style="justify-content:flex-start;gap:10px;">' +
          '<div class="mock-window-bar">' +
            '<div class="mock-dots"><i></i><i></i><i></i></div>' +
            '<span style="font-size:11.5px;font-weight:700;color:var(--muted);">' + winTitle + '</span>' +
            '<span class="mock-pill" style="padding:2px 8px;font-size:10.5px;">完整比例 · 零裁切</span>' +
          '</div>' +
          '<div class="mock-win-grid">' +
            '<div class="mock-sidebar">' +
              '<div class="mock-sline is-on"></div>' +
              '<div class="mock-sline" style="width:90%;"></div>' +
              '<div class="mock-sline" style="width:68%;"></div>' +
              '<div class="mock-sline" style="width:84%;"></div>' +
              '<div class="mock-sline" style="width:58%;"></div>' +
            '</div>' +
            '<div class="mock-canvas-box">' +
              '<div class="mock-focus-ring">' +
                '<div class="mock-kicker" style="margin-bottom:4px;">重点聚焦区 · 荧光标注</div>' +
                '<div class="mock-headline" style="font-size:15.5px;-webkit-line-clamp:3;"><span class="mock-hl">' + hlText + '</span></div>' +
              '</div>' +
              '<div class="mock-sub-row">' +
                '<span class="mock-pill">' + esc(s.highlightLabel) + '</span>' +
                '<span class="mock-pill">' + esc(s.visualLabel) + '</span>' +
              '</div>' +
            '</div>' +
          '</div>' +
        '</div>'
      );
    }}
    if (s.stageType === 'checklist') {{
      return (
        '<div class="mock-frame">' +
          '<div class="mock-kicker">检查清单面板 · 自动核验</div>' +
          '<div class="mock-headline" style="font-size:16.5px;-webkit-line-clamp:2;">' + fullText + '</div>' +
          '<div class="mock-check-row"><span>节奏与冷开场检查</span><span class="mock-check-ok">✓ 已通过</span></div>' +
          '<div class="mock-check-row"><span>画面强相关与零裁切</span><span class="mock-check-ok">✓ 已通过</span></div>' +
          '<div class="mock-check-row"><span>底部单行精简字幕</span><span class="mock-check-ok">✓ 已通过</span></div>' +
        '</div>'
      );
    }}
    if (s.stageType === 'wave') {{
      const bars = [24, 48, 34, 62, 74, 44, 68, 52, 70, 42, 60, 32, 46, 22];
      const waveHtml = bars.map(function(h) {{ return '<i style="height:' + h + 'px;"></i>'; }}).join('');
      return (
        '<div class="mock-frame" style="align-items:center;text-align:center;">' +
          '<div class="mock-kicker">纯音波形对比舞台</div>' +
          '<div class="mock-waves">' + waveHtml + '</div>' +
          '<div class="mock-sub-row" style="justify-content:center;">' +
            '<span class="mock-pill">暂隐配乐 · 直出原音</span>' +
            '<span class="mock-pill">字幕自动避让</span>' +
          '</div>' +
        '</div>'
      );
    }}
    if (s.stageType === 'outro') {{
      return (
        '<div class="mock-frame" style="align-items:center;text-align:center;">' +
          '<div class="mock-kicker">片尾收束卡 · 轻致谢与指引</div>' +
          '<div class="mock-headline" style="font-size:18px;-webkit-line-clamp:2;">' + fullText + '</div>' +
          '<div class="mock-outro-grid" style="width:100%;">' +
            '<div class="mock-outro-item">清晰总结核心收获</div>' +
            '<div class="mock-outro-item">致谢参考开源与创作者</div>' +
            '<div class="mock-outro-item">按平台合规收尾</div>' +
          '</div>' +
        '</div>'
      );
    }}
    const leadText = esc(s.excerpt.length > 38 ? s.excerpt.slice(0, 38) + '…' : s.excerpt);
    const barHeights = [35, 58, 42, 78, 92, 60, 84, 52, 70, 48, 66, 40];
    const meterHtml = barHeights.map(function(h) {{ return '<i style="height:' + h + '%;"></i>'; }}).join('');
    return (
      '<div class="mock-frame">' +
        '<div class="mock-hero-grid">' +
          '<div class="mock-hero-left">' +
            '<div class="mock-kicker">' + esc(s.phaseLabel) + ' · ' + esc(s.visualLabel) + '</div>' +
            '<div class="mock-headline" style="font-size:18.5px;-webkit-line-clamp:3;"><span class="mock-hl">' + hlText + '</span></div>' +
            '<div style="font-size:12.5px;line-height:1.5;color:var(--muted);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;">' + leadText + '</div>' +
            '<div class="mock-sub-row">' +
              '<span class="mock-pill">时长 ' + s.dur.toFixed(1) + 's</span>' +
              '<span class="mock-pill">' + esc(s.fxLabel) + '</span>' +
              '<span class="mock-pill">' + esc(s.bgmLabel) + '</span>' +
            '</div>' +
          '</div>' +
          '<div class="mock-hero-art">' +
            '<div class="mock-art-stack">' +
              '<div class="mock-art-card is-accent"><span class="mock-art-dot"></span><span>' + esc(s.skill) + ' · 主视觉层</span></div>' +
              '<div class="mock-art-card"><span class="mock-art-dot" style="opacity:0.5;"></span><span>' + esc(s.highlightLabel) + '</span></div>' +
              '<div class="mock-art-card"><span class="mock-art-dot" style="background:var(--ok);"></span><span>' + esc(s.captionLabel) + '</span></div>' +
            '</div>' +
            '<div class="mock-art-meter">' + meterHtml + '</div>' +
          '</div>' +
        '</div>' +
      '</div>'
    );
  }}

  function renderThumbs(activeIdx) {{
    if (!SHOTS.length) {{
      elThumbGrid.innerHTML = '';
      elThumbRange.textContent = '暂无镜头';
      return;
    }}
    const winSize = 4;
    let start = Math.max(0, activeIdx - 1);
    if (start + winSize > SHOTS.length) start = Math.max(0, SHOTS.length - winSize);
    const end = Math.min(SHOTS.length, start + winSize);
    elThumbRange.textContent = '镜头 ' + SHOTS[start].num + ' – ' + SHOTS[end - 1].num;
    let html = '';
    for (let i = start; i < end; i++) {{
      const s = SHOTS[i];
      const st = state.status[i];
      const stText = st === 'approved' ? '已通过' : (st === 'rework' ? '待返修' : '待审');
      html += (
        '<button type="button" class="thumb-card' + (i === activeIdx ? ' is-active' : '') + '" data-thumb="' + i + '">' +
          '<div class="thumb-top">' +
            '<div class="thumb-id-row">' +
              '<span class="thumb-num">' + s.num + '</span>' +
              '<span class="q-skill" style="background:' + s.skillBg + ';color:' + s.skillFg + ';">' + esc(s.skill) + '</span>' +
            '</div>' +
            '<span class="thumb-time">' + s.timeRange + '</span>' +
          '</div>' +
          '<div class="thumb-excerpt">' + esc(s.excerpt) + '</div>' +
          '<div class="thumb-foot"><span>' + esc(s.fxLabel) + '</span><span>' + stText + '</span></div>' +
        '</button>'
      );
    }}
    elThumbGrid.innerHTML = html;
    elThumbGrid.querySelectorAll('[data-thumb]').forEach(function(btn) {{
      btn.addEventListener('click', function() {{
        selectShot(parseInt(btn.getAttribute('data-thumb'), 10), true);
      }});
    }});
  }}

  function updateStatusUI() {{
    let approved = 0;
    for (let i = 0; i < SHOTS.length; i++) {{
      const st = state.status[i] || '';
      if (st === 'approved') approved++;
      const dot = document.querySelector('[data-status-dot="' + i + '"]');
      if (dot) {{
        dot.classList.remove('is-approved', 'is-rework');
        if (st === 'approved') {{ dot.classList.add('is-approved'); dot.title = '已通过'; }}
        else if (st === 'rework') {{ dot.classList.add('is-rework'); dot.title = '待返修'; }}
        else {{ dot.title = '待审'; }}
      }}
      const seg = document.querySelector('.tl-seg[data-idx="' + i + '"]');
      if (seg) {{
        seg.classList.toggle('is-approved', st === 'approved');
        seg.classList.toggle('is-rework', st === 'rework');
      }}
    }}
    elApprovedCount.textContent = String(approved);
    const curSt = state.status[state.active] || '';
    elBtnApprove.classList.toggle('is-on', curSt === 'approved');
    elBtnRework.classList.toggle('is-on', curSt === 'rework');
    if (state.filter === 'rework') applyFilter();
  }}

  function applyFilter() {{
    let visible = 0;
    document.querySelectorAll('.q-item').forEach(function(btn) {{
      const i = parseInt(btn.getAttribute('data-idx'), 10);
      const s = SHOTS[i];
      let show = true;
      if (state.filter === 'fx') show = !!s.fxEnabled;
      else if (state.filter === 'avatar') show = !!s.avatarOn;
      else if (state.filter === 'rework') show = state.status[i] === 'rework';
      btn.classList.toggle('is-hidden', !show);
      if (show) visible++;
    }});
    elQueueCount.textContent = visible + ' 镜';
  }}

  function selectShot(idx, scrollQueue) {{
    if (!SHOTS.length) return;
    const clamped = Math.max(0, Math.min(SHOTS.length - 1, idx));
    state.active = clamped;
    const s = SHOTS[clamped];

    document.querySelectorAll('.q-item').forEach(function(btn) {{
      const on = parseInt(btn.getAttribute('data-idx'), 10) === clamped;
      btn.classList.toggle('is-active', on);
      if (on && scrollQueue) {{
        btn.scrollIntoView({{ block: 'nearest', behavior: 'smooth' }});
      }}
    }});
    document.querySelectorAll('.tl-seg').forEach(function(seg) {{
      seg.classList.toggle('is-active', parseInt(seg.getAttribute('data-idx'), 10) === clamped);
    }});

    elPlayhead.textContent = s.timeRangeExact.split(' – ')[0] + ' / ' + TOTAL_FMT;
    elStageSub.textContent = '镜头 ' + s.num + ' · ' + s.visualLabel + ' · ' + s.dur.toFixed(1) + 's';
    elStId.textContent = '镜头 ' + s.num;
    elStTime.textContent = s.timeRange;
    elStSkill.textContent = s.skill;
    elStSkill.style.background = s.skillBg;
    elStSkill.style.color = s.skillFg;
    elStSkill.style.borderColor = 'transparent';
    elStFx.textContent = s.fxLabel;
    elStTrans.textContent = s.transitionLabel;
    elStageCenter.innerHTML = buildStageBlueprint(s);

    elAvatarSafe.hidden = !s.avatarOn;
    if (s.avatarOn) {{
      elAvatarSafe.innerHTML = s.avatarFull
        ? '<strong>开场出镜</strong><span>≤3.5s 单段</span>'
        : '<strong>10% 圆窗</strong><span>左下安全位</span>';
    }}

    if (s.captionLayers === 0) {{
      elCapPill.classList.add('is-silent');
      elCapTag.textContent = '静音避让';
      elCapTag.style.background = 'rgba(120,113,108,0.16)';
      elCapTag.style.color = 'inherit';
      elCapText.textContent = '纯音试听 · 零字幕';
    }} else {{
      elCapPill.classList.remove('is-silent');
      elCapTag.textContent = '单行字幕';
      elCapTag.style.background = 'rgba(255,255,255,0.16)';
      elCapTag.style.color = '#FDE68A';
      elCapText.textContent = s.captionSample;
    }}

    elInsNarration.textContent = s.excerpt;
    elInsGain.textContent = s.gain;
    elInsFx.textContent = s.fxLabel + ' · ' + s.transitionLabel + ' · ' + s.dur.toFixed(1) + 's';
    elInsAspect.textContent = '✓ ' + s.aspectLabel + ' · 安全区已校验';
    elInsCapAv.textContent = s.captionLabel + ' · ' + s.avatarRoleLabel;
    elReviewNote.value = state.notes[clamped] || '';

    updateStatusUI();
    renderThumbs(clamped);
  }}

  // Bind queue clicks
  document.querySelectorAll('.q-item').forEach(function(btn) {{
    btn.addEventListener('click', function() {{
      selectShot(parseInt(btn.getAttribute('data-idx'), 10), false);
    }});
  }});

  // Bind timeline scrub clicks & hover tooltips
  document.querySelectorAll('.tl-seg').forEach(function(seg) {{
    const idx = parseInt(seg.getAttribute('data-idx'), 10);
    seg.addEventListener('click', function() {{
      selectShot(idx, true);
    }});
    seg.addEventListener('mouseenter', function() {{
      const s = SHOTS[idx];
      elTipHead.textContent = '镜头 ' + s.num + ' · ' + s.timeRange + ' · ' + s.skill + ' · ' + s.fxLabel;
      elTipText.textContent = s.excerpt;
      const rect = seg.getBoundingClientRect();
      const left = Math.max(16, Math.min(window.innerWidth - 316, rect.left + rect.width / 2 - 140));
      elTooltip.style.left = left + 'px';
      elTooltip.style.top = (rect.bottom + 8) + 'px';
      elTooltip.classList.add('is-show');
    }});
    seg.addEventListener('mouseleave', function() {{
      elTooltip.classList.remove('is-show');
    }});
  }});

  // Bind filters
  document.querySelectorAll('.filter-btn').forEach(function(btn) {{
    btn.addEventListener('click', function() {{
      document.querySelectorAll('.filter-btn').forEach(function(b) {{ b.classList.remove('is-active'); }});
      btn.classList.add('is-active');
      state.filter = btn.getAttribute('data-filter');
      applyFilter();
    }});
  }});

  // Bind prev / next & review actions
  document.getElementById('btn-prev').addEventListener('click', function() {{ selectShot(state.active - 1, true); }});
  document.getElementById('btn-next').addEventListener('click', function() {{ selectShot(state.active + 1, true); }});
  elBtnApprove.addEventListener('click', function() {{ state.status[state.active] = 'approved'; updateStatusUI(); renderThumbs(state.active); }});
  elBtnRework.addEventListener('click', function() {{ state.status[state.active] = 'rework'; updateStatusUI(); renderThumbs(state.active); }});
  document.getElementById('btn-reset').addEventListener('click', function() {{ delete state.status[state.active]; updateStatusUI(); renderThumbs(state.active); }});
  elReviewNote.addEventListener('input', function() {{ state.notes[state.active] = elReviewNote.value; }});

  document.addEventListener('keydown', function(ev) {{
    if (ev.target && (ev.target.tagName === 'INPUT' || ev.target.tagName === 'TEXTAREA')) return;
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowRight') {{
      ev.preventDefault();
      selectShot(state.active + 1, true);
    }} else if (ev.key === 'ArrowUp' || ev.key === 'ArrowLeft') {{
      ev.preventDefault();
      selectShot(state.active - 1, true);
    }}
  }});

  selectShot(0, false);
}})();
</script>
</body>
</html>
"""
    out_html = out_html.resolve()
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(doc, encoding="utf-8")
    return out_html
