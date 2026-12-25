"""Customize a 'one take, two uses' teleprompter cue card from external templates + creator DNA."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def _load_cue_template(language: Optional[str] = None) -> Dict[str, Any]:
    lang = (language or "zh-CN").strip()
    candidates = [TEMPLATES_DIR / f"cue_card_{lang}.json"]
    if "-" in lang:
        base = lang.split("-", 1)[0].lower()
        for fp in sorted(TEMPLATES_DIR.glob(f"cue_card_{base}-*.json")):
            candidates.append(fp)
    elif lang.lower().startswith("en"):
        candidates.append(TEMPLATES_DIR / "cue_card_en-US.json")
    elif lang.lower() in {"bilingual", "zh"}:
        candidates.append(TEMPLATES_DIR / "cue_card_zh-CN.json")
    candidates.append(TEMPLATES_DIR / "cue_card_zh-CN.json")
    for fp in candidates:
        if fp.is_file():
            return json.loads(fp.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"No cue_card template found under {TEMPLATES_DIR}")


BASE_BLOCKS: List[Dict[str, Any]] = list(_load_cue_template("zh-CN").get("speaking_blocks", []))


def load_lexicon_terms(lexicon_path: Path) -> List[str]:
    """Load English terms, polyphones, and acronyms from public/voice_lexicon.json."""
    if not lexicon_path.exists():
        raise FileNotFoundError(f"Lexicon file not found: {lexicon_path}")
    data = json.loads(lexicon_path.read_text(encoding="utf-8"))
    terms: List[str] = []
    for item in data.get("english_terms", []):
        if isinstance(item, dict) and item.get("term"):
            terms.append(str(item["term"]).strip())
    for item in data.get("polyphones", []):
        if isinstance(item, dict) and item.get("phrase"):
            terms.append(str(item["phrase"]).strip())
    for item in data.get("domain_acronyms", []):
        if isinstance(item, dict) and item.get("acronym"):
            terms.append(str(item["acronym"]).strip())
    return terms


def _load_profile_context(profile_dir: Optional[Path]) -> Dict[str, Any]:
    ctx: Dict[str, Any] = {}
    if profile_dir is None:
        return ctx
    p = Path(profile_dir).resolve()
    pub = p / "public" if (p / "public").is_dir() else p
    for key, fname in (
        ("profile", "profile.json"),
        ("brand_visual", "brand_visual.json"),
        ("edit_grammar", "edit_grammar.json"),
        ("style_dna", "style_dna.json"),
    ):
        fp = pub / fname
        if fp.is_file():
            try:
                ctx[key] = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                pass
    return ctx


def _inject_domain_terms(terms: List[str], tpl_cfg: Dict[str, Any]) -> List[str]:
    clean: List[str] = []
    seen = set()
    for t in terms:
        s = t.strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            clean.append(s)
    if not clean:
        return []
    sentences: List[str] = []
    step = 3
    templates = list(tpl_cfg.get("domain_term_templates") or ["Key terms: {chunk}."])
    join_two = str(tpl_cfg.get("domain_join_two") or "{a} and {b}")
    join_sep = str(tpl_cfg.get("domain_join_many_sep") or ", ")
    join_last = str(tpl_cfg.get("domain_join_last") or ", and ")
    for idx in range(0, len(clean), step):
        group = clean[idx:idx + step]
        if len(group) == 1:
            chunk = group[0]
        elif len(group) == 2:
            chunk = join_two.format(a=group[0], b=group[1])
        else:
            chunk = join_sep.join(group[:-1]) + f"{join_last}{group[-1]}"
        tpl = templates[(idx // step) % len(templates)]
        sentences.append(tpl.format(chunk=chunk))
    return sentences


def _format_text(text: str, vars_map: Dict[str, Any]) -> str:
    try:
        return text.format(**vars_map)
    except Exception:
        return text


def generate_cue_card(
    domain_terms: Optional[List[str]] = None,
    include_listening: bool = True,
    target_minutes: float = 15.0,
    creator_label: Optional[str] = None,
    profile_dir: Optional[Path] = None,
    lexicon_path: Optional[Path] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    pctx = _load_profile_context(profile_dir)
    resolved_lang = language or str((pctx.get("profile") or {}).get("language") or "zh-CN")
    tpl_cfg = _load_cue_template(resolved_lang)
    resolved_label = (
        creator_label
        or str((pctx.get("profile") or {}).get("display_name") or "").strip()
        or str(tpl_cfg.get("default_creator_label") or "Creator Channel")
    )

    vars_map = dict(tpl_cfg.get("defaults") or {})
    bgm = (pctx.get("brand_visual") or {}).get("bgm_profile") or {}
    if isinstance(bgm.get("target_lufs_narration"), (int, float)):
        vars_map["narration_lufs"] = bgm["target_lufs_narration"]
    if isinstance(bgm.get("true_peak_dbtp"), (int, float)):
        vars_map["true_peak_dbtp"] = bgm["true_peak_dbtp"]
    av = (pctx.get("edit_grammar") or {}).get("avatar_policy") or {}
    if isinstance(av.get("target_ratio"), (int, float)):
        vars_map["avatar_pct"] = int(round(float(av["target_ratio"]) * 100))
    if isinstance(av.get("fullscreen_open_sec"), (int, float)):
        vars_map["opening_sec"] = f"{float(av['fullscreen_open_sec']):g}"

    merged_terms: List[str] = []
    loaded_from: Optional[str] = None
    if lexicon_path is not None:
        merged_terms.extend(load_lexicon_terms(lexicon_path))
        loaded_from = str(lexicon_path)
    elif profile_dir is not None:
        p = Path(profile_dir).resolve()
        candidate = p / "public" / "voice_lexicon.json"
        if not candidate.exists():
            candidate = p / "voice_lexicon.json"
        if candidate.exists():
            merged_terms.extend(load_lexicon_terms(candidate))
            loaded_from = str(candidate)
    if domain_terms:
        merged_terms.extend(domain_terms)

    dedup_terms: List[str] = []
    seen = set()
    for t in merged_terms:
        s = t.strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            dedup_terms.append(s)

    blocks: List[Dict[str, Any]] = []
    for blk in tpl_cfg.get("speaking_blocks", []):
        copied = {
            "id": blk["id"],
            "title": _format_text(str(blk["title"]), vars_map),
            "emotion": _format_text(str(blk["emotion"]), vars_map),
            "duration_min": blk["duration_min"],
            "lines": [_format_text(str(ln), vars_map) for ln in blk["lines"]],
        }
        if blk["id"] == "B05" and dedup_terms:
            copied["lines"].extend(_inject_domain_terms(dedup_terms, tpl_cfg))
        blocks.append(copied)

    listening_block: Optional[Dict[str, Any]] = None
    if include_listening and isinstance(tpl_cfg.get("listening_block"), dict):
        lb_raw = tpl_cfg["listening_block"]
        listening_block = {
            "id": lb_raw["id"],
            "title": str(lb_raw["title"]),
            "emotion": str(lb_raw["emotion"]),
            "duration_min": lb_raw["duration_min"],
            "instructions": list(lb_raw["instructions"]),
        }

    speak_min = round(sum(b["duration_min"] for b in blocks), 1)
    listen_min = listening_block["duration_min"] if listening_block else 0.0
    total_min = round(speak_min + listen_min, 1)

    return {
        "ok": True,
        "language": tpl_cfg.get("language", resolved_lang),
        "creator_label": resolved_label,
        "target_minutes": target_minutes,
        "speaking_minutes": speak_min,
        "listening_minutes": listen_min,
        "total_minutes": total_min,
        "lexicon_source": loaded_from,
        "domain_terms_injected": dedup_terms,
        "speaking_blocks": blocks,
        "listening_block": listening_block,
        "tips": list(tpl_cfg.get("tips") or []),
    }


def render_cue_card_markdown(card: Dict[str, Any]) -> str:
    is_en = str(card.get("language") or "").lower().startswith("en")
    lines = [
        (f"# One-Take Teleprompter Cue Card · {card['creator_label']}" if is_en else f"# 一鱼两吃定制提词卡 · {card['creator_label']}"),
        "",
        (
            f"- **Duration Plan**: ~{card['total_minutes']} min (speaking {card['speaking_minutes']} min + listening {card['listening_minutes']} min)"
            if is_en
            else f"- **总时长规划**：约 {card['total_minutes']} 分钟（说话 {card['speaking_minutes']} 分钟 + 闭口静听 {card['listening_minutes']} 分钟）"
        ),
    ]
    if card.get("lexicon_source"):
        lines.append(f"- **{'Lexicon Source' if is_en else '已关联词库'}**：`{card['lexicon_source']}`")
    if card["domain_terms_injected"]:
        lines.append(f"- **{'Injected Domain Terms' if is_en else '已注入行业专词'}**：{', '.join(card['domain_terms_injected'])}")
    lines.extend(["", "## Recording Tips" if is_en else "## 录制小贴士", ""])
    for tip in card["tips"]:
        lines.append(f"- {tip}")

    for blk in card["speaking_blocks"]:
        lines.extend([
            "",
            f"## {blk['id']} · {blk['title']}",
            "",
            f"> {'Tone' if is_en else '语气提示'}：{blk['emotion']}",
            "",
        ])
        for sent in blk["lines"]:
            lines.append(f"- {sent}")

    if card.get("listening_block"):
        lb = card["listening_block"]
        lines.extend([
            "",
            f"## {lb['id']} · {lb['title']}",
            "",
            f"> {'Posture' if is_en else '状态提示'}：{lb['emotion']}",
            "",
        ])
        for inst in lb["instructions"]:
            lines.append(f"- {inst}")

    return "\n".join(lines) + "\n"
