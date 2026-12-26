"""Build structured TTS & Digital Human evaluation acceptance reports."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"

REQUIRED_TTS_METRICS = ("cer_pct", "speaker_cosine", "br_spread_db", "rate_ratio", "f0_span_hz")
REQUIRED_DH_METRICS = (
    "holdout_mouth_psnr_raw_db",
    "holdout_mouth_psnr_aligned_db",
    "zero_audio_mar_p95",
    "av_lag_frames",
    "p0_defects",
)


def load_eval_thresholds(override_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    base_file = TEMPLATES_DIR / "thresholds.json"
    data = json.loads(base_file.read_text(encoding="utf-8")).get("eval_report", {}) if base_file.is_file() else {}
    merged = {
        "tts": dict(data.get("tts") or {}),
        "digital_human": dict(data.get("digital_human") or {}),
    }
    if override_path is not None:
        ovr = json.loads(Path(override_path).read_text(encoding="utf-8"))
        src = ovr.get("eval_report") if isinstance(ovr.get("eval_report"), dict) else ovr
        for sec in ("tts", "digital_human"):
            if isinstance(src.get(sec), dict):
                merged[sec].update(src[sec])
    return merged


def _num_check(metric: str, value: Any, rule: str, predicate) -> Dict[str, Any]:
    valid = type(value) in (float, int) and math.isfinite(value)
    if valid:
        if metric == "tts.speaker_cosine":
            valid = -1 <= value <= 1
        elif metric == "tts.rate_ratio":
            valid = value >= 1
        elif metric == "dh.av_lag_frames":
            valid = type(value) is int
        elif metric == "dh.p0_defects":
            valid = type(value) is int and value >= 0
        else:
            valid = value >= 0
    return {"metric": metric, "value": value if valid else None, "rule": rule,
            "pass": valid and bool(predicate(value)), "valid_measurement": valid}


def build_eval_report(
    metrics: Dict[str, Any],
    thresholds: Optional[Dict[str, Dict[str, Any]]] = None,
    mode: Optional[str] = None,
) -> Dict[str, Any]:
    cfg = thresholds or load_eval_thresholds()
    tts_t = cfg.get("tts") or {}
    dh_t = cfg.get("digital_human") or {}
    checks: List[Dict[str, Any]] = []
    missing_metrics: List[str] = []

    if not isinstance(metrics, dict):
        raise ValueError("Expected grouped evaluation measurements")
    required = {"tts": ("tts",), "tts_qwen3": ("tts",), "avatar": ("digital_human",),
                "dh_musetalk15": ("digital_human",), "digital_human": ("digital_human",),
                "both": ("tts", "digital_human")}
    requested = set()
    for selected in (mode, metrics.get("mode")):
        if selected is not None:
            if not isinstance(selected, str) or selected not in required:
                raise ValueError(f"Unsupported evaluation mode: {selected}")
            requested.update(required[selected])
    for name in ("tts", "digital_human"):
        if (name in metrics or name in requested) and not isinstance(metrics.get(name), dict):
            missing_metrics.append(name + " (expected metrics object)")

    tts = metrics.get("tts")
    if isinstance(tts, dict):
        for k in REQUIRED_TTS_METRICS:
            if k not in tts or tts[k] is None:
                missing_metrics.append(f"tts.{k}")
        cer_max = float(tts_t.get("cer_pct_max", 3.0))
        cos_min = float(tts_t.get("speaker_cosine_min", 0.88))
        br_max = float(tts_t.get("br_spread_db_max", 2.0))
        rr_max = float(tts_t.get("rate_ratio_max", 1.12))
        f0_max = float(tts_t.get("f0_span_hz_max", 20.0))
        if "cer_pct" in tts:
            checks.append(_num_check("tts.cer_pct", tts["cer_pct"], f"<= {cer_max}%", lambda v, lim=cer_max: v <= lim))
        if "speaker_cosine" in tts:
            checks.append(_num_check("tts.speaker_cosine", tts["speaker_cosine"], f">= {cos_min}", lambda v, lim=cos_min: v >= lim))
        if "br_spread_db" in tts:
            checks.append(_num_check("tts.br_spread_db", tts["br_spread_db"], f"<= {br_max} dB", lambda v, lim=br_max: v <= lim))
        if "rate_ratio" in tts:
            checks.append(_num_check("tts.rate_ratio", tts["rate_ratio"], f"<= {rr_max}x", lambda v, lim=rr_max: v <= lim))
        if "f0_span_hz" in tts:
            checks.append(_num_check("tts.f0_span_hz", tts["f0_span_hz"], f"<= {f0_max} Hz", lambda v, lim=f0_max: v <= lim))

    dh = metrics.get("digital_human")
    if isinstance(dh, dict):
        for k in REQUIRED_DH_METRICS:
            if k not in dh or dh[k] is None:
                missing_metrics.append(f"digital_human.{k}")
        raw_min = float(dh_t.get("holdout_mouth_psnr_raw_db_min", 22.0))
        aln_min = float(dh_t.get("holdout_mouth_psnr_aligned_db_min", 25.0))
        mar_max = float(dh_t.get("zero_audio_mar_p95_max", 0.12))
        lag_max = int(dh_t.get("av_lag_frames_abs_max", 0))
        p0_max = int(dh_t.get("p0_defects_max", 0))
        if "holdout_mouth_psnr_raw_db" in dh:
            checks.append(_num_check("dh.holdout_mouth_psnr_raw_db", dh["holdout_mouth_psnr_raw_db"], f"not None & >= {raw_min} dB", lambda v, lim=raw_min: v >= lim))
        if "holdout_mouth_psnr_aligned_db" in dh:
            checks.append(_num_check("dh.holdout_mouth_psnr_aligned_db", dh["holdout_mouth_psnr_aligned_db"], f"not None & >= {aln_min} dB", lambda v, lim=aln_min: v >= lim))
        if "zero_audio_mar_p95" in dh:
            checks.append(_num_check("dh.zero_audio_mar_p95", dh["zero_audio_mar_p95"], f"<= {mar_max}", lambda v, lim=mar_max: v <= lim))
        if "av_lag_frames" in dh:
            checks.append(_num_check("dh.av_lag_frames", dh["av_lag_frames"], f"<= {lag_max}", lambda v, lim=lag_max: abs(v) <= lim))
        if "p0_defects" in dh:
            checks.append(_num_check("dh.p0_defects", dh["p0_defects"], f"<= {p0_max}", lambda v, lim=p0_max: v <= lim))

    if not checks and not missing_metrics:
        raise ValueError("No evaluation metrics found under 'tts' or 'digital_human'.")

    passed = (len(missing_metrics) == 0) and all(c["pass"] for c in checks)
    return {
        "ok": passed,
        "verdict": "PASS_READY_TO_PROMOTE" if passed else "HOLD_NEEDS_FIX",
        "label": metrics.get("label", "candidate"),
        "passed_checks": sum(1 for c in checks if c["pass"]),
        "total_checks": len(checks),
        "missing_required_metrics": missing_metrics,
        "checks": checks,
    }


def render_eval_markdown(report: Dict[str, Any]) -> str:
    lines = [
        f"# 训练验收评估报告 · {report['label']}",
        "",
        f"- **结论**：`{report['verdict']}`（{report['passed_checks']}/{report['total_checks']} 项通过）",
    ]
    if report.get("missing_required_metrics"):
        lines.append(f"- **缺失必填项**：{', '.join(report['missing_required_metrics'])}")
    lines.extend([
        "",
        "| 指标 | 实测值 | 门槛 | 结果 |",
        "| --- | ---: | --- | --- |",
    ])
    for c in report["checks"]:
        badge = "PASS" if c["pass"] else "FAIL"
        lines.append(f"| `{c['metric']}` | `{c['value']}` | {c['rule']} | {badge} |")
    return "\n".join(lines) + "\n"


def eval_report_from_file(input_json: Path, thresholds_json: Optional[Path] = None, mode: Optional[str] = None) -> Dict[str, Any]:
    data = json.loads(input_json.read_text(encoding="utf-8"))
    thresholds = load_eval_thresholds(thresholds_json)
    return build_eval_report(data, thresholds=thresholds, mode=mode)
