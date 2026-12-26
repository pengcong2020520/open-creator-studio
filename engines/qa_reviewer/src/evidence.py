"""Validation of opt-in delivery evidence, including legacy text traces."""
from __future__ import annotations

import re


def has_nomusic_export(value) -> bool:
    """Recognize delivery keys, named variants and file paths without checking prose."""
    marker = r"(?:no[_-]?(?:music|bgm)|without[_-]?(?:music|bgm))"
    if isinstance(value, dict):
        for key, item in value.items():
            if item and re.fullmatch(marker + r"(?:_?(?:exports?|path|mp4|output))?", key, re.I):
                return True
            if has_nomusic_export(item):
                return True
    elif isinstance(value, list):
        return any(has_nomusic_export(item) for item in value)
    elif isinstance(value, str):
        return bool(re.search(r"(?:^|[/\\_.-])" + marker + r"(?:$|[_.-])", value, re.I))
    return False


def trace_findings(bundle: dict) -> list[dict]:
    """Validate declared stages and explicit attestations in both supported shapes."""
    findings = []
    required = set()
    stages = {}
    reported = set()

    def fail(code, field, actual, message, severity="P0"):
        if (code, field) not in reported:
            findings.append({"code": code, "severity": severity, "field": field, "stage": "workflow",
                             "expected": message, "actual": actual, "detail": message})
            reported.add((code, field))

    def inspect(record, path, step=False):
        if isinstance(record, list):
            for i, item in enumerate(record):
                inspect(item, f"{path}[{i}]", True)
            return
        if not isinstance(record, dict):
            if step and isinstance(record, str) and record.strip():
                stages.setdefault(record.strip(), set()).add("completed")
            return
        if record.get("bypassed") is True:
            fail("E_SKILL_BYPASS_DETECTED", f"{path}.bypassed", True, "Required skill was bypassed")
        if record.get("profile_dna_loaded") is False:
            fail("E_DNA_NOT_LOADED", f"{path}.profile_dna_loaded", False, "Creator DNA was not loaded")
        audit = record.get("script_audit")
        if isinstance(audit, dict) and audit.get("cross_family_verified") is False:
            fail("W_SAME_FAMILY_SCRIPT_AUDIT", f"{path}.script_audit.cross_family_verified",
                 False, "Independent script review has not been verified", "warning")
        names = record.get("required_stages", [])
        if not isinstance(names, list) or any(not isinstance(n, str) or not n.strip() for n in names):
            fail("E_WORKFLOW_STEP_SKIPPED", f"{path}.required_stages", names, "Invalid required stages")
        else:
            required.update(name.strip() for name in names)
        name = record.get("stage") or record.get("stage_id") or record.get("name") or record.get("skill") or record.get("id")
        if isinstance(name, str):
            stages.setdefault(name.strip(), set()).add(str(record.get("status", "completed")).strip().lower())
        for key in ("steps", "stages", "entries", "events", "invocations", "invocation_trace"):
            child = record.get(key)
            if key != "invocation_trace" and isinstance(child, dict):
                child = [dict(v, stage=k) if isinstance(v, dict) else {"stage": k, "status": v}
                         for k, v in child.items()]
            if isinstance(child, (dict, list)):
                inspect(child, f"{path}.{key}", True)

    inspect(bundle, "evidence_bundle")
    for name in sorted(required):
        status = stages.get(name, set())
        if not status or status.intersection({"failed", "skipped", "failure", "error", "cancelled", "bypassed"}):
            fail("E_WORKFLOW_STEP_SKIPPED", f"required_stages.{name}", sorted(status),
                 f"Required stage {name} is missing, failed or skipped")
    return findings


def source_failures(report: dict) -> list[dict]:
    failures = []
    for name, child in [("report", report), *report.items()]:
        if not isinstance(child, dict) or child.get("skipped") is True:
            continue
        if (child.get("passed") is False or child.get("ok") is False or child.get("status") == "failed"
                or child.get("verdict") in {"REJECT", "FAIL", "REPAIR_REQUIRED"}):
            for issue in child.get("violations") or []:
                if isinstance(issue, dict) and issue.get("code"):
                    failures.append({**issue, "stage": "editing"})
            failures.append({"code": child.get("code") or "E_SOURCE_GATE_FAILED",
                             "severity": child.get("severity", "error"), "stage": "editing",
                             "field": f"source_gates_report.{name}", "expected": True, "actual": False,
                             "detail": f"Upstream source check failed: {name}"})
    return failures
