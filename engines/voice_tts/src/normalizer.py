"""Text normalizer with zero-cue guard, boundary-protected lexicon rules & v2.6 spoken_unit_len."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_EN_WORD_RE = re.compile(r"[A-Za-z]+")
_DIGIT_RE = re.compile(r"\d+")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+", re.IGNORECASE)
_CLAUSE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])")

CONTINUOUS_HEAD_PREFIXES: Tuple[str, ...] = (
    "然后", "但是", "所以", "而且", "再加上", "或者", "毕竟", "另外", "同时", "接着", "甚至", "反而",
)

# Built-in boundary-protected numeric counter rule: "2句" -> "两句" (never mutates 第2句/12句/22句)
_BOUNDARY_RULES: Tuple[Tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"(?<![0-9第])2(?=句)"), "两", "2句->两句"),
    (re.compile(r"(?<![0-9第])2(?=个)"), "两", "2个->两个"),
    (re.compile(r"(?<![0-9第])2(?=步)"), "两", "2步->两步"),
)


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def _estimate_english_syllables(word: str) -> int:
    w = word.lower()
    if len(w) <= 3:
        # Likely short acronym or short word (e.g. API, CLI, TTS)
        if word.isupper() and len(word) >= 2:
            return len(word)
        return 1
    groups = _VOWEL_GROUP_RE.findall(w)
    count = len(groups)
    if w.endswith("e") and count > 1:
        count -= 1
    return max(1, count)


def spoken_unit_len(text: str) -> int:
    """
    v2.6 mixed ZH+EN spoken unit count (han chars + English syllable equivalents + digits).
    Prevents English-heavy beats from appearing artificially slow when counting Han chars only.
    """
    if not text:
        return 0
    han = len(_HAN_RE.findall(text))
    en_units = sum(_estimate_english_syllables(w) for w in _EN_WORD_RE.findall(text))
    digits = sum(len(d) for d in _DIGIT_RE.findall(text))
    return han + en_units + digits


def _load_lexicon_and_pacing(profile_dir: Optional[Path]) -> Dict[str, Any]:
    cfg: Dict[str, Any] = {
        "english_terms": [],
        "polyphones": [],
        "domain_acronyms": [],
        "sweet_spot_beat_chars": [45, 78],
        "max_beat_chars": 92,
        "target_chars_per_sec": 4.8,
        "pause_ms": {"continuous": 180, "sentence": 220, "question": 280, "section": 380},
    }
    if not profile_dir:
        return cfg
    pub = _resolve_public_dir(profile_dir)
    lex_fp = pub / "voice_lexicon.json"
    if lex_fp.exists():
        lex = json.loads(lex_fp.read_text(encoding="utf-8"))
        cfg["english_terms"] = list(lex.get("english_terms") or [])
        cfg["polyphones"] = list(lex.get("polyphones") or [])
        cfg["domain_acronyms"] = list(lex.get("domain_acronyms") or [])
    sd_fp = pub / "style_dna.json"
    if sd_fp.exists():
        sd = json.loads(sd_fp.read_text(encoding="utf-8"))
        p = sd.get("pacing") or {}
        if isinstance(p.get("sweet_spot_beat_chars"), list) and len(p["sweet_spot_beat_chars"]) == 2:
            cfg["sweet_spot_beat_chars"] = p["sweet_spot_beat_chars"]
        if p.get("max_beat_chars"):
            cfg["max_beat_chars"] = int(p["max_beat_chars"])
        if p.get("target_chars_per_sec"):
            cfg["target_chars_per_sec"] = float(p["target_chars_per_sec"])
        if isinstance(p.get("pause_ms"), dict):
            cfg["pause_ms"].update(p["pause_ms"])
    return cfg


def apply_lexicon_with_boundaries(text: str, cfg: Dict[str, Any]) -> Tuple[str, List[str], List[Dict[str, str]]]:
    """Apply boundary-protected numeric/polyphone/english term rules and emit polyphone reading hints."""
    tts_text = text
    applied: List[str] = []
    polyphone_hints: List[Dict[str, str]] = []

    # 1. Built-in numeric counter boundary rules
    for pat, repl, label in _BOUNDARY_RULES:
        new_text, n = pat.subn(repl, tts_text)
        if n > 0:
            tts_text = new_text
            applied.append(f"{label} (x{n})")

    # 2. English terms from voice_lexicon.json (word-boundary safe)
    for item in cfg.get("english_terms") or []:
        term = str(item.get("term") or "").strip()
        hint = str(item.get("spoken_hint") or "").strip()
        if not term or not hint or term == hint:
            continue
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])")
        new_text, n = pat.subn(hint, tts_text)
        if n > 0:
            tts_text = new_text
            applied.append(f"{term}->{hint} (x{n})")

    # 3. Domain acronyms (word-boundary safe; only replace when spoken_hint differs)
    for item in cfg.get("domain_acronyms") or []:
        acr = str(item.get("acronym") or "").strip()
        hint = str(item.get("spoken_hint") or "").strip()
        if not acr or not hint or acr == hint:
            continue
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(acr)}(?![A-Za-z0-9])")
        new_text, n = pat.subn(hint, tts_text)
        if n > 0:
            tts_text = new_text
            applied.append(f"{acr}->{hint} (x{n})")

    # 4. Polyphones: emit structured reading hints for every matched phrase; apply tts_replace (or legacy replace) if set
    for item in cfg.get("polyphones") or []:
        phrase = str(item.get("phrase") or "").strip()
        reading_hint = str(item.get("reading_hint") or "").strip()
        repl = str(item.get("tts_replace") or item.get("replace") or "").strip()
        if phrase and phrase in tts_text:
            polyphone_hints.append({"phrase": phrase, "reading_hint": reading_hint})
            if repl and phrase != repl:
                cnt = tts_text.count(phrase)
                tts_text = tts_text.replace(phrase, repl)
                applied.append(f"{phrase}->{repl} (x{cnt})")

    return tts_text, applied, polyphone_hints


def _split_into_beats(
    clean_text: str,
    sweet_min: int,
    sweet_max: int,
    max_units: int,
) -> List[Dict[str, Any]]:
    paragraphs = [p.strip() for p in clean_text.splitlines() if p.strip() and not p.strip().startswith("#")]
    beats: List[Dict[str, Any]] = []
    for p_idx, para in enumerate(paragraphs):
        sentences = [s.strip() for s in _CLAUSE_SPLIT_RE.split(para) if s.strip()]
        buf: List[str] = []
        buf_units = 0
        for s_idx, sent in enumerate(sentences):
            su = spoken_unit_len(sent)
            if buf and (buf_units + su > max_units or (buf_units >= sweet_min and buf_units + su > sweet_max)):
                joined = "".join(buf)
                beats.append({
                    "text": joined,
                    "is_para_end": False,
                    "is_question": joined.endswith(("？", "?")),
                    "para_index": p_idx,
                })
                buf = [sent]
                buf_units = su
            else:
                buf.append(sent)
                buf_units += su
        if buf:
            joined = "".join(buf)
            beats.append({
                "text": joined,
                "is_para_end": True,
                "is_question": joined.endswith(("？", "?")),
                "para_index": p_idx,
            })
    return beats


def normalize_script_to_plan(
    raw_text: str,
    profile_dir: Optional[Path] = None,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    # Hard code-level zero director-cue residue assertion
    if "【" in raw_text or "】" in raw_text:
        raise ValueError(
            "Input text still contains director cue brackets '【' or '】'. "
            "Run script.sh strip-cues first before voice normalization."
        )

    cfg = _load_lexicon_and_pacing(profile_dir)
    sweet_min, sweet_max = int(cfg["sweet_spot_beat_chars"][0]), int(cfg["sweet_spot_beat_chars"][1])
    max_units = int(cfg["max_beat_chars"])
    pause_ms = cfg["pause_ms"]
    target_rate = float(cfg["target_chars_per_sec"])

    raw_beats = _split_into_beats(raw_text, sweet_min=sweet_min, sweet_max=sweet_max, max_units=max_units)
    if not raw_beats:
        raise ValueError("Input text produced zero speakable beats.")

    plan_beats: List[Dict[str, Any]] = []
    all_applied: List[str] = []
    total_polyphone_hints = 0
    for idx, b in enumerate(raw_beats):
        disp = b["text"]
        tts_text, applied, phints = apply_lexicon_with_boundaries(disp, cfg)
        all_applied.extend(applied)
        total_polyphone_hints += len(phints)
        units_disp = spoken_unit_len(disp)
        units_tts = spoken_unit_len(tts_text)
        # Determine natural breath gap after this beat
        nxt_head = raw_beats[idx + 1]["text"][:4] if idx + 1 < len(raw_beats) else ""
        if idx + 1 == len(raw_beats):
            gap_ms = 550
        elif b["is_para_end"]:
            gap_ms = int(pause_ms.get("section", 380))
        elif b["is_question"]:
            gap_ms = int(pause_ms.get("question", 280))
        elif any(nxt_head.startswith(p) for p in CONTINUOUS_HEAD_PREFIXES):
            gap_ms = int(pause_ms.get("continuous", 180))
        else:
            gap_ms = int(pause_ms.get("sentence", 220))

        plan_beats.append({
            "id": f"B{idx + 1:02d}",
            "display_text": disp,
            "tts_text": tts_text,
            "spoken_units": units_disp,
            "tts_spoken_units": units_tts,
            "est_dur_s": round(max(0.4, units_tts / max(1.0, target_rate)), 3),
            "is_para_end": b["is_para_end"],
            "is_question": b["is_question"],
            "gap_after_ms": gap_ms,
            "lexicon_applied": applied,
            "polyphone_hints": phints,
        })

    plan = {
        "schema_version": "1.0",
        "pipeline_version": "v2.6",
        "target_spoken_units_per_sec": target_rate,
        "sweet_spot_units": [sweet_min, sweet_max],
        "max_units": max_units,
        "beat_count": len(plan_beats),
        "total_spoken_units": sum(b["spoken_units"] for b in plan_beats),
        "total_est_dur_s": round(sum(b["est_dur_s"] + b["gap_after_ms"] / 1000.0 for b in plan_beats), 3),
        "lexicon_rules_applied_count": len(all_applied),
        "polyphone_hints_count": total_polyphone_hints,
        "beats": plan_beats,
    }
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return plan
