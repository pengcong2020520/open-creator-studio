"""Extract deterministic speaking style statistics and sanitized RAG chunks."""
from __future__ import annotations

import copy
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .validator import resolve_public_dir, validate_document

PRESETS_DIR = Path(__file__).resolve().parent.parent / "presets"
LOCALES_DIR = PRESETS_DIR / "locales"

_NEUTRAL_LOCALE: Dict[str, Any] = {
    "language": "neutral",
    "transitions": [],
    "fallback_transitions": ["next", "for example", "in contrast"],
    "particles": [],
    "fallback_particles": [],
    "default_cliches": [],
    "default_avoid_openings": [],
    "default_tone_keywords": ["conversational", "practical"],
    "default_persona_summary": "Initial style profile extracted statistically from creator transcripts.",
    "default_pacing": {
        "target_chars_per_sec": 6.0,
        "sweet_spot_beat_chars": [45, 90],
        "max_beat_chars": 140,
        "pause_ms": {
            "continuous": 180,
            "sentence": 220,
            "question": 280,
            "section": 380,
        },
    },
}


def _detect_text_language(text: str) -> str:
    cjk_count = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin_count = len(re.findall(r"[A-Za-z]", text))
    if cjk_count >= max(10, latin_count // 3):
        return "zh-CN"
    if latin_count > 0:
        return "en-US"
    return "neutral"


def _load_locale_pack(language: Optional[str]) -> Dict[str, Any]:
    if not language:
        return copy.deepcopy(_NEUTRAL_LOCALE)
    lang = language.strip()
    candidates = [LOCALES_DIR / f"{lang}.json"]
    if "-" in lang:
        base = lang.split("-", 1)[0].lower()
        for fp in sorted(LOCALES_DIR.glob(f"{base}-*.json")) if LOCALES_DIR.is_dir() else []:
            candidates.append(fp)
    elif lang.lower() == "bilingual":
        candidates.append(LOCALES_DIR / "zh-CN.json")
    for fp in candidates:
        if fp.is_file():
            data = json.loads(fp.read_text(encoding="utf-8"))
            merged = copy.deepcopy(_NEUTRAL_LOCALE)
            merged.update(data)
            return merged
    return copy.deepcopy(_NEUTRAL_LOCALE)


_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_URL_RE = re.compile(r"https?://\S+")
_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_UNIX_HOME_RE = re.compile(r"/(?:Users|home|Volumes|root)/[^\s\"'<>]+")
_WIN_HOME_RE = re.compile(r"[A-Za-z]:[\\/][Uu]sers[\\/][^\s\"'<>]+")
_SENT_SPLIT_RE = re.compile(r"([。！？!?；;\n]+|(?<!\d)\.(?!\d))")


def sanitize_text(text: str) -> str:
    """Strip PII-like tokens (emails, URLs, phones, local paths) before emitting chunks."""
    out = _EMAIL_RE.sub("[EMAIL]", text)
    out = _URL_RE.sub("[URL]", out)
    out = _PHONE_RE.sub("[PHONE]", out)
    out = _UNIX_HOME_RE.sub("[LOCAL_PATH]", out)
    out = _WIN_HOME_RE.sub("[LOCAL_PATH]", out)
    return out


def _collect_texts(inputs: List[Path]) -> List[str]:
    docs: List[str] = []
    for p in inputs:
        if p.is_file():
            docs.append(p.read_text(encoding="utf-8", errors="ignore"))
        elif p.is_dir():
            for fp in sorted(p.rglob("*")):
                if fp.is_file() and fp.suffix.lower() in {".txt", ".md"}:
                    docs.append(fp.read_text(encoding="utf-8", errors="ignore"))
    return docs


def _split_sentences_with_punct(text: str) -> List[Tuple[str, str]]:
    """Split text into (sentence_body, original_ending_punct) pairs."""
    tokens = _SENT_SPLIT_RE.split(text)
    out: List[Tuple[str, str]] = []
    i = 0
    while i < len(tokens):
        body = tokens[i].strip(" \t\r-*>#")
        sep = tokens[i + 1] if i + 1 < len(tokens) else ""
        # Keep the first explicit sentence punctuation if present
        punct = ""
        for ch in sep:
            if ch in "。！？!?；;.":
                punct = ch
                break
        if len(body) >= 4:
            default_punct = "。" if re.search(r"[\u4e00-\u9fff]", body) else "."
            out.append((body, punct or default_punct))
        i += 2
    return out


def _percentile(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return round(float(s[idx]), 2)


def _extract_candidate_catchphrases(sentences: List[str], top_k: int = 8) -> List[str]:
    counts: Counter[str] = Counter()
    for s in sentences:
        for clause in re.split(r"[，,：:、]", s):
            c = clause.strip()
            if 3 <= len(c) <= 8 and re.fullmatch(r"[\u4e00-\u9fff]+", c):
                counts[c] += 1
    repeated = [phrase for phrase, cnt in counts.most_common(40) if cnt >= 2]
    return repeated[:top_k]


def extract_style(
    input_paths: List[Path],
    profile_dir: Optional[Path] = None,
    out_chunks_path: Optional[Path] = None,
    out_style_path: Optional[Path] = None,
    chunk_chars: int = 160,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    docs = _collect_texts(input_paths)
    if not docs:
        raise ValueError("No readable .txt/.md input documents found.")

    sanitized_docs = [sanitize_text(d) for d in docs]
    full_text = "\n".join(sanitized_docs)
    sent_pairs = _split_sentences_with_punct(full_text)
    if not sent_pairs:
        raise ValueError("Input documents produced zero valid sentences.")

    resolved_lang = language
    if not resolved_lang and profile_dir is not None:
        prof_fp = resolve_public_dir(profile_dir) / "profile.json"
        if prof_fp.exists():
            try:
                resolved_lang = str(json.loads(prof_fp.read_text(encoding="utf-8")).get("language") or "").strip() or None
            except Exception:
                resolved_lang = None
    if not resolved_lang:
        resolved_lang = _detect_text_language(full_text)
    locale = _load_locale_pack(resolved_lang)

    sentences = [b for b, _ in sent_pairs]
    lengths = [float(len(re.sub(r"\s+", "", s))) for s in sentences]
    total_chars = max(1, int(sum(lengths)))
    q_count = full_text.count("？") + full_text.count("?")
    ex_count = full_text.count("！") + full_text.count("!")
    full_lower = full_text.lower()

    transitions_bank = list(locale.get("transitions") or [])
    trans_counts = {
        t: (full_lower.count(t.lower()) if re.fullmatch(r"[A-Za-z0-9\s'-]+", t) else full_text.count(t))
        for t in transitions_bank
    }
    trans_counts = {k: v for k, v in trans_counts.items() if v > 0}
    sorted_trans = [k for k, _ in sorted(trans_counts.items(), key=lambda kv: (-kv[1], kv[0]))][:12]
    if not sorted_trans:
        sorted_trans = list(locale.get("fallback_transitions") or _NEUTRAL_LOCALE["fallback_transitions"])

    particles_bank = list(locale.get("particles") or [])
    part_counts = {
        p: (full_lower.count(p.lower()) if re.fullmatch(r"[A-Za-z0-9\s'-]+", p) else full_text.count(p))
        for p in particles_bank
    }
    part_counts = {k: v for k, v in part_counts.items() if v > 0}
    total_particles = sum(part_counts.values())
    particles_per_1k = round((total_particles / total_chars) * 1000.0, 2)
    sorted_particles = [k for k, _ in sorted(part_counts.items(), key=lambda kv: (-kv[1], kv[0]))][:10]
    if not sorted_particles:
        sorted_particles = list(locale.get("fallback_particles") or [])

    catchphrases = _extract_candidate_catchphrases(sentences)
    cliches_bank = list(locale.get("default_cliches") or [])
    cliche_hits = {
        c: (full_lower.count(c.lower()) if re.fullmatch(r"[A-Za-z0-9\s'-]+", c) else full_text.count(c))
        for c in cliches_bank
    }
    cliche_hits = {k: v for k, v in cliche_hits.items() if v > 0}

    avg_len = round(sum(lengths) / len(lengths), 2)
    p50_len = _percentile(lengths, 0.50)
    p90_len = _percentile(lengths, 0.90)

    style_dna: Dict[str, Any] = {
        "schema_version": "creator-dna/v1",
        "tone_keywords": list(locale.get("default_tone_keywords") or _NEUTRAL_LOCALE["default_tone_keywords"]),
        "persona_summary": str(locale.get("default_persona_summary") or _NEUTRAL_LOCALE["default_persona_summary"]),
        "pacing": copy.deepcopy(locale.get("default_pacing") or _NEUTRAL_LOCALE["default_pacing"]),
        "sentence_profile": {
            "avg_len_chars": max(4.0, min(200.0, avg_len)),
            "p50_len_chars": max(4.0, min(200.0, p50_len)),
            "p90_len_chars": max(6.0, min(320.0, p90_len)),
            "question_ratio": round(min(0.8, q_count / max(1, len(sentences))), 3),
            "exclamation_ratio": round(min(0.8, ex_count / max(1, len(sentences))), 3),
        },
        "transitions": sorted_trans,
        "colloquial_markers": {
            "catchphrases": catchphrases,
            "particles": sorted_particles,
            "min_quirks_per_1k": round(min(10.0, max(0.0, len(catchphrases) * 0.5)), 2),
            "min_particles_per_1k": round(min(12.0, max(0.0, particles_per_1k * 0.5)), 2),
        },
        "deai_rules": {
            "banned_cliches": cliches_bank,
            "avoid_openings": list(locale.get("default_avoid_openings") or []),
            "max_consecutive_textbook_starts": 2,
            "prefer_concrete_examples": True,
        },
        "benchmark_insights": [],
    }

    # Preserve customized fields when incrementally updating an existing profile
    if profile_dir is not None:
        pub = resolve_public_dir(profile_dir)
        existing_fp = pub / "style_dna.json"
        if existing_fp.exists():
            try:
                old = json.loads(existing_fp.read_text(encoding="utf-8"))
                if isinstance(old.get("benchmark_insights"), list):
                    style_dna["benchmark_insights"] = copy.deepcopy(old["benchmark_insights"])
                if isinstance(old.get("tone_keywords"), list) and len(old["tone_keywords"]) >= 2:
                    style_dna["tone_keywords"] = copy.deepcopy(old["tone_keywords"])
                if isinstance(old.get("persona_summary"), str) and old["persona_summary"].strip():
                    style_dna["persona_summary"] = old["persona_summary"]
                if isinstance(old.get("pacing"), dict):
                    style_dna["pacing"] = copy.deepcopy(old["pacing"])
                if isinstance(old.get("deai_rules"), dict):
                    style_dna["deai_rules"] = copy.deepcopy(old["deai_rules"])
            except Exception:
                pass
        if out_style_path is None:
            out_style_path = existing_fp

    errors = validate_document(style_dna, "style_dna.schema.json")
    if errors:
        raise ValueError(f"Generated style_dna failed schema validation: {errors}")

    if out_style_path is not None:
        out_style_path.parent.mkdir(parents=True, exist_ok=True)
        out_style_path.write_text(json.dumps(style_dna, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Build sanitized RAG chunks JSONL preserving original sentence-ending punctuation
    chunks: List[Dict[str, Any]] = []
    buf: List[str] = []
    buf_len = 0
    for body, punct in sent_pairs:
        buf.append(f"{body}{punct}")
        buf_len += len(body)
        if buf_len >= chunk_chars:
            chunks.append({
                "chunk_id": f"chunk_{len(chunks) + 1:04d}",
                "text": "".join(buf),
                "char_count": buf_len,
                "sanitized": True,
            })
            buf = []
            buf_len = 0
    if buf:
        chunks.append({
            "chunk_id": f"chunk_{len(chunks) + 1:04d}",
            "text": "".join(buf),
            "char_count": buf_len,
            "sanitized": True,
        })

    if out_chunks_path is not None:
        out_chunks_path.parent.mkdir(parents=True, exist_ok=True)
        with out_chunks_path.open("w", encoding="utf-8") as fp:
            for ch in chunks:
                fp.write(json.dumps(ch, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "documents_read": len(docs),
        "sentences_parsed": len(sentences),
        "total_chars": total_chars,
        "particles_per_1k": particles_per_1k,
        "cliche_hits": cliche_hits,
        "chunk_count": len(chunks),
        "style_dna_path": str(out_style_path) if out_style_path else None,
        "rag_chunks_path": str(out_chunks_path) if out_chunks_path else None,
        "style_dna": style_dna,
    }
