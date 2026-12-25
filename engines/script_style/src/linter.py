"""Deterministic DNA-driven de-AI linter and repair-ticket generator for creator-script-style."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ENGINE_ROOT = Path(__file__).resolve().parents[1]
LOCALES_DIR = ENGINE_ROOT / "presets" / "locales"
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
STRIP_CUE_RE = re.compile(r"【[^】]*】")


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def _load_locale_ruleset(locale: Optional[str]) -> Dict[str, Any]:
    if not locale:
        return {}
    raw = str(locale).strip()
    candidates = [LOCALES_DIR / f"{raw}.json"]
    low = raw.lower()
    if low.startswith("zh") or low == "bilingual":
        candidates.append(LOCALES_DIR / "zh-CN.json")
    elif low.startswith("en"):
        candidates.append(LOCALES_DIR / "en-US.json")
    for fp in candidates:
        if fp.is_file():
            return json.loads(fp.read_text(encoding="utf-8"))
    return {}


def _platform_policy(ch: Dict[str, Any], plat: str) -> Dict[str, Any]:
    plat_l = plat.lower()
    p_entry: Dict[str, Any] = {}
    for item in ch.get("platforms") or []:
        if isinstance(item, dict) and str(item.get("platform") or "").lower() == plat_l:
            p_entry = item
            break
    pcg = ch.get("platform_compliance_gates") if isinstance(ch.get("platform_compliance_gates"), dict) else {}
    per_plat = pcg.get("per_platform") if isinstance(pcg.get("per_platform"), dict) else {}
    p_gate = per_plat.get(plat_l) if isinstance(per_plat.get(plat_l), dict) else {}

    forbid_urls = bool(
        p_gate["forbid_external_urls"]
        if "forbid_external_urls" in p_gate
        else (str(p_entry.get("compliance_profile") or "") == "clean_no_external_links")
    )
    global_banned = [str(w).strip() for w in (pcg.get("global_banned_terms") or []) if str(w).strip()]
    strict_zero = [str(w).strip() for w in (p_gate.get("strict_zero_terms") or []) if str(w).strip()]
    max_title_chars = p_gate.get("max_title_chars")
    return {
        "forbid_external_urls": forbid_urls,
        "global_banned_terms": global_banned,
        "strict_zero_terms": strict_zero,
        "max_title_chars": int(max_title_chars) if max_title_chars is not None else None,
    }


def _load_profile_rules(
    profile_dir: Optional[Path],
    ruleset: Optional[str] = None,
) -> Dict[str, Any]:
    """Load rules strictly from DNA when profile_dir is given; never append hidden language defaults onto DNA."""
    if profile_dir is None:
        loc = _load_locale_ruleset(ruleset)
        if not loc:
            return {
                "has_profile": False,
                "language": "",
                "locale_pack": {},
                "banned_cliches": [],
                "banned_patterns": [],
                "avoid_openings": [],
                "avoid_words": [],
                "particles": [],
                "catchphrases": [],
                "transitions": [],
                "min_quirks_per_1k": 0.0,
                "min_particles_per_1k": 0.0,
                "sweet_spot_beat_chars": None,
                "max_beat_chars": None,
                "expression_guardrails": {},
                "title_grammar": {},
                "channel_dna": {},
                "qa_and_delivery_policy": {},
            }
        return {
            "has_profile": False,
            "language": str(loc.get("locale") or ruleset or ""),
            "locale_pack": loc,
            "banned_cliches": list(loc.get("default_cliches") or []),
            "banned_patterns": [tuple(p) for p in (loc.get("default_patterns") or []) if isinstance(p, list) and len(p) == 2],
            "avoid_openings": list(loc.get("default_avoid_openings") or []),
            "avoid_words": list(loc.get("extreme_words") or []),
            "particles": [],
            "catchphrases": [],
            "transitions": [],
            "min_quirks_per_1k": 0.0,
            "min_particles_per_1k": 0.0,
            "sweet_spot_beat_chars": None,
            "max_beat_chars": None,
            "expression_guardrails": {},
            "title_grammar": {},
            "channel_dna": {},
            "qa_and_delivery_policy": {},
        }

    pub = _resolve_public_dir(profile_dir)
    prof = json.loads((pub / "profile.json").read_text(encoding="utf-8")) if (pub / "profile.json").exists() else {}
    language = str(prof.get("language") or "")
    loc = _load_locale_ruleset(ruleset or language)

    rules: Dict[str, Any] = {
        "has_profile": True,
        "language": language,
        "locale_pack": loc,
        "banned_cliches": [],
        "banned_patterns": [],
        "avoid_openings": [],
        "avoid_words": [],
        "particles": [],
        "catchphrases": [],
        "transitions": [],
        "min_quirks_per_1k": 0.0,
        "min_particles_per_1k": 0.0,
        "sweet_spot_beat_chars": None,
        "max_beat_chars": None,
        "expression_guardrails": {},
        "title_grammar": {},
        "channel_dna": {},
        "qa_and_delivery_policy": {},
    }

    sd_fp = pub / "style_dna.json"
    if sd_fp.exists():
        sd = json.loads(sd_fp.read_text(encoding="utf-8"))
        deai = sd.get("deai_rules") or {}
        if isinstance(deai.get("banned_cliches"), list):
            rules["banned_cliches"] = [str(w) for w in deai["banned_cliches"] if str(w).strip()]
        if isinstance(deai.get("avoid_openings"), list):
            rules["avoid_openings"] = [str(w) for w in deai["avoid_openings"] if str(w).strip()]
        if isinstance(deai.get("banned_patterns"), list):
            rules["banned_patterns"] = [
                (f"custom_{i}", str(pat))
                for i, pat in enumerate(deai["banned_patterns"], start=1)
                if str(pat).strip()
            ]
        cm = sd.get("colloquial_markers") or {}
        if isinstance(cm.get("particles"), list):
            rules["particles"] = [str(x) for x in cm["particles"] if str(x).strip()]
        if isinstance(cm.get("catchphrases"), list):
            rules["catchphrases"] = [str(x) for x in cm["catchphrases"] if str(x).strip()]
        if isinstance(sd.get("transitions"), list):
            rules["transitions"] = [str(x) for x in sd["transitions"] if str(x).strip()]
        if "min_quirks_per_1k" in cm:
            rules["min_quirks_per_1k"] = float(cm["min_quirks_per_1k"])
        if "min_particles_per_1k" in cm:
            rules["min_particles_per_1k"] = float(cm["min_particles_per_1k"])
        pacing = sd.get("pacing") or {}
        if isinstance(pacing.get("sweet_spot_beat_chars"), list) and len(pacing["sweet_spot_beat_chars"]) == 2:
            rules["sweet_spot_beat_chars"] = pacing["sweet_spot_beat_chars"]
        if pacing.get("max_beat_chars"):
            rules["max_beat_chars"] = int(pacing["max_beat_chars"])
        if isinstance(sd.get("expression_guardrails"), dict):
            rules["expression_guardrails"] = dict(sd["expression_guardrails"])

    ch_fp = pub / "channel_dna.json"
    if ch_fp.exists():
        ch = json.loads(ch_fp.read_text(encoding="utf-8"))
        rules["channel_dna"] = ch
        tr = ch.get("title_rules") if isinstance(ch.get("title_rules"), dict) else {}
        if isinstance(tr.get("avoid_words"), list):
            rules["avoid_words"] = [str(w) for w in tr["avoid_words"] if str(w).strip()]
        if isinstance(ch.get("title_grammar"), dict):
            rules["title_grammar"] = dict(ch["title_grammar"])

    eg_fp = pub / "edit_grammar.json"
    if eg_fp.exists():
        eg = json.loads(eg_fp.read_text(encoding="utf-8"))
        if isinstance(eg.get("qa_and_delivery_policy"), dict):
            rules["qa_and_delivery_policy"] = dict(eg["qa_and_delivery_policy"])

    return rules


def _match_term(term: str, text: str) -> bool:
    if not term:
        return False
    return (term.lower() in text.lower()) if term.isascii() else (term in text)


def lint_title(
    title: str,
    profile_dir: Optional[Path] = None,
    platform: Optional[str] = None,
    ruleset: Optional[str] = None,
) -> Dict[str, Any]:
    """Validate candidate video title against title_grammar and generic per-platform compliance gates."""
    rules = _load_profile_rules(profile_dir, ruleset=ruleset)
    tg = rules.get("title_grammar") or {}
    ch = rules.get("channel_dna") or {}
    loc = rules.get("locale_pack") or {}
    if not platform:
        plats = ch.get("platforms") or []
        platform = str(plats[0]["platform"]) if plats and isinstance(plats[0], dict) else "default"
    plat = platform.lower()
    p_pol = _platform_policy(ch, plat)

    clean = title.strip()
    length = len(clean)
    findings: List[Dict[str, Any]] = []

    def add(severity: str, code: str, detail: str) -> None:
        findings.append({"severity": severity, "code": code, "detail": detail})

    if not clean:
        add("P0", "empty_title", "Title must not be empty")

    pcr = tg.get("preferred_char_range")
    if isinstance(pcr, list) and len(pcr) == 2:
        if length < int(pcr[0]):
            add("P1", "title_too_short", f"Title length {length} < preferred min {pcr[0]}")
        if length > int(pcr[1]):
            add("P1", "title_over_preferred_range", f"Title length {length} > preferred max {pcr[1]}")

    pmc = tg.get("platform_max_chars")
    cap: Optional[int] = None
    if isinstance(pmc, dict) and plat in pmc:
        cap = int(pmc[plat])
    elif p_pol["max_title_chars"] is not None:
        cap = p_pol["max_title_chars"]
    if cap is not None and length > cap:
        add("P0", "title_exceeds_platform_max", f"{plat} title length {length} > max {cap}")

    if bool(tg.get("forbid_jargon_list_and_clickbait", False)):
        cb_phrases = tg.get("clickbait_phrases")
        if not isinstance(cb_phrases, list):
            cb_phrases = loc.get("title_clickbait_phrases") or []
        for cb in cb_phrases:
            if _match_term(str(cb), clean):
                add("P1", "title_clickbait_forbidden", f"Title matched forbidden clickbait phrase: {cb}")
        if sum(clean.count(sep) for sep in ("·", "/", "+")) >= 3:
            add("P1", "title_jargon_list_forbidden", "Title stacks too many separated jargon items; simplify to one core idea")

    banned_global = list(dict.fromkeys(p_pol["global_banned_terms"] + rules["avoid_words"]))
    for ew in banned_global:
        if _match_term(ew, clean):
            add("P0", "title_extreme_word", f"Title contains banned term: {ew}")

    if p_pol["forbid_external_urls"] and URL_RE.search(clean):
        add("P0", "title_clean_platform_url", f"{plat} title forbids external URLs")

    for term in p_pol["strict_zero_terms"]:
        if term in banned_global:
            continue
        if _match_term(term, clean):
            add("P0", "title_platform_zero_term", f"{plat} title contains platform-banned term: {term}")

    return {
        "ok": len(findings) == 0,
        "title": clean,
        "platform": plat,
        "length": length,
        "findings": findings,
    }


def lint_script(
    script_text: str,
    profile_dir: Optional[Path] = None,
    platform: Optional[str] = None,
    round_num: int = 1,
    max_rounds: Optional[int] = None,
    title: Optional[str] = None,
    ruleset: Optional[str] = None,
) -> Dict[str, Any]:
    rules = _load_profile_rules(profile_dir, ruleset=ruleset)
    eg_rules = rules.get("expression_guardrails") or {}
    ch = rules.get("channel_dna") or {}
    loc = rules.get("locale_pack") or {}
    qa_pol = rules.get("qa_and_delivery_policy") or {}

    eff_max_rounds = int(max_rounds if max_rounds is not None else qa_pol.get("review_max_rounds", 3))
    if not platform:
        plats = ch.get("platforms") or []
        platform = str(plats[0]["platform"]) if plats and isinstance(plats[0], dict) else "default"
    plat = platform.lower()
    p_pol = _platform_policy(ch, plat)

    lines = script_text.splitlines()
    findings: List[Dict[str, Any]] = []

    def add(severity: str, code: str, lineno: int, detail: str, fix_hint: str) -> None:
        findings.append({
            "severity": severity,
            "code": code,
            "line": lineno,
            "detail": detail,
            "fix_hint": fix_hint,
        })

    # 1. Universal bracket balance check for 【...】 director tags
    depth = 0
    for lineno, line in enumerate(lines, start=1):
        for ch_sym in line:
            if ch_sym == "【":
                depth += 1
            elif ch_sym == "】":
                depth -= 1
                if depth < 0:
                    add("P0", "unclosed_cue_bracket", lineno, "Extra closing bracket '】' detected", "Balance or remove unpaired 【...】 director cue")
                    depth = 0
    if depth > 0:
        add("P0", "unclosed_cue_bracket", len(lines), f"{depth} unclosed '【' director bracket(s) detected", "Close all 【...】 cues before TTS")

    toc_pat_str = str(loc.get("toc_opening_regex") or "").strip()
    toc_re = re.compile(toc_pat_str, re.IGNORECASE) if toc_pat_str else None
    not_a_pat_str = str(loc.get("not_a_but_b_regex") or "").strip()
    not_a_re = re.compile(not_a_pat_str, re.IGNORECASE) if not_a_pat_str else None
    bridges_list: List[str] = (
        [str(x) for x in eg_rules["banned_bridges"] if str(x).strip()]
        if isinstance(eg_rules.get("banned_bridges"), list)
        else [str(x) for x in (loc.get("marketing_soup_bridges") or []) if str(x).strip()]
    )
    banned_global = list(dict.fromkeys(p_pol["global_banned_terms"] + rules["avoid_words"]))

    # 2. Line-by-line rule checks
    non_empty_checked = 0
    for lineno, raw_line in enumerate(lines, start=1):
        s = raw_line.strip()
        if not s or s.startswith("#"):
            continue
        spoken = STRIP_CUE_RE.sub("", s).strip()
        if not spoken:
            continue
        non_empty_checked += 1

        if non_empty_checked <= 2:
            for opener in rules["avoid_openings"]:
                if _match_term(opener, spoken):
                    add("P0", "slow_cold_open", lineno, f"Opening matched avoided phrase: {opener}", "Lead directly with the result, contrast, or core question")

        if non_empty_checked <= 3 and bool(eg_rules.get("forbid_table_of_contents_opening", False)) and toc_re is not None:
            if toc_re.search(spoken):
                add("P1", "toc_opening_forbidden", lineno, "Opening uses table-of-contents outline style", "Remove outline announcement and open with the main scene")
        if bool(eg_rules.get("forbid_empty_not_a_but_b_parallelism", False)) and not_a_re is not None:
            if not_a_re.search(spoken):
                add("P1", "empty_not_a_but_b", lineno, "Detected empty 'not A but B' parallelism", "State the concrete fact directly")
        if bool(eg_rules.get("forbid_marketing_soup_and_host_bridges", False)):
            for bridge in bridges_list:
                if _match_term(bridge, spoken):
                    add("P1", "marketing_soup_or_host_bridge", lineno, f"Detected marketing filler bridge: {bridge}", f"Replace '{bridge}' with a natural transition")

        for cliche in rules["banned_cliches"]:
            if _match_term(cliche, spoken):
                add("P1", "deai_cliche", lineno, f"Detected banned cliché: {cliche}", f"Rewrite '{cliche}' into plain spoken language")

        for pat_name, pat_re in rules["banned_patterns"]:
            if re.search(pat_re, spoken):
                add("P1", f"deai_pattern_{pat_name}", lineno, f"Matched banned sentence pattern: {pat_name}", "Split into direct, natural short sentences")

        for ew in banned_global:
            if _match_term(ew, spoken):
                add("P0", "extreme_or_avoid_word", lineno, f"Detected banned term: {ew}", f"Replace '{ew}' with neutral phrasing")

        if p_pol["forbid_external_urls"] and URL_RE.search(spoken):
            add("P0", "clean_platform_url", lineno, f"Clean platform '{plat}' forbids external URLs", "Remove external http(s):// URL")
        for zt in p_pol["strict_zero_terms"]:
            if zt in banned_global:
                continue
            if _match_term(zt, spoken):
                add("P0", "platform_strict_zero_term", lineno, f"Platform '{plat}' forbids term: {zt}", f"Remove or replace '{zt}'")

        if rules["max_beat_chars"] is not None:
            clean_len = len(re.sub(r"\s+", "", spoken))
            if clean_len > int(rules["max_beat_chars"]):
                ss = rules["sweet_spot_beat_chars"]
                hint = f"Split into beats of {ss[0]}-{ss[1]} chars" if ss else "Split into shorter spoken beats"
                add("P1", "beat_too_long", lineno, f"Beat length {clean_len} > max {rules['max_beat_chars']}", hint)

    # 3. Document-level naturalness / sterility check (>= 400 spoken chars, only if DNA requests min thresholds)
    all_spoken = STRIP_CUE_RE.sub("", "\n".join(ln for ln in lines if not ln.strip().startswith("#")))
    char_count = len(re.sub(r"\s+", "", all_spoken))
    particle_hits = sum(all_spoken.count(p) for p in rules["particles"] if p)
    quirk_vocab = list(dict.fromkeys(rules["catchphrases"] + rules["transitions"]))
    catchphrase_hits = sum(all_spoken.count(q) for q in rules["catchphrases"] if q)
    transition_hits = sum(all_spoken.count(t) for t in rules["transitions"] if t)
    quirk_hits = sum(all_spoken.count(q) for q in quirk_vocab if q)
    particles_per_1k = round((particle_hits / max(1, char_count)) * 1000.0, 2)
    quirks_per_1k = round((quirk_hits / max(1, char_count)) * 1000.0, 2)

    if char_count >= 400:
        if rules["particles"] and rules["min_particles_per_1k"] > 0 and particles_per_1k < rules["min_particles_per_1k"]:
            add(
                "P1",
                "sterile_no_particles",
                1,
                f"Particle density {particles_per_1k}/1k < {rules['min_particles_per_1k']}/1k",
                "Keep natural spoken particles per style_dna",
            )
        if quirk_vocab and rules["min_quirks_per_1k"] > 0 and quirks_per_1k < rules["min_quirks_per_1k"]:
            add(
                "P1",
                "sterile_no_quirks",
                1,
                f"Quirk/transition density {quirks_per_1k}/1k < {rules['min_quirks_per_1k']}/1k",
                "Incorporate creator transitions or catchphrases from style_dna",
            )

    title_report: Optional[Dict[str, Any]] = None
    if title is not None:
        title_report = lint_title(title, profile_dir=profile_dir, platform=plat, ruleset=ruleset)
        for tf in title_report["findings"]:
            add(tf["severity"], tf["code"], 0, tf["detail"], "Adjust title to satisfy title_grammar and platform compliance")

    p0_count = sum(1 for f in findings if f["severity"] == "P0")
    p1_count = sum(1 for f in findings if f["severity"] == "P1")
    passed = (p0_count == 0 and p1_count == 0)
    circuit_breaker = (not passed) and (round_num >= eff_max_rounds)

    repair_ticket = {
        "schema_version": "1.0",
        "round_num": round_num,
        "max_rounds": eff_max_rounds,
        "status": "PASS" if passed else ("CIRCUIT_BREAKER_TRIPPED" if circuit_breaker else "REPAIR_REQUIRED"),
        "p0_count": p0_count,
        "p1_count": p1_count,
        "action_items": [
            {"line": f["line"], "code": f["code"], "severity": f["severity"], "fix_hint": f["fix_hint"]}
            for f in findings
        ],
    }

    out_result: Dict[str, Any] = {
        "ok": passed,
        "platform": plat,
        "spoken_chars": char_count,
        "particles_per_1k": particles_per_1k,
        "quirks_per_1k": quirks_per_1k,
        "catchphrase_hits": catchphrase_hits,
        "transition_hits": transition_hits,
        "summary": {"total": len(findings), "p0": p0_count, "p1": p1_count},
        "findings": findings,
        "repair_ticket": repair_ticket,
    }
    if title_report is not None:
        out_result["title_report"] = title_report
    return out_result
