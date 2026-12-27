"""Shotlist planner, 5-gate validator, TREATMENT.md writer, and offline HTML storyboard renderer."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engines.script_style.src.cues import bind_cues, parse_script
from . import boards
from .evidence import duplicated_images, has_media, recording, requires_capture, resolve_assets, shot_duration

ENGINE_ROOT = Path(__file__).resolve().parents[1]
I18N_DIR = ENGINE_ROOT / "presets" / "i18n"
THEME_DEFAULTS_PATH = ENGINE_ROOT / "presets" / "theme_defaults.json"

VALID_VISUAL_KINDS = {
    "motion_card", "screencast", "pagecam_evidence", "before_after",
    "terminal_gate", "audio_wave_stage", "outro_card", "avatar_full_open",
}
STATIC_KINDS = {"static_text_card", "still_image"}
ALLOWED_KINDS = VALID_VISUAL_KINDS | STATIC_KINDS

REAL_MEDIA_MEDIUMS = {
    "real_ai_video",
    "real_ai_image",
    "real_screencast",
    "real_webpage_capture",
    "real_before_after_media",
    "real_camera_footage",
    "real_audio_waveform",
}
SAAS_TEXT_CARD_MEDIUMS = {"saas_text_card", "static_text_card", "text_card", "bullet_card"}
MOCK_UI_MEDIUMS = {"mock_ui_demo", "mock_ui", "fake_ui_demo"}
PLACEHOLDER_BRIEFS = {"", "tbd", "todo", "n/a", "na", "none", "null", "placeholder", "...", "-"}
VALID_ASSET_GAP_TYPES = {
    "ai_video_generation",
    "ai_image_generation",
    "real_browser_recording",
    "screen_capture",
    "real_camera_footage",
    "audio_sample",
    "reference_document",
    "custom",
}
_ASSET_GAP_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_GAP_TYPES = {"real_ai_video": "ai_video_generation", "real_ai_image": "ai_image_generation",
              "real_screencast": "real_browser_recording", "real_webpage_capture": "screen_capture",
              "real_camera_footage": "real_camera_footage", "real_audio_waveform": "audio_sample"}

_VISUAL_KIND_TO_DEFAULT_MEDIUM = {
    "screencast": "real_screencast",
    "pagecam_evidence": "real_webpage_capture",
    "before_after": "real_before_after_media",
    "terminal_gate": "real_screencast",
    "audio_wave_stage": "real_audio_waveform",
    "avatar_full_open": "real_camera_footage",
    "outro_card": "kinetic_title_card",
    "static_text_card": "saas_text_card",
    "still_image": "real_ai_image",
    "motion_card": "saas_text_card",
}

_VISUAL_KIND_CANDIDATE_MEDIUMS: Dict[str, List[str]] = {
    "avatar_full_open": ["real_camera_footage", "real_ai_video"],
    "audio_wave_stage": ["real_audio_waveform"],
    "before_after": ["real_before_after_media", "loupe_annotation", "real_ai_image", "real_screencast"],
    "pagecam_evidence": ["real_webpage_capture", "real_screencast", "loupe_annotation", "real_before_after_media"],
    "screencast": ["real_screencast", "real_webpage_capture", "loupe_annotation", "real_before_after_media"],
    "terminal_gate": ["real_screencast", "real_webpage_capture", "bespoke_kinetic_diagram", "real_before_after_media"],
    "outro_card": ["kinetic_title_card", "real_ai_image", "real_screencast"],
    "motion_card": [
        "real_ai_video",
        "real_ai_image",
        "bespoke_kinetic_diagram",
        "filmstrip_relay",
        "real_screencast",
        "loupe_annotation",
    ],
}

_FALLBACK_MEDIUM_POOL: List[str] = [
    "real_ai_video",
    "real_ai_image",
    "real_screencast",
    "real_webpage_capture",
    "real_before_after_media",
    "loupe_annotation",
    "filmstrip_relay",
    "bespoke_kinetic_diagram",
    "kinetic_title_card",
]

def _load_theme_defaults() -> Dict[str, Any]:
    return json.loads(THEME_DEFAULTS_PATH.read_text(encoding="utf-8"))


def _load_i18n(language: Optional[str]) -> Dict[str, Any]:
    lang = str(language or "").strip()
    candidates = []
    if lang:
        candidates.append(I18N_DIR / f"{lang}.json")
        if lang.lower().startswith("zh") or lang.lower() == "bilingual":
            candidates.append(I18N_DIR / "zh-CN.json")
        elif lang.lower().startswith("en"):
            candidates.append(I18N_DIR / "en-US.json")
    candidates.append(I18N_DIR / "en-US.json")
    for fp in candidates:
        if fp.is_file():
            return json.loads(fp.read_text(encoding="utf-8"))
    return {}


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


def validate_title_against_grammar(
    title: str,
    channel_dna: Dict[str, Any],
    platform: Optional[str] = None,
) -> Dict[str, Any]:
    """Check candidate title against channel_dna.title_grammar (when configured)."""
    tg = channel_dna.get("title_grammar") if isinstance(channel_dna.get("title_grammar"), dict) else {}
    plats = channel_dna.get("platforms") or []
    eff_plat = (platform or (str(plats[0]["platform"]) if plats and isinstance(plats[0], dict) else "default")).lower()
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
        if isinstance(pmc, dict) and eff_plat in pmc:
            cap = int(pmc[eff_plat])
            if length > cap:
                issues.append(f"title length {length} > platform_max_chars[{eff_plat}] {cap}")
    return {
        "ok": len(issues) == 0,
        "title": clean,
        "platform": eff_plat,
        "length": length,
        "issues": issues,
    }


def _match_any_kw(text: str, keywords: List[str]) -> bool:
    low = text.lower()
    for kw in keywords:
        s = str(kw)
        if not s:
            continue
        if (s.lower() in low) if s.isascii() else (s in text):
            return True
    return False


def _infer_fx_tag(idx: int, total: int, line: str, vkind: str, i18n: Dict[str, Any]) -> str:
    if idx == 0:
        return "hook"
    if idx == total - 1 or vkind == "outro_card":
        return "summary"
    kw_map = i18n.get("fx_tag_keywords") or {}
    if vkind == "before_after" or _match_any_kw(line, kw_map.get("contrast") or []):
        return "contrast"
    if _match_any_kw(line, kw_map.get("warning") or []):
        return "warning"
    if _match_any_kw(line, kw_map.get("metric") or []):
        return "metric"
    if vkind in {"screencast", "pagecam_evidence", "terminal_gate"} or _match_any_kw(line, kw_map.get("walkthrough") or []):
        return "walkthrough"
    return "step"


def _choose_visual_kind(
    idx: int,
    total: int,
    line: str,
    has_pause_play: bool,
    avatar_mode: str,
    i18n: Dict[str, Any],
    forbid_code_and_dark_terminal: bool = False,
) -> str:
    if has_pause_play:
        return "audio_wave_stage"
    if idx == 0:
        return "avatar_full_open" if avatar_mode == "hybrid_restrained" else "motion_card"
    if idx == total - 1:
        return "outro_card"
    kw_map = i18n.get("visual_kind_keywords") or {}
    if _match_any_kw(line, kw_map.get("terminal_gate") or []):
        return "screencast" if forbid_code_and_dark_terminal else "terminal_gate"
    if _match_any_kw(line, kw_map.get("before_after") or []):
        return "before_after"
    if _match_any_kw(line, kw_map.get("pagecam_evidence") or []):
        return "pagecam_evidence"
    if _match_any_kw(line, kw_map.get("screencast") or []):
        return "screencast"
    return "motion_card"


def _resolve_section_label(
    shot: Dict[str, Any],
    idx: int,
    total: int,
    chapter_taxonomy: Optional[Dict[str, Any]],
    i18n: Dict[str, Any],
) -> str:
    explicit = str(
        shot.get("section_label")
        or shot.get("skill_label")
        or shot.get("chapter_label")
        or shot.get("skill_scope_hud")
        or ""
    ).strip()
    if explicit:
        return explicit

    text = str(shot.get("narration_excerpt") or "")
    if isinstance(chapter_taxonomy, dict) and chapter_taxonomy:
        for label, meta in chapter_taxonomy.items():
            if isinstance(meta, dict) and _match_any_kw(text, meta.get("keywords") or []):
                return str(label)

    phase = str(shot.get("phase") or "body")
    phase_labels = i18n.get("phase_labels") or {}
    if idx == 0 or phase == "hook":
        return str(phase_labels.get("hook", "Hook"))
    if idx == total - 1 or phase == "outro" or str(shot.get("visual_kind") or "") == "outro_card":
        return str(phase_labels.get("outro", "Outro"))
    if phase == "insert" or str(shot.get("visual_kind") or "") == "audio_wave_stage":
        return str(phase_labels.get("insert", "Insert"))
    return str(phase_labels.get("body", "Body"))


def _resolve_shot_medium(shot: Dict[str, Any]) -> str:
    explicit = str(shot.get("visual_medium") or "").strip()
    if explicit:
        return explicit
    vkind = str(shot.get("visual_kind") or "").strip()
    return _VISUAL_KIND_TO_DEFAULT_MEDIUM.get(vkind, "saas_text_card")


def _is_brief_missing_or_placeholder(brief: Any) -> bool:
    s = str(brief or "").strip()
    if s.lower() in PLACEHOLDER_BRIEFS:
        return True
    compact = re.sub(r"\s+", "", s)
    return len(compact) < 4


def compute_shotlist_media_metrics(
    shotlist: Dict[str, Any],
    asset_manifest: Optional[Dict[str, Any]] = None,
    *, workbench: bool = False,
) -> Dict[str, Any]:
    """Compute duration-weighted real-media, diversity, monotony, brief, and P0 gap metrics."""
    shots = list(shotlist.get("shots") or [])
    total_dur = 0.0
    real_dur = planned_real = previous = 0.0
    bound, unfulfilled_p0 = resolve_assets(shotlist, asset_manifest, workbench=workbench)
    invalid = []
    seen_shot_ids = set()
    verified = []
    saas_dur = 0.0
    medium_durs: Dict[str, float] = {}
    max_consec = 0
    cur_consec = 0
    prev_medium: Optional[str] = None
    missing_brief_shots: List[str] = []
    mock_ui_shots: List[str] = []

    for idx, s in enumerate(shots):
        sid = str(s.get("shot_id") or f"S{idx + 1:02d}")
        eff_dur, previous, valid_time = shot_duration(s, previous)
        if not valid_time or sid in seen_shot_ids:
            invalid.append(sid)
        seen_shot_ids.add(sid)
        total_dur += eff_dur

        medium = _resolve_shot_medium(s)
        medium_durs[medium] = medium_durs.get(medium, 0.0) + eff_dur

        if medium == prev_medium:
            cur_consec += 1
        else:
            prev_medium = medium
            cur_consec = 1
        if cur_consec > max_consec:
            max_consec = cur_consec

        if medium not in MOCK_UI_MEDIUMS and s.get("is_mock_ui") is not True:
            if medium in REAL_MEDIA_MEDIUMS or medium.startswith("real_") or s.get("planned_real_media"):
                planned_real += eff_dur
            item = bound.get(sid, {})
            verified_media = recording(s, item) if workbench else has_media(item, medium)
            if medium not in SAAS_TEXT_CARD_MEDIUMS and verified_media:
                verified.append(sid)
                real_dur += eff_dur

        is_saas = (
            bool(s["is_saas_text_card"])
            if isinstance(s.get("is_saas_text_card"), bool)
            else (medium in SAAS_TEXT_CARD_MEDIUMS)
        )
        if is_saas:
            saas_dur += eff_dur

        if medium in MOCK_UI_MEDIUMS or s.get("is_mock_ui") is True:
            mock_ui_shots.append(sid)

        if _is_brief_missing_or_placeholder(s.get("bespoke_motion_brief")):
            missing_brief_shots.append(sid)

    denom = max(1e-9, total_dur)
    dominant_medium = None
    max_single_ratio = 0.0
    for med, mdur in medium_durs.items():
        r = mdur / denom
        if r > max_single_ratio:
            max_single_ratio = r
            dominant_medium = med

    declared = shotlist.get("total_duration_sec", previous)
    if (not shots or type(declared) not in (float, int)
            or not math.isclose(declared, previous, abs_tol=0.001)):
        invalid.append("total_duration_sec")
    board = (asset_manifest or {}).get("copyboard_path") or shotlist.get("copyboard_path")
    board_ok = False
    if isinstance(board, (str, Path)) and board:
        try:
            page = Path(board).read_text(encoding="utf-8")
            board_ok = boards.matches_assignments(page, shotlist.get("asset_gap_list", []))
        except (OSError, UnicodeError, ValueError):
            pass

    return {
        "shot_count": len(shots),
        "total_duration_sec": round(total_dur, 6),
        "invalid_timeline_shots": invalid,
        "duplicate_generated_images": duplicated_images(shots, bound),
        "verified_real_media_shots": verified,
        "planned_real_media_ratio": planned_real / denom,
        "copyboard_verified": board_ok,
        "real_media_ratio": real_dur / denom,
        "saas_text_card_ratio": saas_dur / denom,
        "max_single_visual_medium_ratio": max_single_ratio,
        "dominant_visual_medium": dominant_medium,
        "distinct_visual_media_count": len(medium_durs),
        "medium_distribution": {k: round(v / denom, 4) for k, v in sorted(medium_durs.items())},
        "max_consecutive_same_medium": max_consec,
        "missing_bespoke_brief_shots": missing_brief_shots,
        "missing_bespoke_brief_count": len(missing_brief_shots),
        "mock_ui_demo_shots": mock_ui_shots,
        "mock_ui_demo_count": len(mock_ui_shots),
        "unfulfilled_p0_asset_gaps": unfulfilled_p0,
        "unfulfilled_p0_asset_gaps_count": len(unfulfilled_p0),
    }


def evaluate_media_gate(shotlist: dict, vis_auth: dict, bespoke: dict, asset_manifest=None,
                        *, planning: bool = False, bespoke_enabled: bool = False, workbench: bool = False) -> dict:
    """One policy evaluator for the director, editing and independent QA."""
    metrics = compute_shotlist_media_metrics(shotlist, asset_manifest=asset_manifest, workbench=workbench)
    if workbench:
        # An operation needs its own source. A global coverage percentage cannot replace it.
        capture_gaps = any(requires_capture(g) for g in metrics["unfulfilled_p0_asset_gaps"])
        vis_auth = {**vis_auth, "block_render_on_unfulfilled_p0_gaps": True,
                    "require_real_media_for_visual_topics": capture_gaps,
                    "forbid_mock_ui_as_real_demo": capture_gaps}
        vis_auth.pop("min_real_media_duration_ratio", None)
    enforced = bool(vis_auth or bespoke) or bespoke_enabled

    if not enforced:
        return {
            "ok": True,
            "enforced": False,
            "skipped": True,
            "code": "SKIPPED_NOT_IN_DNA",
            "verdict": "PASS",
            "p0_count": 0,
            "render_blocked": False,
            **metrics,
            "violations": [],
        }

    violations: List[Dict[str, Any]] = []
    advice = []

    def add_p0(code: str, field: str, expected: Any, actual: Any, detail: str) -> None:
        stylistic = workbench and field.startswith("bespoke_motion_policy.")
        target = advice if stylistic else violations
        target.append({
            "code": code,
            "severity": "advice" if stylistic else "P0",
            "field": field,
            "expected": expected,
            "actual": actual,
            "detail": detail,
        })

    block_p0_gaps = bool(vis_auth.get("block_render_on_unfulfilled_p0_gaps", False))
    render_blocked = False

    if metrics["invalid_timeline_shots"]:
        add_p0("E_INVALID_SHOT_TIMELINE", "duration_sec", "consistent finite endpoints",
               metrics["invalid_timeline_shots"], "Invalid or inconsistent shot timeline")
    if bespoke_enabled and metrics["duplicate_generated_images"]:
        add_p0("E_DUP_GENERATED_IMAGE", "generated_image", "distinct or explicitly reusable",
               metrics["duplicate_generated_images"], "Generated static image reused across shots")
    if vis_auth:
        if vis_auth.get("require_creator_copyboard_for_web_tools") and not planning:
            tools = [g for g in shotlist.get("asset_gap_list", []) if isinstance(g, dict) and g.get("tool_name")]
            if tools and not metrics["copyboard_verified"]:
                add_p0("E_MISSING_ASSET_COPYBOARD", "copyboard_path", "offline asset copyboard", None,
                       "Web capture requires an exported copyboard")
        req_real = bool(vis_auth.get("require_real_media_for_visual_topics", True))
        if req_real and ("min_real_media_duration_ratio" in vis_auth or vis_auth.get("require_real_media_for_visual_topics")):
            min_real = float(vis_auth.get("min_real_media_duration_ratio", 0))
            actual = metrics["planned_real_media_ratio" if planning else "real_media_ratio"]
            if actual < min_real or (min_real == 0 and actual == 0 and "min_real_media_duration_ratio" not in vis_auth):
                add_p0(
                    "E_MISSING_REQUIRED_REAL_MEDIA",
                    "visual_authenticity_policy.min_real_media_duration_ratio",
                    f">={min_real}",
                    actual,
                    f"real_media_ratio={actual:.3f} < DNA min {min_real:.3f}",
                )
        if bool(vis_auth.get("forbid_mock_ui_as_real_demo", False)) and metrics["mock_ui_demo_shots"]:
            add_p0(
                "E_MOCK_UI_AS_REAL_DEMO",
                "visual_authenticity_policy.forbid_mock_ui_as_real_demo",
                0,
                metrics["mock_ui_demo_shots"],
                f"mock UI demo forbidden by DNA on shots {metrics['mock_ui_demo_shots']}",
            )
        if not planning and block_p0_gaps and metrics["unfulfilled_p0_asset_gaps"]:
            render_blocked = True
            gap_ids = [
                str(g.get("gap_id") or g.get("shot_id") or "P0_GAP")
                for g in metrics["unfulfilled_p0_asset_gaps"]
                if isinstance(g, dict)
            ]
            add_p0(
                "E_UNFULFILLED_P0_ASSET_GAP",
                "visual_authenticity_policy.block_render_on_unfulfilled_p0_gaps",
                [],
                gap_ids,
                f"unfulfilled P0 asset gaps block render: {gap_ids}",
            )

    shot_count = int(metrics["shot_count"])
    if bespoke:
        if "max_saas_text_card_ratio" in bespoke:
            max_saas = float(bespoke["max_saas_text_card_ratio"])
            if metrics["saas_text_card_ratio"] > max_saas + 1e-9:
                add_p0(
                    "E_SINGLE_TEMPLATE_MONOTONY",
                    "bespoke_motion_policy.max_saas_text_card_ratio",
                    f"<={max_saas}",
                    metrics["saas_text_card_ratio"],
                    f"saas_text_card_ratio={metrics['saas_text_card_ratio']:.3f} > DNA max {max_saas:.3f}",
                )
        if "max_single_visual_medium_ratio" in bespoke and shot_count >= 3:
            max_single = float(bespoke["max_single_visual_medium_ratio"])
            if metrics["max_single_visual_medium_ratio"] > max_single + 1e-9:
                add_p0(
                    "E_SINGLE_TEMPLATE_MONOTONY",
                    "bespoke_motion_policy.max_single_visual_medium_ratio",
                    f"<={max_single}",
                    metrics["max_single_visual_medium_ratio"],
                    f"max_single_visual_medium_ratio={metrics['max_single_visual_medium_ratio']:.3f} "
                    f"({metrics['dominant_visual_medium']}) > DNA max {max_single:.3f}",
                )
        if "min_distinct_visual_media" in bespoke and shot_count >= 2:
            eff_min = min(int(bespoke["min_distinct_visual_media"]), shot_count)
            if metrics["distinct_visual_media_count"] < eff_min:
                add_p0(
                    "E_SINGLE_TEMPLATE_MONOTONY",
                    "bespoke_motion_policy.min_distinct_visual_media",
                    f">={eff_min}",
                    metrics["distinct_visual_media_count"],
                    f"distinct_visual_media_count={metrics['distinct_visual_media_count']} < required {eff_min}",
                )
        if "max_consecutive_same_medium" in bespoke:
            max_consec = int(bespoke["max_consecutive_same_medium"])
            if metrics["max_consecutive_same_medium"] > max_consec:
                add_p0(
                    "E_CONSECUTIVE_SAME_MEDIUM",
                    "bespoke_motion_policy.max_consecutive_same_medium",
                    f"<={max_consec}",
                    metrics["max_consecutive_same_medium"],
                    f"max_consecutive_same_medium={metrics['max_consecutive_same_medium']} > DNA max {max_consec}",
                )
        if bool(bespoke.get("require_line_driven_visual_brief", False)) and metrics["missing_bespoke_brief_shots"]:
            add_p0(
                "E_MISSING_BESPOKE_MOTION_BRIEF",
                "bespoke_motion_policy.require_line_driven_visual_brief",
                "non-empty bespoke_motion_brief on every shot",
                metrics["missing_bespoke_brief_shots"],
                f"missing or placeholder bespoke_motion_brief on shots {metrics['missing_bespoke_brief_shots']}",
            )

    p0_count = len(violations)
    return {
        "ok": p0_count == 0,
        "enforced": True,
        "skipped": False,
        "code": "PASS" if p0_count == 0 else violations[0]["code"],
        "verdict": "REJECT" if p0_count > 0 else "PASS",
        "p0_count": p0_count,
        "render_blocked": render_blocked or p0_count > 0,
        **metrics,
        "advice": advice,
        "violations": violations,
    }


def _build_bespoke_brief(medium: str, excerpt: str, i18n: Dict[str, Any]) -> str:
    templates = i18n.get("bespoke_brief_templates") or {}
    tpl = str(templates.get(medium) or templates.get("default") or "Line-driven visual for: {excerpt}")
    snippet = re.sub(r"\s+", " ", excerpt).strip()[:48]
    return tpl.format(excerpt=snippet or medium)


def _select_balanced_visual_medium(
    vkind: str,
    dur: float,
    total_dur_est: float,
    total_shots_est: int,
    medium_durs: Dict[str, float],
    prev_mediums: List[str],
    real_dur_so_far: float,
    vis_auth_policy: Optional[Dict[str, Any]],
    bespoke_policy: Optional[Dict[str, Any]],
    loop_flywheel: bool = False,
) -> str:
    max_consec = int((bespoke_policy or {}).get("max_consecutive_same_medium", 2))
    max_single_ratio = float((bespoke_policy or {}).get("max_single_visual_medium_ratio", 0.45))
    min_distinct = int((bespoke_policy or {}).get("min_distinct_visual_media", 4))
    eff_min_distinct = min(min_distinct, max(1, total_shots_est))
    min_real_ratio = float((vis_auth_policy or {}).get("min_real_media_duration_ratio", 0.55)) if vis_auth_policy else 0.0

    preferred = list(_VISUAL_KIND_CANDIDATE_MEDIUMS.get(vkind, ["real_ai_video", "bespoke_kinetic_diagram"]))
    if loop_flywheel and "bespoke_kinetic_diagram" in preferred:
        preferred.remove("bespoke_kinetic_diagram")
        preferred.insert(0, "bespoke_kinetic_diagram")
    elif loop_flywheel:
        preferred.insert(0, "bespoke_kinetic_diagram")

    candidates = list(dict.fromkeys(preferred + _FALLBACK_MEDIUM_POOL))
    denom = max(0.1, total_dur_est)
    need_real = (real_dur_so_far / denom) < (min_real_ratio + 0.05)
    need_new_medium = len(medium_durs) < eff_min_distinct

    best_cand = candidates[0]
    best_score = -1e9
    for idx, cand in enumerate(candidates):
        score = 100.0 - idx * 3.0
        # Avoid exceeding max_consecutive_same_medium
        consec_tail = 0
        for pm in reversed(prev_mediums):
            if pm == cand:
                consec_tail += 1
            else:
                break
        if consec_tail >= max_consec:
            score -= 500.0
        elif consec_tail > 0:
            score -= 12.0 * consec_tail

        # Avoid exceeding max_single_visual_medium_ratio when total_shots >= 3
        projected_ratio = (medium_durs.get(cand, 0.0) + dur) / denom
        if total_shots_est >= 3 and projected_ratio > max_single_ratio - 1e-6:
            score -= 220.0 + (projected_ratio - max_single_ratio) * 100.0

        # Reward unseen mediums until min_distinct is met
        if need_new_medium and cand not in medium_durs:
            score += 45.0

        # Reward real media when real_media_ratio needs headroom
        is_real = cand in REAL_MEDIA_MEDIUMS or cand.startswith("real_")
        if need_real:
            score += 35.0 if is_real else -20.0

        # Prefer under-used mediums slightly for balanced pacing
        score -= (medium_durs.get(cand, 0.0) / denom) * 25.0

        if score > best_score:
            best_score = score
            best_cand = cand
    return best_cand


def build_plan(
    profile_dir: Path,
    script_path: Path,
    audio_manifest_path: Optional[Path] = None,
    cues_path: Optional[Path] = None,
    mode: str = "review",
    open_mode: str = "profile",
    out_dir: Optional[Path] = None,
    title: Optional[str] = None,
    platform: Optional[str] = None,
) -> Dict[str, Any]:
    if mode not in {"review", "auto"}:
        raise ValueError(f"Unsupported director mode: {mode} (use review or auto)")
    if open_mode not in {"profile", "hybrid_restrained", "circle_only", "none", "talking_head", "full_host", "custom"}:
        raise ValueError(f"Unsupported open_mode: {open_mode}")

    ctx = _load_profile(profile_dir)
    bv = ctx["brand_visual"]
    eg = ctx["edit_grammar"]
    sd = ctx["style_dna"]
    prof = ctx["profile"]
    ch = ctx.get("channel_dna") or {}

    language = str(prof.get("language") or "en-US")
    i18n = _load_i18n(language)
    ui = i18n.get("ui") or {}
    loop_keywords = list(i18n.get("loop_keywords") or [])

    ap = dict(eg["avatar_policy"])
    motion_fx = dict(eg["motion_fx_profile"]) if isinstance(eg.get("motion_fx_profile"), dict) else None
    narrative_logic = dict(sd.get("narrative_logic") or {})
    layout_grammar = dict(eg["layout_grammar"]) if isinstance(eg.get("layout_grammar"), dict) else None
    card_surface_style = dict(bv["card_surface_style"]) if isinstance(bv.get("card_surface_style"), dict) else None
    chapter_taxonomy = dict(eg["chapter_taxonomy"]) if isinstance(eg.get("chapter_taxonomy"), dict) else None
    vis_auth_policy = dict(eg["visual_authenticity_policy"]) if isinstance(eg.get("visual_authenticity_policy"), dict) else None
    bespoke_policy = dict(eg["bespoke_motion_policy"]) if isinstance(eg.get("bespoke_motion_policy"), dict) else None
    track_bespoke_media = (vis_auth_policy is not None) or (bespoke_policy is not None)

    forbid_code_terminal = bool((layout_grammar or {}).get("forbid_code_and_dark_terminal", False))
    split_enabled = bool((layout_grammar or {}).get("split_theory_demo_enabled", False))
    split_ratios: Optional[List[float]] = None
    if layout_grammar and "split_left_ratio" in layout_grammar and "split_right_ratio" in layout_grammar:
        split_ratios = [float(layout_grammar["split_left_ratio"]), float(layout_grammar["split_right_ratio"])]
    max_zoom_scale = float(layout_grammar["max_zoom_scale"]) if (layout_grammar and "max_zoom_scale" in layout_grammar) else None
    media_fit_mode = str(layout_grammar["media_fit_mode"]) if (layout_grammar and "media_fit_mode" in layout_grammar) else None
    require_flywheel = bool((layout_grammar or {}).get("require_circular_flywheel_for_loop", False))
    hud_enabled = bool((layout_grammar or {}).get("skill_scope_hud_enabled", False))
    max_chars_per_card = int(card_surface_style["max_chars_per_card"]) if (card_surface_style and "max_chars_per_card" in card_surface_style) else None
    card_design_lang = str(card_surface_style["design_language"]) if (card_surface_style and "design_language" in card_surface_style) else None

    fx_target_ratio = float(motion_fx["fx_density_ratio"]) if (motion_fx and "fx_density_ratio" in motion_fx) else 0.0
    fx_tag_map = dict((motion_fx or {}).get("cue_tag_map") or {})
    hl_style = str((motion_fx or {}).get("highlight_style") or "none")
    tr_style = str((motion_fx or {}).get("transition_style") or "clean_cut")
    bgm_energy = str((motion_fx or {}).get("bgm_energy") or "none")

    profile_avatar_mode = str(ap["mode"])
    if profile_avatar_mode == "none" and open_mode not in {"profile", "none"}:
        raise ValueError("[E_AVATAR_FORBIDDEN_IN_NONE_MODE] edit_grammar.avatar_policy.mode == 'none' forbids avatar override.")
    avatar_mode = profile_avatar_mode if open_mode == "profile" else open_mode
    ap["mode"] = avatar_mode
    target_cps = float(sd["pacing"]["target_chars_per_sec"])

    plats = ch.get("platforms") or []
    eff_platform = (platform or (str(plats[0]["platform"]) if plats and isinstance(plats[0], dict) else "default")).lower()

    parsed = parse_script(script_path.read_text(encoding="utf-8-sig"))
    raw_lines = [p["text"] for p in parsed["paragraphs"]]
    external = json.loads(cues_path.read_text(encoding="utf-8")) if cues_path is not None else None
    if cues_path is not None and external is None:
        raise ValueError("Missing director cue sheet")
    cues_by_beat, standalone_inserts_after = bind_cues(parsed, external)
    insert_lengths = {}
    audio_beats = []
    if audio_manifest_path is not None:
        mf = json.loads(audio_manifest_path.read_text(encoding="utf-8"))
        audio_beats = mf.get("beats") or []
        from .timeline import bind_narration
        source_lines = raw_lines
        raw_lines, cues_by_beat, standalone_inserts_after, est_durations, insert_lengths, total_est = (
            bind_narration(source_lines, mf, cues_by_beat, standalone_inserts_after)
        )

    shots: List[Dict[str, Any]] = []
    cursor = 0.0
    total_lines = len(raw_lines)
    raw_full_open_sec = float(ap.get("fullscreen_open_sec", 0.0))
    insert_default_dur = float(eg.get("shot_rhythm", {}).get("avg_shot_sec", 3.0))
    standalone_count = sum(len(v) for v in standalone_inserts_after.values())
    if audio_manifest_path is None:
        min_beat_est = max(1.0, float(eg.get("shot_rhythm", {}).get("avg_shot_sec", 3.6)) * 0.6)
        est_durations = [
            max(round(min_beat_est, 2),
                round(len(re.sub(r"\s+", "", line)) / max(1.5, target_cps), 2))
            for line in raw_lines
        ]
        total_est = sum(est_durations) + insert_default_dur * standalone_count
    total_shots_est = total_lines + standalone_count
    planned_medium_durs: Dict[str, float] = {}
    planned_prev_mediums: List[str] = []
    planned_real_dur = 0.0

    avatar_time_used = 0.0
    avatar_budget = total_est * float(ap.get("max_ratio", 0.0)) if avatar_mode != "none" else 0.0
    full_open_sec = min(raw_full_open_sec, avatar_budget)
    host_budget = min(avatar_budget, total_est * float(ap.get("target_ratio", 0.0)))
    max_full_sec = float(ap.get("fullscreen_open_max_sec") or 0.0)

    custom_anchors = ap.get("circle_anchors_norm")
    circle_target_indices: set[int] = set()
    if avatar_mode == "circle_only" and total_lines >= 4:
        if isinstance(custom_anchors, list) and custom_anchors:
            circle_target_indices = {max(1, min(total_lines - 2, int(total_lines * float(a)))) for a in custom_anchors}
        elif total_lines >= 12:
            circle_target_indices = {max(1, int(total_lines * 0.22)), max(2, int(total_lines * 0.56)), min(total_lines - 2, int(total_lines * 0.85))}
        elif total_lines >= 7:
            circle_target_indices = {max(1, int(total_lines * 0.32)), min(total_lines - 2, int(total_lines * 0.72))}
        else:
            circle_target_indices = {max(1, total_lines // 2)}
    elif avatar_mode == "hybrid_restrained" and total_lines >= 2:
        circle_target_indices = {max(1, total_lines // 2)}

    if avatar_mode == "circle_only" and not circle_target_indices:
        circle_target_indices.add(total_lines // 2)

    def _emit_standalone_inserts(after_beat_num: int) -> None:
        nonlocal cursor, planned_real_dur
        for ins in standalone_inserts_after.get(after_beat_num, []):
            dur_ins = round(insert_lengths.get(after_beat_num, insert_default_dur), 6)
            ts_ins = round(cursor, 6)
            te_ins = round(cursor + dur_ins, 6)
            cursor = te_ins
            ins_excerpt = str(ins.get("text") or "PAUSE_CLICK_PLAY")[:120]
            ins_entry: Dict[str, Any] = {
                "shot_id": f"S{len(shots) + 1:02d}",
                "phase": "insert",
                "t_start": ts_ins,
                "t_end": te_ins,
                "duration_sec": dur_ins,
                "visual_kind": "audio_wave_stage",
                "is_static": False,
                "narration_excerpt": ins_excerpt,
                "viewer_gain": str(ui.get("viewer_gain_insert", "Audio insert comparison on clean waveform stage")),
                "relevance_proof": "standalone_audio_insert_cue",
                "avatar_role": "none",
                "avatar_sec": 0.0,
                "bottom_caption_layers": 0,
                "caption_policy": "pure_listen_zero_caption",
                "is_decorative_waveform": False,
                "fx_tag": "metric",
                "fx_enabled": True,
                "fx_recipe": fx_tag_map.get("metric", "audio_wave_focus"),
                "highlight_style": hl_style,
                "transition": tr_style,
                "bgm_energy": bgm_energy,
            }
            if track_bespoke_media:
                ins_med = "real_audio_waveform"
                ins_entry["visual_medium"] = ins_med
                ins_entry["planned_real_media"] = True
                ins_entry["is_real_media"] = False
                ins_entry["bespoke_motion_brief"] = _build_bespoke_brief(ins_med, ins_excerpt, i18n)
                planned_medium_durs[ins_med] = planned_medium_durs.get(ins_med, 0.0) + dur_ins
                planned_prev_mediums.append(ins_med)
                planned_real_dur += dur_ins
            shots.append(ins_entry)

    _emit_standalone_inserts(0)
    fx_enabled_indices: set[int] = set()
    if motion_fx is not None and fx_target_ratio > 0:
        fx_target_count = max(1, min(total_lines, round(total_lines * fx_target_ratio)))
        scored_fx_priority: List[Tuple[int, int]] = []
        for idx, raw_line in enumerate(raw_lines):
            clean_line = raw_line
            vkind_est = _choose_visual_kind(
                idx, total_lines, clean_line,
                any(c.get("action_type") == "audio_insert" for c in cues_by_beat.get(idx + 1, [])), avatar_mode,
                i18n, forbid_code_and_dark_terminal=forbid_code_terminal,
            )
            tag = _infer_fx_tag(idx, total_lines, clean_line, vkind_est, i18n)
            prio = {"hook": 100, "contrast": 80, "metric": 75, "warning": 70, "walkthrough": 65, "summary": 60, "step": 30}.get(tag, 20)
            scored_fx_priority.append((-prio, idx))
        scored_fx_priority.sort()
        fx_enabled_indices = {idx for _, idx in scored_fx_priority[:fx_target_count]}

    for idx, raw_line in enumerate(raw_lines):
        clean_line = raw_line
        beat_cues = cues_by_beat.get(idx + 1, [])
        has_pause_play = any(c.get("action_type") == "audio_insert" for c in beat_cues)
        dur = round(est_durations[idx], 6)
        t_start = round(cursor, 6)
        if audio_beats and (idx or 0 in insert_lengths):
            t_start = float(audio_beats[idx]["start_s"])
        t_end = round(t_start + dur, 6)
        cursor = t_end

        vkind = _choose_visual_kind(
            idx, total_lines, clean_line, has_pause_play, avatar_mode,
            i18n, forbid_code_and_dark_terminal=forbid_code_terminal,
        )
        phase = "hook" if idx == 0 else ("outro" if idx == total_lines - 1 else "body")
        fx_tag = _infer_fx_tag(idx, total_lines, clean_line, vkind, i18n)
        fx_on = (idx in fx_enabled_indices) or has_pause_play
        fx_recipe = fx_tag_map.get(fx_tag, "clean_hold") if fx_on else "none"

        shot_avatar_role = "none"
        avatar_sec = 0.0
        remaining = max(0.0, avatar_budget - avatar_time_used)
        if not has_pause_play and remaining > 0:
            if avatar_mode in {"talking_head", "full_host", "custom"}:
                available = min(dur, max(0.0, host_budget - avatar_time_used))
                if max_full_sec > 0:
                    shot_avatar_role, avatar_sec = "full_open", min(available, max_full_sec)
                elif ap.get("circle_pip_enabled"):
                    shot_avatar_role, avatar_sec = "round_corner", available
            elif avatar_mode == "hybrid_restrained" and idx == 0:
                shot_avatar_role, avatar_sec = "full_open", min(dur, full_open_sec)
            elif idx in circle_target_indices and ap.get("circle_pip_enabled"):
                shot_avatar_role, avatar_sec = "round_corner", min(dur, remaining, host_budget)
        avatar_sec = math.floor((avatar_sec + 1e-9) * 1000) / 1000
        if avatar_sec <= 0:
            shot_avatar_role = "none"
        avatar_time_used += avatar_sec

        if vkind == "avatar_full_open" and shot_avatar_role != "full_open":
            vkind = "motion_card"

        is_demo_shot = vkind in {"screencast", "pagecam_evidence"}
        is_loop_beat = _match_any_kw(clean_line, loop_keywords)
        gain_text = (
            str(ui.get("viewer_gain_hook", "Establish hook at 0s"))
            if phase == "hook"
            else str(ui.get("viewer_gain_body_fmt", "Beat #{n} core visual proof")).format(n=idx + 1)
        )
        shot_entry: Dict[str, Any] = {
            "shot_id": f"S{len(shots) + 1:02d}",
            "phase": phase,
            "t_start": t_start,
            "t_end": t_end,
            "duration_sec": dur,
            "visual_kind": vkind,
            "is_static": vkind in STATIC_KINDS,
            "narration_excerpt": clean_line[:120],
            "viewer_gain": gain_text,
            "relevance_proof": "anchored_to_spoken_beat",
            "avatar_role": shot_avatar_role,
            "avatar_sec": avatar_sec,
            "bottom_caption_layers": 0 if has_pause_play else 1,
            "caption_policy": "pure_listen_zero_caption" if has_pause_play else "concise_single_line",
            "is_decorative_waveform": False,
            "fx_tag": fx_tag,
            "fx_enabled": fx_on,
            "fx_recipe": fx_recipe,
            "highlight_style": hl_style if fx_on else "none",
            "transition": tr_style,
            "bgm_energy": bgm_energy,
            "layout_mode": "split_theory_demo" if (split_enabled and is_demo_shot) else "full_frame",
        }
        if audio_beats:
            beat = audio_beats[idx]
            shot_entry.update(audio_beat_id=beat.get("id", f"B{idx + 1:02d}"),
                              source_line=beat.get("source_line", idx + 1),
                              narration_start_s=beat["start_s"], narration_end_s=beat["end_s"])
        if media_fit_mode is not None:
            shot_entry["media_fit_mode"] = media_fit_mode
        if max_zoom_scale is not None:
            shot_entry["max_zoom_scale"] = max_zoom_scale
        if max_chars_per_card is not None:
            shot_entry["card_max_chars"] = max_chars_per_card
        if card_design_lang is not None:
            shot_entry["card_design_language"] = card_design_lang
        if split_enabled and is_demo_shot and split_ratios is not None:
            shot_entry["split_ratios"] = list(split_ratios)
        if is_loop_beat and require_flywheel:
            shot_entry["loop_visual_hint"] = "circular_flywheel"
        if hud_enabled:
            shot_entry["skill_scope_hud"] = _resolve_section_label(shot_entry, idx, total_lines, chapter_taxonomy, i18n)
        if track_bespoke_media:
            chosen_medium = _select_balanced_visual_medium(
                vkind,
                dur,
                total_est,
                total_shots_est,
                planned_medium_durs,
                planned_prev_mediums,
                planned_real_dur,
                vis_auth_policy,
                bespoke_policy,
                loop_flywheel=(is_loop_beat and require_flywheel),
            )
            is_real_med = chosen_medium in REAL_MEDIA_MEDIUMS or chosen_medium.startswith("real_")
            shot_entry["visual_medium"] = chosen_medium
            shot_entry["planned_real_media"] = is_real_med
            shot_entry["is_real_media"] = False
            shot_entry["bespoke_motion_brief"] = _build_bespoke_brief(chosen_medium, clean_line, i18n)
            planned_medium_durs[chosen_medium] = planned_medium_durs.get(chosen_medium, 0.0) + dur
            planned_prev_mediums.append(chosen_medium)
            if is_real_med:
                planned_real_dur += dur
        shots.append(shot_entry)
        _emit_standalone_inserts(idx + 1)

    fx_enabled_count = sum(1 for s in shots if s.get("fx_enabled"))
    actual_fx_ratio = round(fx_enabled_count / max(1, len(shots)), 3)
    title_check = validate_title_against_grammar(title, ch, platform=eff_platform) if title else None

    avoid_openings = list((sd.get("deai_rules") or {}).get("avoid_openings") or [])
    shotlist: Dict[str, Any] = {
        "schema_version": "1.2.2",
        "director_version": "2.6",
        "mode": mode,
        "profile_id": prof["profile_id"],
        "language": language,
        "avoid_openings": avoid_openings,
        "shot_rhythm": dict(eg.get("shot_rhythm") or {}),
        "narrative_logic": narrative_logic,
        "motion_fx_profile": motion_fx,
        "layout_grammar": layout_grammar,
        "card_surface_style": card_surface_style,
        "chapter_taxonomy": chapter_taxonomy,
        "visual_authenticity_policy": vis_auth_policy,
        "bespoke_motion_policy": bespoke_policy,
        "asset_gap_list": [
            {"gap_id": f"capture-{s['shot_id']}", "shot_id": s["shot_id"], "priority": "P0",
             "gap_type": _GAP_TYPES.get(s["visual_medium"], "custom"), "status": "pending", "requires_media": True,
             "capture_instruction": s["bespoke_motion_brief"]}
            for s in shots if s.get("planned_real_media") and vis_auth_policy
            and vis_auth_policy.get("require_real_media_for_visual_topics", "min_real_media_duration_ratio" in vis_auth_policy)
        ],
        "fx_ratio": actual_fx_ratio,
        "theme": {
            "theme_name": bv["theme_name"],
            "polarity": bv["polarity"],
            "palette": bv["palette"],
            "typography": bv["typography"],
        },
        "aspect_profiles": eg["aspect_profiles"],
        "avatar_policy": ap,
        "total_duration_sec": round(cursor, 6),
        "shot_count": len(shots),
        "shots": shots,
    }
    if title:
        shotlist["title"] = title
        shotlist["platform"] = eff_platform
        shotlist["title_check"] = title_check

    report = validate_shotlist(shotlist, profile_dir=profile_dir, planning=True)
    fx_family_disp = (motion_fx or {}).get("fx_family") or "none"
    treatment_lines = [
        f"# {ui.get('treatment_title', 'Video Director Treatment')} · {prof['display_name']}",
        "",
        f"- **Profile**: `{prof['profile_id']}` | **Mode**: `{mode}` | **Language**: `{language}`",
        f"- **Theme**: {bv['theme_name']} (`{bv['polarity']}`, bg `{bv['palette']['bg']}` / accent `{bv['palette']['accent']}`)",
        f"- **Narrative**: `{narrative_logic.get('reasoning_pattern', 'default')}` / `{narrative_logic.get('hook_style', 'default')}` / `{narrative_logic.get('density_level', 'balanced')}`",
        f"- **Motion FX**: `{fx_family_disp}` (target `{fx_target_ratio:.0%}` / actual `{actual_fx_ratio:.0%}` / highlight `{hl_style}` / transition `{tr_style}` / bgm `{bgm_energy}`)",
        f"- **Avatar**: `{avatar_mode}` (target `{ap['target_ratio']:.0%}` / max `{ap['max_ratio']:.0%}` / silent_listen `{ap['silent_listen_enabled']}`)",
        f"- **Duration**: `{shotlist['total_duration_sec']:.2f}s` | **Shots**: `{len(shots)}` | **5-Gate Verdict**: `{'PASS' if report['ok'] else 'FAIL'}`",
        "",
        "## Shotlist Overview",
        "",
        str(ui.get("treatment_table_header", "| Shot | Time | Visual Kind | FX Recipe | Avatar | Narration Excerpt |")),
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


def validate_shotlist(shotlist: Dict[str, Any], profile_dir: Optional[Path] = None, *,
                      asset_manifest: Optional[dict] = None, planning: bool = False,
                      workbench: bool = False) -> Dict[str, Any]:
    """Run all 5 executable hard gates on shotlist.json using DNA or shotlist snapshots."""
    errors: List[Dict[str, str]] = []

    eg_rhythm = dict(shotlist.get("shot_rhythm") or {})
    ap_rule = dict(shotlist.get("avatar_policy") or {})
    lg_rule = dict(shotlist.get("layout_grammar") or {}) if isinstance(shotlist.get("layout_grammar"), dict) else {}
    card_rule = dict(shotlist.get("card_surface_style") or {}) if isinstance(shotlist.get("card_surface_style"), dict) else {}
    vis_auth_rule = (
        dict(shotlist["visual_authenticity_policy"])
        if isinstance(shotlist.get("visual_authenticity_policy"), dict)
        else {}
    )
    bespoke_enabled = isinstance(shotlist.get("bespoke_motion_policy"), dict)
    bespoke_rule = (
        dict(shotlist["bespoke_motion_policy"])
        if isinstance(shotlist.get("bespoke_motion_policy"), dict)
        else {}
    )
    avoid_openings: Optional[List[str]] = (
        [str(x) for x in shotlist["avoid_openings"] if str(x).strip()]
        if isinstance(shotlist.get("avoid_openings"), list)
        else None
    )
    ch_doc: Dict[str, Any] = {}
    language = str(shotlist.get("language") or "")

    if profile_dir is not None:
        pub = _resolve_public_dir(profile_dir)
        prof_fp = pub / "profile.json"
        if prof_fp.exists():
            language = str(json.loads(prof_fp.read_text(encoding="utf-8")).get("language") or language)
        eg_fp = pub / "edit_grammar.json"
        if eg_fp.exists():
            eg = json.loads(eg_fp.read_text(encoding="utf-8"))
            eg_rhythm = dict(eg.get("shot_rhythm") or eg_rhythm)
            ap_rule = dict(eg.get("avatar_policy") or ap_rule)
            lg_rule = dict(eg["layout_grammar"]) if isinstance(eg.get("layout_grammar"), dict) else {}
            vis_auth_rule = (
                dict(eg["visual_authenticity_policy"])
                if isinstance(eg.get("visual_authenticity_policy"), dict)
                else {}
            )
            bespoke_enabled = isinstance(eg.get("bespoke_motion_policy"), dict)
            bespoke_rule = (
                dict(eg["bespoke_motion_policy"])
                if isinstance(eg.get("bespoke_motion_policy"), dict)
                else {}
            )
        bv_fp = pub / "brand_visual.json"
        if bv_fp.exists():
            bv = json.loads(bv_fp.read_text(encoding="utf-8"))
            card_rule = dict(bv["card_surface_style"]) if isinstance(bv.get("card_surface_style"), dict) else {}
        sd_fp = pub / "style_dna.json"
        if sd_fp.exists():
            sd = json.loads(sd_fp.read_text(encoding="utf-8"))
            avoid_openings = [str(x) for x in ((sd.get("deai_rules") or {}).get("avoid_openings") or []) if str(x).strip()]
        ch_fp = pub / "channel_dna.json"
        if ch_fp.exists():
            ch_doc = json.loads(ch_fp.read_text(encoding="utf-8"))

    # Only fall back to locale default_avoid_openings if neither profile nor shotlist provided avoid_openings
    if avoid_openings is None:
        loc_fallback = _load_i18n(language or "zh-CN")
        avoid_openings = list(loc_fallback.get("default_avoid_openings") or [])

    max_static_hold = float(eg_rhythm["max_static_hold_sec"]) if "max_static_hold_sec" in eg_rhythm else 6.0
    max_still_ratio = float(eg_rhythm["max_still_ratio"]) if "max_still_ratio" in eg_rhythm else 0.15

    def fail(gate: str, code: str, detail: str, severity: Optional[str] = None) -> None:
        entry: Dict[str, str] = {"gate": gate, "code": code, "detail": detail}
        if severity:
            entry["severity"] = severity
        errors.append(entry)

    shots = shotlist.get("shots")
    if not isinstance(shots, list) or not shots:
        fail("schema_timeline", "E_EMPTY_SHOTS", "shotlist.shots must be a non-empty list")
        return {"ok": False, "gates_checked": 5, "error_count": len(errors), "errors": errors}

    prev_end = 0.0
    total_dur = 0.0
    static_dur = 0.0
    avatar_dur = 0.0

    for i, s in enumerate(shots):
        sid = str(s.get("shot_id") or f"S{i + 1:02d}")
        dur, te, valid_time = shot_duration(s, prev_end)
        ts = te - dur
        if not valid_time:
            fail("schema_timeline", "E_BAD_TIME_RANGE", f"{sid}: invalid range {ts}..{te}")
        if i > 0 and abs(ts - prev_end) > 0.05:
            fail("schema_timeline", "E_TIMELINE_GAP_OR_OVERLAP", f"{sid}: starts at {ts}, expected ~{prev_end}")
        prev_end = te
        dur = max(0.0, te - ts)
        total_dur += dur

        vkind = str(s.get("visual_kind") or "")
        if vkind not in ALLOWED_KINDS:
            fail("schema_timeline", "E_INVALID_VISUAL_KIND", f"{sid}: unsupported visual_kind '{vkind}'")

        # Gate 2: Cold open 0s hook
        if i == 0:
            if ts > 0.4:
                fail("cold_open_hook", "E_LATE_FIRST_SHOT", f"{sid}: first shot starts at {ts}s (> 0.4s)")
            if not workbench and (s.get("is_static") or vkind in STATIC_KINDS):
                fail("cold_open_hook", "E_STATIC_OPENING", f"{sid}: cold open must not be static text card")
            excerpt = str(s.get("narration_excerpt") or "")
            for bad in avoid_openings:
                if _match_any_kw(excerpt, [bad]):
                    fail("cold_open_hook", "E_SLOW_OPENING_PHRASE", f"{sid}: opening hits avoided phrase '{bad}'")

        # Gate 3: Anti-static & rhythm
        if s.get("is_static") or vkind in STATIC_KINDS:
            static_dur += dur
            if not workbench and dur > max_static_hold:
                fail("anti_static_rhythm", "E_STATIC_HOLD_TOO_LONG", f"{sid}: static hold {dur:.2f}s > limit {max_static_hold}s")

        # Gate 4: Avatar budget
        role = str(s.get("avatar_role") or "none")
        a_sec = float(s.get("avatar_sec", 0.0))
        if ap_rule.get("mode") == "none" and (role != "none" or vkind == "avatar_full_open" or a_sec > 0):
            fail("avatar_budget", "E_AVATAR_FORBIDDEN_IN_NONE_MODE", f"{sid}: avatar role '{role}' not allowed when mode=none")
        if role == "full_open" and "fullscreen_open_max_sec" in ap_rule:
            if a_sec > float(ap_rule["fullscreen_open_max_sec"]):
                fail("avatar_budget", "E_FULL_OPEN_TOO_LONG", f"{sid}: full_open {a_sec:.2f}s > max")
        if role == "silent_listen" and not ap_rule.get("silent_listen_enabled", False):
            fail("avatar_budget", "E_SILENT_LISTEN_DISABLED", f"{sid}: silent_listen is disabled by edit_grammar")
        avatar_dur += a_sec

        # Gate 5: Relevance & single bottom caption + Opt-In v1.2 DNA guards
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
        tc = validate_title_against_grammar(str(shotlist["title"]), ch_doc, platform=shotlist.get("platform"))
        for iss in tc["issues"]:
            fail("relevance_single_caption", "E_TITLE_GRAMMAR_VIOLATION", iss)

    if total_dur > 0:
        still_ratio = static_dur / total_dur
        if not workbench and still_ratio > max_still_ratio:
            fail("anti_static_rhythm", "E_STILL_RATIO_TOO_HIGH", f"still_ratio={still_ratio:.3f} > max {max_still_ratio:.3f}")
        if ap_rule.get("mode") not in (None, "none") and "max_ratio" in ap_rule:
            av_ratio = avatar_dur / total_dur
            max_ratio = float(ap_rule["max_ratio"])
            if av_ratio > max_ratio + 1e-6:
                fail("avatar_budget", "E_AVATAR_RATIO_TOO_HIGH", f"avatar_ratio={av_ratio:.3f} > max {max_ratio:.3f}")

    # Validate optional asset_gap_list item slugs
    for idx_g, gap in enumerate(shotlist.get("asset_gap_list") or []):
        if isinstance(gap, dict) and gap.get("gap_type") is not None:
            gtype = str(gap["gap_type"]).strip()
            if not _ASSET_GAP_SLUG_RE.fullmatch(gtype):
                fail(
                    "visual_authenticity",
                    "E_INVALID_ASSET_GAP_TYPE",
                    f"asset_gap_list[{idx_g}].gap_type {gtype!r} must be a lowercase slug (e.g. 'ai_video_generation')",
                )

    media = evaluate_media_gate(shotlist, vis_auth_rule, bespoke_rule, asset_manifest,
                                planning=planning, bespoke_enabled=bespoke_enabled, workbench=workbench)
    gates_checked = 5 + int(bool(vis_auth_rule)) + int(bespoke_enabled)
    for violation in media["violations"]:
        gate = "bespoke_motion" if violation["field"].startswith("bespoke_motion") else "visual_authenticity"
        fail(gate, violation["code"], violation["detail"], severity="P0")

    p0_count = sum(1 for e in errors if e.get("severity") == "P0")
    return {
        "ok": len(errors) == 0,
        "gates_checked": gates_checked,
        "error_count": len(errors),
        "p0_count": p0_count,
        "total_duration_sec": round(total_dur, 3),
        "still_ratio": round(static_dur / max(0.001, total_dur), 3),
        "avatar_ratio": round(avatar_dur / max(0.001, total_dur), 3),
        "planning_only": planning,
        "media_authenticity_metrics": media,
        "errors": errors,
    }


def _compact_subtitle(text: str, default_sample: str, max_len: int = 16) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return default_sample
    parts = [p.strip() for p in re.split(r"[，。！？；：、,.!?;:]", clean) if p.strip()]
    candidate = parts[0] if parts else clean
    if len(candidate) > max_len:
        return candidate[: max_len - 1] + "…"
    return candidate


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


def render_storyboard_html(shotlist: Dict[str, Any], out_html: Path, report: Optional[Dict[str, Any]] = None) -> Path:
    """Write a standalone review page. Marks do not sign off the final cut."""
    language = str(shotlist.get("language") or "zh-CN")
    i18n = _load_i18n(language)
    shots = shotlist.get("shots") or []
    sections = shotlist.get("chapter_taxonomy")
    rows = []
    ui = boards.words(language)
    for i, shot in enumerate(shots):
        rows.append(boards.shot_view(
            shot, i, shotlist, i18n, _infer_stage_key(str(shot.get("visual_kind"))),
            _resolve_section_label(shot, i, len(shots), sections, i18n),
            _compact_subtitle(str(shot.get("narration_excerpt") or ""), ""), ui,
        ))
    if report is None and shots:
        report = validate_shotlist(shotlist)
    page = boards.storyboard(shotlist, rows, language, _load_theme_defaults(), (report or {}).get("errors"), ui)
    out_html = out_html.resolve()
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(page, encoding="utf-8")
    return out_html


def export_asset_copyboard(
    shotlist: Dict[str, Any],
    out_html: Path,
    *,
    out_md: Optional[Path] = None,
    profile_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Export a zero-CDN, tool-agnostic offline creator asset copyboard (HTML + optional Markdown).

    Tool names are read strictly from shotlist.asset_gap_list[].tool_name; all bilingual labels
    are loaded from presets/i18n/*.json and colors from DNA theme / theme_defaults.json.
    """
    theme = dict(shotlist.get("theme") or {})
    language = str(shotlist.get("language") or "zh-CN")
    if profile_dir is not None:
        ctx = _load_profile(profile_dir)
        language = str(ctx["profile"].get("language") or language)
        bv = ctx["brand_visual"]
        if not theme.get("palette"):
            theme = {
                "theme_name": bv.get("theme_name"),
                "polarity": bv.get("polarity"),
                "palette": bv.get("palette"),
                "typography": bv.get("typography"),
            }

    i18n = _load_i18n(language)
    cb = i18n.get("copyboard") or {}
    gap_type_labels = i18n.get("asset_gap_type_labels") or {}
    unspecified_tool = str(cb.get("unspecified_tool") or "Creator-Chosen Tool")
    raw_gaps = [g for g in (shotlist.get("asset_gap_list") or []) if isinstance(g, dict)]
    normalized_gaps: List[Dict[str, Any]] = []
    tools_referenced: List[str] = []

    for idx, g in enumerate(raw_gaps, start=1):
        gid = str(g.get("gap_id") or g.get("id") or f"G{idx:02d}")
        sid = str(g.get("shot_id") or "-")
        prio = str(g.get("priority") or "P0").strip().upper()
        gtype = str(g.get("gap_type") or "custom").strip()
        gtype_label = str(gap_type_labels.get(gtype) or gtype)
        tool_name = str(g.get("tool_name") or "").strip() or unspecified_tool
        if tool_name not in tools_referenced:
            tools_referenced.append(tool_name)
        _, pending = resolve_assets({**shotlist, "asset_gap_list": [{**g, "priority": "P0"}],
                                     "unfulfilled_p0_asset_gaps": []}, None)
        is_fulfilled = not pending
        prompt_text = str(g.get("prompt") or g.get("capture_instruction") or "").strip()
        notes_text = str(g.get("notes") or "").strip()
        normalized_gaps.append({
            "gap_id": gid,
            "shot_id": sid,
            "priority": prio,
            "gap_type": gtype,
            "gap_type_label": gtype_label,
            "tool_name": tool_name,
            "fulfilled": is_fulfilled,
            "status_label": str(cb.get("status_fulfilled", "Fulfilled") if is_fulfilled else cb.get("status_pending", "Pending")),
            "target_aspect": str(g.get("target_aspect") or ""),
            "target_duration_sec": g.get("target_duration_sec"),
            "target_filename": str(g.get("target_filename") or ""),
            "prompt": prompt_text,
            "notes": notes_text,
        })

    unfulfilled_p0_count = sum(1 for g in normalized_gaps if g["priority"] == "P0" and not g["fulfilled"])
    html_doc = boards.capture(shotlist, normalized_gaps, language, theme, _load_theme_defaults(), cb)
    out_html = out_html.resolve()
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html_doc, encoding="utf-8")

    md_path_str: Optional[str] = None
    if out_md is not None:
        md_lines = [
            f"# {cb.get('md_heading', 'Creator Asset Capture Checklist')}",
            "",
            f"- **{cb.get('total_gaps_label', 'Total Gaps')}**: {len(normalized_gaps)}",
            f"- **{cb.get('p0_pending_label', 'Unfulfilled P0')}**: {unfulfilled_p0_count}",
            f"- **{cb.get('tools_label', 'Tools')}**: {', '.join(tools_referenced) if tools_referenced else '-'}",
            "",
        ]
        for g in normalized_gaps:
            box = "x" if g["fulfilled"] else " "
            md_lines.extend([
                f"## [{box}] {g['gap_id']} ({g['priority']} · {g['shot_id']} · {g['tool_name']})",
                f"- **{cb.get('type_prefix', 'Type')}**: `{g['gap_type']}` ({g['gap_type_label']})",
            ])
            if g["target_aspect"]:
                md_lines.append(f"- **{cb.get('aspect_prefix', 'Aspect')}**: `{g['target_aspect']}`")
            if g["target_duration_sec"] is not None:
                md_lines.append(f"- **{cb.get('duration_prefix', 'Duration')}**: `{g['target_duration_sec']}s`")
            if g["target_filename"]:
                md_lines.append(f"- **{cb.get('filename_prefix', 'Target File')}**: `{g['target_filename']}`")
            if g["prompt"]:
                md_lines.extend(["", "```text", g["prompt"], "```"])
            if g["notes"]:
                md_lines.append(f"\n> {g['notes']}")
            md_lines.append("")
        out_md = out_md.resolve()
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text("\n".join(md_lines), encoding="utf-8")
        md_path_str = str(out_md)

    return {
        "ok": True,
        "copyboard_html": str(out_html),
        "copyboard_md": md_path_str,
        "total_gaps": len(normalized_gaps),
        "unfulfilled_p0_count": unfulfilled_p0_count,
        "tools_referenced": tools_referenced,
    }
