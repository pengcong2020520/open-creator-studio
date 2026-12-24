"""DNA-aligned cross-stage rubric generator, drift auditor, and multi-reviewer verdict gate."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

VALID_STAGES = {"script", "voice", "director", "avatar", "editing", "all"}


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def _load_profile(profile_dir: Path) -> Dict[str, Any]:
    pub = _resolve_public_dir(profile_dir)
    return {
        "profile": json.loads((pub / "profile.json").read_text(encoding="utf-8")),
        "style_dna": json.loads((pub / "style_dna.json").read_text(encoding="utf-8")),
        "brand_visual": json.loads((pub / "brand_visual.json").read_text(encoding="utf-8")),
        "edit_grammar": json.loads((pub / "edit_grammar.json").read_text(encoding="utf-8")),
        "channel_dna": json.loads((pub / "channel_dna.json").read_text(encoding="utf-8")),
    }


def build_rubric(
    profile_dir: Path,
    stage: str = "all",
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    if stage not in VALID_STAGES:
        raise ValueError(f"Unsupported stage: {stage!r} (choose from {sorted(VALID_STAGES)})")

    ctx = _load_profile(profile_dir)
    prof = ctx["profile"]
    sd = ctx["style_dna"]
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    ch = ctx["channel_dna"]

    nl = dict(sd.get("narrative_logic") or {})
    fx = dict(eg.get("motion_fx_profile") or {})
    ap = dict(eg.get("avatar_policy") or {})
    rhythm = dict(eg.get("shot_rhythm") or {})
    sub = dict(bv.get("subtitle_style") or {})
    pacing = dict(sd.get("pacing") or {})
    vg = dict(ch.get("viral_genes") or {})

    stage_rubrics: Dict[str, Dict[str, Any]] = {
        "script": {
            "reasoning_pattern": nl.get("reasoning_pattern", "conversational_step_by_step"),
            "hook_style": nl.get("hook_style", "result_first_calm"),
            "density_level": nl.get("density_level", "balanced"),
            "tone_keywords": sd.get("tone_keywords", []),
            "target_chars_per_sec": pacing.get("target_chars_per_sec", 4.8),
            "criteria": [
                {"key": "dna_voice_fit", "weight": 40, "check": f"语气契合 {sd.get('tone_keywords', [])[:4]} 且遵循 {nl.get('reasoning_pattern', 'default')}"},
                {"key": "hook_alignment", "weight": 25, "check": f"前 3 秒命中 {nl.get('hook_style', 'result_first_calm')} 风格"},
                {"key": "deai_authenticity", "weight": 20, "check": "无套话模板与虚假经历"},
                {"key": "platform_rules", "weight": 15, "check": "无极限词与跨平台违规导流"},
            ],
        },
        "voice": {
            "target_chars_per_sec": pacing.get("target_chars_per_sec", 4.8),
            "sweet_spot_beat_chars": pacing.get("sweet_spot_beat_chars", [45, 78]),
            "pause_ms": pacing.get("pause_ms", {}),
            "criteria": [
                {"key": "pace_match", "weight": 35, "check": f"语速靠近 {pacing.get('target_chars_per_sec', 4.8)} 单元/秒"},
                {"key": "room_tone_continuity", "weight": 35, "check": "尾气口连续自然房声，无纯零断音"},
                {"key": "pronunciation_lexicon", "weight": 30, "check": "中英专词与多音字严格遵循词库"},
            ],
        },
        "director": {
            "theme_polarity": bv.get("polarity"),
            "avg_shot_sec": rhythm.get("avg_shot_sec", 3.6),
            "max_static_hold_sec": rhythm.get("max_static_hold_sec", 6.0),
            "fx_family": fx.get("fx_family", "editorial_paper_glide"),
            "fx_density_ratio": fx.get("fx_density_ratio", 0.4),
            "transition_style": fx.get("transition_style", "clean_cut"),
            "criteria": [
                {"key": "fx_dna_alignment", "weight": 35, "check": f"特效家族锁定 {fx.get('fx_family', 'editorial_paper_glide')}，比例接近 {fx.get('fx_density_ratio', 0.4):.0%}"},
                {"key": "rhythm_fidelity", "weight": 30, "check": f"平均镜长靠近 {rhythm.get('avg_shot_sec', 3.6)}s"},
                {"key": "cold_open_and_single_sub", "weight": 35, "check": "0-3s 钩子强、底部单字幕、无无关凑数画面"},
            ],
        },
        "avatar": {
            "mode": ap.get("mode", "none"),
            "target_ratio": ap.get("target_ratio", 0.0),
            "max_ratio": ap.get("max_ratio", 0.0),
            "circle_diameter_px": ap.get("circle_diameter_px", 0),
            "silent_listen_enabled": bool(ap.get("silent_listen_enabled", False)),
            "criteria": [
                {"key": "ratio_discipline", "weight": 45, "check": f"严格遵守 mode={ap.get('mode', 'none')} 且比例 <= {ap.get('max_ratio', 0.0):.0%}"},
                {"key": "lip_sync_and_silence_gate", "weight": 55, "check": "停顿不泄露张嘴、安全区无遮挡正文"},
            ],
        },
        "editing": {
            "palette_bg": (bv.get("palette") or {}).get("bg"),
            "highlight_style": fx.get("highlight_style", "warm_accent_pill"),
            "subtitle_motion": fx.get("subtitle_motion", "steady_fade"),
            "bgm_energy": fx.get("bgm_energy", "warm_lo_fi"),
            "subtitle_char_range": [sub.get("min_chars_per_line", 6), sub.get("max_chars_per_line", 14)],
            "platforms": [p.get("platform") for p in (ch.get("platforms") or []) if isinstance(p, dict)],
            "criteria": [
                {"key": "visual_fx_dna_consistency", "weight": 35, "check": f"背景/高亮 {fx.get('highlight_style')}/BGM {fx.get('bgm_energy')} 一致"},
                {"key": "subtitle_concise_single", "weight": 30, "check": f"单条精简字幕 {sub.get('min_chars_per_line', 6)}-{sub.get('max_chars_per_line', 14)} 字"},
                {"key": "loudness_and_dual_export", "weight": 35, "check": "-11 LUFS / -1.0 dBTP 双版母带同源"},
            ],
        },
    }

    selected = stage_rubrics if stage == "all" else {stage: stage_rubrics[stage]}
    rubric = {
        "schema_version": "1.1",
        "profile_id": prof["profile_id"],
        "theme_name": bv["theme_name"],
        "polarity": bv["polarity"],
        "fx_family": fx.get("fx_family", "editorial_paper_glide"),
        "bgm_energy": fx.get("bgm_energy", "warm_lo_fi"),
        "reasoning_pattern": nl.get("reasoning_pattern", "conversational_step_by_step"),
        "hook_style": nl.get("hook_style", "result_first_calm"),
        "avatar_mode": ap.get("mode", "none"),
        "viral_genes_generation": int(vg.get("generation", 0)),
        "viral_genes": vg,
        "stage": stage,
        "rubrics": selected,
    }
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(rubric, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "rubric": rubric}


def audit_dna_alignment(
    profile_dir: Path,
    *,
    shotlist: Optional[Dict[str, Any]] = None,
    fx_plan: Optional[Dict[str, Any]] = None,
    avatar_plan: Optional[Dict[str, Any]] = None,
    subtitle_qa: Optional[Dict[str, Any]] = None,
    cover_spec: Optional[Dict[str, Any]] = None,
    fx_insert_report: Optional[Dict[str, Any]] = None,
    max_fx_ratio_drift: float = 0.25,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Audit stage artifacts against creator-dna/v1 and reject homogenization / cross-profile drift."""
    ctx = _load_profile(profile_dir)
    prof = ctx["profile"]
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    sd = ctx["style_dna"]

    expected_fx = dict(eg.get("motion_fx_profile") or {})
    expected_ap = dict(eg.get("avatar_policy") or {})
    expected_nl = dict(sd.get("narrative_logic") or {})
    expected_sub = dict(bv.get("subtitle_style") or {})

    drifts: List[Dict[str, Any]] = []
    checks_run: List[str] = []

    def add_drift(stage_name: str, field: str, expected: Any, actual: Any, detail: str) -> None:
        drifts.append({
            "code": "E_DNA_DRIFT",
            "stage": stage_name,
            "field": field,
            "expected": expected,
            "actual": actual,
            "detail": detail,
        })

    if shotlist is not None:
        checks_run.append("shotlist")
        sl_theme = shotlist.get("theme") or {}
        if not sl_theme.get("polarity"):
            add_drift("director", "theme.polarity", bv.get("polarity"), None, "待审 shotlist 缺失主题明暗极性字段")
        elif sl_theme.get("polarity") != bv.get("polarity"):
            add_drift("director", "theme.polarity", bv.get("polarity"), sl_theme.get("polarity"), "主题明暗极性与作者 DNA 不符")
        sl_bg = (sl_theme.get("palette") or {}).get("bg")
        exp_bg = (bv.get("palette") or {}).get("bg")
        if exp_bg and not sl_bg:
            add_drift("director", "theme.palette.bg", exp_bg, None, "待审 shotlist 缺失主背景色字段")
        elif sl_bg and exp_bg and str(sl_bg).lower() != str(exp_bg).lower():
            add_drift("director", "theme.palette.bg", exp_bg, sl_bg, "主背景色与作者 DNA 不符")
        sl_fx = shotlist.get("motion_fx_profile") or {}
        if expected_fx.get("fx_family"):
            if not sl_fx.get("fx_family"):
                add_drift("director", "motion_fx_profile.fx_family", expected_fx.get("fx_family"), None, "待审 shotlist 缺失 motion_fx_profile.fx_family")
            elif sl_fx.get("fx_family") != expected_fx.get("fx_family"):
                add_drift("director", "motion_fx_profile.fx_family", expected_fx.get("fx_family"), sl_fx.get("fx_family"), "动效风格家族发生串台漂移")
        if expected_fx.get("transition_style"):
            if not sl_fx.get("transition_style"):
                add_drift("director", "motion_fx_profile.transition_style", expected_fx.get("transition_style"), None, "待审 shotlist 缺失转场语法")
            elif sl_fx.get("transition_style") != expected_fx.get("transition_style"):
                add_drift("director", "motion_fx_profile.transition_style", expected_fx.get("transition_style"), sl_fx.get("transition_style"), "转场语法与作者 DNA 不符")
        if expected_fx.get("bgm_energy"):
            if not sl_fx.get("bgm_energy"):
                add_drift("director", "motion_fx_profile.bgm_energy", expected_fx.get("bgm_energy"), None, "待审 shotlist 缺失 BGM 能量字段")
            elif sl_fx.get("bgm_energy") != expected_fx.get("bgm_energy"):
                add_drift("director", "motion_fx_profile.bgm_energy", expected_fx.get("bgm_energy"), sl_fx.get("bgm_energy"), "BGM 能量曲线与作者 DNA 不符")
        if expected_fx.get("fx_density_ratio") is not None:
            exp_r = float(expected_fx["fx_density_ratio"])
            if shotlist.get("fx_ratio") is None:
                add_drift("director", "fx_ratio", exp_r, None, "待审 shotlist 缺失实配动效比例 fx_ratio")
            else:
                act_r = float(shotlist["fx_ratio"])
                if abs(act_r - exp_r) > max_fx_ratio_drift:
                    add_drift("director", "fx_ratio", exp_r, act_r, f"实配动效比例 {act_r:.3f} 偏离 DNA 目标 {exp_r:.3f} 超过 ±{max_fx_ratio_drift:.2f}")
        sl_nl = shotlist.get("narrative_logic") or {}
        if expected_nl.get("reasoning_pattern"):
            if not sl_nl.get("reasoning_pattern"):
                add_drift("director", "narrative_logic.reasoning_pattern", expected_nl.get("reasoning_pattern"), None, "待审 shotlist 缺失叙事推理模式")
            elif sl_nl.get("reasoning_pattern") != expected_nl.get("reasoning_pattern"):
                add_drift("director", "narrative_logic.reasoning_pattern", expected_nl.get("reasoning_pattern"), sl_nl.get("reasoning_pattern"), "叙事推理模式与作者 DNA 不符")
        for s in (shotlist.get("shots") or []):
            s_role = s.get("avatar_role") or "none"
            if expected_ap.get("mode") == "none" and (s_role != "none" or float(s.get("avatar_sec", 0.0)) > 0):
                add_drift("director", f"shots.{s.get('shot_id')}.avatar_role", "none", s_role, "无出镜 DNA 档案误入出镜镜头")
                break
            if expected_ap.get("mode") == "circle_only" and s_role == "full_open":
                add_drift("director", f"shots.{s.get('shot_id')}.avatar_role", "round_corner|none", s_role, "circle_only 模式严禁出现全屏开场 full_open")
                break
            if not expected_ap.get("silent_listen_enabled", False) and s_role == "silent_listen":
                add_drift("director", f"shots.{s.get('shot_id')}.avatar_role", "none", s_role, "silent_listen_enabled=false 严禁出现静听出镜")
                break

    if fx_plan is not None:
        checks_run.append("fx_plan")
        for key in ("fx_family", "highlight_style", "transition_style", "subtitle_motion", "bgm_energy"):
            if expected_fx.get(key):
                if not fx_plan.get(key):
                    add_drift("editing", f"fx_plan.{key}", expected_fx.get(key), None, f"动效清单缺失必填 DNA 字段 {key}")
                elif fx_plan.get(key) != expected_fx.get(key):
                    add_drift("editing", f"fx_plan.{key}", expected_fx.get(key), fx_plan.get(key), f"动效清单 {key} 与作者 DNA 串台")
        if expected_fx.get("fx_density_ratio") is not None:
            exp_r = float(expected_fx["fx_density_ratio"])
            if fx_plan.get("actual_fx_ratio") is None:
                add_drift("editing", "fx_plan.actual_fx_ratio", exp_r, None, "动效清单缺失 actual_fx_ratio")
            else:
                act_r = float(fx_plan["actual_fx_ratio"])
                if abs(act_r - exp_r) > max_fx_ratio_drift:
                    add_drift("editing", "fx_plan.actual_fx_ratio", exp_r, act_r, f"特效比例 {act_r:.3f} 偏离 DNA 目标 {exp_r:.3f}")

    if avatar_plan is not None:
        checks_run.append("avatar_plan")
        segs = list(avatar_plan.get("segments") or [])
        if expected_ap.get("mode") == "none" and segs:
            add_drift("avatar", "segments", 0, len(segs), "avatar_policy.mode == 'none' 禁止出现出镜片段")
        for seg in segs:
            s_role = str(seg.get("role") or "")
            if expected_ap.get("mode") == "circle_only" and s_role == "full_open":
                add_drift("avatar", f"segments.{seg.get('id', '?')}.role", "round_corner", s_role, "circle_only 模式严禁包含 full_open 片段")
            if not expected_ap.get("silent_listen_enabled", False) and s_role == "silent_listen":
                add_drift("avatar", f"segments.{seg.get('id', '?')}.role", "none", s_role, "silent_listen_enabled=false 严禁包含 silent_listen 片段")
        bs = avatar_plan.get("budget_summary") or {}
        if expected_ap.get("mode") != "none" and bs.get("actual_ratio") is not None:
            max_r = float(expected_ap.get("max_ratio", 0.15))
            if float(bs["actual_ratio"]) > max_r + 1e-6:
                add_drift("avatar", "budget_summary.actual_ratio", f"<={max_r}", bs["actual_ratio"], "出镜总比例超出 DNA 上限")

    if subtitle_qa is not None:
        checks_run.append("subtitle_qa")
        if not subtitle_qa.get("ok", True):
            add_drift("editing", "subtitle_qa.ok", True, False, "精简字幕硬门禁未通过")
        if not subtitle_qa.get("single_track_only", True):
            add_drift("editing", "subtitle_qa.single_track_only", True, False, "违背底部单条字幕铁律")
        cr = subtitle_qa.get("char_range_rule")
        exp_cr = [expected_sub.get("min_chars_per_line", 6), expected_sub.get("max_chars_per_line", 14)]
        if isinstance(cr, list) and len(cr) == 2 and cr != exp_cr:
            add_drift("editing", "subtitle_qa.char_range_rule", exp_cr, cr, "字幕字数区间与作者 DNA 不符")

    if cover_spec is not None:
        checks_run.append("cover_spec")
        if expected_ap.get("mode") == "none" and bool(cover_spec.get("has_face", False)):
            add_drift("editing", "cover_spec.has_face", False, True, "无出镜 DNA 档案封面不得出现真人/人像")

    if fx_insert_report is not None:
        checks_run.append("fx_insert_report")

        def add_fx_err(code: str, field: str, expected: Any, actual: Any, detail: str) -> None:
            drifts.append({
                "code": code,
                "stage": "editing",
                "field": field,
                "expected": expected,
                "actual": actual,
                "detail": detail,
            })

        def is_strict_int(v: Any) -> bool:
            return isinstance(v, int) and not isinstance(v, bool)

        def is_finite_num(v: Any) -> bool:
            return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))

        schema_ok = True
        if not isinstance(fx_insert_report, dict):
            add_fx_err("E_FX_REPORT_INVALID", "fx_insert_report", "dict", type(fx_insert_report).__name__, "fx_insert_report 必须是 JSON 对象")
            schema_ok = False
        else:
            req_bools = ("ok", "plan_only", "safe_zone_ok", "video_stream_ok")
            req_ints = ("planned_count", "inserted_count")
            req_strs = ("output_sha256", "profile_id")
            for k in req_bools:
                if k not in fx_insert_report or not isinstance(fx_insert_report[k], bool):
                    add_fx_err("E_FX_REPORT_INVALID", f"fx_insert_report.{k}", "bool", repr(fx_insert_report.get(k)), f"必填布尔字段 {k} 缺失或类型错误")
                    schema_ok = False
            for k in req_ints:
                if k not in fx_insert_report or not is_strict_int(fx_insert_report[k]):
                    add_fx_err("E_FX_REPORT_INVALID", f"fx_insert_report.{k}", "int", repr(fx_insert_report.get(k)), f"必填整数字段 {k} 缺失或类型错误")
                    schema_ok = False
            for k in req_strs:
                if k not in fx_insert_report or not isinstance(fx_insert_report[k], str):
                    add_fx_err("E_FX_REPORT_INVALID", f"fx_insert_report.{k}", "str", repr(fx_insert_report.get(k)), f"必填字符串字段 {k} 缺失或类型错误")
                    schema_ok = False
            if "duration_diff_sec" not in fx_insert_report or not is_finite_num(fx_insert_report["duration_diff_sec"]):
                add_fx_err("E_FX_REPORT_INVALID", "fx_insert_report.duration_diff_sec", "finite number", repr(fx_insert_report.get("duration_diff_sec")), "必填数值字段 duration_diff_sec 缺失或非有限数")
                schema_ok = False

        if schema_ok:
            if fx_insert_report["plan_only"] is True:
                add_fx_err("E_FX_PLAN_ONLY_NOT_EXECUTED", "fx_insert_report.plan_only", False, True, "仅生成方案未真正执行 ffmpeg 动效合成")
            if fx_insert_report["ok"] is not True or fx_insert_report["video_stream_ok"] is not True:
                add_fx_err(
                    "E_FX_INSERT_FAILED",
                    "fx_insert_report.ok/video_stream_ok",
                    {"ok": True, "video_stream_ok": True},
                    {"ok": fx_insert_report["ok"], "video_stream_ok": fx_insert_report["video_stream_ok"]},
                    "动效插入合成报告标记失败或缺失合法视频流",
                )
            sha_val = fx_insert_report["output_sha256"].strip()
            dur_diff = float(fx_insert_report["duration_diff_sec"])
            if not sha_val or not math.isfinite(dur_diff) or dur_diff < 0.0 or dur_diff > 0.2:
                add_fx_err(
                    "E_FX_OUTPUT_INVALID",
                    "fx_insert_report.output_sha256/duration_diff_sec",
                    "non-empty sha256 & 0<=diff<=0.2",
                    {"output_sha256": sha_val, "duration_diff_sec": dur_diff},
                    "输出成片缺失 SHA-256 校验值或时长偏差越界",
                )
            if fx_insert_report["safe_zone_ok"] is not True or bool(fx_insert_report.get("safe_zone_violations")):
                add_fx_err(
                    "E_FX_SAFE_ZONE_VIOLATION",
                    "fx_insert_report.safe_zone_ok",
                    True,
                    {"safe_zone_ok": fx_insert_report["safe_zone_ok"], "violations": fx_insert_report.get("safe_zone_violations")},
                    "动效叠层坐标入侵底部单字幕安全带或左下圆窗安全区",
                )
            planned_cnt = int(fx_insert_report["planned_count"])
            inserted_cnt = int(fx_insert_report["inserted_count"])
            if planned_cnt < 0 or inserted_cnt < 0 or (planned_cnt > 0 and inserted_cnt < planned_cnt):
                add_fx_err(
                    "E_FX_NOT_INSERTED",
                    "fx_insert_report.inserted_count",
                    f">={planned_cnt} (non-negative)",
                    {"planned_count": planned_cnt, "inserted_count": inserted_cnt},
                    "动效已规划但实际插入数量不足或存在非法负数计数",
                )
            if fx_insert_report["profile_id"] != prof["profile_id"]:
                add_fx_err(
                    "E_FX_PROFILE_MISMATCH",
                    "fx_insert_report.profile_id",
                    prof["profile_id"],
                    fx_insert_report["profile_id"],
                    "动效合成报告的 profile_id 与当前作者 DNA 不匹配",
                )
            if fx_plan is not None:
                expected_enabled = int(fx_plan.get("fx_enabled_count", 0))
                if planned_cnt < expected_enabled:
                    add_fx_err(
                        "E_FX_PLAN_MISMATCH",
                        "fx_insert_report.planned_count",
                        f">={expected_enabled}",
                        planned_cnt,
                        "动效合成报告的 planned_count 少于 fx_plan.json 中的 fx_enabled_count",
                    )

    if not checks_run:
        drifts.append({
            "code": "E_NO_ARTIFACTS_PROVIDED",
            "stage": "audit",
            "field": "artifacts",
            "expected": ">=1 artifact JSON",
            "actual": 0,
            "detail": "至少传入一份待审产物（shotlist/fx-plan/avatar-plan/subtitle-qa/cover-spec/fx-insert-report）",
        })

    report = {
        "ok": len(drifts) == 0,
        "profile_id": prof["profile_id"],
        "checks_run": checks_run,
        "drift_count": len(drifts),
        "drifts": drifts,
    }
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def evaluate_verdict(
    scores_payload: Dict[str, Any],
    round_num: int = 1,
    min_score: float = 90.0,
    max_rounds: int = 3,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    reviews = scores_payload.get("reviews")
    if not isinstance(reviews, list) or not reviews:
        raise ValueError("scores JSON must contain a non-empty 'reviews' list.")

    totals: List[float] = []
    total_p0 = 0
    low_reviewers: List[Dict[str, Any]] = []
    action_items: List[str] = []

    for idx, rev in enumerate(reviews, start=1):
        rid = str(rev.get("reviewer") or f"reviewer_{idx}")
        sc = float(rev.get("total_score", 0.0))
        p0 = int(rev.get("p0_count", 0))
        totals.append(sc)
        total_p0 += p0
        if sc < min_score or p0 > 0:
            low_reviewers.append({"reviewer": rid, "score": sc, "p0_count": p0})
            for iss in (rev.get("issues") or []):
                action_items.append(f"[{rid}] {iss}")

    avg_score = round(sum(totals) / len(totals), 2)
    min_actual = min(totals)
    passed = (avg_score >= min_score) and (min_actual >= min_score) and (total_p0 == 0)

    if passed:
        verdict = "PASS"
        repair_ticket = None
    elif round_num >= max_rounds:
        verdict = "ESCALATE_TO_OWNER"
        repair_ticket = {
            "schema_version": "1.0",
            "round_num": round_num,
            "max_rounds": max_rounds,
            "verdict": verdict,
            "avg_score": avg_score,
            "min_score_required": min_score,
            "total_p0": total_p0,
            "low_reviewers": low_reviewers,
            "action_items": action_items or ["连续 3 轮未达放行标准，暂停自动返修并交创作者拍板。"],
        }
    else:
        verdict = "REPAIR_REQUIRED"
        repair_ticket = {
            "schema_version": "1.0",
            "round_num": round_num,
            "max_rounds": max_rounds,
            "verdict": verdict,
            "avg_score": avg_score,
            "min_score_required": min_score,
            "total_p0": total_p0,
            "low_reviewers": low_reviewers,
            "action_items": action_items or ["围绕未达标维度做定点返修，冻结已通过部分后重新提交评审。"],
        }

    result = {
        "ok": passed,
        "verdict": verdict,
        "round_num": round_num,
        "max_rounds": max_rounds,
        "min_score_required": min_score,
        "avg_score": avg_score,
        "min_score": min_actual,
        "total_p0": total_p0,
        "reviewer_count": len(reviews),
        "repair_ticket": repair_ticket,
    }
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result
