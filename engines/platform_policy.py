"""One platform policy and copy sanitizer for topic, script and publishing engines."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple


URL_RE = re.compile(r"https?://[^\s，。！？；：、（）【】\"'<>]+", re.IGNORECASE)


def _platform_entry(ch: Dict[str, Any], plat: str) -> Dict[str, Any]:
    plat_l = plat.lower()
    for p in ch.get("platforms") or []:
        if isinstance(p, dict) and str(p.get("platform") or "").lower() == plat_l:
            return p
    return {}


def platform_policy(ch: Dict[str, Any], plat: str) -> Dict[str, Any]:
    pcg = ch.get("platform_compliance_gates") if isinstance(ch.get("platform_compliance_gates"), dict) else {}
    per_plat = pcg.get("per_platform") if isinstance(pcg.get("per_platform"), dict) else {}
    p_gate = per_plat.get(plat.lower()) if isinstance(per_plat.get(plat.lower()), dict) else {}
    p_entry = _platform_entry(ch, plat)

    global_terms = [str(w).strip() for w in (pcg.get("global_banned_terms") or []) if str(w).strip()]
    tr = ch.get("title_rules") if isinstance(ch.get("title_rules"), dict) else {}
    avoid_words = [str(w).strip() for w in (tr.get("avoid_words") or []) if str(w).strip()]
    strict_zero = [str(w).strip() for w in (p_gate.get("strict_zero_terms") or []) if str(w).strip()]
    merged_terms = list(dict.fromkeys(global_terms + avoid_words + strict_zero))

    is_clean = bool(
        p_gate.get("forbid_external_urls")
        if "forbid_external_urls" in p_gate
        else (str(p_entry.get("compliance_profile") or "") == "clean_no_external_links")
    )
    publish_notes = str(p_gate.get("publish_notes") or p_entry.get("publish_notes") or "").strip()
    grammar = ch.get("title_grammar") or {}
    cap = (grammar.get("platform_max_chars") or {}).get(plat.lower())
    limits = [int(n) for n in (cap, p_gate.get("max_title_chars")) if n is not None]
    return {
        "max_title_chars": min(limits) if limits else None,
        "strict_zero_terms": strict_zero,
        "platform": plat.lower(),
        "preferred_aspect": str(p_entry.get("preferred_aspect") or ""),
        "forbid_external_urls": is_clean,
        "banned_terms": merged_terms,
        "global_banned_terms": list(dict.fromkeys(global_terms + avoid_words)),
        "publish_notes": publish_notes,
        "require_dedicated_sanitized_assets": bool(p_gate.get("require_dedicated_sanitized_assets", False)),
    }


def _sanitize_once(
    text: str,
    strip_urls: bool,
    banned_terms: List[str],
    dangling_lead_re: Optional[re.Pattern[str]] = None,
) -> Tuple[str, List[str]]:
    out = text
    warnings: List[str] = []
    if strip_urls and URL_RE.search(out):
        out = URL_RE.sub("", out)
        if dangling_lead_re is not None:
            out = dangling_lead_re.sub("", out)
        warnings.append("removed_external_url")
    for ew in banned_terms:
        if not ew:
            continue
        if ew.isascii():
            pat = re.compile(re.escape(ew), re.IGNORECASE)
            if pat.search(out):
                out = pat.sub("", out)
                warnings.append(f"removed_banned_term:{ew}")
        else:
            if ew in out:
                out = out.replace(ew, "")
                warnings.append(f"removed_banned_term:{ew}")
    return re.sub(r"\s{2,}", " ", out).strip(), warnings


def sanitize_copy(value: str, gate: dict, dangling_lead_re=None) -> tuple[str, list[str]]:
    """Removing one term may bring its neighbors together into another forbidden term."""
    text, notes = " ".join(value.split()), []
    while True:
        result, warnings = _sanitize_once(text, gate["forbid_external_urls"], gate["banned_terms"], dangling_lead_re)
        if not warnings:
            return result, notes
        if result == text:
            raise ValueError(f"Unable to sanitize copy for {gate['platform']}")
        notes.extend(warnings)
        text = result
