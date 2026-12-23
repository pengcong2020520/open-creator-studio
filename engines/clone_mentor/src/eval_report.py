"""Build structured TTS & Digital Human evaluation acceptance reports."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

REQUIRED_TTS_METRICS = ("cer_pct", "speaker_cosine", "br_spread_db", "rate_ratio", "f0_span_hz")
REQUIRED_DH_METRICS = (
    "holdout_mouth_psnr_raw_db",
    "holdout_mouth_psnr_aligned_db",
    "zero_audio_mar_p95",
    "av_lag_frames",
    "p0_defects",
)


def _num_check(metric: str, value: Any, rule: str, predicate) -> Dict[str, Any]:
    if value is None or isinstance(value, bool):
        return {"metric": metric, "value": value, "rule": rule, "pass": False}
    try:
        num = float(value)
    except (TypeError, ValueError):
        return {"metric": metric, "value": value, "rule": rule, "pass": False}
    return {"metric": metric, "value": value, "rule": rule, "pass": bool(predicate(num))}


def build_eval_report(metrics: Dict[str, Any]) -> Dict[str, Any]:
    checks: List[Dict[str, Any]] = []
    missing_metrics: List[str] = []

    tts = metrics.get("tts")
    if isinstance(tts, dict):
        for k in REQUIRED_TTS_METRICS:
            if k not in tts or tts[k] is None:
                missing_metrics.append(f"tts.{k}")
        if "cer_pct" in tts:
            checks.append(_num_check("tts.cer_pct", tts["cer_pct"], "<= 3.0%", lambda v: v <= 3.0))
        if "speaker_cosine" in tts:
            checks.append(_num_check("tts.speaker_cosine", tts["speaker_cosine"], ">= 0.88", lambda v: v >= 0.88))
        if "br_spread_db" in tts:
            checks.append(_num_check("tts.br_spread_db", tts["br_spread_db"], "<= 2.0 dB", lambda v: v <= 2.0))
        if "rate_ratio" in tts:
            checks.append(_num_check("tts.rate_ratio", tts["rate_ratio"], "<= 1.12x", lambda v: v <= 1.12))
        if "f0_span_hz" in tts:
            checks.append(_num_check("tts.f0_span_hz", tts["f0_span_hz"], "<= 20.0 Hz", lambda v: v <= 20.0))

    dh = metrics.get("digital_human")
    if isinstance(dh, dict):
        for k in REQUIRED_DH_METRICS:
            if k not in dh or dh[k] is None:
                missing_metrics.append(f"digital_human.{k}")
        if "holdout_mouth_psnr_raw_db" in dh:
            checks.append(_num_check("dh.holdout_mouth_psnr_raw_db", dh["holdout_mouth_psnr_raw_db"], "not None & >= 22.0 dB", lambda v: v >= 22.0))
        if "holdout_mouth_psnr_aligned_db" in dh:
            checks.append(_num_check("dh.holdout_mouth_psnr_aligned_db", dh["holdout_mouth_psnr_aligned_db"], "not None & >= 25.0 dB", lambda v: v >= 25.0))
        if "zero_audio_mar_p95" in dh:
            checks.append(_num_check("dh.zero_audio_mar_p95", dh["zero_audio_mar_p95"], "<= 0.12", lambda v: v <= 0.12))
        if "av_lag_frames" in dh:
            checks.append(_num_check("dh.av_lag_frames", dh["av_lag_frames"], "== 0", lambda v: abs(v) == 0))
        if "p0_defects" in dh:
            checks.append(_num_check("dh.p0_defects", dh["p0_defects"], "== 0", lambda v: v == 0))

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


def eval_report_from_file(input_json: Path) -> Dict[str, Any]:
    data = json.loads(input_json.read_text(encoding="utf-8"))
    return build_eval_report(data)
