"""v2.6 safe tempo planning with overspeed anti-boost lock and sliding-window stability gate."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

FAST_CLAUSE_VOICED_THR = 5.9
DEFAULT_SENTENCE_BREAK_PAUSE_MIN_MS = 180


def _resolve_sentence_pause_min_ms(profile_dir: Optional[Path]) -> int:
    if profile_dir is None:
        return DEFAULT_SENTENCE_BREAK_PAUSE_MIN_MS
    p = profile_dir.resolve()
    pub = p if (p.name == "public" and p.is_dir()) else (p / "public")
    sd_fp = pub / "style_dna.json"
    if sd_fp.exists():
        sd = json.loads(sd_fp.read_text(encoding="utf-8"))
        eg = sd.get("expression_guardrails")
        if isinstance(eg, dict) and eg.get("sentence_break_pause_min_ms") is not None:
            return int(eg["sentence_break_pause_min_ms"])
    return DEFAULT_SENTENCE_BREAK_PAUSE_MIN_MS


def check_sentence_break_pause(
    pause_ms: float,
    min_ms: Optional[int] = None,
    profile_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Verify physical sentence-break pause meets DNA sentence_break_pause_min_ms (default 180ms)."""
    resolved_min = int(min_ms) if min_ms is not None else _resolve_sentence_pause_min_ms(profile_dir)
    val = round(float(pause_ms), 2)
    passed = val >= float(resolved_min)
    return {
        "ok": passed,
        "code": "PASS" if passed else "E_SENTENCE_BREAK_PAUSE_TOO_SHORT",
        "pause_ms": val,
        "min_ms": resolved_min,
        "deficit_ms": round(max(0.0, float(resolved_min) - val), 2),
    }


def compute_safe_tempo(
    raw_rate: float,
    desired_rate: float,
    tempo_min: float = 0.93,
    tempo_max: float = 1.07,
    fast_clause_count: int = 0,
    max_voiced_han_s: float = 0.0,
) -> Tuple[float, bool, bool]:
    """
    Compute safe atempo with v2.6 overspeed anti-boost lock.
    Returns (tempo, was_clamped, overspeed_locked).
    Never accelerates (tempo > 1.00) any beat that already has >=2 fast clauses
    or max_voiced_han_s >= 5.9.
    """
    raw_tempo = desired_rate / max(0.5, float(raw_rate))
    was_clamped = (raw_tempo < tempo_min or raw_tempo > tempo_max)
    tempo = max(tempo_min, min(tempo_max, raw_tempo))
    overspeed_locked = False
    if fast_clause_count >= 2 or max_voiced_han_s >= FAST_CLAUSE_VOICED_THR:
        if tempo > 1.00:
            tempo = 1.00
            overspeed_locked = True
    return round(tempo, 4), was_clamped, overspeed_locked


def build_pace_plan(
    tts_plan: Dict[str, Any],
    observed_rates: Dict[str, Dict[str, Any]] | None = None,
    tempo_min: float = 0.93,
    tempo_max: float = 1.07,
) -> Dict[str, Any]:
    desired = float(tts_plan.get("target_spoken_units_per_sec", 4.8))
    obs = observed_rates or {}
    items: List[Dict[str, Any]] = []
    locked_count = 0
    clamped_count = 0
    eff_rates: List[float] = []

    for beat in tts_plan.get("beats", []):
        bid = str(beat["id"])
        meta = obs.get(bid) or {}
        raw_rate = float(meta.get("raw_rate", desired))
        fast_clauses = int(meta.get("fast_clause_count", 0))
        max_voiced = float(meta.get("max_voiced_han_s", 0.0))

        tempo, clamped, locked = compute_safe_tempo(
            raw_rate=raw_rate,
            desired_rate=desired,
            tempo_min=tempo_min,
            tempo_max=tempo_max,
            fast_clause_count=fast_clauses,
            max_voiced_han_s=max_voiced,
        )
        if locked:
            locked_count += 1
        if clamped:
            clamped_count += 1
        eff = round(raw_rate * tempo, 3)
        eff_rates.append(eff)

        items.append({
            "id": bid,
            "raw_rate": round(raw_rate, 3),
            "desired_rate": desired,
            "fast_clause_count": fast_clauses,
            "max_voiced_han_s": max_voiced,
            "tempo": tempo,
            "was_clamped": clamped,
            "overspeed_locked": locked,
            "effective_rate": eff,
            "sliding_window_4s_gate": {"max_f0_span_hz": 20.0, "max_br_span_db": 5.5, "max_rms_span_db": 5.5},
        })

    rate_ratio = round(max(eff_rates) / max(0.01, min(eff_rates)), 4) if eff_rates else 1.0
    max_adj_jump_pct = 0.0
    for i in range(1, len(eff_rates)):
        prev_r = max(0.01, eff_rates[i - 1])
        jump = abs(eff_rates[i] - prev_r) / prev_r * 100.0
        max_adj_jump_pct = max(max_adj_jump_pct, jump)

    return {
        "schema_version": "1.0",
        "pipeline_version": "v2.6",
        "beat_count": len(items),
        "overspeed_locked_beats": locked_count,
        "clamped_beats": clamped_count,
        "rate_ratio": rate_ratio,
        "max_adj_jump_pct": round(max_adj_jump_pct, 2),
        "gates_ok": (rate_ratio <= 1.15) and (max_adj_jump_pct <= 10.0),
        "beats": items,
    }


def pace_plan_from_files(
    plan_path: Path,
    observed_json: Path | None = None,
    out_path: Path | None = None,
) -> Dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    obs = json.loads(observed_json.read_text(encoding="utf-8")) if observed_json else None
    result = build_pace_plan(plan, observed_rates=obs)
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result
