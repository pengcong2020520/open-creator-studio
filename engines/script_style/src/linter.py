"""Deterministic de-AI linter and repair-ticket generator for creator-script-style."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_CLICHES: Tuple[str, ...] = (
    "综上所述", "值得一提的是", "赋能", "抓手", "矩阵", "闭环",
    "毫无疑问", "总而言之", "让我们拭目以待", "在当今数字化时代",
)
DEFAULT_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("not_only_but_also", r"不仅.{1,30}更"),
)
TOC_OPENING_RE = re.compile(
    r"(?:(?:今天|这期|本期|下面)(?:咱们|我们)?(?:过|聊|讲|看)(?:这)?[两三四五六几](?:件事|块|步|个部分|大块)|一块过[两三四五六几]件事)"
)
NOT_A_BUT_B_RE = re.compile(r"不是[^，。！？；\n]{1,24}[，,、]?\s*而是")
MARKETING_SOUP_BRIDGES: Tuple[str, ...] = (
    "心里就踏实多了",
    "这样才做得长久",
    "把底子搭稳以后再往下走",
    "前面讲完了接下来看真家伙",
    "干货满满",
    "建议收藏转发",
    "听完你就懂了",
)
TITLE_CLICKBAIT_PHRASES: Tuple[str, ...] = (
    "免费开源！一条龙",
    "一个人太累",
    "全网最强",
    "震惊",
    "建议立刻收藏",
)
EXTREME_WORDS: Tuple[str, ...] = ("最好", "最强", "第一", "唯一", "100%", "彻底")
DEFAULT_AVOID_OPENINGS: Tuple[str, ...] = ("之前我录过一期", "上期回顾", "大家好欢迎来到", "在开始今天的内容之前")
CLEAN_PLATFORMS = {"xiaohongshu", "douyin"}
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
STRIP_CUE_RE = re.compile(r"【[^】]*】")


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def _load_profile_rules(profile_dir: Optional[Path]) -> Dict[str, Any]:
    rules: Dict[str, Any] = {
        "banned_cliches": list(DEFAULT_CLICHES),
        "avoid_openings": list(DEFAULT_AVOID_OPENINGS),
        "avoid_words": [],
        "particles": ["啊", "呢", "吧", "其实"],
        "catchphrases": [],
        "transitions": [],
        "min_quirks_per_1k": 3.0,
        "min_particles_per_1k": 4.0,
        "sweet_spot_beat_chars": [45, 78],
        "max_beat_chars": 92,
        "expression_guardrails": {},
        "title_grammar": {},
        "platform_compliance_gates": {},
    }
    if not profile_dir:
        return rules
    pub = _resolve_public_dir(profile_dir)
    sd_fp = pub / "style_dna.json"
    if sd_fp.exists():
        sd = json.loads(sd_fp.read_text(encoding="utf-8"))
        deai = sd.get("deai_rules") or {}
        if isinstance(deai.get("banned_cliches"), list):
            for w in deai["banned_cliches"]:
                if w and w not in rules["banned_cliches"]:
                    rules["banned_cliches"].append(str(w))
        if isinstance(deai.get("avoid_openings"), list):
            for w in deai["avoid_openings"]:
                if w and w not in rules["avoid_openings"]:
                    rules["avoid_openings"].append(str(w))
        cm = sd.get("colloquial_markers") or {}
        if isinstance(cm.get("particles"), list) and cm["particles"]:
            rules["particles"] = [str(x) for x in cm["particles"]]
        if isinstance(cm.get("catchphrases"), list):
            rules["catchphrases"] = [str(x) for x in cm["catchphrases"]]
        if isinstance(sd.get("transitions"), list):
            rules["transitions"] = [str(x) for x in sd["transitions"]]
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
        tr = ch.get("title_rules") if isinstance(ch.get("title_rules"), dict) else {}
        if isinstance(tr.get("avoid_words"), list):
            rules["avoid_words"] = [str(w) for w in tr["avoid_words"] if str(w).strip()]
        if isinstance(ch.get("title_grammar"), dict):
            rules["title_grammar"] = dict(ch["title_grammar"])
        if isinstance(ch.get("platform_compliance_gates"), dict):
            rules["platform_compliance_gates"] = dict(ch["platform_compliance_gates"])
    return rules


def lint_title(
    title: str,
    profile_dir: Optional[Path] = None,
    platform: str = "bilibili",
) -> Dict[str, Any]:
    """Validate candidate video title against title_grammar and platform_compliance_gates."""
    rules = _load_profile_rules(profile_dir)
    tg = rules.get("title_grammar") or {}
    pcg = rules.get("platform_compliance_gates") or {}
    plat = platform.lower()
    clean = title.strip()
    length = len(clean)
    findings: List[Dict[str, Any]] = []

    def add(severity: str, code: str, detail: str) -> None:
        findings.append({"severity": severity, "code": code, "detail": detail})

    if not clean:
        add("P0", "empty_title", "标题不能为空")

    pcr = tg.get("preferred_char_range")
    if isinstance(pcr, list) and len(pcr) == 2:
        if length < int(pcr[0]):
            add("P1", "title_too_short", f"标题长度 {length} 字 < 建议下限 {pcr[0]} 字")
        if length > int(pcr[1]):
            add("P1", "title_over_preferred_range", f"标题长度 {length} 字 > 建议上限 {pcr[1]} 字")

    pmc = tg.get("platform_max_chars")
    if isinstance(pmc, dict) and plat in pmc:
        cap = int(pmc[plat])
        if length > cap:
            add("P0", "title_exceeds_platform_max", f"{plat} 标题长度 {length} 字 > 平台硬上限 {cap} 字")

    if bool(tg.get("forbid_jargon_list_and_clickbait", False)):
        for cb in TITLE_CLICKBAIT_PHRASES:
            if cb in clean:
                add("P1", "title_clickbait_forbidden", f"标题命中营销号/焦虑腔短语: {cb}")
        if sum(clean.count(sep) for sep in ("·", "/", "+")) >= 3:
            add("P1", "title_jargon_list_forbidden", "标题堆砌过多术语分隔清单，请收束为一句话核心大事件")

    for ew in list(EXTREME_WORDS) + rules["avoid_words"]:
        if ew and ew in clean:
            add("P0", "title_extreme_word", f"标题命中极限/禁用词: {ew}")

    if plat == "xiaohongshu":
        if pcg.get("xiaohongshu_forbid_external_urls", True) and URL_RE.search(clean):
            add("P0", "title_clean_platform_url", "小红书标题禁止出现外链 URL")
        for term in pcg.get("xiaohongshu_strict_zero_terms") or []:
            t = str(term).strip()
            if not t:
                continue
            matched = (t.lower() in clean.lower()) if t.isascii() else (t in clean)
            if matched:
                add("P0", "title_platform_zero_term", f"小红书标题命中零容忍词: {t}")
    elif plat in CLEAN_PLATFORMS and URL_RE.search(clean):
        add("P0", "title_clean_platform_url", f"{plat} 标题禁止出现外链 URL")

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
    platform: str = "bilibili",
    round_num: int = 1,
    max_rounds: int = 3,
    title: Optional[str] = None,
) -> Dict[str, Any]:
    rules = _load_profile_rules(profile_dir)
    eg_rules = rules.get("expression_guardrails") or {}
    pcg = rules.get("platform_compliance_gates") or {}
    lines = script_text.splitlines()
    findings: List[Dict[str, Any]] = []
    plat = platform.lower()

    def add(severity: str, code: str, lineno: int, detail: str, fix_hint: str) -> None:
        findings.append({
            "severity": severity,
            "code": code,
            "line": lineno,
            "detail": detail,
            "fix_hint": fix_hint,
        })

    # 1. Bracket balance check for 【...】 director tags
    depth = 0
    for lineno, line in enumerate(lines, start=1):
        for ch in line:
            if ch == "【":
                depth += 1
            elif ch == "】":
                depth -= 1
                if depth < 0:
                    add("P0", "unclosed_cue_bracket", lineno, "发现多余的闭合符 】", "补全或删除不成对的 【...】 导演指令")
                    depth = 0
    if depth > 0:
        add("P0", "unclosed_cue_bracket", len(lines), f"存在 {depth} 个未闭合的 【 导演指令符", "闭合所有 【...】 标签后再进入配音")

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

        # Cold open check (first 2 spoken lines)
        if non_empty_checked <= 2:
            for opener in rules["avoid_openings"]:
                if opener in spoken:
                    add("P0", "slow_cold_open", lineno, f"开头命中慢热套话: {opener}", "0 秒直给结果、反差或真实痛点")

        # v1.2 expression_guardrails (DNA-driven)
        if non_empty_checked <= 3 and bool(eg_rules.get("forbid_table_of_contents_opening", False)):
            if TOC_OPENING_RE.search(spoken):
                add("P1", "toc_opening_forbidden", lineno, "开场命中目录提纲报幕腔", "删除提纲报幕，直接抛出核心场景或问题")
        if bool(eg_rules.get("forbid_empty_not_a_but_b_parallelism", False)):
            if NOT_A_BUT_B_RE.search(spoken):
                add("P1", "empty_not_a_but_b", lineno, "命中空洞「不是……而是……」AI 排比句式", "改为直白具体事实陈述")
        if bool(eg_rules.get("forbid_marketing_soup_and_host_bridges", False)):
            for bridge in MARKETING_SOUP_BRIDGES:
                if bridge in spoken:
                    add("P1", "marketing_soup_or_host_bridge", lineno, f"命中营销鸡汤/主持人过场: {bridge}", f"删去或改写为自然口语过渡，替代 '{bridge}'")

        # Clichés & AI patterns
        for cliché in rules["banned_cliches"]:
            if cliché and cliché in spoken:
                add("P1", "deai_cliche", lineno, f"命中套话/黑话: {cliché}", f"删去或改写为具体口语动作，替代 '{cliché}'")

        for pat_name, pat_re in DEFAULT_PATTERNS:
            if re.search(pat_re, spoken):
                add("P1", f"deai_pattern_{pat_name}", lineno, f"命中典型 AI 句式: {pat_name}", "拆成两句短平快大白话")

        # Extreme compliance words
        for ew in list(EXTREME_WORDS) + rules["avoid_words"]:
            if ew and ew in spoken:
                add("P0", "extreme_or_avoid_word", lineno, f"命中极限/禁用词: {ew}", f"替换为中性客观描述，移除 '{ew}'")

        # Clean-platform external URL & strict zero-term guards
        if plat == "xiaohongshu":
            if pcg.get("xiaohongshu_forbid_external_urls", True) and URL_RE.search(spoken):
                add("P0", "clean_platform_url", lineno, f"洁净平台 {plat} 稿件包含外链 URL", "移除 https:// 或 http:// 外链")
            for zt in pcg.get("xiaohongshu_strict_zero_terms") or []:
                t = str(zt).strip()
                if not t or t in EXTREME_WORDS:
                    continue
                matched = (t.lower() in spoken.lower()) if t.isascii() else (t in spoken)
                if matched:
                    add("P0", "platform_strict_zero_term", lineno, f"小红书命中零容忍词: {t}", f"移除或替换为洁净平台合规表达，去掉 '{t}'")
        elif plat in CLEAN_PLATFORMS and URL_RE.search(spoken):
            add("P0", "clean_platform_url", lineno, f"洁净平台 {plat} 稿件包含外链 URL", "移除 https:// 或 http:// 外链")

        # Beat max length check (for single spoken paragraphs)
        clean_len = len(re.sub(r"\s+", "", spoken))
        if clean_len > rules["max_beat_chars"]:
            add(
                "P1",
                "beat_too_long",
                lineno,
                f"单拍长度 {clean_len} 字 > 上限 {rules['max_beat_chars']} 字",
                f"按自然意群拆分成 {rules['sweet_spot_beat_chars'][0]}–{rules['sweet_spot_beat_chars'][1]} 字甜点拍",
            )

    # 3. Document-level naturalness / sterility check (>= 400 spoken chars)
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
        if particles_per_1k < rules["min_particles_per_1k"]:
            add(
                "P1",
                "sterile_no_particles",
                1,
                f"语气词密度 {particles_per_1k}/1k < {rules['min_particles_per_1k']}/1k",
                "适当保留自然语气词，避免过度书面腔",
            )
        if quirk_vocab and quirks_per_1k < rules["min_quirks_per_1k"]:
            add(
                "P1",
                "sterile_no_quirks",
                1,
                f"个人口癖/过渡词密度 {quirks_per_1k}/1k < {rules['min_quirks_per_1k']}/1k",
                "参考 retrieve 召回片段补充自然连接与个人表达习惯",
            )

    title_report: Optional[Dict[str, Any]] = None
    if title is not None:
        title_report = lint_title(title, profile_dir=profile_dir, platform=plat)
        for tf in title_report["findings"]:
            add(tf["severity"], tf["code"], 0, tf["detail"], "按 title_grammar 与平台规范调整标题")

    p0_count = sum(1 for f in findings if f["severity"] == "P0")
    p1_count = sum(1 for f in findings if f["severity"] == "P1")
    passed = (p0_count == 0 and p1_count == 0)
    circuit_breaker = (not passed) and (round_num >= max_rounds)

    repair_ticket = {
        "schema_version": "1.0",
        "round_num": round_num,
        "max_rounds": max_rounds,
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
