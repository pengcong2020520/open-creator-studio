"""Pure-stdlib BM25/overlap style anchor retriever reading private RAG chunks or public style_dna."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple

_WORD_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")


def _resolve_profile_paths(profile_dir: Path) -> Tuple[Path, Path]:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p, p.parent / "private"
    return p / "public", p / "private"


def _tokenize(text: str) -> List[str]:
    low = text.lower()
    chars = _WORD_RE.findall(low)
    bigrams: List[str] = []
    han_runs = re.findall(r"[\u4e00-\u9fff]{2,}", low)
    for run in han_runs:
        for i in range(len(run) - 1):
            bigrams.append(run[i:i + 2])
    return chars + bigrams


def _load_corpus_chunks(profile_dir: Path) -> Tuple[List[Dict[str, Any]], str]:
    pub, priv = _resolve_profile_paths(profile_dir)
    rag_path = priv / "corpus" / "rag_chunks.jsonl"
    if rag_path.exists():
        chunks: List[Dict[str, Any]] = []
        for idx, line in enumerate(rag_path.read_text(encoding="utf-8").splitlines(), start=1):
            s = line.strip()
            if not s:
                continue
            item = json.loads(s)
            text = str(item.get("text") or "").strip()
            if text:
                raw_tags = item.get("pattern_tags") if item.get("pattern_tags") is not None else item.get("tags")
                tags = [str(t).strip() for t in (raw_tags or []) if str(t).strip()]
                category = str(item.get("category") or "").strip()
                usage_note = str(item.get("usage_note") or "").strip()
                chunks.append({
                    "chunk_id": str(item.get("chunk_id") or item.get("snippet_id") or item.get("id") or f"chunk_{idx:04d}"),
                    "text": text,
                    "source": "private_rag",
                    "category": category,
                    "tags": tags,
                    "usage_note": usage_note,
                })
        if chunks:
            return chunks, "private_rag"

    # Graceful fallback to public/style_dna.json
    sd_path = pub / "style_dna.json"
    if not sd_path.exists():
        raise FileNotFoundError(f"Missing both private/corpus/rag_chunks.jsonl and {sd_path}")
    sd = json.loads(sd_path.read_text(encoding="utf-8"))
    fallback_chunks: List[Dict[str, Any]] = []
    seq = 1
    cm = sd.get("colloquial_markers") or {}
    for phrase in (cm.get("catchphrases") or []):
        fallback_chunks.append({"chunk_id": f"pub_catch_{seq:02d}", "text": str(phrase), "source": "public_style_dna"})
        seq += 1
    for tr in (sd.get("transitions") or []):
        fallback_chunks.append({"chunk_id": f"pub_trans_{seq:02d}", "text": str(tr), "source": "public_style_dna"})
        seq += 1
    if sd.get("persona_summary"):
        fallback_chunks.append({"chunk_id": f"pub_persona_{seq:02d}", "text": str(sd["persona_summary"]), "source": "public_style_dna"})
        seq += 1
    for bm in (sd.get("benchmark_insights") or []):
        for line in (bm.get("narrative_logic") or []):
            fallback_chunks.append({"chunk_id": f"pub_logic_{seq:02d}", "text": str(line), "source": "public_style_dna"})
            seq += 1
    return fallback_chunks, "public_style_dna"


def retrieve_style_anchors(
    profile_dir: Path,
    query: str,
    top_k: int = 5,
) -> Dict[str, Any]:
    chunks, source_mode = _load_corpus_chunks(profile_dir)
    if not chunks:
        return {"ok": True, "source_mode": source_mode, "query": query, "results": []}

    q_tokens = _tokenize(query)
    doc_tokens = [
        _tokenize(" ".join([c["text"], c.get("category", ""), " ".join(c.get("tags") or [])]))
        for c in chunks
    ]
    n_docs = len(chunks)
    avgdl = sum(len(dt) for dt in doc_tokens) / float(max(1, n_docs))

    df: Counter[str] = Counter()
    for dts in doc_tokens:
        for tok in set(dts):
            df[tok] += 1

    k1 = 1.5
    b = 0.75
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for c, dts in zip(chunks, doc_tokens):
        tf = Counter(dts)
        dl = len(dts)
        score = 0.0
        for qt in set(q_tokens):
            f = tf.get(qt, 0)
            if f == 0:
                continue
            idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
            denom = f + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
            score += idf * ((f * (k1 + 1.0)) / max(1e-6, denom))
        scored.append((round(score, 4), c))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["chunk_id"]))
    results = []
    for sc, c in scored[:max(1, top_k)]:
        entry: Dict[str, Any] = {
            "chunk_id": c["chunk_id"],
            "score": sc,
            "source": c["source"],
            "text": c["text"],
        }
        if c.get("category"):
            entry["category"] = c["category"]
        if c.get("tags"):
            entry["tags"] = c["tags"]
        if c.get("usage_note"):
            entry["usage_note"] = c["usage_note"]
        results.append(entry)
    pub, _ = _resolve_profile_paths(profile_dir)
    sd_path = pub / "style_dna.json"
    narrative_logic: Dict[str, Any] = {}
    pacing_summary: Dict[str, Any] = {}
    if sd_path.exists():
        sd_meta = json.loads(sd_path.read_text(encoding="utf-8"))
        narrative_logic = dict(sd_meta.get("narrative_logic") or {})
        pacing = sd_meta.get("pacing") or {}
        if pacing:
            pacing_summary = {
                "target_chars_per_sec": pacing.get("target_chars_per_sec"),
                "sweet_spot_beat_chars": pacing.get("sweet_spot_beat_chars"),
            }
    ch_path = pub / "channel_dna.json"
    viral_hook_patterns: List[str] = []
    viral_genes_generation = 0
    if ch_path.exists():
        ch_meta = json.loads(ch_path.read_text(encoding="utf-8"))
        vg = ch_meta.get("viral_genes") or {}
        if isinstance(vg, dict):
            viral_genes_generation = int(vg.get("generation", 0))
            viral_hook_patterns = [str(x) for x in (vg.get("winning_hook_patterns") or []) if str(x).strip()]
    return {
        "ok": True,
        "source_mode": source_mode,
        "total_candidates": n_docs,
        "query": query,
        "narrative_logic": narrative_logic,
        "viral_genes_generation": viral_genes_generation,
        "viral_hook_patterns": viral_hook_patterns,
        "pacing": pacing_summary,
        "results": results,
    }
