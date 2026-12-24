"""Zero-crawler, profile-driven topic scoring, title drafting, and brief locking."""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

EXTREME_WORDS: Tuple[str, ...] = ("最好", "最强", "第一", "唯一", "100%", "彻底", "零穿帮", "史诗级")
PRACTICAL_BONUS_TERMS: Tuple[str, ...] = (
    "教程", "实操", "搭建", "工作流", "参数", "模板", "复现", "排错", "避坑", "开源", "自动化", "清单",
    "tutorial", "workflow", "setup", "benchmark", "open-source", "template", "guide",
)
GOSSIP_PENALTY_TERMS: Tuple[str, ...] = ("融资", "八卦", "瓜", "震惊", "突发传闻", "rumor", "drama")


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

    weights = ch.get("topic_weights") or {}
    viral_genes = dict(ch.get("viral_genes") or {})
    # Normalize weights cleanly to sum to 1.0
    raw_w = {
        "heat": float(weights.get("heat", 0.25)),
        "outlier_ratio": float(weights.get("outlier_ratio", 0.30)),
        "audience_fit": float(weights.get("audience_fit", 0.25)),
        "conversion_potential": float(weights.get("conversion_potential", 0.20)),
    }
    total_w = sum(raw_w.values()) or 1.0
    norm_w = {k: v / total_w for k, v in raw_w.items()}

    keywords: List[str] = [str(k).strip() for k in (ch.get("title_keywords") or []) if str(k).strip()]
    tr = ch.get("title_rules") if isinstance(ch.get("title_rules"), dict) else {}
    must_any = [str(k).strip() for k in (tr.get("must_include_any_keywords") or keywords[:3]) if str(k).strip()]
    avoid_words = [str(k).strip() for k in (tr.get("avoid_words") or []) if str(k).strip()]

    platforms = [
        str(p.get("platform")).strip().lower()
        for p in (ch.get("platforms") or [])
        if isinstance(p, dict) and p.get("platform")
    ] or ["bilibili", "xiaohongshu", "douyin"]

    return {
        "profile_id": prof.get("profile_id", profile_dir.name),
        "track": ch.get("track", ""),
        "weights": norm_w,
        "title_keywords": keywords,
        "must_include_any_keywords": must_any,
        "avoid_words": avoid_words,
        "platforms": platforms,
        "roadmap_text": roadmap_text,
        "recent_titles": recent_titles,
        "narrative_logic": narrative_logic,
        "viral_genes": viral_genes,
    }


def build_template(profile_dir: Path) -> Dict[str, Any]:
    ctx = _load_profile_context(profile_dir)
    kws = ctx["title_keywords"] or ["AI", "工作流"]
    return {
        "schema_version": "1.0",
        "profile_id": ctx["profile_id"],
        "track": ctx["track"],
        "byod_note": "请由创作者或宿主 Agent 自行调研整理候选选题 JSON/CSV/Markdown 后传入 scout.sh score。",
        "host_agent_prompt": (
            f"请围绕赛道「{ctx['track']}」与核心热词 {', '.join(kws[:6])}，"
            "整理 5–8 个有真实痛点、可演示对比或可复现步骤的候选视频选题，输出为 candidates JSON 数组，"
            "每项包含 id / title / summary / pain_point / keywords / heat_score(0-100) / outlier_ratio(>=0.5) / "
            "age_days / unique_angle / source_notes。"
        ),
        "candidates": [
            {
                "id": "cand_001",
                "title": f"{kws[0]} 自动化工作流从 0 到 1 实测",
                "summary": "用可复现步骤解决常见效率瓶颈，给出完整参数与对照结果。",
                "pain_point": "新手反复试错但找不到清晰步骤与验收指标",
                "keywords": kws[:3],
                "heat_score": 78,
                "outlier_ratio": 2.4,
                "age_days": 3,
                "unique_angle": "用真实前后对比与 3 步检查单呈现",
                "source_notes": ["创作者日常观察"],
            },
            {
                "id": "cand_002",
                "title": f"{kws[0]} 常见参数踩坑与复盘指南",
                "summary": "拆解 3 个高频翻车原因与可直接照抄的修复方法。",
                "pain_point": "按网帖做完效果不稳定，不知道先调哪一项",
                "keywords": kws[:2],
                "heat_score": 68,
                "outlier_ratio": 1.8,
                "age_days": 7,
                "unique_angle": "量化对照 + 避坑清单",
                "source_notes": ["观众高频提问"],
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


def _sanitize_title_text(title: str, avoid_words: List[str]) -> str:
    cleaned = title
    for word in list(EXTREME_WORDS) + list(avoid_words):
        if word:
            cleaned = cleaned.replace(word, "")
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ，,：:-")
    return cleaned or title.strip()


def _ensure_keyword(title: str, must_any: List[str]) -> str:
    if not must_any:
        return title
    low = title.lower()
    if any(k.lower() in low for k in must_any):
        return title
    return f"{must_any[0]} · {title}"


def _build_platform_titles(base_title: str, ctx: Dict[str, Any]) -> Dict[str, str]:
    clean = _sanitize_title_text(base_title, ctx["avoid_words"])
    with_kw = _ensure_keyword(clean, ctx["must_include_any_keywords"])
    titles: Dict[str, str] = {}
    for plat in ctx["platforms"]:
        if plat == "bilibili":
            titles[plat] = with_kw[:48]
        elif plat == "xiaohongshu":
            titles[plat] = f"{with_kw[:22]}｜可复现攻略" if len(with_kw) <= 22 else with_kw[:28]
        elif plat == "douyin":
            titles[plat] = f"直接看结果：{with_kw[:26]}" if len(with_kw) <= 26 else with_kw[:32]
        else:
            titles[plat] = with_kw[:60]
    return titles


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

        # 1. Heat & timeliness (0-100)
        heat_val = c.get("heat_score") if c.get("heat_score") is not None else c.get("heat", 50.0)
        heat_raw = max(0.0, min(100.0, float(heat_val)))
        age_days = max(0.0, float(c.get("age_days", 7.0)))
        freshness = max(0.25, 1.0 - (age_days / 45.0))
        heat_score = round(min(100.0, heat_raw * (0.65 + 0.35 * freshness)), 2)

        # 2. Outlier & differentiation (0-100)
        outlier_ratio = max(0.0, float(c.get("outlier_ratio", 1.0)))
        diff_base = min(85.0, outlier_ratio * 28.0)
        if angle:
            diff_base += 15.0
        outlier_score = round(min(100.0, diff_base), 2)

        # 3. Track / audience fit (0-100)
        matched_kws = [kw for kw in ctx["title_keywords"] if kw.lower() in blob]
        kw_ratio = (len(matched_kws) / max(1, min(4, len(kws_lower)))) if kws_lower else 0.5
        roadmap_bonus = 12.0 if any(kw.lower() in roadmap_low for kw in matched_kws) and roadmap_low else 0.0
        fit_score = round(min(100.0, 35.0 + kw_ratio * 55.0 + roadmap_bonus), 2)

        # 4. Practical / conversion value (0-100)
        prac_hits = sum(1 for t in PRACTICAL_BONUS_TERMS if t in blob)
        gossip_hits = sum(1 for t in GOSSIP_PENALTY_TERMS if t in blob)
        pain_bonus = 20.0 if pain else 0.0
        conv_score = round(max(0.0, min(100.0, 35.0 + prac_hits * 12.0 + pain_bonus - gossip_hits * 20.0)), 2)

        # 5. Saturation penalty vs recent covered titles in private/analytics/
        max_sim = max((_bigram_jaccard(title.lower(), rt.lower()) for rt in ctx["recent_titles"]), default=0.0)
        saturation_penalty = round(max_sim * 25.0, 2) if max_sim >= 0.45 else 0.0

        # 6. Viral genes bonus from channel_dna.viral_genes (self-evolving flywheel!)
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
        viral_gene_bonus = round(min(15.0, len(viral_gene_hits) * 7.5), 2)

        weighted_total = (
            heat_score * w["heat"]
            + outlier_score * w["outlier_ratio"]
            + fit_score * w["audience_fit"]
            + conv_score * w["conversion_potential"]
            + viral_gene_bonus
            - saturation_penalty
        )
        total_score = round(max(0.0, min(100.0, weighted_total)), 2)

        title_ideas = _build_platform_titles(title, ctx)
        checklist = [
            f"亲自实测核心流程并留存录屏证据：{title[:36]}",
            "记录至少 1 组对比数据或踩坑前后效果",
            f"确认观众照做的 3 个关键步骤与适用边界（受众痛点：{pain[:30] or '待补充'}）",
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
            "creator_research_checklist": checklist,
            "source_notes": c.get("source_notes") or [],
            "next_skill_handoff": {
                "target": "creator-script-style",
                "narrative_logic": ctx["narrative_logic"],
                "suggested_outline": (
                    [
                        "0 秒抛出反差数据与核心结论",
                        "快速交代控制变量与测试基线",
                        "三轮量化对照拆解瓶颈",
                        "按场景与预算给出决策矩阵",
                    ]
                    if ctx["narrative_logic"].get("reasoning_pattern") == "contrarian_hook_rapid_proof"
                    else [
                        "0 秒结果钩子与问题反差",
                        "工具清单与复现预期",
                        "核心实操步骤（3–5 步）",
                        "踩坑对照与检查单收束",
                    ]
                ),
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

    md_lines = [
        f"# 选题评分简报 · {ctx['profile_id']}（{today}）",
        "",
        f"- **垂直赛道**：{ctx['track']}",
        f"- **候选总量**：{len(scored)} 条（展示 Top {len(top_items)}）",
        f"- **权重口径**：热度 {w['heat']:.2f} / 差异化 {w['outlier_ratio']:.2f} / 契合度 {w['audience_fit']:.2f} / 转化价值 {w['conversion_potential']:.2f}",
        "",
    ]
    for rank, item in enumerate(top_items, start=1):
        sb = item["score_breakdown"]
        md_lines.extend([
            f"## Top {rank} · {item['title']}（`{item['total_score']}` 分）",
            "",
            f"- **Topic ID**：`{item['topic_id']}` ｜ **命中热词**：{', '.join(item['matched_keywords']) or '待补'}",
            f"- **分项明细**：热度 `{sb['heat_timeliness']}` / 差异 `{sb['differentiation_outlier']}` / 契合 `{sb['track_audience_fit']}` / 实用 `{sb['practical_conversion']}` / 饱和扣分 `-{sb['saturation_penalty']}`",
            f"- **推荐标题草案**：",
        ])
        for plat, tstr in item["title_ideas"].items():
            md_lines.append(f"  - `{plat}`：{tstr}")
        md_lines.append("- **实测前 3 条调研点**：")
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


def lock_topic_brief(pool_path: Path, topic_id: str, out_path: Path) -> Dict[str, Any]:
    pool = json.loads(pool_path.read_text(encoding="utf-8"))
    topics = pool.get("topics") or []
    selected = next((t for t in topics if t.get("topic_id") == topic_id), None)
    if selected is None:
        available = [t.get("topic_id") for t in topics]
        raise ValueError(f"Topic ID '{topic_id}' not found in {pool_path}. Available: {available}")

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
