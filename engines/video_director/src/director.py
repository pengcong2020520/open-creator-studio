"""Shotlist planner, 5-gate validator, TREATMENT.md writer, and offline HTML storyboard renderer."""
from __future__ import annotations

import html
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .evidence import duplicated_images, has_media, resolve_assets, shot_duration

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

_CUE_RE = re.compile(r"【[^】]*】")
_YAML_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]+[ \t]*:")
_YAML_CONT_RE = re.compile(r"^[ \t]+(?:-\s|\S)")
_HR_RE = re.compile(r"^[-*_]{3,}$")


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
) -> Dict[str, Any]:
    """Compute duration-weighted real-media, diversity, monotony, brief, and P0 gap metrics."""
    shots = list(shotlist.get("shots") or [])
    total_dur = 0.0
    real_dur = planned_real = previous = 0.0
    bound, unfulfilled_p0 = resolve_assets(shotlist, asset_manifest)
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
            if medium not in SAAS_TEXT_CARD_MEDIUMS and has_media(bound.get(sid, {}), medium):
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
            board_ok = "class='copy-btn'" in page and all(
                f"{html.escape(str(g.get('gap_id') or g.get('id') or f'G{i:02d}'))} · {html.escape(str(g['tool_name']).strip())}" in page
                for i, g in enumerate(shotlist.get("asset_gap_list", []), 1) if isinstance(g, dict) and g.get("tool_name")
            )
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
                        *, planning: bool = False, bespoke_enabled: bool = False) -> dict:
    """One policy evaluator for the director, editing and independent QA."""
    metrics = compute_shotlist_media_metrics(shotlist, asset_manifest=asset_manifest)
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

    def add_p0(code: str, field: str, expected: Any, actual: Any, detail: str) -> None:
        violations.append({
            "code": code,
            "severity": "P0",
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
    if audio_manifest_path is not None:
        mf = json.loads(audio_manifest_path.read_text(encoding="utf-8"))
        audio_beats = list(mf.get("beats") or [])

    cues_by_beat: Dict[int, List[Dict[str, Any]]] = {}
    standalone_inserts_after: Dict[int, List[Dict[str, Any]]] = {}
    if cues_path is not None:
        cd = json.loads(cues_path.read_text(encoding="utf-8"))
        for c in (cd.get("cues") or []):
            if c.get("standalone") and c.get("action_type") == "audio_insert":
                after_bi = int(c.get("insert_after_beat", c.get("beat_index", 0)))
                standalone_inserts_after.setdefault(after_bi, []).append(c)
            else:
                bi = int(c.get("beat_index", 1))
                cues_by_beat.setdefault(bi, []).append(c)

    if (any(not 1 <= k <= len(raw_lines) for k in cues_by_beat)
            or any(not 0 <= k <= len(raw_lines) for k in standalone_inserts_after)):
        raise ValueError("Cue refers to a missing source line")
    insert_lengths = {}
    if audio_manifest_path is not None:
        from .timeline import bind_narration
        source_lines = [_CUE_RE.sub("", s).strip() for s in raw_lines]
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
                round(len(re.sub(r"\s+", "", _CUE_RE.sub("", line))) / max(1.5, target_cps), 2))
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
            clean_line = _CUE_RE.sub("", raw_line).strip()
            vkind_est = _choose_visual_kind(
                idx, total_lines, clean_line, "PAUSE_CLICK_PLAY" in raw_line, avatar_mode,
                i18n, forbid_code_and_dark_terminal=forbid_code_terminal,
            )
            tag = _infer_fx_tag(idx, total_lines, clean_line, vkind_est, i18n)
            prio = {"hook": 100, "contrast": 80, "metric": 75, "warning": 70, "walkthrough": 65, "summary": 60, "step": 30}.get(tag, 20)
            scored_fx_priority.append((-prio, idx))
        scored_fx_priority.sort()
        fx_enabled_indices = {idx for _, idx in scored_fx_priority[:fx_target_count]}

    for idx, raw_line in enumerate(raw_lines):
        clean_line = _CUE_RE.sub("", raw_line).strip()
        beat_cues = cues_by_beat.get(idx + 1, [])
        has_pause_play = ("PAUSE_CLICK_PLAY" in raw_line) or any(c.get("action_type") == "audio_insert" for c in beat_cues)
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
                      asset_manifest: Optional[dict] = None, planning: bool = False) -> Dict[str, Any]:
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
            if s.get("is_static") or vkind in STATIC_KINDS:
                fail("cold_open_hook", "E_STATIC_OPENING", f"{sid}: cold open must not be static text card")
            excerpt = str(s.get("narration_excerpt") or "")
            for bad in avoid_openings:
                if _match_any_kw(excerpt, [bad]):
                    fail("cold_open_hook", "E_SLOW_OPENING_PHRASE", f"{sid}: opening hits avoided phrase '{bad}'")

        # Gate 3: Anti-static & rhythm
        if s.get("is_static") or vkind in STATIC_KINDS:
            static_dur += dur
            if dur > max_static_hold:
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
        if still_ratio > max_still_ratio:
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
                                planning=planning, bespoke_enabled=bespoke_enabled)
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


def _safe_json_for_script(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def render_storyboard_html(shotlist: Dict[str, Any], out_html: Path, report: Optional[Dict[str, Any]] = None) -> Path:
    """Render a zero-CDN, DNA-themed offline HTML storyboard with zero hardcoded hex colors or episode strings."""
    theme = shotlist.get("theme") or {}
    pal = theme.get("palette") or {}
    typo = theme.get("typography") or {}
    polarity = str(theme.get("polarity") or "light").lower()
    is_dark = polarity == "dark"
    language = str(shotlist.get("language") or "en-US")

    i18n = _load_i18n(language)
    ui = i18n.get("ui") or {}
    defaults_all = _load_theme_defaults()
    td = defaults_all["dark" if is_dark else "light"]

    bg = str(pal.get("bg") or td["bg"])
    surface = str(pal.get("surface") or td["surface"])
    text_primary = str(pal.get("text_primary") or td["text_primary"])
    text_secondary = str(pal.get("text_secondary") or td["text_secondary"])
    accent = str(pal.get("accent") or td["accent"])
    accent_soft = str(pal.get("accent_soft") or td["accent_soft"])
    border = str(pal.get("border") or td["border"])

    surface_sub = str(pal.get("bg_secondary") or td["surface_sub"])
    surface_hover = str(td["surface_hover"])
    ok_fg = str(pal.get("status_good") or td["ok_fg"])
    ok_bg = str(td["ok_bg"])
    ok_border = str(td["ok_border"])
    warn_fg = str(td["warn_fg"])
    warn_bg = str(td["warn_bg"])
    warn_border = str(td["warn_border"])
    err_fg = str(pal.get("status_bad") or td["err_fg"])
    err_bg = str(td["err_bg"])
    stage_bg = str(pal.get("bg_primary") or td["stage_bg"])
    stage_card_bg = str(pal.get("surface") or td["stage_card_bg"])
    caption_fg = str(td["caption_fg"])
    caption_tag_fg = str(pal.get("highlight") or td["caption_tag_fg"])
    dots = list(td.get("window_dots") or [border, border, border])
    dot1, dot2, dot3 = (dots + [border, border, border])[:3]

    font_sans = str(typo.get("body_font_stack") or "system-ui, -apple-system, sans-serif")
    font_mono = str(typo.get("mono_font_stack") or "ui-monospace, Menlo, monospace")
    shadow_soft = "0 1px 2px rgba(0,0,0,0.28), 0 10px 28px -12px rgba(0,0,0,0.52)" if is_dark else "0 1px 2px rgba(35,31,29,0.04), 0 12px 30px -16px rgba(35,31,29,0.12)"
    shadow_card = "0 1px 2px rgba(0,0,0,0.22)" if is_dark else "0 1px 3px rgba(35,31,29,0.04), 0 6px 16px -10px rgba(35,31,29,0.08)"
    highlight_band = "rgba(251,191,36,0.28)" if is_dark else "rgba(250,204,21,0.45)"

    raw_theme_name = str(theme.get("theme_name") or ("Dark Theme" if is_dark else "Light Theme"))
    mode_labels = i18n.get("mode_labels") or {}
    mode_label = str(mode_labels.get(str(shotlist.get("mode") or "review"), str(shotlist.get("mode") or "review")))
    ap = shotlist.get("avatar_policy") or {}
    ap_mode = str(ap.get("mode") or "none")
    ap_label = str((i18n.get("avatar_policy_labels") or {}).get(ap_mode, ap_mode))
    ap_target_pct = round(float(ap.get("target_ratio") or 0.0) * 100)
    ap_full_max_sec = float(ap.get("fullscreen_open_max_sec") or 0.0)

    rep = report or validate_shotlist(shotlist)
    errors = rep.get("errors") or []
    error_gates = {str(e.get("gate") or "") for e in errors}
    shots = list(shotlist.get("shots") or [])
    total_dur = float(
        shotlist.get("total_duration_sec")
        or rep.get("total_duration_sec")
        or sum(float(s.get("duration_sec") or max(0.0, float(s.get("t_end", 0)) - float(s.get("t_start", 0)))) for s in shots)
    )
    total_dur = max(0.1, total_dur)
    shot_count = len(shots)
    avg_dur = total_dur / max(1, shot_count)
    fx_on_count = sum(1 for s in shots if s.get("fx_enabled"))
    fx_pct = round(fx_on_count / max(1, shot_count) * 100)
    avatar_pct = round(float(rep.get("avatar_ratio") or 0.0) * 100, 1)
    max_avatar_pct = round(float(ap.get("max_ratio") or 0.0) * 100)

    if ap_mode == "none":
        avatar_gate_label = str(ui.get("gate_avatar_none", "Faceless Locked"))
    else:
        cap_pct = max_avatar_pct if max_avatar_pct > 0 else max(1, ap_target_pct)
        if avatar_pct <= cap_pct:
            avatar_gate_label = str(ui.get("gate_avatar_cap_fmt", "Avatar <= {cap}%")).format(cap=cap_pct)
        else:
            avatar_gate_label = str(ui.get("gate_avatar_pct_fmt", "Avatar {pct}%")).format(pct=avatar_pct)

    gate_pills = [
        (str(ui.get("gate_rhythm", "Rhythm OK")), ("anti_static_rhythm" not in error_gates and "cold_open_hook" not in error_gates)),
        (str(ui.get("gate_relevance", "Visual Fit")), "relevance_single_caption" not in error_gates and "schema_timeline" not in error_gates),
        (str(ui.get("gate_single_caption", "Single Caption")), "relevance_single_caption" not in error_gates),
        (avatar_gate_label, "avatar_budget" not in error_gates),
        (str(ui.get("gate_compliance", "Compliant")), bool(rep.get("ok"))),
    ]

    aspect_map = i18n.get("aspect_labels") or {}
    raw_aspects = shotlist.get("aspect_profiles") or ["16:9"]
    aspect_label = " · ".join(str(aspect_map.get(str(a), str(a))) for a in raw_aspects)

    motion_fx = shotlist.get("motion_fx_profile") or {}
    bgm_labels = i18n.get("bgm_labels") or {}
    bgm_default_label = str(bgm_labels.get(str(motion_fx.get("bgm_energy") or "none"), str(motion_fx.get("bgm_energy") or "none")))

    phase_palette = td.get("phase_palette") or {}
    chapter_taxonomy = shotlist.get("chapter_taxonomy") if isinstance(shotlist.get("chapter_taxonomy"), dict) else {}
    default_colors = (accent, accent_soft, accent)

    vkind_labels = i18n.get("visual_kind_labels") or {}
    fx_labels = i18n.get("fx_recipe_labels") or {}
    tr_labels = i18n.get("transition_labels") or {}
    hl_labels = i18n.get("highlight_labels") or {}
    av_role_labels = i18n.get("avatar_role_labels") or {}
    phase_labels = i18n.get("phase_labels") or {}

    view_shots: List[Dict[str, Any]] = []
    legend_seen: Dict[str, str] = {}
    max_shot_dur = max((max(0.1, float(s.get("t_end", 0)) - float(s.get("t_start", 0))) for s in shots), default=1.0)
    default_cap_sample = str(ui.get("caption_default_sample", "Caption safe band"))

    for idx, s in enumerate(shots):
        ts = float(s.get("t_start", 0.0))
        te = float(s.get("t_end", ts))
        dur = max(0.1, te - ts)
        vkind = str(s.get("visual_kind") or "motion_card")
        fx_enabled = bool(s.get("fx_enabled"))
        fx_raw = str(s.get("fx_recipe") or "none") if fx_enabled else "none"
        tr_raw = str(s.get("transition") or "clean_cut")
        hl_raw = str(s.get("highlight_style") or "none") if fx_enabled else "none"
        role_raw = str(s.get("avatar_role") or "none")
        phase_raw = str(s.get("phase") or "body")
        excerpt = str(s.get("narration_excerpt") or "").strip()
        gain = str(s.get("viewer_gain") or "").strip()
        cap_layers = int(s.get("bottom_caption_layers", 1))
        cap_text = str(ui.get("caption_silent_text", "Audio playback · No caption")) if cap_layers == 0 else _compact_subtitle(excerpt, default_cap_sample)
        section_label = _resolve_section_label(s, idx, shot_count, chapter_taxonomy, i18n)

        if section_label in chapter_taxonomy and isinstance(chapter_taxonomy[section_label], dict):
            cm = chapter_taxonomy[section_label]
            bar_c = str(cm.get("accent") or accent)
            pill_bg = str(cm.get("bg") or accent_soft)
            pill_fg = str(cm.get("text") or accent)
        else:
            pc = phase_palette.get(phase_raw)
            if isinstance(pc, list) and len(pc) == 3:
                bar_c, pill_bg, pill_fg = str(pc[0]), str(pc[1]), str(pc[2])
            else:
                bar_c, pill_bg, pill_fg = default_colors
        legend_seen.setdefault(section_label, bar_c)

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
            "skill": section_label,
            "skillBar": bar_c,
            "skillBg": pill_bg,
            "skillFg": pill_fg,
            "phaseLabel": str(phase_labels.get(phase_raw, phase_raw)),
            "visualLabel": str(vkind_labels.get(vkind, vkind)),
            "stageType": _infer_stage_key(vkind),
            "fxEnabled": fx_enabled,
            "fxLabel": str(fx_labels.get(fx_raw, fx_labels.get("none", "FX") if fx_raw == "none" else fx_raw.replace("_", " "))),
            "transitionLabel": str(tr_labels.get(tr_raw, tr_raw.replace("_", " "))),
            "highlightLabel": str(hl_labels.get(hl_raw, hl_raw.replace("_", " "))),
            "bgmLabel": str(bgm_labels.get(str(s.get("bgm_energy") or motion_fx.get("bgm_energy") or "none"), bgm_default_label)),
            "avatarOn": role_raw != "none",
            "avatarRoleLabel": str(av_role_labels.get(role_raw, role_raw)),
            "avatarFull": role_raw == "full_open",
            "captionLayers": cap_layers,
            "captionLabel": str(ui.get("caption_silent_text", "No caption")) if cap_layers == 0 else str(ui.get("caption_single_label", "Single bottom caption")),
            "captionSample": cap_text,
            "excerpt": excerpt,
            "gain": gain,
            "aspectLabel": aspect_label,
            "isStatic": bool(s.get("is_static")),
        })

    shot_prefix = str(ui.get("shot_prefix", "Shot"))
    badge_fx = str(ui.get("badge_fx", "FX"))
    badge_av = str(ui.get("badge_avatar", "PiP"))
    status_pending = str(ui.get("status_pending", "Pending"))

    timeline_segs_html = []
    queue_items_html = []
    for i, item in enumerate(view_shots):
        active_cls = " is-active" if i == 0 else ""
        tip = f'{shot_prefix} {item["num"]} · {item["timeRange"]} · {item["skill"]} · {item["fxLabel"]}'
        timeline_segs_html.append(
            f'<button type="button" class="tl-seg{active_cls}" data-idx="{i}" '
            f'style="width:{item["durPct"]:.3f}%;--seg-c:{item["skillBar"]};" '
            f'aria-label="{html.escape(tip)}">'
            f'<span class="tl-num">{item["num"] if item["durPct"] >= 2.2 else ""}</span>'
            f'</button>'
        )
        badges = [f'<span class="q-skill" style="background:{item["skillBg"]};color:{item["skillFg"]};">{html.escape(item["skill"])}</span>']
        if item["fxEnabled"]:
            badges.append(f'<span class="q-mini q-mini-fx">{html.escape(badge_fx)}</span>')
        if item["avatarOn"]:
            badges.append(f'<span class="q-mini q-mini-av">{html.escape(badge_av)}</span>')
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
            f'<span class="q-status" data-status-dot="{i}" title="{html.escape(status_pending)}"></span>'
            f'</button>'
        )

    gate_pills_html = "".join(
        f'<span class="gate-pill {"is-pass" if ok else "is-fail"}">'
        f'<span class="gate-dot" aria-hidden="true">{"✓" if ok else "!"}</span>{html.escape(label)}</span>'
        for label, ok in gate_pills
    )

    legend_html = "".join(
        f'<span class="tl-leg"><i style="background:{color};"></i>{html.escape(label)}</span>'
        for label, color in legend_seen.items()
    )

    tick_labels = [
        _fmt_mmss(0),
        _fmt_mmss(total_dur * 0.25),
        _fmt_mmss(total_dur * 0.5),
        _fmt_mmss(total_dur * 0.75),
        _fmt_mmss(total_dur),
    ]

    studio_title = str(ui.get("studio_title", "Storyboard Studio"))
    preview_title = f"{ui.get('preview_title', 'Storyboard Preview')} · {raw_theme_name}"
    page_title = f"{studio_title} · {raw_theme_name}"
    data_json = _safe_json_for_script(view_shots)
    total_dur_fmt = _fmt_mmss(total_dur)

    avatar_full_title = str(ui.get("avatar_full_title", "Open Host"))
    avatar_full_sub = str(ui.get("avatar_full_sub_fmt", "<= {sec}s")).format(sec=f"{ap_full_max_sec:.1f}" if ap_full_max_sec > 0 else "N/A")
    avatar_circle_title = str(ui.get("avatar_circle_title_fmt", "{pct}% PiP")).format(pct=ap_target_pct)
    avatar_circle_sub = str(ui.get("avatar_circle_sub", "Safe Zone"))

    ui_js = _safe_json_for_script({
        "shotPrefix": shot_prefix,
        "shotUnit": str(ui.get("shot_unit", "shots")),
        "statusApproved": str(ui.get("status_approved", "Approved")),
        "statusRework": str(ui.get("status_rework", "Rework")),
        "statusPending": status_pending,
        "avatarFullTitle": avatar_full_title,
        "avatarFullSub": avatar_full_sub,
        "avatarCircleTitle": avatar_circle_title,
        "avatarCircleSub": avatar_circle_sub,
        "captionSingle": str(ui.get("caption_single", "Single Line")),
        "captionSilentTag": str(ui.get("caption_silent_tag", "Audio Insert")),
        "captionSilentText": str(ui.get("caption_silent_text", "No caption")),
        "captionTagFg": caption_tag_fg,
    })

    doc = f"""<!doctype html>
<html lang="{html.escape(language)}" data-polarity="{html.escape(polarity)}">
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
    --caption-fg: {caption_fg};
    --caption-tag-fg: {caption_tag_fg};
    --dot-1: {dot1};
    --dot-2: {dot2};
    --dot-3: {dot3};
    --shadow-soft: {shadow_soft};
    --shadow-card: {shadow_card};
    --hl: {highlight_band};
    --font-sans: {font_sans};
    --font-mono: {font_mono};
  }}
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; background: var(--bg); color: var(--text); font-family: var(--font-sans); -webkit-font-smoothing: antialiased; }}
  body {{ min-height: 100vh; display: flex; flex-direction: column; overflow-x: hidden; }}
  button {{ font-family: inherit; color: inherit; cursor: pointer; }}
  .tabular {{ font-variant-numeric: tabular-nums; }}
  .studio-header {{ height: 68px; padding: 0 24px; background: var(--surface); border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between; gap: 16px; position: sticky; top: 0; z-index: 40; }}
  .brand-group {{ display: flex; align-items: center; gap: 12px; min-width: 0; }}
  .brand-mark {{ width: 36px; height: 36px; border-radius: 10px; flex-shrink: 0; background: var(--accent); color: var(--surface); display: flex; align-items: center; justify-content: center; box-shadow: 0 4px 12px -4px var(--accent); }}
  .brand-titles {{ display: flex; flex-direction: column; min-width: 0; }}
  .brand-row {{ display: flex; align-items: center; gap: 8px; flex-wrap: nowrap; }}
  .brand-title {{ margin: 0; font-size: 16px; font-weight: 700; letter-spacing: -0.01em; white-space: nowrap; }}
  .style-badge {{ font-size: 11px; font-weight: 600; padding: 2px 8px; border-radius: 999px; background: var(--accent-soft); color: var(--accent); white-space: nowrap; }}
  .brand-meta {{ font-size: 12px; color: var(--muted); display: flex; align-items: center; gap: 8px; margin-top: 2px; white-space: nowrap; }}
  .brand-meta .sep {{ opacity: 0.45; }}
  .gates-group {{ display: flex; align-items: center; gap: 7px; flex-wrap: nowrap; }}
  .gate-pill {{ display: inline-flex; align-items: center; gap: 5px; padding: 5px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; border: 1px solid var(--ok-border); background: var(--ok-bg); color: var(--ok); }}
  .gate-pill.is-fail {{ background: var(--err-bg); color: var(--err); border-color: var(--err); }}
  .gate-dot {{ width: 14px; height: 14px; border-radius: 999px; font-size: 10px; font-weight: 800; display: inline-flex; align-items: center; justify-content: center; background: var(--ok); color: var(--surface); line-height: 1; }}
  .gate-pill.is-fail .gate-dot {{ background: var(--err); }}
  .review-counter {{ margin-left: 6px; padding: 5px 11px; border-radius: 999px; background: var(--surface-sub); border: 1px solid var(--border); font-size: 12px; font-weight: 600; color: var(--muted); white-space: nowrap; }}
  .review-counter strong {{ color: var(--text); }}
  .studio-shell {{ flex: 1; width: 100%; max-width: 1880px; margin: 0 auto; padding: 14px 22px 22px; display: flex; flex-direction: column; gap: 14px; }}
  .timeline-panel {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 11px 16px 10px; box-shadow: var(--shadow-card); position: relative; }}
  .tl-head {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 8px; flex-wrap: wrap; }}
  .tl-title-group {{ display: flex; align-items: center; gap: 10px; }}
  .tl-title {{ font-size: 12.5px; font-weight: 700; color: var(--text); }}
  .tl-playhead {{ font-family: var(--font-mono); font-size: 11.5px; font-weight: 600; color: var(--accent); background: var(--accent-soft); padding: 2px 8px; border-radius: 6px; }}
  .tl-legend {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
  .tl-leg {{ font-size: 11px; color: var(--muted); display: inline-flex; align-items: center; gap: 4px; }}
  .tl-leg i {{ width: 8px; height: 8px; border-radius: 3px; display: inline-block; }}
  .tl-track {{ display: flex; align-items: stretch; gap: 2px; height: 34px; width: 100%; position: relative; padding: 2px; border-radius: 9px; background: var(--surface-sub); border: 1px solid var(--border); }}
  .tl-seg {{ position: relative; border: 0; border-radius: 5px; padding: 0; background: var(--seg-c); opacity: 0.78; min-width: 11px; transition: transform 0.14s ease, opacity 0.14s ease, box-shadow 0.14s ease; display: flex; align-items: center; justify-content: center; overflow: hidden; }}
  .tl-seg:hover {{ opacity: 0.96; transform: translateY(-1px); z-index: 2; }}
  .tl-seg.is-active {{ opacity: 1; z-index: 3; transform: translateY(-2px); box-shadow: 0 0 0 2px var(--surface), 0 0 0 4px var(--accent), 0 6px 12px -4px rgba(0,0,0,0.22); }}
  .tl-seg.is-approved::after {{ content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--ok); }}
  .tl-seg.is-rework::after {{ content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 3px; background: var(--warn); }}
  .tl-num {{ font-family: var(--font-mono); font-size: 10px; font-weight: 700; color: rgba(255,255,255,0.92); }}
  .tl-ruler {{ display: flex; justify-content: space-between; margin-top: 5px; font-family: var(--font-mono); font-size: 10.5px; color: var(--muted); }}
  .tl-tooltip {{ position: fixed; pointer-events: none; z-index: 80; max-width: 300px; padding: 8px 11px; border-radius: 10px; background: var(--surface); border: 1px solid var(--border); box-shadow: var(--shadow-soft); font-size: 12px; color: var(--text); opacity: 0; transform: translateY(4px); transition: opacity 0.12s ease, transform 0.12s ease; }}
  .tl-tooltip.is-show {{ opacity: 1; transform: translateY(0); }}
  .tl-tooltip-head {{ font-weight: 700; color: var(--accent); margin-bottom: 3px; font-size: 11.5px; }}
  .tl-tooltip-text {{ color: var(--muted); line-height: 1.4; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
  .workspace {{ display: grid; grid-template-columns: minmax(420px, 42fr) minmax(560px, 58fr); gap: 16px; align-items: start; }}
  .panel {{ background: var(--surface); border: 1px solid var(--border); border-radius: 16px; box-shadow: var(--shadow-card); overflow: hidden; display: flex; flex-direction: column; }}
  .panel-head {{ padding: 12px 16px; border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between; gap: 10px; background: var(--surface); }}
  .panel-title-wrap {{ display: flex; align-items: center; gap: 8px; min-width: 0; }}
  .panel-title {{ margin: 0; font-size: 14px; font-weight: 700; white-space: nowrap; }}
  .panel-sub {{ font-size: 11.5px; color: var(--muted); white-space: nowrap; }}
  .filter-row {{ display: flex; align-items: center; gap: 5px; flex-wrap: nowrap; }}
  .filter-btn {{ border: 1px solid var(--border); background: var(--surface-sub); color: var(--muted); border-radius: 999px; padding: 3px 9px; font-size: 11.5px; font-weight: 600; white-space: nowrap; }}
  .filter-btn.is-active {{ background: var(--accent); color: var(--surface); border-color: var(--accent); }}
  .queue-scroll {{ max-height: 750px; overflow-y: auto; padding: 10px; display: flex; flex-direction: column; gap: 7px; }}
  .q-item {{ width: 100%; text-align: left; display: grid; grid-template-columns: 34px 1fr 12px; gap: 10px; align-items: start; padding: 10px 12px; border-radius: 12px; border: 1px solid var(--border); background: var(--surface); }}
  .q-item.is-active {{ background: var(--accent-soft); border-color: var(--accent); }}
  .q-item.is-hidden {{ display: none; }}
  .q-num {{ font-family: var(--font-mono); font-size: 13px; font-weight: 800; color: var(--muted); background: var(--surface-sub); border-radius: 8px; height: 30px; display: flex; align-items: center; justify-content: center; }}
  .q-item.is-active .q-num {{ background: var(--accent); color: var(--surface); }}
  .q-main {{ display: flex; flex-direction: column; gap: 5px; min-width: 0; }}
  .q-top {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .q-time {{ font-family: var(--font-mono); font-size: 11.5px; font-weight: 600; color: var(--text); }}
  .q-dur {{ font-family: var(--font-mono); font-size: 10.5px; color: var(--muted); }}
  .q-skill {{ font-size: 11px; font-weight: 700; padding: 1.5px 7px; border-radius: 999px; line-height: 1.4; white-space: nowrap; }}
  .q-mini {{ font-size: 10px; font-weight: 700; padding: 1px 6px; border-radius: 5px; border: 1px solid var(--border); background: var(--surface-sub); color: var(--muted); }}
  .q-mini-fx {{ color: var(--accent); border-color: transparent; background: var(--accent-soft); }}
  .q-mini-av {{ color: var(--ok); border-color: var(--ok-border); background: var(--ok-bg); }}
  .q-text {{ font-size: 12.5px; line-height: 1.45; color: var(--text); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
  .q-bar-track {{ display: block; height: 3px; width: 100%; background: var(--surface-sub); border-radius: 99px; overflow: hidden; }}
  .q-bar-fill {{ display: block; height: 100%; border-radius: 99px; opacity: 0.72; }}
  .q-status {{ width: 9px; height: 9px; border-radius: 999px; margin-top: 6px; background: var(--border); justify-self: center; }}
  .q-status.is-approved {{ background: var(--ok); box-shadow: 0 0 0 3px var(--ok-bg); }}
  .q-status.is-rework {{ background: var(--warn); box-shadow: 0 0 0 3px var(--warn-bg); }}
  .canvas-body {{ padding: 14px 16px 16px; display: flex; flex-direction: column; gap: 13px; }}
  .nav-btns {{ display: flex; align-items: center; gap: 6px; }}
  .nav-btn {{ border: 1px solid var(--border); background: var(--surface-sub); color: var(--text); border-radius: 8px; padding: 4px 10px; font-size: 12px; font-weight: 600; }}
  .kbd-hint {{ font-size: 11px; color: var(--muted); margin-right: 4px; }}
  .stage-shell {{ position: relative; width: min(100%, 780px); aspect-ratio: 16 / 9; margin: 0 auto; background: var(--stage-bg); border: 1px solid var(--border); border-radius: 14px; overflow: hidden; box-shadow: var(--shadow-soft); display: flex; flex-direction: column; justify-content: space-between; }}
  .stage-topbar {{ position: relative; z-index: 4; padding: 12px 14px; display: flex; align-items: center; justify-content: space-between; gap: 10px; }}
  .stage-chip {{ display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 700; background: var(--surface); border: 1px solid var(--border); }}
  .stage-chip-accent {{ background: var(--accent); color: var(--surface); border-color: transparent; }}
  .stage-chip-group {{ display: flex; align-items: center; gap: 6px; flex-wrap: nowrap; }}
  .stage-center {{ position: relative; z-index: 3; flex: 1; padding: 0 28px; display: flex; align-items: center; justify-content: center; }}
  .mock-frame {{ width: 100%; max-width: 820px; height: 92%; background: var(--stage-card); border: 1px solid var(--border); border-radius: 13px; box-shadow: var(--shadow-soft); padding: 20px 24px; display: flex; flex-direction: column; justify-content: center; gap: 12px; position: relative; overflow: hidden; }}
  .mock-kicker {{ font-size: 11px; font-weight: 700; color: var(--accent); display: flex; align-items: center; gap: 6px; }}
  .mock-headline {{ font-size: 20px; font-weight: 800; line-height: 1.42; color: var(--text); display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }}
  .mock-hl {{ background: linear-gradient(transparent 58%, var(--hl) 58%, var(--hl) 96%, transparent 96%); padding: 0 3px; border-radius: 2px; }}
  .mock-sub-row {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .mock-pill {{ font-size: 11.5px; font-weight: 600; padding: 4px 10px; border-radius: 8px; background: var(--surface-sub); border: 1px solid var(--border); color: var(--muted); }}
  .mock-window-bar {{ display: flex; align-items: center; justify-content: space-between; padding-bottom: 10px; margin-bottom: 4px; border-bottom: 1px solid var(--border); }}
  .mock-dots {{ display: flex; gap: 5px; }}
  .mock-dots i {{ width: 8px; height: 8px; border-radius: 999px; background: var(--border); display: block; }}
  .mock-dots i:first-child {{ background: var(--dot-1); }}
  .mock-dots i:nth-child(2) {{ background: var(--dot-2); }}
  .mock-dots i:nth-child(3) {{ background: var(--dot-3); }}
  .avatar-safe[hidden] {{ display: none !important; }}
  .avatar-safe {{ position: absolute; left: 22px; bottom: 52px; z-index: 6; width: 78px; height: 78px; border-radius: 999px; border: 2px dashed var(--accent); background: var(--surface); display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 4px; }}
  .avatar-safe strong {{ font-size: 11px; color: var(--accent); line-height: 1.15; }}
  .avatar-safe span {{ font-size: 9.5px; color: var(--muted); line-height: 1.2; margin-top: 2px; }}
  .stage-caption-band {{ position: relative; z-index: 4; padding: 8px 18px 12px; display: flex; align-items: center; justify-content: center; }}
  .caption-pill {{ display: inline-flex; align-items: center; gap: 8px; padding: 5px 16px; border-radius: 999px; background: rgba(24, 21, 18, 0.84); color: var(--caption-fg); font-size: 13.5px; font-weight: 600; max-width: 82%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .caption-pill.is-silent {{ background: var(--surface); color: var(--muted); border: 1px dashed var(--border); }}
  .caption-tag {{ font-size: 10px; font-weight: 700; padding: 1px 6px; border-radius: 99px; background: rgba(255,255,255,0.16); color: var(--caption-tag-fg); }}
  .inspector-card {{ background: var(--surface-sub); border: 1px solid var(--border); border-radius: 13px; padding: 13px 15px; display: flex; flex-direction: column; gap: 11px; }}
  .inspector-narration {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 10px 13px; font-size: 13.5px; line-height: 1.55; color: var(--text); }}
  .meta-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }}
  .meta-box {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 8px 11px; display: flex; flex-direction: column; gap: 2px; }}
  .meta-label {{ font-size: 11px; font-weight: 600; color: var(--muted); }}
  .meta-val {{ font-size: 12.5px; font-weight: 700; color: var(--text); }}
  .meta-val-ok {{ color: var(--ok); }}
  .review-bar {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }}
  .review-btns {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .btn-review {{ border: 1px solid var(--border); background: var(--surface); color: var(--text); padding: 7px 14px; border-radius: 9px; font-size: 12.5px; font-weight: 700; }}
  .btn-approve.is-on {{ background: var(--ok); border-color: var(--ok); color: var(--surface); }}
  .btn-rework.is-on {{ background: var(--warn); border-color: var(--warn); color: var(--surface); }}
  .review-note-wrap {{ flex: 1; min-width: 190px; }}
  .review-note {{ width: 100%; border: 1px solid var(--border); background: var(--surface); color: var(--text); border-radius: 9px; padding: 7px 11px; font-size: 12px; font-family: inherit; }}
  .grid-section-head {{ display: flex; align-items: center; justify-content: space-between; font-size: 12px; font-weight: 700; color: var(--muted); }}
  .thumb-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }}
  .thumb-card {{ text-align: left; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; display: flex; flex-direction: column; gap: 6px; }}
  .thumb-card.is-active {{ border-color: var(--accent); background: var(--accent-soft); }}
  .thumb-top {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; }}
  .thumb-id-row {{ display: flex; align-items: center; gap: 6px; }}
  .thumb-num {{ font-family: var(--font-mono); font-size: 12px; font-weight: 800; color: var(--accent); }}
  .thumb-time {{ font-family: var(--font-mono); font-size: 10.5px; color: var(--muted); }}
  .thumb-excerpt {{ font-size: 12px; line-height: 1.42; color: var(--text); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
  .thumb-foot {{ display: flex; align-items: center; justify-content: space-between; font-size: 11px; color: var(--muted); }}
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
          <h1 class="brand-title">{html.escape(studio_title)}</h1>
          <span class="style-badge">{html.escape(raw_theme_name)}</span>
          <span class="style-badge">{html.escape(mode_label)}</span>
        </div>
        <div class="brand-meta tabular">
          <span>{html.escape(str(ui.get("total_dur_label", "Total")))} {total_dur_fmt}</span>
          <span class="sep">·</span>
          <span>{html.escape(str(ui.get("total_shots_label", "Shots")))} {shot_count} {html.escape(str(ui.get("shot_unit", "shots")))}</span>
          <span class="sep">·</span>
          <span>{html.escape(str(ui.get("avg_dur_label", "Avg")))} {avg_dur:.1f}s</span>
          <span class="sep">·</span>
          <span>{html.escape(str(ui.get("fx_ratio_label", "FX")))} {fx_pct}%</span>
          <span class="sep">·</span>
          <span>{html.escape(ap_label)}</span>
        </div>
      </div>
    </div>
    <div class="gates-group">
      {gate_pills_html}
      <span class="review-counter tabular">{html.escape(str(ui.get("approved_label", "Approved")))} <strong id="approved-count">0</strong>/{shot_count}</span>
    </div>
  </header>

  <main class="studio-shell">
    <section class="timeline-panel" aria-label="{html.escape(str(ui.get('timeline_title', 'Timeline')))}">
      <div class="tl-head">
        <div class="tl-title-group">
          <span class="tl-title">{html.escape(str(ui.get("timeline_title", "Timeline")))}</span>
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
      <aside class="panel" aria-label="{html.escape(str(ui.get('queue_title', 'Queue')))}">
        <div class="panel-head">
          <div class="panel-title-wrap">
            <h2 class="panel-title">{html.escape(str(ui.get("queue_title", "Queue")))}</h2>
            <span class="panel-sub tabular" id="queue-count">{shot_count} {html.escape(str(ui.get("shot_unit", "shots")))}</span>
          </div>
          <div class="filter-row" id="filter-row">
            <button type="button" class="filter-btn is-active" data-filter="all">{html.escape(str(ui.get("filter_all", "All")))}</button>
            <button type="button" class="filter-btn" data-filter="fx">{html.escape(str(ui.get("filter_fx", "FX")))}</button>
            <button type="button" class="filter-btn" data-filter="avatar">{html.escape(str(ui.get("filter_avatar", "PiP")))}</button>
            <button type="button" class="filter-btn" data-filter="rework">{html.escape(str(ui.get("filter_rework", "Rework")))}</button>
          </div>
        </div>
        <div class="queue-scroll" id="queue-list">
          {"".join(queue_items_html)}
        </div>
      </aside>

      <section class="panel" aria-label="{html.escape(preview_title)}">
        <div class="panel-head">
          <div class="panel-title-wrap">
            <h2 class="panel-title">{html.escape(preview_title)}</h2>
            <span class="panel-sub" id="stage-subtitle">{html.escape(shot_prefix)} 01</span>
          </div>
          <div class="nav-btns">
            <span class="kbd-hint">{html.escape(str(ui.get("kbd_hint", "↑↓")))}</span>
            <button type="button" class="nav-btn" id="btn-prev">{html.escape(str(ui.get("btn_prev", "Prev")))}</button>
            <button type="button" class="nav-btn" id="btn-next">{html.escape(str(ui.get("btn_next", "Next")))}</button>
          </div>
        </div>

        <div class="canvas-body">
          <div class="stage-shell" id="stage-shell">
            <div class="stage-topbar">
              <div class="stage-chip-group">
                <span class="stage-chip stage-chip-accent tabular" id="st-id">{html.escape(shot_prefix)} 01</span>
                <span class="stage-chip tabular" id="st-time">00:00–00:00</span>
                <span class="stage-chip" id="st-skill"></span>
              </div>
              <div class="stage-chip-group">
                <span class="stage-chip" id="st-fx"></span>
                <span class="stage-chip" id="st-trans"></span>
              </div>
            </div>

            <div class="stage-center" id="stage-center"></div>

            <div class="avatar-safe" id="st-avatar-safe" hidden>
              <strong>{html.escape(avatar_circle_title)}</strong>
              <span>{html.escape(avatar_circle_sub)}</span>
            </div>

            <div class="stage-caption-band">
              <div class="caption-pill" id="st-caption-pill">
                <span class="caption-tag" id="st-caption-tag">{html.escape(str(ui.get("caption_single", "Single Line")))}</span>
                <span id="st-caption-text">{html.escape(default_cap_sample)}</span>
              </div>
            </div>
          </div>

          <div class="inspector-card">
            <div class="inspector-narration" id="ins-narration"></div>
            <div class="meta-grid">
              <div class="meta-box">
                <span class="meta-label">{html.escape(str(ui.get("meta_gain", "Viewer Value")))}</span>
                <span class="meta-val" id="ins-gain"></span>
              </div>
              <div class="meta-box">
                <span class="meta-label">{html.escape(str(ui.get("meta_fx", "FX & Pacing")))}</span>
                <span class="meta-val" id="ins-fx"></span>
              </div>
              <div class="meta-box">
                <span class="meta-label">{html.escape(str(ui.get("meta_aspect", "Aspect & Safe Zone")))}</span>
                <span class="meta-val meta-val-ok" id="ins-aspect"></span>
              </div>
              <div class="meta-box">
                <span class="meta-label">{html.escape(str(ui.get("meta_caption_avatar", "Caption & Avatar")))}</span>
                <span class="meta-val" id="ins-caption-avatar"></span>
              </div>
            </div>
            <div class="review-bar">
              <div class="review-btns">
                <button type="button" class="btn-review btn-approve" id="btn-approve">{html.escape(str(ui.get("btn_approve", "Approve")))}</button>
                <button type="button" class="btn-review btn-rework" id="btn-rework">{html.escape(str(ui.get("btn_rework", "Rework")))}</button>
                <button type="button" class="btn-review btn-reset" id="btn-reset">{html.escape(str(ui.get("btn_reset", "Reset")))}</button>
              </div>
              <div class="review-note-wrap">
                <input type="text" class="review-note" id="review-note" placeholder="{html.escape(str(ui.get('note_placeholder', 'Add review note')))}">
              </div>
            </div>
          </div>

          <div class="grid-section-head">
            <span>{html.escape(str(ui.get("adjacent_grid_title", "Adjacent Shots")))}</span>
            <span class="tabular" id="thumb-range"></span>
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
  const UI = {ui_js};
  const state = {{ active: 0, filter: 'all', status: {{}}, notes: {{}} }};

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
    return (
      '<div class="mock-frame">' +
        '<div class="mock-window-bar">' +
          '<div class="mock-dots"><i></i><i></i><i></i></div>' +
          '<span style="font-size:11.5px;font-weight:700;color:var(--muted);">' + esc(s.visualLabel) + '</span>' +
          '<span class="mock-pill">' + s.dur.toFixed(1) + 's</span>' +
        '</div>' +
        '<div class="mock-kicker">' + esc(s.phaseLabel) + ' · ' + esc(s.skill) + '</div>' +
        '<div class="mock-headline"><span class="mock-hl">' + hlText + '</span></div>' +
        '<div class="mock-sub-row">' +
          '<span class="mock-pill">' + esc(s.fxLabel) + '</span>' +
          '<span class="mock-pill">' + esc(s.highlightLabel) + '</span>' +
          '<span class="mock-pill">' + esc(s.bgmLabel) + '</span>' +
        '</div>' +
      '</div>'
    );
  }}

  function renderThumbs(activeIdx) {{
    if (!SHOTS.length) {{ elThumbGrid.innerHTML = ''; elThumbRange.textContent = ''; return; }}
    const winSize = 4;
    let start = Math.max(0, activeIdx - 1);
    if (start + winSize > SHOTS.length) start = Math.max(0, SHOTS.length - winSize);
    const end = Math.min(SHOTS.length, start + winSize);
    elThumbRange.textContent = UI.shotPrefix + ' ' + SHOTS[start].num + ' – ' + SHOTS[end - 1].num;
    let htmlOut = '';
    for (let i = start; i < end; i++) {{
      const s = SHOTS[i];
      const st = state.status[i];
      const stText = st === 'approved' ? UI.statusApproved : (st === 'rework' ? UI.statusRework : UI.statusPending);
      htmlOut += (
        '<button type="button" class="thumb-card' + (i === activeIdx ? ' is-active' : '') + '" data-thumb="' + i + '">' +
          '<div class="thumb-top">' +
            '<div class="thumb-id-row">' +
              '<span class="thumb-num">' + s.num + '</span>' +
              '<span class="q-skill" style="background:' + s.skillBg + ';color:' + s.skillFg + ';">' + esc(s.skill) + '</span>' +
            '</div>' +
            '<span class="thumb-time">' + s.timeRange + '</span>' +
          '</div>' +
          '<div class="thumb-excerpt">' + esc(s.excerpt) + '</div>' +
          '<div class="thumb-foot"><span>' + esc(s.fxLabel) + '</span><span>' + esc(stText) + '</span></div>' +
        '</button>'
      );
    }}
    elThumbGrid.innerHTML = htmlOut;
    elThumbGrid.querySelectorAll('[data-thumb]').forEach(function(btn) {{
      btn.addEventListener('click', function() {{ selectShot(parseInt(btn.getAttribute('data-thumb'), 10), true); }});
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
        if (st === 'approved') {{ dot.classList.add('is-approved'); dot.title = UI.statusApproved; }}
        else if (st === 'rework') {{ dot.classList.add('is-rework'); dot.title = UI.statusRework; }}
        else {{ dot.title = UI.statusPending; }}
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
    elQueueCount.textContent = visible + ' ' + UI.shotUnit;
  }}

  function selectShot(idx, scrollQueue) {{
    if (!SHOTS.length) return;
    const clamped = Math.max(0, Math.min(SHOTS.length - 1, idx));
    state.active = clamped;
    const s = SHOTS[clamped];

    document.querySelectorAll('.q-item').forEach(function(btn) {{
      const on = parseInt(btn.getAttribute('data-idx'), 10) === clamped;
      btn.classList.toggle('is-active', on);
      if (on && scrollQueue) btn.scrollIntoView({{ block: 'nearest', behavior: 'smooth' }});
    }});
    document.querySelectorAll('.tl-seg').forEach(function(seg) {{
      seg.classList.toggle('is-active', parseInt(seg.getAttribute('data-idx'), 10) === clamped);
    }});

    elPlayhead.textContent = s.timeRangeExact.split(' – ')[0] + ' / ' + TOTAL_FMT;
    elStageSub.textContent = UI.shotPrefix + ' ' + s.num + ' · ' + s.visualLabel + ' · ' + s.dur.toFixed(1) + 's';
    elStId.textContent = UI.shotPrefix + ' ' + s.num;
    elStTime.textContent = s.timeRange;
    elStSkill.textContent = s.skill;
    elStSkill.style.background = s.skillBg;
    elStSkill.style.color = s.skillFg;
    elStFx.textContent = s.fxLabel;
    elStTrans.textContent = s.transitionLabel;
    elStageCenter.innerHTML = buildStageBlueprint(s);

    elAvatarSafe.hidden = !s.avatarOn;
    if (s.avatarOn) {{
      elAvatarSafe.innerHTML = s.avatarFull
        ? '<strong>' + esc(UI.avatarFullTitle) + '</strong><span>' + esc(UI.avatarFullSub) + '</span>'
        : '<strong>' + esc(UI.avatarCircleTitle) + '</strong><span>' + esc(UI.avatarCircleSub) + '</span>';
    }}

    if (s.captionLayers === 0) {{
      elCapPill.classList.add('is-silent');
      elCapTag.textContent = UI.captionSilentTag;
      elCapTag.style.background = 'rgba(120,113,108,0.16)';
      elCapTag.style.color = 'inherit';
      elCapText.textContent = UI.captionSilentText;
    }} else {{
      elCapPill.classList.remove('is-silent');
      elCapTag.textContent = UI.captionSingle;
      elCapTag.style.background = 'rgba(255,255,255,0.16)';
      elCapTag.style.color = UI.captionTagFg;
      elCapText.textContent = s.captionSample;
    }}

    elInsNarration.textContent = s.excerpt;
    elInsGain.textContent = s.gain;
    elInsFx.textContent = s.fxLabel + ' · ' + s.transitionLabel + ' · ' + s.dur.toFixed(1) + 's';
    elInsAspect.textContent = '✓ ' + s.aspectLabel;
    elInsCapAv.textContent = s.captionLabel + ' · ' + s.avatarRoleLabel;
    elReviewNote.value = state.notes[clamped] || '';

    updateStatusUI();
    renderThumbs(clamped);
  }}

  document.querySelectorAll('.q-item').forEach(function(btn) {{
    btn.addEventListener('click', function() {{ selectShot(parseInt(btn.getAttribute('data-idx'), 10), false); }});
  }});
  document.querySelectorAll('.tl-seg').forEach(function(seg) {{
    const idx = parseInt(seg.getAttribute('data-idx'), 10);
    seg.addEventListener('click', function() {{ selectShot(idx, true); }});
    seg.addEventListener('mouseenter', function() {{
      const s = SHOTS[idx];
      elTipHead.textContent = UI.shotPrefix + ' ' + s.num + ' · ' + s.timeRange + ' · ' + s.skill + ' · ' + s.fxLabel;
      elTipText.textContent = s.excerpt;
      const rect = seg.getBoundingClientRect();
      elTooltip.style.left = Math.max(16, Math.min(window.innerWidth - 316, rect.left + rect.width / 2 - 140)) + 'px';
      elTooltip.style.top = (rect.bottom + 8) + 'px';
      elTooltip.classList.add('is-show');
    }});
    seg.addEventListener('mouseleave', function() {{ elTooltip.classList.remove('is-show'); }});
  }});
  document.querySelectorAll('.filter-btn').forEach(function(btn) {{
    btn.addEventListener('click', function() {{
      document.querySelectorAll('.filter-btn').forEach(function(b) {{ b.classList.remove('is-active'); }});
      btn.classList.add('is-active');
      state.filter = btn.getAttribute('data-filter');
      applyFilter();
    }});
  }});
  document.getElementById('btn-prev').addEventListener('click', function() {{ selectShot(state.active - 1, true); }});
  document.getElementById('btn-next').addEventListener('click', function() {{ selectShot(state.active + 1, true); }});
  elBtnApprove.addEventListener('click', function() {{ state.status[state.active] = 'approved'; updateStatusUI(); renderThumbs(state.active); }});
  elBtnRework.addEventListener('click', function() {{ state.status[state.active] = 'rework'; updateStatusUI(); renderThumbs(state.active); }});
  document.getElementById('btn-reset').addEventListener('click', function() {{ delete state.status[state.active]; updateStatusUI(); renderThumbs(state.active); }});
  elReviewNote.addEventListener('input', function() {{ state.notes[state.active] = elReviewNote.value; }});

  document.addEventListener('keydown', function(ev) {{
    if (ev.target && (ev.target.tagName === 'INPUT' || ev.target.tagName === 'TEXTAREA')) return;
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowRight') {{ ev.preventDefault(); selectShot(state.active + 1, true); }}
    else if (ev.key === 'ArrowUp' || ev.key === 'ArrowLeft') {{ ev.preventDefault(); selectShot(state.active - 1, true); }}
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
    language = str(shotlist.get("language") or "en-US")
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

    pal = theme.get("palette") or {}
    typo = theme.get("typography") or {}
    polarity = str(theme.get("polarity") or "light").lower()
    is_dark = polarity == "dark"

    i18n = _load_i18n(language)
    cb = i18n.get("copyboard") or {}
    gap_type_labels = i18n.get("asset_gap_type_labels") or {}
    defaults_all = _load_theme_defaults()
    td = defaults_all["dark" if is_dark else "light"]

    bg = str(pal.get("bg") or td["bg"])
    surface = str(pal.get("surface") or td["surface"])
    text_primary = str(pal.get("text_primary") or td["text_primary"])
    text_secondary = str(pal.get("text_secondary") or td["text_secondary"])
    accent = str(pal.get("accent") or td["accent"])
    accent_soft = str(pal.get("accent_soft") or td["accent_soft"])
    border = str(pal.get("border") or td["border"])
    ok_fg = str(pal.get("status_good") or td["ok_fg"])
    ok_bg = str(td["ok_bg"])
    err_fg = str(pal.get("status_bad") or td["err_fg"])
    err_bg = str(td["err_bg"])
    font_sans = str(typo.get("body_font_stack") or "system-ui, -apple-system, sans-serif")
    font_mono = str(typo.get("mono_font_stack") or "ui-monospace, Menlo, monospace")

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
    page_title = str(cb.get("title") or "Creator Asset Capture Copyboard")
    if shotlist.get("title"):
        page_title = f"{page_title} · {shotlist['title']}"
    page_sub = str(cb.get("subtitle") or "Offline one-click checklist for required real media assets")

    cards_html: List[str] = []
    for idx, g in enumerate(normalized_gaps):
        meta_bits = [
            f"{html.escape(str(cb.get('shot_prefix', 'Shot')))}: <strong>{html.escape(g['shot_id'])}</strong>",
            f"{html.escape(str(cb.get('tool_prefix', 'Tool')))}: <strong>{html.escape(g['tool_name'])}</strong>",
            f"{html.escape(str(cb.get('type_prefix', 'Type')))}: <strong>{html.escape(g['gap_type_label'])}</strong>",
        ]
        if g["target_aspect"]:
            meta_bits.append(f"{html.escape(str(cb.get('aspect_prefix', 'Aspect')))}: <strong>{html.escape(g['target_aspect'])}</strong>")
        if g["target_duration_sec"] is not None:
            meta_bits.append(f"{html.escape(str(cb.get('duration_prefix', 'Duration')))}: <strong>{html.escape(str(g['target_duration_sec']))}s</strong>")
        if g["target_filename"]:
            meta_bits.append(f"{html.escape(str(cb.get('filename_prefix', 'Target File')))}: <code>{html.escape(g['target_filename'])}</code>")

        badge_cls = "badge-ok" if g["fulfilled"] else ("badge-p0" if g["priority"] == "P0" else "badge-pending")
        notes_block = (
            f"<div class='notes'><strong>{html.escape(str(cb.get('notes_label', 'Notes')))}:</strong> {html.escape(g['notes'])}</div>"
            if g["notes"]
            else ""
        )
        cards_html.append(
            f"<article class='card' data-prio='{html.escape(g['priority'])}' data-fulfilled='{'1' if g['fulfilled'] else '0'}'>"
            f"<div class='card-head'>"
            f"<div class='card-id'>{html.escape(g['gap_id'])} · {html.escape(g['tool_name'])}</div>"
            f"<div class='badges'><span class='badge {badge_cls}'>{html.escape(g['priority'])} · {html.escape(g['status_label'])}</span></div>"
            f"</div>"
            f"<div class='meta'>{' · '.join(meta_bits)}</div>"
            f"<div class='prompt-wrap'>"
            f"<div class='prompt-head'><span>{html.escape(str(cb.get('prompt_label', 'Prompt')))}</span>"
            f"<button type='button' class='copy-btn' data-idx='{idx}'>{html.escape(str(cb.get('btn_copy', 'Copy Prompt')))}</button></div>"
            f"<pre class='prompt-box' id='prompt-{idx}'>{html.escape(g['prompt'])}</pre>"
            f"</div>"
            f"{notes_block}"
            f"</article>"
        )

    cards_markup = (
        "\n".join(cards_html)
        if cards_html
        else f"<div class='empty'>{html.escape(str(cb.get('empty_state', 'No asset gaps recorded.')))}</div>"
    )
    btn_copy_js = _safe_json_for_script(str(cb.get("btn_copy", "Copy Prompt")))
    btn_copied_js = _safe_json_for_script(str(cb.get("btn_copied", "Copied")))

    html_doc = f"""<!doctype html>
<html lang="{html.escape(language)}">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(page_title)}</title>
<style>
  :root {{
    --bg: {bg};
    --surface: {surface};
    --fg: {text_primary};
    --muted: {text_secondary};
    --accent: {accent};
    --accent-soft: {accent_soft};
    --border: {border};
    --ok-fg: {ok_fg};
    --ok-bg: {ok_bg};
    --err-fg: {err_fg};
    --err-bg: {err_bg};
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 28px 20px 60px;
    background: var(--bg);
    color: var(--fg);
    font-family: {font_sans};
    line-height: 1.55;
  }}
  .wrap {{ max-width: 980px; margin: 0 auto; }}
  header {{ margin-bottom: 20px; }}
  h1 {{ margin: 0 0 6px; font-size: 24px; }}
  .sub {{ color: var(--muted); font-size: 14px; margin: 0 0 14px; }}
  .stats {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }}
  .stat {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 8px 14px;
    font-size: 13px;
  }}
  .filters {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 18px; }}
  .flt {{
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--fg);
    border-radius: 999px;
    padding: 6px 14px;
    cursor: pointer;
    font-size: 13px;
  }}
  .flt.is-active {{ background: var(--accent); color: var(--surface); border-color: var(--accent); }}
  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 16px 18px;
    margin-bottom: 14px;
  }}
  .card.is-hidden {{ display: none; }}
  .card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 8px; }}
  .card-id {{ font-weight: 700; font-size: 16px; }}
  .badge {{ font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 999px; }}
  .badge-p0 {{ background: var(--err-bg); color: var(--err-fg); }}
  .badge-ok {{ background: var(--ok-bg); color: var(--ok-fg); }}
  .badge-pending {{ background: var(--accent-soft); color: var(--accent); }}
  .meta {{ font-size: 13px; color: var(--muted); margin-bottom: 12px; }}
  .prompt-wrap {{ background: var(--bg); border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; }}
  .prompt-head {{ display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: var(--muted); margin-bottom: 6px; }}
  .copy-btn {{
    border: 0;
    background: var(--accent);
    color: var(--surface);
    border-radius: 8px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }}
  .prompt-box {{
    margin: 0;
    white-space: pre-wrap;
    word-break: break-word;
    font-family: {font_mono};
    font-size: 13px;
    color: var(--fg);
  }}
  .notes {{ margin-top: 10px; font-size: 13px; color: var(--muted); }}
  .empty {{ padding: 28px; text-align: center; background: var(--surface); border: 1px solid var(--border); border-radius: 14px; color: var(--muted); }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>{html.escape(page_title)}</h1>
    <p class="sub">{html.escape(page_sub)}</p>
    <div class="stats">
      <div class="stat">{html.escape(str(cb.get('total_gaps_label', 'Total Gaps')))}: <strong>{len(normalized_gaps)}</strong></div>
      <div class="stat">{html.escape(str(cb.get('p0_pending_label', 'Unfulfilled P0')))}: <strong>{unfulfilled_p0_count}</strong></div>
      <div class="stat">{html.escape(str(cb.get('tools_label', 'Tools')))}: <strong>{html.escape(', '.join(tools_referenced) if tools_referenced else '-')}</strong></div>
    </div>
    <div class="filters">
      <button type="button" class="flt is-active" data-filter="all">{html.escape(str(cb.get('filter_all', 'All Gaps')))}</button>
      <button type="button" class="flt" data-filter="p0">{html.escape(str(cb.get('filter_p0', 'P0 Blockers')))}</button>
      <button type="button" class="flt" data-filter="pending">{html.escape(str(cb.get('filter_pending', 'Pending Only')))}</button>
    </div>
  </header>
  <main id="cards">{cards_markup}</main>
</div>
<script>
(function() {{
  const COPY_TXT = {btn_copy_js};
  const COPIED_TXT = {btn_copied_js};
  document.querySelectorAll('.copy-btn').forEach(function(btn) {{
    btn.addEventListener('click', function() {{
      const idx = btn.getAttribute('data-idx');
      const box = document.getElementById('prompt-' + idx);
      const txt = box ? box.textContent : '';
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(txt).catch(function() {{}});
      }}
      btn.textContent = COPIED_TXT;
      setTimeout(function() {{ btn.textContent = COPY_TXT; }}, 1400);
    }});
  }});
  document.querySelectorAll('.flt').forEach(function(btn) {{
    btn.addEventListener('click', function() {{
      document.querySelectorAll('.flt').forEach(function(b) {{ b.classList.remove('is-active'); }});
      btn.classList.add('is-active');
      const mode = btn.getAttribute('data-filter');
      document.querySelectorAll('.card').forEach(function(card) {{
        const prio = card.getAttribute('data-prio');
        const done = card.getAttribute('data-fulfilled') === '1';
        let show = true;
        if (mode === 'p0') show = prio === 'P0';
        else if (mode === 'pending') show = !done;
        card.classList.toggle('is-hidden', !show);
      }});
    }});
  }});
}})();
</script>
</body>
</html>
"""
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
