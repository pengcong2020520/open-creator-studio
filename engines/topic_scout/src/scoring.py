"""Zero-crawler, DNA-driven topic scoring, title drafting, and brief locking."""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
from pathlib import Path
from string import Formatter
from typing import Any, Dict, List, Optional, Tuple

from engines.platform_policy import URL_RE, platform_policy, sanitize_copy
from engines.script_style.src.linter import check_title, load_profile_rules

ENGINE_ROOT = Path(__file__).resolve().parents[1]
SCORING_DEFAULTS_PATH = ENGINE_ROOT / "presets" / "scoring_defaults.json"


def _load_scoring_defaults() -> Dict[str, Any]:
    return json.loads(SCORING_DEFAULTS_PATH.read_text(encoding="utf-8"))


def _resolve_locale_key(language: str) -> str:
    low = str(language or "").strip().lower()
    if low.startswith("zh") or low == "bilingual":
        return "zh-CN"
    return "en-US"


def _resolve_profile_paths(profile_dir: Path) -> Tuple[Path, Path]:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p, p.parent / "private"
    return p / "public", p / "private"


def _load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _load_profile_context(profile_dir: Path) -> Dict[str, Any]:
    pub, priv = _resolve_profile_paths(profile_dir)
    ch = _load_json(pub / "channel_dna.json")
    if not ch:
        raise FileNotFoundError(f"Missing public/channel_dna.json under {pub}")
    prof = _load_json(pub / "profile.json")
    sd = _load_json(pub / "style_dna.json")
    defaults = _load_scoring_defaults()
    scoring_override = ch.get("scoring_config") if isinstance(ch.get("scoring_config"), dict) else {}

    language = str(prof.get("language") or "en-US")
    locale_key = _resolve_locale_key(language)
    narrative_logic = dict(sd.get("narrative_logic") or {})
    roadmap_path = pub / "growth_roadmap.md"
    roadmap_text = roadmap_path.read_text(encoding="utf-8") if roadmap_path.exists() else ""

    analytics_summary = _load_json(priv / "analytics" / "latest" / "summary.json")
    recent_titles: List[str] = []
    for work in analytics_summary.get("works_cross_platform", []):
        ct = str(work.get("canonical_title") or "").strip()
        if ct:
            recent_titles.append(ct)
        for rec in work.get("records", []):
            rt = str(rec.get("title") or "").strip()
            if rt:
                recent_titles.append(rt)

    def_w = dict(defaults.get("default_weights") or {})
    weights = ch.get("topic_weights") or {}
    viral_genes = dict(ch.get("viral_genes") or {})
    raw_w = {
        "heat": float(weights.get("heat", def_w.get("heat", 0.25))),
        "outlier_ratio": float(weights.get("outlier_ratio", def_w.get("outlier_ratio", 0.30))),
        "audience_fit": float(weights.get("audience_fit", def_w.get("audience_fit", 0.25))),
        "conversion_potential": float(weights.get("conversion_potential", def_w.get("conversion_potential", 0.20))),
    }
    total_w = sum(raw_w.values()) or 1.0
    norm_w = {k: v / total_w for k, v in raw_w.items()}

    keywords: List[str] = [str(k).strip() for k in (ch.get("title_keywords") or []) if str(k).strip()]
    tr = ch.get("title_rules") if isinstance(ch.get("title_rules"), dict) else {}
    must_any = [str(k).strip() for k in (tr.get("must_include_any_keywords") or keywords[:3]) if str(k).strip()]

    tg = ch.get("title_grammar") if isinstance(ch.get("title_grammar"), dict) else {}
    title_rules = load_profile_rules(profile_dir)
    platform_templates: Dict[str, str] = {}
    if isinstance(tg.get("platform_templates"), dict):
        for k, v in tg["platform_templates"].items():
            platform_templates[str(k).lower()] = str(v)

    platforms = [
        str(p.get("platform")).strip().lower()
        for p in (ch.get("platforms") or [])
        if isinstance(p, dict) and p.get("platform")
    ]

    params = dict(defaults.get("scoring_params") or {})
    if isinstance(scoring_override.get("scoring_params"), dict):
        params.update(scoring_override["scoring_params"])

    practical_terms = [
        str(t).lower()
        for t in (scoring_override.get("practical_bonus_terms") or defaults.get("practical_bonus_terms") or [])
        if str(t).strip()
    ]
    gossip_terms = [
        str(t).lower()
        for t in (scoring_override.get("gossip_penalty_terms") or defaults.get("gossip_penalty_terms") or [])
        if str(t).strip()
    ]

    return {
        "profile_id": prof.get("profile_id", profile_dir.name),
        "language": language,
        "locale_key": locale_key,
        "track": ch.get("track", ""),
        "weights": norm_w,
        "scoring_params": params,
        "practical_bonus_terms": practical_terms,
        "gossip_penalty_terms": gossip_terms,
        "title_keywords": keywords,
        "must_include_any_keywords": must_any,
        "title_rules": title_rules,
        "platform_templates": platform_templates,
        "platforms": platforms,
        "roadmap_text": roadmap_text,
        "recent_titles": recent_titles,
        "narrative_logic": narrative_logic,
        "viral_genes": viral_genes,
        "defaults": defaults,
    }


def build_template(profile_dir: Path) -> Dict[str, Any]:
    ctx = _load_profile_context(profile_dir)
    loc = ctx["locale_key"]
    tcopy = (ctx["defaults"].get("template_copy") or {}).get(loc) or (ctx["defaults"].get("template_copy") or {}).get("en-US") or {}
    kws = ctx["title_keywords"] or [ctx["track"] or "topic"]
    return {
        "schema_version": "1.0",
        "profile_id": ctx["profile_id"],
        "language": ctx["language"],
        "track": ctx["track"],
        "byod_note": str(tcopy.get("byod_note", "")),
        "host_agent_prompt": str(tcopy.get("prompt_fmt", "")).format(
            track=ctx["track"],
            keywords=", ".join(kws[:6]),
        ),
        "candidates": [
            {
                "id": "cand_001",
                "title": f"{kws[0]} workflow hands-on walkthrough",
                "summary": "Reproducible steps with clear parameters and before/after verification.",
                "pain_point": "Repeated trial and error without clear steps",
                "keywords": kws[:3],
                "heat_score": 78,
                "outlier_ratio": 2.4,
                "age_days": 3,
                "unique_angle": "Real side-by-side comparison + checklist",
                "source_notes": ["creator_observation"],
            },
            {
                "id": "cand_002",
                "title": f"{kws[0]} common pitfalls & troubleshooting guide",
                "summary": "Break down 3 frequent failure modes with deterministic fixes.",
                "pain_point": "Unstable results without clear diagnostics",
                "keywords": kws[:2],
                "heat_score": 68,
                "outlier_ratio": 1.8,
                "age_days": 7,
                "unique_angle": "Quantitative benchmark + checklist",
                "source_notes": ["audience_faq"],
            },
        ],
    }


def _load_candidates(path: Path) -> List[Dict[str, Any]]:
    suf = path.suffix.lower()
    if suf in {".csv", ".tsv"}:
        delim = "\t" if suf == ".tsv" else ","
        out: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8-sig", newline="") as fp:
            for idx, row in enumerate(csv.DictReader(fp, delimiter=delim), start=1):
                title = str(row.get("title") or "").strip()
                if not title:
                    continue
                kws = [x.strip() for x in str(row.get("keywords") or "").replace("|", ",").split(",") if x.strip()]
                out.append({
                    "id": str(row.get("id") or f"cand_{idx:03d}").strip(),
                    "title": title,
                    "summary": str(row.get("summary") or "").strip(),
                    "pain_point": str(row.get("pain_point") or "").strip(),
                    "keywords": kws,
                    "heat_score": float(row.get("heat_score") or 50.0),
                    "outlier_ratio": float(row.get("outlier_ratio") or 1.0),
                    "age_days": float(row.get("age_days") or 7.0),
                    "unique_angle": str(row.get("unique_angle") or "").strip(),
                    "source_notes": [str(row.get("source_notes") or "").strip()] if row.get("source_notes") else [],
                })
        return out

    if suf in {".md", ".txt"}:
        out = []
        idx = 1
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip().lstrip("-*0123456789. ").strip()
            if len(s) >= 6 and not s.startswith("#"):
                out.append({
                    "id": f"cand_{idx:03d}",
                    "title": s[:80],
                    "summary": "",
                    "pain_point": "",
                    "keywords": [],
                    "heat_score": 55.0,
                    "outlier_ratio": 1.2,
                    "age_days": 5.0,
                    "unique_angle": "",
                    "source_notes": ["markdown_input"],
                })
                idx += 1
        return out

    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("candidates"), list):
        return data["candidates"]
    raise ValueError(f"Unrecognized candidates format: {path}")


def _ensure_keyword(title: str, must_any: List[str]) -> str:
    if not must_any:
        return title
    low = title.lower()
    if any(k.lower() in low for k in must_any):
        return title
    return f"{must_any[0]} · {title}"


def _render_title(template: str, title: str) -> str:
    """Only the title placeholder is part of the platform template contract."""
    parts = []
    inserted = False
    for literal, field, spec, conversion in Formatter().parse(template):
        parts.append(literal)
        if field is not None:
            if field != "title" or spec or conversion:
                raise ValueError("Unsupported title placeholder")
            parts.append(title)
            inserted = True
    if not inserted:
        raise ValueError("Missing title placeholder")
    return "".join(parts)


def _build_platform_titles(base_title: str, ctx: Dict[str, Any]) -> tuple[dict, dict]:
    rules = ctx["title_rules"]
    default_cap = int(ctx["scoring_params"].get("default_title_max_chars", 60))
    titles, reviews = {}, {}
    for plat in ctx["platforms"]:
        gate = platform_policy(rules["channel_dna"], plat)
        cap = gate["max_title_chars"] or default_cap
        clean = sanitize_copy(URL_RE.sub("", base_title), gate)[0].strip(" ，,：:-")
        if not any(ch.isalnum() for ch in clean):
            reviews[plat] = {"status": "needs_rewrite", "codes": ["empty_after_sanitizing"]}
            continue
        # Only add whole, permitted keywords. A forbidden keyword must not reappear via the template.
        keywords = [k for k in ctx["must_include_any_keywords"]
                    if sanitize_copy(k, gate)[0] == k and len(k) + 3 < cap]
        with_kw = _ensure_keyword(clean, keywords)
        template = ctx["platform_templates"].get(plat, "{title}")
        try:
            rendered = _render_title(template, with_kw)
        except ValueError:
            reviews[plat] = {"status": "needs_rewrite", "codes": ["invalid_title_template"]}
            continue
        rendered = sanitize_copy(rendered, gate)[0].strip(" ，,：:-")[:cap].strip()
        check = check_title(rendered, rules, plat)
        findings = check["findings"]
        if not check["ok"]:
            review = {"status": "needs_rewrite", "codes": [f["code"] for f in findings]}
            if all(f["severity"] != "P0" for f in findings):
                review["draft"] = rendered
            reviews[plat] = review
            continue
        titles[plat] = rendered
        reviews[plat] = {"status": "ready", "codes": []}
    return titles, reviews


def _bigram_jaccard(a: str, b: str) -> float:
    sa = {a[i:i + 2] for i in range(max(0, len(a) - 1))}
    sb = {b[i:i + 2] for i in range(max(0, len(b) - 1))}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / float(len(sa | sb))


def score_candidates(
    profile_dir: Path,
    candidates_path: Path,
    top_n: int = 10,
    out_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    ctx = _load_profile_context(profile_dir)
    candidates = _load_candidates(candidates_path)
    if not candidates:
        raise ValueError("No topic candidates found in input.")

    kws_lower = [k.lower() for k in ctx["title_keywords"]]
    roadmap_low = ctx["roadmap_text"].lower()
    w = ctx["weights"]
    sp = ctx["scoring_params"]
    loc = ctx["locale_key"]
    tcopy = (ctx["defaults"].get("template_copy") or {}).get(loc) or (ctx["defaults"].get("template_copy") or {}).get("en-US") or {}
    outlines_loc = (ctx["defaults"].get("outline_templates") or {}).get(loc) or (ctx["defaults"].get("outline_templates") or {}).get("en-US") or {}

    age_decay = float(sp.get("age_decay_days", 45.0))
    outlier_scale = float(sp.get("outlier_scale", 28.0))
    angle_bonus = float(sp.get("angle_bonus", 15.0))
    roadmap_bonus_val = float(sp.get("roadmap_bonus", 12.0))
    pain_bonus_val = float(sp.get("pain_bonus", 20.0))
    prac_pts = float(sp.get("practical_hit_points", 12.0))
    gossip_pen = float(sp.get("gossip_hit_penalty", 20.0))
    sat_thr = float(sp.get("saturation_threshold", 0.45))
    sat_scale = float(sp.get("saturation_penalty_scale", 25.0))
    vg_cap = float(sp.get("viral_gene_bonus_cap", 15.0))
    vg_pts = float(sp.get("viral_gene_hit_points", 7.5))

    pattern_key = str(ctx["narrative_logic"].get("reasoning_pattern") or "default")
    suggested_outline = list(outlines_loc.get(pattern_key) or outlines_loc.get("default") or [])

    scored: List[Dict[str, Any]] = []
    for idx, c in enumerate(candidates, start=1):
        cid = str(c.get("id") or c.get("topic_id") or f"cand_{idx:03d}")
        title = str(c.get("title") or "").strip()
        summary = str(c.get("summary") or "").strip()
        pain = str(c.get("pain_point") or "").strip()
        angle = str(c.get("unique_angle") or "").strip()
        raw_kws = c.get("keywords") if c.get("keywords") is not None else c.get("tags")
        cand_kws = [str(k).strip() for k in (raw_kws or []) if str(k).strip()]
        blob = " ".join([title, summary, pain, angle, " ".join(cand_kws)]).lower()

        heat_val = c.get("heat_score") if c.get("heat_score") is not None else c.get("heat", 50.0)
        heat_raw = max(0.0, min(100.0, float(heat_val)))
        age_days = max(0.0, float(c.get("age_days", 7.0)))
        freshness = max(0.25, 1.0 - (age_days / max(1.0, age_decay)))
        heat_score = round(min(100.0, heat_raw * (0.65 + 0.35 * freshness)), 2)

        outlier_ratio = max(0.0, float(c.get("outlier_ratio", 1.0)))
        diff_base = min(85.0, outlier_ratio * outlier_scale)
        if angle:
            diff_base += angle_bonus
        outlier_score = round(min(100.0, diff_base), 2)

        matched_kws = [kw for kw in ctx["title_keywords"] if kw.lower() in blob]
        kw_ratio = (len(matched_kws) / max(1, min(4, len(kws_lower)))) if kws_lower else 0.5
        roadmap_bonus = roadmap_bonus_val if any(kw.lower() in roadmap_low for kw in matched_kws) and roadmap_low else 0.0
        fit_score = round(min(100.0, 35.0 + kw_ratio * 55.0 + roadmap_bonus), 2)

        prac_hits = sum(1 for t in ctx["practical_bonus_terms"] if t in blob)
        gossip_hits = sum(1 for t in ctx["gossip_penalty_terms"] if t in blob)
        pain_bonus = pain_bonus_val if pain else 0.0
        conv_score = round(max(0.0, min(100.0, 35.0 + prac_hits * prac_pts + pain_bonus - gossip_hits * gossip_pen)), 2)

        max_sim = max((_bigram_jaccard(title.lower(), rt.lower()) for rt in ctx["recent_titles"]), default=0.0)
        saturation_penalty = round(max_sim * sat_scale, 2) if max_sim >= sat_thr else 0.0

        vg = ctx.get("viral_genes") or {}
        vg_angles = [str(x).strip() for x in (vg.get("proven_topic_angles") or []) if str(x).strip()]
        vg_formulas = [str(x).strip() for x in (vg.get("winning_title_formulas") or []) if str(x).strip()]
        viral_gene_hits: List[str] = []
        for ang in vg_angles:
            if ang.lower() in blob:
                viral_gene_hits.append(f"angle:{ang}")
        for fm in vg_formulas:
            tokens = [t for t in re.findall(r"[A-Za-z0-9_+-]+|[\u4e00-\u9fff]{2,}", fm.lower()) if len(t) >= 2]
            if any(t in blob for t in tokens):
                viral_gene_hits.append(f"formula:{fm}")
        viral_gene_bonus = round(min(vg_cap, len(viral_gene_hits) * vg_pts), 2)

        weighted_total = (
            heat_score * w["heat"]
            + outlier_score * w["outlier_ratio"]
            + fit_score * w["audience_fit"]
            + conv_score * w["conversion_potential"]
            + viral_gene_bonus
            - saturation_penalty
        )
        total_score = round(max(0.0, min(100.0, weighted_total)), 2)

        title_ideas, title_review = _build_platform_titles(title, ctx)
        checklist = [
            str(tcopy.get("checklist_1_fmt", "Verify core workflow: {title}")).format(title=title[:36]),
            str(tcopy.get("checklist_2", "Record before/after metrics")),
            str(tcopy.get("checklist_3_fmt", "Confirm actionable steps (pain: {pain})")).format(pain=pain[:30] or "TBD"),
        ]

        scored.append({
            "topic_id": cid,
            "title": title,
            "summary": summary,
            "pain_point": pain,
            "unique_angle": angle,
            "total_score": total_score,
            "score_breakdown": {
                "heat_timeliness": heat_score,
                "differentiation_outlier": outlier_score,
                "track_audience_fit": fit_score,
                "practical_conversion": conv_score,
                "viral_gene_bonus": viral_gene_bonus,
                "saturation_penalty": saturation_penalty,
            },
            "viral_gene_hits": viral_gene_hits,
            "matched_keywords": matched_kws,
            "title_ideas": title_ideas,
            "title_review": title_review,
            "creator_research_checklist": checklist,
            "source_notes": c.get("source_notes") or [],
            "next_skill_handoff": {
                "target": "creator-script-style",
                "narrative_logic": ctx["narrative_logic"],
                "suggested_outline": suggested_outline,
            },
        })

    scored.sort(key=lambda x: (-x["total_score"], x["topic_id"]))
    top_items = scored[:max(1, top_n)]
    today = dt.date.today().isoformat()

    pool = {
        "schema_version": "1.0",
        "generated_at": today,
        "profile_id": ctx["profile_id"],
        "track": ctx["track"],
        "weights_applied": ctx["weights"],
        "viral_genes_generation": int((ctx.get("viral_genes") or {}).get("generation", 0)),
        "candidate_count": len(scored),
        "topics": top_items,
    }

    report_heading = str(tcopy.get("report_heading", "Topic Scoring Brief"))
    md_lines = [
        f"# {report_heading} · {ctx['profile_id']} ({today})",
        "",
        f"- **Track**: {ctx['track']}",
        f"- **Candidates**: {len(scored)} (Top {len(top_items)})",
        f"- **Weights**: heat {w['heat']:.2f} / outlier {w['outlier_ratio']:.2f} / fit {w['audience_fit']:.2f} / conversion {w['conversion_potential']:.2f}",
        "",
    ]
    for rank, item in enumerate(top_items, start=1):
        sb = item["score_breakdown"]
        md_lines.extend([
            f"## Top {rank} · {item['title']} (`{item['total_score']}`)",
            "",
            f"- **Topic ID**: `{item['topic_id']}` | **Matched Keywords**: {', '.join(item['matched_keywords']) or 'none'}",
            f"- **Breakdown**: heat `{sb['heat_timeliness']}` / outlier `{sb['differentiation_outlier']}` / fit `{sb['track_audience_fit']}` / conversion `{sb['practical_conversion']}` / saturation `-{sb['saturation_penalty']}`",
            "- **Platform Title Drafts**:",
        ])
        for plat, tstr in item["title_ideas"].items():
            md_lines.append(f"  - `{plat}`: {tstr}")
        for plat, review in item["title_review"].items():
            if review["status"] != "ready":
                md_lines.append(f"  - `{plat}` needs revision ({', '.join(review['codes'])})")
        md_lines.append("- **Pre-Recording Checklist**:")
        for ck in item["creator_research_checklist"]:
            md_lines.append(f"  - [ ] {ck}")
        md_lines.append("")

    md_text = "\n".join(md_lines)
    if out_dir is not None:
        out_dir = out_dir.resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "topic_pool.json").write_text(json.dumps(pool, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_dir / f"topic_brief_report_{today}.md").write_text(md_text, encoding="utf-8")

    return {"ok": True, "pool": pool, "markdown": md_text, "out_dir": str(out_dir) if out_dir else None}


def lock_topic_brief(
    pool_path: Path, topic_id: str, out_path: Path, profile_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    pool = json.loads(pool_path.read_text(encoding="utf-8"))
    topics = pool.get("topics") or []
    selected = next((t for t in topics if t.get("topic_id") == topic_id), None)
    if selected is None:
        available = [t.get("topic_id") for t in topics]
        raise ValueError(f"Topic ID '{topic_id}' not found in {pool_path}. Available: {available}")

    if profile_dir is not None:
        ctx = _load_profile_context(profile_dir)
        if pool.get("profile_id") != ctx["profile_id"]:
            raise ValueError("Topic pool belongs to a different profile")
        ideas, reviews = _build_platform_titles(selected["title"], ctx)
        if ideas != selected.get("title_ideas") or reviews != selected.get("title_review"):
            raise ValueError("Changed title drafts or profile. Score candidates again.")
    reviews = selected.get("title_review") or {}
    if reviews and not selected.get("title_ideas") and not any(r.get("draft") for r in reviews.values()):
        raise ValueError("No usable title remains. Rewrite the candidate and score again.")
    brief = {
        "schema_version": "1.0",
        "locked_at": dt.date.today().isoformat(),
        "profile_id": pool.get("profile_id"),
        "track": pool.get("track"),
        "topic": selected,
        "outline_seed": selected["next_skill_handoff"]["suggested_outline"],
        "downstream": "creator-script-style",
    }
    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "brief_path": str(out_path), "topic_id": topic_id, "brief": brief}
