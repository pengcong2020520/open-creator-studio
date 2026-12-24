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
    return {"profile": prof, "brand_visual": bv, "edit_grammar": eg, "style_dna": sd}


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


def _choose_visual_kind(idx: int, total: int, line: str, has_pause_play: bool, avatar_mode: str) -> str:
    if has_pause_play:
        return "audio_wave_stage"
    if idx == 0:
        return "avatar_full_open" if avatar_mode == "hybrid_restrained" else "motion_card"
    if idx == total - 1:
        return "outro_card"
    if any(k in line for k in ("终端", "门禁", "测试", "命令", "CLI", "脚本")):
        return "terminal_gate"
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

    ap = dict(eg["avatar_policy"])
    motion_fx = _resolve_motion_fx(eg)
    narrative_logic = dict(sd.get("narrative_logic") or {})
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
        vkind_est = _choose_visual_kind(idx, total_lines, clean_line, "PAUSE_CLICK_PLAY" in raw_line, avatar_mode)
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

        vkind = _choose_visual_kind(idx, total_lines, clean_line, has_pause_play, avatar_mode)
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

        shots.append({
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
        })
        _emit_standalone_inserts(idx + 1)

    fx_enabled_count = sum(1 for s in shots if s.get("fx_enabled"))
    actual_fx_ratio = round(fx_enabled_count / max(1, len(shots)), 3)

    shotlist = {
        "schema_version": "1.0",
        "director_version": "2.3",
        "mode": mode,
        "profile_id": prof["profile_id"],
        "narrative_logic": narrative_logic,
        "motion_fx_profile": motion_fx,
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
    if profile_dir is not None:
        pub = _resolve_public_dir(profile_dir)
        eg_fp = pub / "edit_grammar.json"
        if eg_fp.exists():
            eg = json.loads(eg_fp.read_text(encoding="utf-8"))
            eg_rhythm = dict(eg.get("shot_rhythm") or eg_rhythm)
            ap_rule = dict(eg.get("avatar_policy") or ap_rule)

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

        # Gate 5: Relevance & single bottom caption
        if not str(s.get("viewer_gain") or "").strip():
            fail("relevance_single_caption", "E_MISSING_VIEWER_GAIN", f"{sid}: viewer_gain must be non-empty")
        if s.get("is_decorative_waveform") and vkind != "audio_wave_stage":
            fail("relevance_single_caption", "E_DECORATIVE_WAVEFORM_FILLER", f"{sid}: unrelated decorative waveform disallowed")
        if int(s.get("bottom_caption_layers", 1)) > 1:
            fail("relevance_single_caption", "E_DOUBLE_BOTTOM_CAPTION", f"{sid}: bottom_caption_layers > 1 disallowed")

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


def render_storyboard_html(shotlist: Dict[str, Any], out_html: Path, report: Optional[Dict[str, Any]] = None) -> Path:
    """Render a zero-CDN, single-file offline HTML storyboard themed by brand_visual.json."""
    theme = shotlist["theme"]
    pal = theme["palette"]
    rep = report or validate_shotlist(shotlist)
    badge_text = "PASS" if rep["ok"] else f"FAIL ({rep['error_count']})"
    ap = shotlist["avatar_policy"]

    cards_html: List[str] = []
    for s in shotlist["shots"]:
        fx_badge = f'<span class="tag">{html.escape(str(s.get("fx_recipe") or "none"))}</span>' if s.get("fx_enabled") else ""
        cards_html.append(
            f'<article class="card">'
            f'<div class="meta"><span class="sid">{html.escape(s["shot_id"])}</span>'
            f'<span>{s["t_start"]:.1f}s – {s["t_end"]:.1f}s</span>'
            f'<span class="tag">{html.escape(s["visual_kind"])}</span>'
            f'{fx_badge}'
            f'<span class="tag av">avatar: {html.escape(s["avatar_role"])}</span></div>'
            f'<p class="txt">{html.escape(s["narration_excerpt"])}</p>'
            f'<p class="gain">观众获得：{html.escape(s["viewer_gain"])}</p>'
            f'</article>'
        )

    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Storyboard · {html.escape(shotlist["profile_id"])}</title>
<style>
  :root {{
    --bg: {pal["bg"]};
    --surface: {pal["surface"]};
    --text: {pal["text_primary"]};
    --muted: {pal["text_secondary"]};
    --accent: {pal["accent"]};
    --accent-soft: {pal["accent_soft"]};
    --border: {pal["border"]};
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding: 28px; background: var(--bg); color: var(--text); font-family: system-ui, -apple-system, sans-serif; }}
  header {{ display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 20px; }}
  .pill {{ display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: var(--accent-soft); color: var(--accent); }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 14px; }}
  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px; }}
  .meta {{ display: flex; flex-wrap: wrap; gap: 8px; font-size: 12px; color: var(--muted); align-items: center; margin-bottom: 8px; }}
  .sid {{ color: var(--accent); font-weight: 700; }}
  .tag {{ background: var(--accent-soft); color: var(--accent); border-radius: 6px; padding: 2px 6px; }}
  .txt {{ margin: 6px 0; font-size: 14px; line-height: 1.5; }}
  .gain {{ margin: 0; font-size: 12px; color: var(--muted); }}
</style>
</head>
<body>
<header>
  <div>
    <h1 style="margin:0;font-size:20px;">审稿分镜板 · {html.escape(shotlist["profile_id"])}</h1>
    <div style="font-size:13px;color:var(--muted);margin-top:4px;">主题：{html.escape(theme["theme_name"])} ({html.escape(theme["polarity"])}) ｜ 出镜策略：{html.escape(ap["mode"])} ｜ 总时长：{shotlist["total_duration_sec"]:.2f}s</div>
  </div>
  <div>
    <span class="pill">模式: {html.escape(shotlist["mode"])}</span>
    <span class="pill">5门禁: {html.escape(badge_text)}</span>
  </div>
</header>
<section class="grid">
{chr(10).join(cards_html)}
</section>
</body>
</html>
"""
    out_html = out_html.resolve()
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(doc, encoding="utf-8")
    return out_html
