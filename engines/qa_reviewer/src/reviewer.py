"""DNA-aligned cross-stage rubric generator, drift auditor, and multi-reviewer verdict gate."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.video_director.src.director import evaluate_media_gate
from .evidence import has_nomusic_export, source_failures, trace_findings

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
    eg_guard = dict(sd.get("expression_guardrails") or {})
    fx = dict(eg.get("motion_fx_profile") or {})
    ap = dict(eg.get("avatar_policy") or {})
    acp = dict(eg.get("avatar_crop_policy") or {})
    lg = dict(eg.get("layout_grammar") or {})
    qa_pol = dict(eg.get("qa_and_delivery_policy") or {})
    vis_auth = dict(eg.get("visual_authenticity_policy") or {})
    bespoke = dict(eg.get("bespoke_motion_policy") or {})
    rhythm = dict(eg.get("shot_rhythm") or {})
    sub = dict(bv.get("subtitle_style") or {})
    bgm_prof = dict(bv.get("bgm_profile") or {})
    audio_dist = dict(bv.get("audio_playback_distinction") or {})
    card_style = dict(bv.get("card_surface_style") or {})
    cover_pol = dict(bv.get("cover_policy") or {})
    vsub_pol = dict(bv.get("vertical_subtitle_policy") or {})
    pacing = dict(sd.get("pacing") or {})
    vg = dict(ch.get("viral_genes") or {})
    tg = dict(ch.get("title_grammar") or {})

    target_lufs = audio_dist.get("target_lufs_video_master", bgm_prof.get("target_lufs_narration"))
    target_tp = audio_dist.get("video_master_true_peak_max_dbtp", bgm_prof.get("true_peak_dbtp"))
    lufs_str = f"{target_lufs} LUFS / {target_tp} dBTP" if (target_lufs is not None and target_tp is not None) else "creator DNA loudness spec"
    sub_min = sub.get("min_chars_per_line")
    sub_max = sub.get("max_chars_per_line")
    sub_range = [sub_min, sub_max] if (sub_min is not None and sub_max is not None) else None
    sub_range_str = f"{sub_min}-{sub_max}" if sub_range else "DNA subtitle_style"

    fx_fam = fx.get("fx_family")
    fx_ratio = fx.get("fx_density_ratio")
    fx_ratio_str = f"{float(fx_ratio):.0%}" if fx_ratio is not None else "creator DNA"
    avg_shot = rhythm.get("avg_shot_sec")
    target_cps = pacing.get("target_chars_per_sec")
    max_av_ratio = ap.get("max_ratio")
    max_av_str = f"{float(max_av_ratio):.0%}" if max_av_ratio is not None else "DNA max_ratio"
    min_real_ratio = vis_auth.get("min_real_media_duration_ratio")
    min_real_str = f">={float(min_real_ratio):.0%}" if min_real_ratio is not None else "creator DNA visual_authenticity_policy"
    max_saas_ratio = bespoke.get("max_saas_text_card_ratio")
    max_saas_str = f"<={float(max_saas_ratio):.0%}" if max_saas_ratio is not None else "creator DNA bespoke_motion_policy"
    min_distinct_media = bespoke.get("min_distinct_visual_media")
    min_distinct_str = f">={int(min_distinct_media)} distinct media" if min_distinct_media is not None else "diverse non-monotonous visual media"

    stage_rubrics: Dict[str, Dict[str, Any]] = {
        "script": {
            "reasoning_pattern": nl.get("reasoning_pattern"),
            "hook_style": nl.get("hook_style"),
            "density_level": nl.get("density_level"),
            "tone_keywords": sd.get("tone_keywords", []),
            "target_chars_per_sec": target_cps,
            "expression_guardrails": eg_guard,
            "title_grammar": tg,
            "criteria": [
                {"key": "dna_voice_fit", "weight": 40, "check": f"Tone matches {sd.get('tone_keywords', [])[:4]} and reasoning pattern {nl.get('reasoning_pattern') or 'creator style_dna'}"},
                {"key": "hook_alignment", "weight": 25, "check": f"Opening matches hook_style={nl.get('hook_style') or 'creator style_dna'}"},
                {"key": "deai_authenticity", "weight": 20, "check": "Authentic creator phrasing with zero banned clichés"},
                {"key": "platform_rules", "weight": 15, "check": "Satisfies channel_dna platform_compliance_gates"},
            ],
        },
        "voice": {
            "target_chars_per_sec": target_cps,
            "sweet_spot_beat_chars": pacing.get("sweet_spot_beat_chars"),
            "pause_ms": pacing.get("pause_ms", {}),
            "sentence_break_pause_min_ms": eg_guard.get("sentence_break_pause_min_ms"),
            "surgical_beat_reroll_lock_sha256": bool(eg_guard.get("surgical_beat_reroll_lock_sha256", False)),
            "criteria": [
                {"key": "pace_match", "weight": 35, "check": f"Pacing aligns with {target_cps} units/sec"},
                {"key": "room_tone_continuity", "weight": 35, "check": "Continuous natural room tone with zero digital-zero cliffs"},
                {"key": "pronunciation_lexicon", "weight": 30, "check": "Pronunciation adheres strictly to voice_lexicon.json"},
            ],
        },
        "director": {
            "theme_polarity": bv.get("polarity"),
            "avg_shot_sec": avg_shot,
            "max_static_hold_sec": rhythm.get("max_static_hold_sec"),
            "fx_family": fx_fam,
            "fx_density_ratio": fx_ratio,
            "transition_style": fx.get("transition_style"),
            "layout_grammar": lg,
            "card_surface_style": card_style,
            "visual_authenticity_policy": vis_auth,
            "bespoke_motion_policy": bespoke,
            "criteria": [
                {"key": "real_media_evidence_coverage", "weight": 25, "check": f"Core visual topic real-media coverage ({min_real_str}) with zero unfulfilled P0 gaps or mock-UI demos"},
                {"key": "visual_medium_diversity_and_bespoke_motion", "weight": 25, "check": f"Avoid single text-card template ({max_saas_str}, {min_distinct_str}) with line-driven bespoke_motion_brief"},
                {"key": "fx_dna_alignment", "weight": 20, "check": f"FX family={fx_fam or 'none'}, target density={fx_ratio_str}"},
                {"key": "rhythm_fidelity", "weight": 15, "check": f"Average shot length aligns with {avg_shot}s"},
                {"key": "cold_open_and_single_sub", "weight": 15, "check": "Strong opening, visual relevance, and single caption track"},
            ],
        },
        "avatar": {
            "mode": ap.get("mode"),
            "target_ratio": ap.get("target_ratio"),
            "max_ratio": max_av_ratio,
            "circle_diameter_px": ap.get("circle_diameter_px"),
            "silent_listen_enabled": bool(ap.get("silent_listen_enabled", False)),
            "avatar_crop_policy": acp,
            "criteria": [
                {"key": "ratio_discipline", "weight": 45, "check": f"Enforce mode={ap.get('mode')} and ratio <= {max_av_str}"},
                {"key": "lip_sync_and_silence_gate", "weight": 55, "check": "Zero pause leaks, undistorted framing, and safe-zone clearance"},
            ],
        },
        "editing": {
            "palette_bg": (bv.get("palette") or {}).get("bg"),
            "highlight_style": fx.get("highlight_style"),
            "subtitle_motion": fx.get("subtitle_motion"),
            "bgm_energy": fx.get("bgm_energy"),
            "subtitle_char_range": sub_range,
            "loudness_target": {"lufs": target_lufs, "true_peak_dbtp": target_tp},
            "platforms": [p.get("platform") for p in (ch.get("platforms") or []) if isinstance(p, dict)],
            "card_surface_style": card_style,
            "cover_policy": cover_pol,
            "vertical_subtitle_policy": vsub_pol,
            "layout_grammar": lg,
            "qa_and_delivery_policy": qa_pol,
            "visual_authenticity_policy": vis_auth,
            "bespoke_motion_policy": bespoke,
            "criteria": [
                {"key": "real_media_evidence_coverage", "weight": 25, "check": f"Real-media evidence coverage ({min_real_str}) and fulfilled P0 assets (P0 veto on violation)"},
                {"key": "visual_medium_diversity_and_bespoke_motion", "weight": 25, "check": f"Visual medium variety ({max_saas_str}, {min_distinct_str}) with bespoke line-driven motion (P0 veto on single-template monotony)"},
                {"key": "visual_fx_dna_consistency", "weight": 20, "check": f"Palette/highlight={fx.get('highlight_style') or 'none'}/BGM={fx.get('bgm_energy') or 'none'} matches DNA"},
                {"key": "subtitle_concise_single", "weight": 15, "check": f"Single-track subtitle range {sub_range_str}"},
                {"key": "loudness_and_dual_export", "weight": 15, "check": f"{lufs_str} master export & DNA delivery policy"},
            ],
        },
    }

    selected = stage_rubrics if stage == "all" else {stage: stage_rubrics[stage]}
    rubric = {
        "schema_version": "1.2.2",
        "profile_id": prof["profile_id"],
        "theme_name": bv["theme_name"],
        "polarity": bv["polarity"],
        "fx_family": fx_fam,
        "bgm_energy": fx.get("bgm_energy"),
        "reasoning_pattern": nl.get("reasoning_pattern"),
        "hook_style": nl.get("hook_style"),
        "avatar_mode": ap.get("mode"),
        "card_design_language": card_style.get("design_language"),
        "forbid_left_accent_stripe": bool(card_style.get("forbid_left_accent_stripe", False)),
        "max_zoom_scale": lg.get("max_zoom_scale"),
        "require_4d_source_evidence": bool(qa_pol.get("require_4d_source_evidence", False)),
        "visual_authenticity_policy": vis_auth,
        "bespoke_motion_policy": bespoke,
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
    source_gates_report: Optional[Dict[str, Any]] = None,
    vertical_subtitle_spec: Optional[Dict[str, Any]] = None,
    evidence_bundle: Optional[Dict[str, Any]] = None,
    asset_manifest: Optional[Dict[str, Any]] = None,
    delivery_manifest: Optional[Dict[str, Any]] = None,
    max_fx_ratio_drift: Optional[float] = None,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Audit stage artifacts against creator-dna/v1 (opt-in on optional sections) and reject cross-profile drift."""
    ctx = _load_profile(profile_dir)
    prof = ctx["profile"]
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    sd = ctx["style_dna"]

    expected_fx = dict(eg.get("motion_fx_profile") or {})
    expected_ap = dict(eg.get("avatar_policy") or {})
    expected_acp = dict(eg.get("avatar_crop_policy") or {})
    expected_lg = dict(eg.get("layout_grammar") or {})
    expected_qa_pol = dict(eg.get("qa_and_delivery_policy") or {})
    expected_vis_auth = dict(eg.get("visual_authenticity_policy") or {})
    expected_bespoke = dict(eg.get("bespoke_motion_policy") or {})
    expected_nl = dict(sd.get("narrative_logic") or {})
    expected_sub = dict(bv.get("subtitle_style") or {})
    expected_card = dict(bv.get("card_surface_style") or {})
    expected_cover = dict(bv.get("cover_policy") or {})
    expected_vsub = dict(bv.get("vertical_subtitle_policy") or {})

    eff_max_drift = float(
        max_fx_ratio_drift
        if max_fx_ratio_drift is not None
        else expected_fx.get("max_density_drift", 0.25)
    )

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

    def add_p0(stage_name: str, code: str, field: str, expected: Any, actual: Any, detail: str) -> None:
        drifts.append({
            "code": code,
            "severity": "P0",
            "stage": stage_name,
            "field": field,
            "expected": expected,
            "actual": actual,
            "detail": detail,
        })

    def audit_media_and_bespoke(
        stage_name: str,
        payload: Dict[str, Any],
        *,
        shot_count: Optional[int],
    ) -> None:
        if expected_vis_auth:
            req_real = bool(expected_vis_auth.get("require_real_media_for_visual_topics", True))
            if req_real and "min_real_media_duration_ratio" in expected_vis_auth and payload.get("real_media_ratio") is not None:
                min_real = float(expected_vis_auth["min_real_media_duration_ratio"])
                act_real = float(payload["real_media_ratio"])
                if act_real < min_real - 1e-9:
                    add_p0(
                        stage_name,
                        "E_MISSING_REQUIRED_REAL_MEDIA",
                        "visual_authenticity_policy.min_real_media_duration_ratio",
                        f">={min_real}",
                        act_real,
                        f"real_media_ratio={act_real:.3f} < DNA min {min_real:.3f}",
                    )
            if bool(expected_vis_auth.get("forbid_mock_ui_as_real_demo", False)):
                mock_shots = payload.get("mock_ui_demo_shots")
                mock_cnt = int(payload.get("mock_ui_demo_count", len(mock_shots) if isinstance(mock_shots, list) else 0))
                if mock_cnt > 0:
                    add_p0(
                        stage_name,
                        "E_MOCK_UI_AS_REAL_DEMO",
                        "visual_authenticity_policy.forbid_mock_ui_as_real_demo",
                        0,
                        mock_shots if isinstance(mock_shots, list) and mock_shots else mock_cnt,
                        "mock UI demo forbidden by DNA visual_authenticity_policy",
                    )
            if bool(expected_vis_auth.get("block_render_on_unfulfilled_p0_gaps", False)):
                unfulfilled = payload.get("unfulfilled_p0_asset_gaps")
                if isinstance(unfulfilled, list) and len(unfulfilled) > 0:
                    add_p0(
                        stage_name,
                        "E_UNFULFILLED_P0_ASSET_GAP",
                        "visual_authenticity_policy.unfulfilled_p0_asset_gaps",
                        [],
                        unfulfilled,
                        f"{len(unfulfilled)} unfulfilled P0 asset gap(s) detected",
                    )

        if expected_bespoke:
            if "max_saas_text_card_ratio" in expected_bespoke and payload.get("saas_text_card_ratio") is not None:
                max_saas = float(expected_bespoke["max_saas_text_card_ratio"])
                act_saas = float(payload["saas_text_card_ratio"])
                if act_saas > max_saas + 1e-9:
                    add_p0(
                        stage_name,
                        "E_SINGLE_TEMPLATE_MONOTONY",
                        "bespoke_motion_policy.max_saas_text_card_ratio",
                        f"<={max_saas}",
                        act_saas,
                        f"saas_text_card_ratio={act_saas:.3f} > DNA max {max_saas:.3f}",
                    )
            if (
                "max_single_visual_medium_ratio" in expected_bespoke
                and payload.get("max_single_visual_medium_ratio") is not None
                and (shot_count is None or shot_count >= 3)
            ):
                max_single = float(expected_bespoke["max_single_visual_medium_ratio"])
                act_single = float(payload["max_single_visual_medium_ratio"])
                if act_single > max_single + 1e-9:
                    add_p0(
                        stage_name,
                        "E_SINGLE_TEMPLATE_MONOTONY",
                        "bespoke_motion_policy.max_single_visual_medium_ratio",
                        f"<={max_single}",
                        act_single,
                        f"max_single_visual_medium_ratio={act_single:.3f} > DNA max {max_single:.3f}",
                    )
            if (
                "min_distinct_visual_media" in expected_bespoke
                and payload.get("distinct_visual_media_count") is not None
                and (shot_count is None or shot_count >= 2)
            ):
                req_distinct = int(expected_bespoke["min_distinct_visual_media"])
                eff_min = min(req_distinct, shot_count) if shot_count is not None else req_distinct
                act_distinct = int(payload["distinct_visual_media_count"])
                if act_distinct < eff_min:
                    add_p0(
                        stage_name,
                        "E_SINGLE_TEMPLATE_MONOTONY",
                        "bespoke_motion_policy.min_distinct_visual_media",
                        f">={eff_min}",
                        act_distinct,
                        f"distinct_visual_media_count={act_distinct} < DNA min {eff_min}",
                    )
            if "max_consecutive_same_medium" in expected_bespoke and payload.get("max_consecutive_same_medium") is not None:
                max_consec = int(expected_bespoke["max_consecutive_same_medium"])
                act_consec = int(payload["max_consecutive_same_medium"])
                if act_consec > max_consec:
                    add_p0(
                        stage_name,
                        "E_CONSECUTIVE_SAME_MEDIUM",
                        "bespoke_motion_policy.max_consecutive_same_medium",
                        f"<={max_consec}",
                        act_consec,
                        f"max_consecutive_same_medium={act_consec} > DNA max {max_consec}",
                    )
            if bool(expected_bespoke.get("require_line_driven_visual_brief", False)):
                miss_shots = payload.get("missing_bespoke_brief_shots")
                miss_cnt = payload.get("missing_bespoke_brief_count")
                if (isinstance(miss_shots, list) and len(miss_shots) > 0) or (miss_cnt is not None and int(miss_cnt) > 0):
                    add_p0(
                        stage_name,
                        "E_MISSING_BESPOKE_MOTION_BRIEF",
                        "bespoke_motion_policy.require_line_driven_visual_brief",
                        "non-empty bespoke_motion_brief on every shot",
                        miss_shots if isinstance(miss_shots, list) and miss_shots else int(miss_cnt or 0),
                        "missing or placeholder bespoke_motion_brief detected",
                    )

    for name, doc in (("shotlist", shotlist), ("fx_plan", fx_plan), ("avatar_plan", avatar_plan),
                      ("subtitle_qa", subtitle_qa), ("source_gates_report", source_gates_report),
                      ("vertical_subtitle_spec", vertical_subtitle_spec), ("delivery_manifest", delivery_manifest)):
        if doc is None:
            continue
        if not isinstance(doc, dict):
            raise ValueError(f"{name} must be an object")
        if doc.get("profile_id", prof["profile_id"]) != prof["profile_id"]:
            add_drift("audit", f"{name}.profile_id", prof["profile_id"], doc.get("profile_id"), "Wrong creator profile")
        if doc.get("profile_version", prof["version"]) != prof["version"]:
            add_drift("audit", f"{name}.profile_version", prof["version"], doc.get("profile_version"), "Stale DNA version")
        if "schema_version" in doc and not str(doc["schema_version"]).startswith("1."):
            add_drift("audit", f"{name}.schema_version", "1.x", doc["schema_version"], "Unsupported artifact version")

    if shotlist is not None:
        checks_run.append("shotlist")
        sl_theme = shotlist.get("theme") or {}
        if not sl_theme.get("polarity"):
            add_drift("director", "theme.polarity", bv.get("polarity"), None, "shotlist missing theme.polarity")
        elif sl_theme.get("polarity") != bv.get("polarity"):
            add_drift("director", "theme.polarity", bv.get("polarity"), sl_theme.get("polarity"), "theme polarity drifts from DNA")
        sl_bg = (sl_theme.get("palette") or {}).get("bg")
        exp_bg = (bv.get("palette") or {}).get("bg")
        if exp_bg and not sl_bg:
            add_drift("director", "theme.palette.bg", exp_bg, None, "shotlist missing theme.palette.bg")
        elif sl_bg and exp_bg and str(sl_bg).lower() != str(exp_bg).lower():
            add_drift("director", "theme.palette.bg", exp_bg, sl_bg, "palette bg drifts from DNA")
        sl_fx = shotlist.get("motion_fx_profile") or {}
        if expected_fx.get("fx_family"):
            if not sl_fx.get("fx_family"):
                add_drift("director", "motion_fx_profile.fx_family", expected_fx.get("fx_family"), None, "shotlist missing motion_fx_profile.fx_family")
            elif sl_fx.get("fx_family") != expected_fx.get("fx_family"):
                add_drift("director", "motion_fx_profile.fx_family", expected_fx.get("fx_family"), sl_fx.get("fx_family"), "fx_family drifts from DNA")
        if expected_fx.get("transition_style"):
            if not sl_fx.get("transition_style"):
                add_drift("director", "motion_fx_profile.transition_style", expected_fx.get("transition_style"), None, "shotlist missing transition_style")
            elif sl_fx.get("transition_style") != expected_fx.get("transition_style"):
                add_drift("director", "motion_fx_profile.transition_style", expected_fx.get("transition_style"), sl_fx.get("transition_style"), "transition_style drifts from DNA")
        if expected_fx.get("bgm_energy"):
            if not sl_fx.get("bgm_energy"):
                add_drift("director", "motion_fx_profile.bgm_energy", expected_fx.get("bgm_energy"), None, "shotlist missing bgm_energy")
            elif sl_fx.get("bgm_energy") != expected_fx.get("bgm_energy"):
                add_drift("director", "motion_fx_profile.bgm_energy", expected_fx.get("bgm_energy"), sl_fx.get("bgm_energy"), "bgm_energy drifts from DNA")
        if expected_fx.get("fx_density_ratio") is not None:
            exp_r = float(expected_fx["fx_density_ratio"])
            if shotlist.get("fx_ratio") is None:
                add_drift("director", "fx_ratio", exp_r, None, "shotlist missing fx_ratio")
            else:
                act_r = float(shotlist["fx_ratio"])
                if not math.isfinite(act_r) or not 0 <= act_r <= 1 or abs(act_r - exp_r) > eff_max_drift:
                    add_drift("director", "fx_ratio", exp_r, act_r, f"fx_ratio {act_r:.3f} deviates from DNA target {exp_r:.3f} by > {eff_max_drift:.2f}")
        sl_nl = shotlist.get("narrative_logic") or {}
        if expected_nl.get("reasoning_pattern"):
            if not sl_nl.get("reasoning_pattern"):
                add_drift("director", "narrative_logic.reasoning_pattern", expected_nl.get("reasoning_pattern"), None, "shotlist missing narrative_logic.reasoning_pattern")
            elif sl_nl.get("reasoning_pattern") != expected_nl.get("reasoning_pattern"):
                add_drift("director", "narrative_logic.reasoning_pattern", expected_nl.get("reasoning_pattern"), sl_nl.get("reasoning_pattern"), "reasoning_pattern drifts from DNA")
        for s in (shotlist.get("shots") or []):
            s_role = s.get("avatar_role") or "none"
            if expected_ap.get("mode") == "none" and (s_role != "none" or float(s.get("avatar_sec", 0.0)) > 0):
                add_drift("director", f"shots.{s.get('shot_id')}.avatar_role", "none", s_role, "avatar shot found when avatar_policy.mode == 'none'")
                break
            if expected_ap.get("mode") == "circle_only" and s_role == "full_open":
                add_drift("director", f"shots.{s.get('shot_id')}.avatar_role", "round_corner|none", s_role, "full_open forbidden in circle_only mode")
                break
            if not expected_ap.get("silent_listen_enabled", False) and s_role == "silent_listen":
                add_drift("director", f"shots.{s.get('shot_id')}.avatar_role", "none", s_role, "silent_listen forbidden when silent_listen_enabled=false")
                break
            if expected_lg.get("max_zoom_scale") is not None and s.get("zoom_scale") is not None:
                lim = float(expected_lg["max_zoom_scale"])
                if float(s["zoom_scale"]) > lim + 1e-9:
                    add_drift("director", f"shots.{s.get('shot_id')}.zoom_scale", f"<={lim}", s["zoom_scale"], "zoom_scale exceeds DNA max_zoom_scale")
                    break
            if expected_lg.get("forbid_code_and_dark_terminal") and s.get("visual_kind") == "terminal_gate":
                add_drift("director", f"shots.{s.get('shot_id')}.visual_kind", "non-terminal", "terminal_gate", "terminal_gate forbidden by DNA")
                break
        media = evaluate_media_gate(shotlist, expected_vis_auth, expected_bespoke, asset_manifest,
                                    bespoke_enabled=isinstance(eg.get("bespoke_motion_policy"), dict))
        drifts.extend({"stage": "director", **v} for v in media["violations"])

    if fx_plan is not None:
        checks_run.append("fx_plan")
        if not fx_plan:
            add_drift("editing", "fx_plan", "shot recipes", None, "Empty FX plan")
        for key in ("fx_family", "highlight_style", "transition_style", "subtitle_motion", "bgm_energy"):
            if expected_fx.get(key):
                if not fx_plan.get(key):
                    add_drift("editing", f"fx_plan.{key}", expected_fx.get(key), None, f"fx_plan missing {key}")
                elif fx_plan.get(key) != expected_fx.get(key):
                    add_drift("editing", f"fx_plan.{key}", expected_fx.get(key), fx_plan.get(key), f"fx_plan.{key} drifts from DNA")
        if expected_fx.get("fx_density_ratio") is not None:
            exp_r = float(expected_fx["fx_density_ratio"])
            if fx_plan.get("actual_fx_ratio") is None:
                add_drift("editing", "fx_plan.actual_fx_ratio", exp_r, None, "fx_plan missing actual_fx_ratio")
            else:
                act_r = float(fx_plan["actual_fx_ratio"])
                if not math.isfinite(act_r) or not 0 <= act_r <= 1 or abs(act_r - exp_r) > eff_max_drift:
                    add_drift("editing", "fx_plan.actual_fx_ratio", exp_r, act_r, f"actual_fx_ratio {act_r:.3f} deviates from DNA target {exp_r:.3f}")

    if avatar_plan is not None:
        checks_run.append("avatar_plan")
        segments = avatar_plan.get("segments")
        segs = [s for s in segments if isinstance(s, dict)] if isinstance(segments, list) else []
        if segs != segments:
            add_drift("avatar", "segments", "list of objects", None, "Malformed avatar segments")
        if expected_ap.get("mode") == "none" and segs:
            add_drift("avatar", "segments", 0, len(segs), "avatar_policy.mode == 'none' forbids avatar segments")
        for seg in segs:
            s_role = str(seg.get("role") or "")
            if expected_ap.get("mode") == "circle_only" and s_role == "full_open":
                add_drift("avatar", f"segments.{seg.get('id', '?')}.role", "round_corner", s_role, "circle_only mode forbids full_open segment")
            if not expected_ap.get("silent_listen_enabled", False) and s_role == "silent_listen":
                add_drift("avatar", f"segments.{seg.get('id', '?')}.role", "none", s_role, "silent_listen_enabled=false forbids silent_listen segment")
        try:
            if any(type(avatar_plan[k]) not in (int, float) for k in ("total_duration_sec", "avatar_ratio")):
                raise ValueError
            if any(type(s[k]) not in (int, float) for s in segs for k in ("t_start", "t_end")):
                raise ValueError
            total = float(avatar_plan["total_duration_sec"])
            declared = float(avatar_plan["avatar_ratio"])
            elapsed = sum(float(s["t_end"]) - float(s["t_start"]) for s in segs)
            actual = elapsed / total if total > 0 else -1
            limit = float(expected_ap.get("max_ratio", 1))
            if (not isinstance(avatar_plan.get("segments"), list) or not math.isfinite(total)
                    or not 0 <= actual <= limit + 1e-6 or not 0 <= declared <= limit + 1e-6
                    or not math.isclose(actual, declared, abs_tol=0.0001)
                    or any(a["t_end"] > b["t_start"] for a, b in zip(segs, segs[1:]))
                    or any(not 0 <= float(s["t_start"]) < float(s["t_end"]) <= total for s in segs)):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            add_drift("avatar", "avatar_ratio", expected_ap.get("max_ratio"), avatar_plan.get("avatar_ratio"),
                      "Missing, inconsistent or over-budget avatar timeline")
        if expected_acp.get("require_square_face_centered_crop"):
            max_dist = float(expected_acp.get("max_aspect_distortion", 0.0))
            if avatar_plan.get("aspect_distortion") is not None and abs(float(avatar_plan["aspect_distortion"])) > max_dist + 1e-9:
                add_drift("avatar", "avatar_crop_policy.aspect_distortion", f"<={max_dist}", avatar_plan["aspect_distortion"], "aspect_distortion exceeds DNA max")
            for seg in segs:
                if seg.get("aspect_distortion") is not None and abs(float(seg["aspect_distortion"])) > max_dist + 1e-9:
                    add_drift("avatar", f"segments.{seg.get('id', '?')}.aspect_distortion", f"<={max_dist}", seg["aspect_distortion"], "segment aspect_distortion exceeds DNA max")
        if expected_acp.get("alphamerge_at_t0_before_setpts") and avatar_plan.get("alphamerge_before_setpts") is False:
            add_drift("avatar", "avatar_crop_policy.alphamerge_at_t0_before_setpts", True, False, "alphamerge must run at t=0 before setpts")
        if expected_acp.get("loudnorm_before_silence_gate") and avatar_plan.get("loudnorm_before_silence_gate") is False:
            add_drift("avatar", "avatar_crop_policy.loudnorm_before_silence_gate", True, False, "loudnorm must precede silence gate")

    if subtitle_qa is not None:
        checks_run.append("subtitle_qa")
        if type(subtitle_qa.get("entry_count")) is not int or subtitle_qa["entry_count"] <= 0:
            add_drift("editing", "subtitle_qa.entry_count", ">0", subtitle_qa.get("entry_count"), "No verified subtitles")
        if subtitle_qa.get("ok") is not True:
            add_drift("editing", "subtitle_qa.ok", True, False, "subtitle QA failed")
        if bool(expected_sub.get("single_track_only", True)) and not subtitle_qa.get("single_track_only", True):
            add_drift("editing", "subtitle_qa.single_track_only", True, False, "single_track_only violated")
        cr = subtitle_qa.get("char_range_rule")
        if expected_sub.get("min_chars_per_line") is not None and expected_sub.get("max_chars_per_line") is not None:
            exp_cr = [expected_sub["min_chars_per_line"], expected_sub["max_chars_per_line"]]
            if isinstance(cr, list) and len(cr) == 2 and cr != exp_cr:
                add_drift("editing", "subtitle_qa.char_range_rule", exp_cr, cr, "subtitle char_range_rule drifts from DNA")

    if cover_spec is not None:
        checks_run.append("cover_spec")
        if not str(cover_spec.get("headline") or "").strip() or cover_spec.get("ok") is False:
            add_drift("editing", "cover_spec.headline", "valid headline", None, "Missing or failed cover input")
        if expected_ap.get("mode") == "none" and bool(cover_spec.get("has_face", False)):
            add_drift("editing", "cover_spec.has_face", False, True, "cover face forbidden when avatar_policy.mode == 'none'")
        if expected_cover.get("forbid_owner_face"):
            allow_virtual = bool(expected_cover.get("virtual_avatar_when_concept_needed", False))
            is_virtual = bool(cover_spec.get("is_virtual_avatar", False))
            if bool(cover_spec.get("has_owner_face", False)) or (bool(cover_spec.get("has_face", False)) and not (allow_virtual and is_virtual)):
                add_drift("editing", "cover_policy.forbid_owner_face", False, True, "cover violates forbid_owner_face")
        if expected_cover.get("forbid_wireframe_and_crosshair") and (bool(cover_spec.get("has_wireframe", False)) or bool(cover_spec.get("has_crosshair", False))):
            add_drift("editing", "cover_policy.forbid_wireframe_and_crosshair", False, True, "cover violates forbid_wireframe_and_crosshair")
        if expected_cover.get("max_headline_chars") is not None and cover_spec.get("headline"):
            hl_len = len(str(cover_spec["headline"]).strip())
            cap = int(expected_cover["max_headline_chars"])
            if hl_len > cap:
                add_drift("editing", "cover_policy.max_headline_chars", f"<={cap}", hl_len, "cover headline exceeds DNA max")
        if expected_cover.get("max_text_layers") is not None and cover_spec.get("text_layers") is not None:
            cap_l = int(expected_cover["max_text_layers"])
            if int(cover_spec["text_layers"]) > cap_l:
                add_drift("editing", "cover_policy.max_text_layers", f"<={cap_l}", cover_spec["text_layers"], "cover text_layers exceeds DNA max")

    if source_gates_report is not None:
        checks_run.append("source_gates_report")
        if not source_gates_report or not any(k in source_gates_report for k in (
            "gate_3b", "gate_3c", "slider_gate", "real_media_and_variety_gate", "real_media_ratio"
        )):
            add_drift("editing", "source_gates_report", "gate results", None, "No source gate results")
        drifts.extend(source_failures(source_gates_report))
        g3b = source_gates_report.get("gate_3b") if isinstance(source_gates_report.get("gate_3b"), dict) else source_gates_report
        g3c = source_gates_report.get("gate_3c") if isinstance(source_gates_report.get("gate_3c"), dict) else source_gates_report
        if expected_card.get("forbid_left_accent_stripe"):
            bl_cnt = int(g3b.get("border_left_hits_count", 0))
            ts_cnt = int(g3b.get("thin_stripe_div_hits_count", 0))
            if bl_cnt > 0 or ts_cnt > 0 or g3b.get("passed") is False:
                add_drift(
                    "editing",
                    "card_surface_style.forbid_left_accent_stripe",
                    {"border_left": 0, "thin_stripe_div": 0},
                    {"border_left": bl_cnt, "thin_stripe_div": ts_cnt},
                    "Gate 3B failed: left accent stripe forbidden by DNA",
                )
        if expected_lg.get("max_zoom_scale") is not None and g3c.get("observed_max_scale") is not None:
            lim = float(expected_lg["max_zoom_scale"])
            obs = float(g3c["observed_max_scale"])
            if obs > lim + 1e-9:
                add_drift("editing", "layout_grammar.max_zoom_scale", f"<={lim}", obs, f"Gate 3C failed: scale {obs} > DNA max {lim}")
        if expected_lg.get("media_fit_mode") == "contain" and int(g3c.get("object_fit_cover_count", 0)) > 0:
            add_drift("editing", "layout_grammar.media_fit_mode", "contain (0 objectFit:cover)", int(g3c.get("object_fit_cover_count", 0)), "Gate 3C failed: objectFit:cover forbidden under contain mode")
        if expected_vis_auth or expected_bespoke:
            rm_src = (
                source_gates_report.get("real_media_and_variety_gate")
                if isinstance(source_gates_report.get("real_media_and_variety_gate"), dict)
                else source_gates_report
            )
            sc_val = int(rm_src["shot_count"]) if rm_src.get("shot_count") is not None else None
            audit_media_and_bespoke("editing", rm_src, shot_count=sc_val)

    if vertical_subtitle_spec is not None:
        checks_run.append("vertical_subtitle_spec")
        if not vertical_subtitle_spec:
            add_drift("editing", "vertical_subtitle_spec", "subtitle layout", None, "Empty subtitle specification")
        if expected_vsub.get("source_mode") and vertical_subtitle_spec.get("source_mode"):
            if vertical_subtitle_spec["source_mode"] != expected_vsub["source_mode"]:
                add_drift("editing", "vertical_subtitle_policy.source_mode", expected_vsub["source_mode"], vertical_subtitle_spec["source_mode"], "vertical subtitle source_mode drifts from DNA")
        if expected_vsub.get("safe_bottom_min_pct") is not None and vertical_subtitle_spec.get("safe_bottom_min_pct") is not None:
            req_b = float(expected_vsub["safe_bottom_min_pct"])
            act_b = float(vertical_subtitle_spec["safe_bottom_min_pct"])
            if act_b < req_b - 1e-6:
                add_drift("editing", "vertical_subtitle_policy.safe_bottom_min_pct", f">={req_b}", act_b, "vertical subtitle safe_bottom_min_pct too low")
        if expected_vsub.get("safe_right_max_pct") is not None and vertical_subtitle_spec.get("safe_right_max_pct") is not None:
            req_r = float(expected_vsub["safe_right_max_pct"])
            act_r = float(vertical_subtitle_spec["safe_right_max_pct"])
            if act_r > req_r + 1e-6:
                add_drift("editing", "vertical_subtitle_policy.safe_right_max_pct", f"<={req_r}", act_r, "vertical subtitle safe_right_max_pct exceeded")
        if vertical_subtitle_spec.get("double_subtitle_detected") is True:
            add_drift("editing", "vertical_subtitle_policy.zero_double_subtitle", False, True, "double vertical subtitle detected")

    if delivery_manifest is not None:
        checks_run.append("delivery_manifest")
        if delivery_manifest.get("ready_for_delivery") is False:
            add_drift("editing", "delivery_manifest.ready_for_delivery", True, False, "Incomplete delivery artifacts")
        verification = delivery_manifest.get("master_verification")
        if isinstance(verification, dict):
            peaks = (bv.get("audio_playback_distinction") or {}).get("video_master_true_peak_max_dbtp",
                                                                       bv["bgm_profile"]["true_peak_dbtp"])
            results = verification.get("masters") or {}
            if (verification.get("ok") is not True or not results or any(
                    type(r.get("true_peak_dbtp")) not in (int, float)
                    or not math.isfinite(r["true_peak_dbtp"]) or r["true_peak_dbtp"] > peaks
                    for r in results.values())):
                add_drift("editing", "master_verification", f"peak <= {peaks}", False, "Unverified or over-limit masters")
        if not delivery_manifest:
            add_drift("editing", "delivery_manifest", "outputs", None, "Empty delivery manifest")
    if (ctx["channel_dna"].get("publish_defaults", {}).get("dual_bgm_export") is False
            and has_nomusic_export([delivery_manifest, evidence_bundle])):
        drifts.append({"code": "E_UNWANTED_NOMUSIC_EXPORT", "stage": "editing",
                       "field": "publish_defaults.dual_bgm_export", "expected": False,
                       "actual": True, "detail": "No-music delivery disabled by this profile"})

    complete_evidence = False
    if evidence_bundle is not None:
        checks_run.append("evidence_bundle")
        if not isinstance(evidence_bundle, dict):
            raise ValueError("evidence_bundle must be an object")
        if expected_qa_pol.get("require_4d_source_evidence"):
            req_4d = ("code_diff", "gates_report", "skill_tests", "invocation_trace")
            missing_4d = [k for k in req_4d if not evidence_bundle.get(k)
                          or not isinstance(evidence_bundle[k], (str, dict, list))
                          or (isinstance(evidence_bundle[k], str) and not evidence_bundle[k].strip())]
            trace_errors = trace_findings(evidence_bundle)
            drifts.extend(trace_errors)
            complete_evidence = not missing_4d and not trace_errors
            if missing_4d:
                add_drift("editing", "qa_and_delivery_policy.require_4d_source_evidence", list(req_4d), {"missing": missing_4d}, f"Missing 4D evidence fields: {missing_4d}")

    if fx_insert_report is not None:
        checks_run.append("fx_insert_report")

        def add_fx_err(code: str, field: str, expected: Any, actual: Any, detail: str) -> None:
            drifts.append({"code": code, "stage": "editing", "field": field, "expected": expected, "actual": actual, "detail": detail})

        def is_strict_int(v: Any) -> bool:
            return isinstance(v, int) and not isinstance(v, bool)

        def is_finite_num(v: Any) -> bool:
            return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))

        schema_ok = True
        if not isinstance(fx_insert_report, dict):
            add_fx_err("E_FX_REPORT_INVALID", "fx_insert_report", "dict", type(fx_insert_report).__name__, "fx_insert_report must be a JSON object")
            schema_ok = False
        else:
            for k in ("ok", "plan_only", "safe_zone_ok", "video_stream_ok"):
                if k not in fx_insert_report or not isinstance(fx_insert_report[k], bool):
                    add_fx_err("E_FX_REPORT_INVALID", f"fx_insert_report.{k}", "bool", repr(fx_insert_report.get(k)), f"missing/invalid bool {k}")
                    schema_ok = False
            for k in ("planned_count", "inserted_count"):
                if k not in fx_insert_report or not is_strict_int(fx_insert_report[k]):
                    add_fx_err("E_FX_REPORT_INVALID", f"fx_insert_report.{k}", "int", repr(fx_insert_report.get(k)), f"missing/invalid int {k}")
                    schema_ok = False
            for k in ("output_sha256", "profile_id"):
                if k not in fx_insert_report or not isinstance(fx_insert_report[k], str):
                    add_fx_err("E_FX_REPORT_INVALID", f"fx_insert_report.{k}", "str", repr(fx_insert_report.get(k)), f"missing/invalid str {k}")
                    schema_ok = False
            if "duration_diff_sec" not in fx_insert_report or not is_finite_num(fx_insert_report["duration_diff_sec"]):
                add_fx_err("E_FX_REPORT_INVALID", "fx_insert_report.duration_diff_sec", "finite number", repr(fx_insert_report.get("duration_diff_sec")), "missing/invalid duration_diff_sec")
                schema_ok = False

        if schema_ok:
            if fx_insert_report["plan_only"] is True:
                add_fx_err("E_FX_PLAN_ONLY_NOT_EXECUTED", "fx_insert_report.plan_only", False, True, "FX insertion was plan_only and not executed")
            if fx_insert_report["ok"] is not True or fx_insert_report["video_stream_ok"] is not True:
                add_fx_err("E_FX_INSERT_FAILED", "fx_insert_report.ok/video_stream_ok", {"ok": True, "video_stream_ok": True}, {"ok": fx_insert_report["ok"], "video_stream_ok": fx_insert_report["video_stream_ok"]}, "FX insert report failed or missing video stream")
            sha_val = fx_insert_report["output_sha256"].strip()
            dur_diff = float(fx_insert_report["duration_diff_sec"])
            if len(sha_val) != 64 or not math.isfinite(dur_diff) or dur_diff < 0.0 or dur_diff > 0.2:
                add_fx_err("E_FX_OUTPUT_INVALID", "fx_insert_report.output_sha256/duration_diff_sec", "non-empty sha256 & 0<=diff<=0.2", {"output_sha256": sha_val, "duration_diff_sec": dur_diff}, "invalid SHA-256 or duration drift")
            if fx_insert_report["safe_zone_ok"] is not True or bool(fx_insert_report.get("safe_zone_violations")):
                add_fx_err("E_FX_SAFE_ZONE_VIOLATION", "fx_insert_report.safe_zone_ok", True, {"safe_zone_ok": fx_insert_report["safe_zone_ok"], "violations": fx_insert_report.get("safe_zone_violations")}, "FX overlay violates safe zone")
            planned_cnt = int(fx_insert_report["planned_count"])
            inserted_cnt = int(fx_insert_report["inserted_count"])
            from engines.video_editing.src.fx_engine import verify_fx_report_files
            try:
                verify_fx_report_files(fx_insert_report, fx_plan)
            except (KeyError, OSError, TypeError, ValueError, RuntimeError) as exc:
                add_fx_err("E_FX_CLIP_EVIDENCE", "fx_insert_report.resolutions_verified", "verified clips",
                           str(exc), "Missing, stale or incomplete FX evidence")
            if planned_cnt < 0 or inserted_cnt != planned_cnt:
                add_fx_err("E_FX_NOT_INSERTED", "fx_insert_report.inserted_count", f">={planned_cnt}", {"planned_count": planned_cnt, "inserted_count": inserted_cnt}, "FX clips planned but not inserted")
            if fx_insert_report["profile_id"] != prof["profile_id"]:
                add_fx_err("E_FX_PROFILE_MISMATCH", "fx_insert_report.profile_id", prof["profile_id"], fx_insert_report["profile_id"], "fx_insert_report profile_id mismatch")
            if fx_plan is not None:
                expected_enabled = int(fx_plan.get("fx_enabled_count", 0))
                if planned_cnt != expected_enabled:
                    add_fx_err("E_FX_PLAN_MISMATCH", "fx_insert_report.planned_count", f">={expected_enabled}", planned_cnt, "fx_insert_report planned_count < fx_plan fx_enabled_count")

    if not checks_run:
        drifts.append({
            "code": "E_NO_ARTIFACTS_PROVIDED",
            "stage": "audit",
            "field": "artifacts",
            "expected": ">=1 artifact JSON",
            "actual": 0,
            "detail": "Provide at least one stage artifact JSON to audit",
        })

    p0_items = [d for d in drifts if d.get("severity") == "P0"]
    p0_count = len(p0_items)
    audit_verdict = "REJECT" if p0_count > 0 else ("PASS" if len(drifts) == 0 else "REPAIR_REQUIRED")

    report = {
        "ok": len(drifts) == 0,
        "verdict": audit_verdict,
        "profile_id": prof["profile_id"],
        "checks_run": checks_run,
        "profile_version": prof["version"],
        "evidence_complete": complete_evidence,
        "drift_count": len(drifts),
        "p0_count": p0_count,
        "p0_codes": sorted({str(d.get("code") or "") for d in p0_items}),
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
    min_score: Optional[float] = None,
    max_rounds: Optional[int] = None,
    out_path: Optional[Path] = None,
    profile_dir: Optional[Path] = None,
    dna_audit: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    reviews = scores_payload.get("reviews")
    if not isinstance(reviews, list) or not reviews:
        raise ValueError("scores JSON must contain a non-empty 'reviews' list.")

    qa_pol: Dict[str, Any] = {}
    if profile_dir is not None:
        eg_fp = _resolve_public_dir(profile_dir) / "edit_grammar.json"
        if eg_fp.exists():
            qa_pol = dict(json.loads(eg_fp.read_text(encoding="utf-8")).get("qa_and_delivery_policy") or {})

    eff_min_score = float(min_score if min_score is not None else qa_pol.get("review_min_score", 90.0))
    eff_max_rounds = int(max_rounds if max_rounds is not None else qa_pol.get("review_max_rounds", 3))

    if not 0 <= eff_min_score <= 100 or eff_max_rounds < 1 or round_num < 1:
        raise ValueError("Invalid review score or round range")

    totals: List[float] = []
    total_p0 = 0
    low_reviewers: List[Dict[str, Any]] = []
    action_items: List[str] = []

    identities = set()
    for idx, rev in enumerate(reviews, start=1):
        if not isinstance(rev, dict) or type(rev.get("total_score")) not in (int, float):
            raise ValueError("Expected numeric reviewer score")
        if type(rev.get("p0_count", 0)) is not int or rev.get("p0_count", 0) < 0:
            raise ValueError("Invalid P0 count")
        if isinstance(rev.get("reviewer"), str) and rev["reviewer"].strip():
            identities.add(rev["reviewer"].strip().casefold())
        rid = str(rev.get("reviewer") or f"reviewer_{idx}")
        sc = float(rev.get("total_score", 0.0))
        if not math.isfinite(sc) or not 0 <= sc <= 100:
            raise ValueError("Reviewer score must be in [0, 100]")
        rev_p0_list = list(rev.get("p0_issues") or [])
        p0 = max(int(rev.get("p0_count", 0)), len(rev_p0_list))
        totals.append(sc)
        total_p0 += p0
        if sc < eff_min_score or p0 > 0:
            low_reviewers.append({"reviewer": rid, "score": sc, "p0_count": p0})
            for iss in (rev.get("issues") or []):
                action_items.append(f"[{rid}] {iss}")
            for p0_iss in rev_p0_list:
                action_items.append(f"[{rid}][P0] {p0_iss}")

    for p0_top in (scores_payload.get("p0_issues") or []):
        total_p0 += 1
        action_items.append(f"[P0] {p0_top}")

    eff_dna_audit = dna_audit if dna_audit is not None else scores_payload.get("dna_audit")
    if isinstance(eff_dna_audit, dict):
        audit_p0_drifts = [d for d in (eff_dna_audit.get("drifts") or []) if isinstance(d, dict) and d.get("severity") == "P0"]
        audit_p0_cnt = max(int(eff_dna_audit.get("p0_count", 0)), len(audit_p0_drifts))
        total_p0 += audit_p0_cnt
        for d in audit_p0_drifts:
            action_items.append(f"[dna_audit][P0][{d.get('code')}] {d.get('detail')}")

    requirements = []
    if qa_pol.get("require_dual_independent_multimodal_review") and len(identities) < 2:
        requirements.append("Two independently identified reviewers required")
    if qa_pol.get("require_4d_source_evidence"):
        if not isinstance(eff_dna_audit, dict) or eff_dna_audit.get("evidence_complete") is not True:
            requirements.append("Complete four-dimensional source evidence required")
    if eff_dna_audit is not None:
        if not isinstance(eff_dna_audit, dict) or eff_dna_audit.get("ok") is not True or eff_dna_audit.get("verdict") != "PASS":
            requirements.append("Resolve the DNA audit before delivery")
        elif profile_dir is not None:
            profile = _load_profile(profile_dir)["profile"]
            if (eff_dna_audit.get("profile_id") != profile["profile_id"]
                    or eff_dna_audit.get("profile_version", profile["version"]) != profile["version"]):
                requirements.append("Audit belongs to a different profile or version")
    if profile_dir is not None:
        profile = _load_profile(profile_dir)["profile"]
        if any(r.get("profile_id", profile["profile_id"]) != profile["profile_id"] or
               r.get("profile_version", profile["version"]) != profile["version"]
               for r in [scores_payload, *reviews]):
            requirements.append("Reviewer target differs from this profile or version")
    action_items.extend(requirements)
    avg_score = round(sum(totals) / len(totals), 2)
    min_actual = min(totals)
    p0_veto = total_p0 > 0
    passed = (avg_score >= eff_min_score) and (min_actual >= eff_min_score) and not p0_veto and not requirements

    if p0_veto:
        verdict = "REJECT"
        repair_ticket = {
            "schema_version": "1.1",
            "round_num": round_num,
            "max_rounds": eff_max_rounds,
            "verdict": verdict,
            "p0_veto": True,
            "avg_score": avg_score,
            "min_score_required": eff_min_score,
            "total_p0": total_p0,
            "low_reviewers": low_reviewers,
            "action_items": action_items or ["P0 gate violation detected; verdict forced to REJECT until all P0 blockers are resolved."],
        }
    elif passed:
        verdict = "PASS"
        repair_ticket = None
    elif round_num >= eff_max_rounds:
        verdict = "ESCALATE_TO_OWNER"
        repair_ticket = {
            "schema_version": "1.1",
            "round_num": round_num,
            "max_rounds": eff_max_rounds,
            "verdict": verdict,
            "p0_veto": False,
            "avg_score": avg_score,
            "min_score_required": eff_min_score,
            "total_p0": total_p0,
            "low_reviewers": low_reviewers,
            "action_items": action_items or [f"Reached max {eff_max_rounds} rounds without passing threshold; escalating to creator."],
        }
    else:
        verdict = "REPAIR_REQUIRED"
        repair_ticket = {
            "schema_version": "1.1",
            "round_num": round_num,
            "max_rounds": eff_max_rounds,
            "verdict": verdict,
            "p0_veto": False,
            "avg_score": avg_score,
            "min_score_required": eff_min_score,
            "total_p0": total_p0,
            "low_reviewers": low_reviewers,
            "action_items": action_items or ["Apply surgical fixes on failing dimensions while freezing passing segments."],
        }

    result = {
        "ok": passed,
        "verdict": verdict,
        "p0_veto": p0_veto,
        "round_num": round_num,
        "max_rounds": eff_max_rounds,
        "min_score_required": eff_min_score,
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
