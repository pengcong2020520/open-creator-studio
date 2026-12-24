"""Blind-review rubric builder and >=90% multi-reviewer gate with 3-round circuit breaker."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def build_review_rubric(profile_dir: Optional[Path] = None, threshold: float = 90.0) -> Dict[str, Any]:
    tone_keywords: List[str] = ["自然口语", "实操导向"]
    catchphrases: List[str] = []
    narrative_logic: Dict[str, Any] = {}
    viral_hook_patterns: List[str] = []
    viral_genes_generation = 0
    if profile_dir:
        pub = _resolve_public_dir(profile_dir)
        sd_fp = pub / "style_dna.json"
        if sd_fp.exists():
            sd = json.loads(sd_fp.read_text(encoding="utf-8"))
            tone_keywords = list(sd.get("tone_keywords") or tone_keywords)
            catchphrases = list((sd.get("colloquial_markers") or {}).get("catchphrases") or [])
            narrative_logic = dict(sd.get("narrative_logic") or {})
        ch_fp = pub / "channel_dna.json"
        if ch_fp.exists():
            vg = json.loads(ch_fp.read_text(encoding="utf-8")).get("viral_genes") or {}
            if isinstance(vg, dict):
                viral_genes_generation = int(vg.get("generation", 0))
                viral_hook_patterns = [str(x) for x in (vg.get("winning_hook_patterns") or []) if str(x).strip()]

    return {
        "schema_version": "1.0",
        "threshold": threshold,
        "require_zero_p0": True,
        "narrative_logic": narrative_logic,
        "viral_genes_generation": viral_genes_generation,
        "viral_hook_patterns": viral_hook_patterns,
        "dimensions": [
            {"key": "voice_fit", "weight_points": 40, "description": f"口语语感与风格契合（关键词：{', '.join(tone_keywords[:4])}）"},
            {"key": "flow_breath", "weight_points": 25, "description": "朗读顺口度、长短句呼吸感与转场衔接"},
            {"key": "deai_sincerity", "weight_points": 20, "description": "去 AI 味、真诚度与具体案例支撑"},
            {"key": "logic_compliance", "weight_points": 15, "description": "逻辑清晰度、0 极限词/0 慢热开场硬约束"},
        ],
        "anchor_phrases_hint": catchphrases[:6],
    }


def evaluate_review_gate(
    scores_payload: Dict[str, Any],
    threshold: float = 90.0,
    max_rounds: int = 3,
) -> Dict[str, Any]:
    reviews = scores_payload.get("reviews")
    if not isinstance(reviews, list) or not reviews:
        raise ValueError("scores JSON must contain a non-empty 'reviews' list.")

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
        if score < threshold or p0 > 0:
            low_reviewers.append({"reviewer": reviewer_id, "score": score, "p0_count": p0})
            for issue in (rev.get("issues") or []):
                action_items.append(f"[{reviewer_id}] {issue}")

    avg_score = round(sum(totals) / len(totals), 2)
    passed = (avg_score >= threshold) and (all(s >= threshold for s in totals)) and (total_p0 == 0)
    circuit_breaker = (not passed) and (round_num >= max_rounds)

    status = "PASS" if passed else ("CIRCUIT_BREAKER_TRIPPED" if circuit_breaker else "REPAIR_REQUIRED")
    ticket = None
    if not passed:
        ticket = {
            "schema_version": "1.0",
            "round_num": round_num,
            "max_rounds": max_rounds,
            "status": status,
            "avg_score": avg_score,
            "threshold": threshold,
            "low_reviewers": low_reviewers,
            "action_items": action_items or ["按失分维度定点润色并重跑 lint 与盲评"],
        }

    return {
        "ok": passed,
        "status": status,
        "avg_score": avg_score,
        "min_score": min(totals),
        "threshold": threshold,
        "total_p0": total_p0,
        "reviewer_count": len(reviews),
        "repair_ticket": ticket,
    }
