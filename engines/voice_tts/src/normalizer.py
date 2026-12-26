"""Text normalizer with zero-cue guard, externalized locale boundary rules & mixed spoken_unit_len."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engines.script_style.src.cues import parse_script
from .pace import _resolve_sentence_pause_min_ms

ENGINE_ROOT = Path(__file__).resolve().parents[1]
LOCALES_DIR = ENGINE_ROOT / "presets" / "locales"
VOICE_DEFAULTS_PATH = ENGINE_ROOT / "presets" / "voice_defaults.json"

_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_EN_WORD_RE = re.compile(r"[A-Za-z]+")
_DIGIT_RE = re.compile(r"\d+")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+", re.IGNORECASE)
_CLAUSE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])|(?<=\.)(?=\s)")


def _load_locale_rules(language: Optional[str]) -> Dict[str, Any]:
    if not language:
        return {"continuous_head_prefixes": [], "numeric_boundary_rules": []}
    lang = str(language).strip()
    candidates = [LOCALES_DIR / f"{lang}.json"]
    if lang.lower().startswith("zh") or lang.lower() == "bilingual":
        candidates.append(LOCALES_DIR / "zh-CN.json")
    elif lang.lower().startswith("en"):
        candidates.append(LOCALES_DIR / "en-US.json")
    for fp in candidates:
        if fp.is_file():
            return json.loads(fp.read_text(encoding="utf-8"))
    return {"continuous_head_prefixes": [], "numeric_boundary_rules": []}


def _load_stitch_defaults() -> Dict[str, Any]:
    data = json.loads(VOICE_DEFAULTS_PATH.read_text(encoding="utf-8"))
    return dict(data.get("stitch") or {})


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def _estimate_english_syllables(word: str) -> int:
    w = word.lower()
    if len(w) <= 3:
        if word.isupper() and len(word) >= 2:
            return len(word)
        return 1
    groups = _VOWEL_GROUP_RE.findall(w)
    count = len(groups)
    if w.endswith("e") and count > 1:
        count -= 1
    return max(1, count)


def spoken_unit_len(text: str) -> int:
    """Mixed CJK+Latin spoken unit count (han chars + English syllable equivalents + digits)."""
    if not text:
        return 0
    han = len(_HAN_RE.findall(text))
    en_units = sum(_estimate_english_syllables(w) for w in _EN_WORD_RE.findall(text))
    digits = sum(len(d) for d in _DIGIT_RE.findall(text))
    return han + en_units + digits


def _load_lexicon_and_pacing(profile_dir: Optional[Path]) -> Dict[str, Any]:
    sdef = _load_stitch_defaults()
    cfg: Dict[str, Any] = {
        "language": "",
        "english_terms": [],
        "polyphones": [],
        "domain_acronyms": [],
        "continuous_head_prefixes": [],
        "numeric_boundary_rules": [],
        "sweet_spot_beat_chars": [45, 78],
        "max_beat_chars": 92,
        "target_chars_per_sec": 4.8,
        "pause_ms": {
            "continuous": 180,
            "sentence": 220,
            "question": 280,
            "section": 380,
            "ending": int(sdef.get("default_ending_pause_ms", 550)),
        },
    }
    if not profile_dir:
        return cfg
    pub = _resolve_public_dir(profile_dir)
    prof_fp = pub / "profile.json"
    if prof_fp.exists():
        cfg["language"] = str(json.loads(prof_fp.read_text(encoding="utf-8")).get("language") or "")

    loc = _load_locale_rules(cfg["language"])
    cfg["continuous_head_prefixes"] = list(loc.get("continuous_head_prefixes") or [])
    cfg["numeric_boundary_rules"] = list(loc.get("numeric_boundary_rules") or [])

    lex_fp = pub / "voice_lexicon.json"
    if lex_fp.exists():
        lex = json.loads(lex_fp.read_text(encoding="utf-8"))
        cfg["english_terms"] = list(lex.get("english_terms") or [])
        cfg["polyphones"] = list(lex.get("polyphones") or [])
        cfg["domain_acronyms"] = list(lex.get("domain_acronyms") or [])
        if isinstance(lex.get("continuous_head_prefixes"), list):
            cfg["continuous_head_prefixes"] = [str(x) for x in lex["continuous_head_prefixes"] if str(x)]
        if isinstance(lex.get("numeric_boundary_rules"), list):
            cfg["numeric_boundary_rules"] = list(lex["numeric_boundary_rules"])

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
    """Apply boundary-protected numeric/polyphone/english term rules loaded from DNA/locale config."""
    tts_text = text
    applied: List[str] = []
    polyphone_hints: List[Dict[str, str]] = []

    for rule in cfg.get("numeric_boundary_rules") or []:
        pat_str = str(rule.get("pattern") or "")
        repl = str(rule.get("replacement") or "")
        label = str(rule.get("note") or f"{pat_str}->{repl}")
        if not pat_str:
            continue
        pat = re.compile(pat_str)
        new_text, n = pat.subn(repl, tts_text)
        if n > 0:
            tts_text = new_text
            applied.append(f"{label} (x{n})")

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
    paragraphs: List[str],
    sweet_min: int,
    sweet_max: int,
    max_units: int,
) -> List[Dict[str, Any]]:
    beats = []
    for p_idx, para in enumerate(paragraphs):
        buf = ""
        for sent in _CLAUSE_SPLIT_RE.split(para):
            combined = buf + sent
            units = spoken_unit_len(combined)
            if buf.strip() and (units > max_units or (spoken_unit_len(buf) >= sweet_min and units > sweet_max)):
                beats.append({"text": buf.strip(), "is_para_end": False, "para_index": p_idx})
                buf = sent
            else:
                buf = combined
        if buf.strip():
            beats.append({"text": buf.strip(), "is_para_end": True, "para_index": p_idx})
    return beats


def _bounded_parts(text: str, cfg: dict, limit: int) -> List[str]:
    """Bound both displayed and expanded speech. Prefer a natural midpoint."""
    spoken, _, _ = apply_lexicon_with_boundaries(text, cfg)
    if max(spoken_unit_len(text), spoken_unit_len(spoken)) <= limit:
        return [text]
    if len(text) <= 1:
        raise ValueError("A single lexicon entry exceeds the beat limit")
    mid = len(text) // 2
    points = [m.end() for m in re.finditer(r"[\s,，、:：]", text)
              if 0 < m.end() < len(text) and len(text) / 4 <= m.end() <= len(text) * 3 / 4]
    pos = min(points, key=lambda p: abs(p - mid)) if points else mid
    return (_bounded_parts(text[:pos].rstrip(), cfg, limit)
            + _bounded_parts(text[pos:].lstrip(), cfg, limit))


def normalize_script_to_plan(
    raw_text: str,
    profile_dir: Optional[Path] = None,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    parsed = parse_script(raw_text)
    if parsed["director_cues"]:
        raise ValueError(
            "Input text still contains director cue brackets '【' or '】'. "
            "Run script.sh strip-cues first before voice normalization."
        )

    cfg = _load_lexicon_and_pacing(profile_dir)
    sweet_min, sweet_max = int(cfg["sweet_spot_beat_chars"][0]), int(cfg["sweet_spot_beat_chars"][1])
    max_units = int(cfg["max_beat_chars"])
    pause_ms = cfg["pause_ms"]
    target_rate = float(cfg["target_chars_per_sec"])
    cont_prefixes = tuple(str(p) for p in (cfg.get("continuous_head_prefixes") or []) if str(p))

    paragraphs = [p["text"] for p in parsed["paragraphs"]]
    raw_beats = _split_into_beats(paragraphs, sweet_min=sweet_min, sweet_max=sweet_max, max_units=max_units)
    bounded = []
    for beat in raw_beats:
        parts = _bounded_parts(beat["text"], cfg, max_units)
        for i, part in enumerate(parts):
            bounded.append({**beat, "text": part, "is_question": part.endswith(("？", "?")),
                            "is_para_end": beat["is_para_end"] and i == len(parts) - 1})
    raw_beats = bounded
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
        nxt_head = raw_beats[idx + 1]["text"][:8].lower() if idx + 1 < len(raw_beats) else ""
        if idx + 1 == len(raw_beats):
            gap_ms = int(pause_ms.get("ending", 550))
        elif b["is_para_end"]:
            gap_ms = int(pause_ms.get("section", 380))
        elif b["is_question"]:
            gap_ms = int(pause_ms.get("question", 280))
        elif cont_prefixes and any(nxt_head.startswith(p.lower()) for p in cont_prefixes):
            gap_ms = int(pause_ms.get("continuous", 180))
        else:
            gap_ms = int(pause_ms.get("sentence", 220))

        plan_beats.append({
            "id": f"B{idx + 1:02d}",
            "source_line": b["para_index"] + 1,
            "script_line": parsed["source_lines"][b["para_index"]],
            "sentence_break_after": idx + 1 < len(raw_beats) and (
                b["is_para_end"] or disp.endswith(("。", "！", "？", ".", "!", "?", "；", ";"))
            ),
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
        "language": cfg["language"] or None,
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
    pause_min = _resolve_sentence_pause_min_ms(profile_dir)
    if pause_min is not None:
        plan["sentence_break_pause_min_ms"] = pause_min
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return plan
