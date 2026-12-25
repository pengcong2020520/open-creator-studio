"""DNA-driven blind-review rubric builder and multi-reviewer gate with configurable circuit breaker."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

ENGINE_ROOT = Path(__file__).resolve().parents[1]
RUBRIC_PRESET_PATH = ENGINE_ROOT / "presets" / "review_rubric.json"


def _load_rubric_preset() -> Dict[str, Any]:
    return json.loads(RUBRIC_PRESET_PATH.read_text(encoding="utf-8"))


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def _load_qa_policy(profile_dir: Optional[Path]) -> Dict[str, Any]:
    if not profile_dir:
        return {}
    eg_fp = _resolve_public_dir(profile_dir) / "edit_grammar.json"
    if not eg_fp.exists():
        return {}
    eg = json.loads(eg_fp.read_text(encoding="utf-8"))
    return dict(eg.get("qa_and_delivery_policy") or {})


def build_review_rubric(
    profile_dir: Optional[Path] = None,
    threshold: Optional[float] = None,
) -> Dict[str, Any]:
    preset = _load_rubric_preset()
    qa_pol = _load_qa_policy(profile_dir)
    eff_threshold = float(
        threshold
        if threshold is not None
        else qa_pol.get("review_min_score", preset.get("default_threshold", 90.0))
    )
    tone_keywords: List[str] = []
    catchphrases: List[str] = []
    narrative_logic: Dict[str, Any] = {}
    viral_hook_patterns: List[str] = []
    viral_genes_generation = 0
    if profile_dir:
        pub = _resolve_public_dir(profile_dir)
        sd_fp = pub / "style_dna.json"
        if sd_fp.exists():
            sd = json.loads(sd_fp.read_text(encoding="utf-8"))
            tone_keywords = list(sd.get("tone_keywords") or [])
            catchphrases = list((sd.get("colloquial_markers") or {}).get("catchphrases") or [])
            narrative_logic = dict(sd.get("narrative_logic") or {})
        ch_fp = pub / "channel_dna.json"
        if ch_fp.exists():
            vg = json.loads(ch_fp.read_text(encoding="utf-8")).get("viral_genes") or {}
            if isinstance(vg, dict):
                viral_genes_generation = int(vg.get("generation", 0))
                viral_hook_patterns = [str(x) for x in (vg.get("winning_hook_patterns") or []) if str(x).strip()]

    tone_str = ", ".join(tone_keywords[:4]) if tone_keywords else "creator style_dna"
    dimensions: List[Dict[str, Any]] = []
    for dim in preset.get("dimensions") or []:
        tmpl = str(dim.get("description_template") or "")
        dimensions.append({
            "key": str(dim["key"]),
            "weight_points": int(dim["weight_points"]),
            "description": tmpl.format(tone_keywords=tone_str),
        })

    return {
        "schema_version": "1.0",
        "threshold": eff_threshold,
        "require_zero_p0": True,
        "narrative_logic": narrative_logic,
        "viral_genes_generation": viral_genes_generation,
        "viral_hook_patterns": viral_hook_patterns,
        "dimensions": dimensions,
        "anchor_phrases_hint": catchphrases[:6],
    }


def evaluate_review_gate(
    scores_payload: Dict[str, Any],
    threshold: Optional[float] = None,
    max_rounds: Optional[int] = None,
    profile_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    reviews = scores_payload.get("reviews")
    if not isinstance(reviews, list) or not reviews:
        raise ValueError("scores JSON must contain a non-empty 'reviews' list.")

    preset = _load_rubric_preset()
    qa_pol = _load_qa_policy(profile_dir)
    eff_threshold = float(
        threshold
        if threshold is not None
        else qa_pol.get("review_min_score", preset.get("default_threshold", 90.0))
    )
    eff_max_rounds = int(
        max_rounds
        if max_rounds is not None
        else qa_pol.get("review_max_rounds", preset.get("default_max_rounds", 3))
    )

    round_num = int(scores_payload.get("round_num", 1))
    totals: List[float] = []
    total_p0 = 0
    low_reviewers: List[Dict[str, Any]] = []
    action_items: List[str] = []

    for idx, rev in enumerate(reviews, start=1):
        reviewer_id = str(rev.get("reviewer") or f"reviewer_{idx}")
        score = float(rev.get("total_score", 0.0))
        p0 = int(rev.get("p0_count", 0))
        totals.append(score)
        total_p0 += p0
        if score < eff_threshold or p0 > 0:
            low_reviewers.append({"reviewer": reviewer_id, "score": score, "p0_count": p0})
            for issue in (rev.get("issues") or []):
                action_items.append(f"[{reviewer_id}] {issue}")

    avg_score = round(sum(totals) / len(totals), 2)
    passed = (avg_score >= eff_threshold) and (all(s >= eff_threshold for s in totals)) and (total_p0 == 0)
    circuit_breaker = (not passed) and (round_num >= eff_max_rounds)

    status = "PASS" if passed else ("CIRCUIT_BREAKER_TRIPPED" if circuit_breaker else "REPAIR_REQUIRED")
    ticket = None
    if not passed:
        ticket = {
            "schema_version": "1.0",
            "round_num": round_num,
            "max_rounds": eff_max_rounds,
            "status": status,
            "avg_score": avg_score,
            "threshold": eff_threshold,
            "low_reviewers": low_reviewers,
            "action_items": action_items or [f"Address low-scoring dimensions and re-run review (max {eff_max_rounds} rounds)"],
        }

    return {
        "ok": passed,
        "status": status,
        "avg_score": avg_score,
        "min_score": min(totals),
        "threshold": eff_threshold,
        "max_rounds": eff_max_rounds,
        "total_p0": total_p0,
        "reviewer_count": len(reviews),
        "repair_ticket": ticket,
    }
