"""Cross-platform 5-funnel quantitative diagnosis engine."""

from __future__ import annotations

import datetime as dt
import json
import statistics
from pathlib import Path
from typing import Any

from .constants import (
    DEFAULT_THRESHOLDS,
    DEFAULT_VERTICAL_PLATFORMS,
    PLATFORM_LABELS,
    SLOW_HOOK_MARKERS,
    WEAK_COVER_MARKERS,
)
from .ingest import has_ctr_sample, load_snapshot, observed_metrics, promotion_rejected


def classify_duration_bucket(duration_sec: float | int | None, thresholds: dict[str, float]) -> str:
    if duration_sec is None:
        return "unknown"
    dur = float(duration_sec)
    if dur <= thresholds["short_max_sec"]:
        return "short"
    if dur <= thresholds["mid_max_sec"]:
        return "mid_highlight"
    return "full_long"


def _safe_rate_pct(numerator: float | int | None, denominator: float | int | None) -> float | None:
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return round((float(numerator) / float(denominator)) * 100.0, 2)


_ENGAGEMENT_WEIGHTS = {"likes": 1, "favorites": 1.5, "comments": 2, "shares": 2, "coins": 1}


def _weighted_engagement_pct(metrics: dict[str, Any]) -> float | None:
    views = metrics.get("views")
    if views is None or views <= 0:
        return None
    if any(metrics.get(key) is None for key in _ENGAGEMENT_WEIGHTS):
        return None
    weighted = sum(float(metrics[k]) * w for k, w in _ENGAGEMENT_WEIGHTS.items())
    return round((weighted / float(views)) * 100.0, 2)


def _load_profile_hints(profile_dir: Path | None) -> dict[str, Any]:
    hints: dict[str, Any] = {
        "required_keywords": [],
        "keyword_platforms": [],
        "platform_aspects": {},
    }
    if not profile_dir:
        return hints
    channel_file = profile_dir / "channel_dna.json"
    if channel_file.exists():
        data = json.loads(channel_file.read_text(encoding="utf-8"))
        # Support creator-dna/v1 (title_keywords + platforms list) AND legacy evolved schema
        title_rules = data.get("title_rules") if isinstance(data.get("title_rules"), dict) else {}
        kws = title_rules.get("must_include_any_keywords")
        if not (isinstance(kws, list) and kws):
            kws = data.get("title_keywords")
        if not (isinstance(kws, list) and kws):
            kws = data.get("required_keywords")
        if isinstance(kws, list):
            hints["required_keywords"] = [str(k).strip() for k in kws if str(k).strip()]
        kplats = data.get("keyword_platforms")
        if isinstance(kplats, list) and kplats:
            hints["keyword_platforms"] = [str(p).strip().lower() for p in kplats if str(p).strip()]
        elif isinstance(data.get("platforms"), list) and data["platforms"]:
            extracted = [
                str(item.get("platform")).strip().lower()
                for item in data["platforms"]
                if isinstance(item, dict) and item.get("platform")
            ]
            if extracted:
                hints["keyword_platforms"] = extracted
        if isinstance(data.get("platforms"), list):
            for item in data["platforms"]:
                if isinstance(item, dict) and item.get("platform") and item.get("preferred_aspect"):
                    hints["platform_aspects"][str(item["platform"]).strip().lower()] = str(item["preferred_aspect"]).strip()
    return hints


def _contains_any_marker(text: str | None, markers: tuple[str, ...]) -> str | None:
    if not text:
        return None
    lower = text.lower()
    for m in markers:
        if m.lower() in lower:
            return m
    return None


def _compute_platform_medians(works: list[dict[str, Any]], thresholds: dict[str, float]) -> dict[str, dict[str, float]]:
    buckets: dict[str, dict[str, list[float]]] = {}
    for work in works:
        for rec in work.get("records", []):
            plat = rec["platform"]
            m = observed_metrics(rec)
            p_map = buckets.setdefault(plat, {"ctr": [], "views": [], "bounce_2s": [], "bounce_3s": []})
            views = m.get("views")
            if views is not None and views > 0:
                p_map["views"].append(float(views))
            ctr = m.get("cover_ctr_pct")
            if has_ctr_sample(m, thresholds):
                p_map["ctr"].append(float(ctr))
            if m.get("bounce_2s_pct") is not None:
                p_map["bounce_2s"].append(float(m["bounce_2s_pct"]))
            if m.get("bounce_3s_pct") is not None:
                p_map["bounce_3s"].append(float(m["bounce_3s_pct"]))

    medians: dict[str, dict[str, float]] = {}
    for plat, p_map in buckets.items():
        medians[plat] = {
            k: round(float(statistics.median(vals)), 2) for k, vals in p_map.items() if vals
        }
    return medians


def diagnose_snapshot(
    snapshot: dict[str, Any],
    *,
    work_key_filter: str | None = None,
    required_keywords: list[str] | None = None,
    keyword_platforms: list[str] | None = None,
    thresholds_override: dict[str, float] | None = None,
    profile_dir: Path | None = None,
) -> dict[str, Any]:
    """Run quantitative 5-funnel diagnosis and cross-platform triage on a snapshot."""
    thresholds = dict(DEFAULT_THRESHOLDS)
    if thresholds_override:
        thresholds.update(thresholds_override)

    profile_hints = _load_profile_hints(profile_dir)
    req_kws = required_keywords if required_keywords is not None else profile_hints["required_keywords"]
    kw_plats = [p.lower() for p in (keyword_platforms if keyword_platforms is not None else profile_hints["keyword_platforms"])]
    platform_aspects: dict[str, str] = dict(profile_hints.get("platform_aspects") or {})

    all_works = snapshot.get("works_cross_platform") or []
    medians = _compute_platform_medians(all_works, thresholds)

    target_works = [w for w in all_works if (not work_key_filter or w["work_key"] == work_key_filter)]
    findings: list[dict[str, Any]] = []
    winning_genes: list[dict[str, Any]] = []
    cross_platform_matrix: list[dict[str, Any]] = []

    # Track per-platform duration-variant performance across all works for comparison
    plat_duration_stats: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for w in all_works:
        for r in w.get("records", []):
            plat = r["platform"]
            bucket = classify_duration_bucket(r.get("duration_sec"), thresholds)
            m = observed_metrics(r)
            plat_duration_stats.setdefault(plat, {}).setdefault(bucket, []).append(
                {
                    "work_key": w["work_key"],
                    "views": m.get("views"),
                    "completion_rate_pct": m.get("completion_rate_pct"),
                    "avg_watch_pct": m.get("avg_watch_pct"),
                    "duration_sec": r.get("duration_sec"),
                    "aspect": r.get("aspect"),
                }
            )

    def add_finding(
        code: str,
        severity: str,
        stage: str,
        work_key: str,
        platform: str,
        evidence: str,
        action: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        findings.append(
            {
                "code": code,
                "severity": severity,
                "stage": stage,
                "work_key": work_key,
                "platform": platform,
                "evidence": evidence,
                "action": action,
                "detail": detail or {},
            }
        )

    for work in target_works:
        wk = work["work_key"]
        title_canonical = work.get("canonical_title") or wk
        work_tags = work.get("topic_tags") or []
        _ = work_tags
        matrix_rows: list[dict[str, Any]] = []

        for rec in work.get("records", []):
            plat = rec["platform"]
            m = observed_metrics(rec)
            promo = rec.get("promotion_audit") or {}
            title = rec.get("title") or title_canonical
            dur = rec.get("duration_sec")
            bucket = classify_duration_bucket(dur, thresholds)
            views = m.get("views")
            imp = m.get("impressions")
            ctr = m.get("cover_ctr_pct")
            b2 = m.get("bounce_2s_pct")
            b3 = m.get("bounce_3s_pct")
            comp = m.get("completion_rate_pct")
            awp = m.get("avg_watch_pct")
            fav_rate = _safe_rate_pct(m.get("favorites"), views)
            like_rate = _safe_rate_pct(m.get("likes"), views)
            comment_rate = _safe_rate_pct(m.get("comments"), views)
            eng_rate = _weighted_engagement_pct(m)

            rec_codes: list[str] = []

            # Stage 1: Exposure / Cold start & hot keywords
            if views is not None and views < thresholds["cold_start_min_views"]:
                if imp is None or imp < thresholds["cold_start_min_impressions"]:
                    add_finding(
                        "D_COLD_START_STALL",
                        "P1",
                        "exposure",
                        wk,
                        plat,
                        f"views={views}, impressions={imp}",
                        "排查冷启动标题热词、发布时间与初始互动种子，确认是否进入基础推荐池",
                        {"views": views, "impressions": imp},
                    )
                    rec_codes.append("D_COLD_START_STALL")

            if req_kws and (not kw_plats or plat in kw_plats):
                haystack = title.lower()
                missing = [kw for kw in req_kws if kw.lower() not in haystack]
                if len(missing) == len(req_kws):
                    add_finding(
                        "D_MISSING_HOT_KEYWORDS",
                        "P1",
                        "exposure",
                        wk,
                        plat,
                        f"title={title!r} missing all configured keywords={req_kws}",
                        f"在标题前半段显式补入赛道/热门工具词（如 {' / '.join(req_kws[:3])}）",
                        {"missing_keywords": missing, "title": title},
                    )
                    rec_codes.append("D_MISSING_HOT_KEYWORDS")

            # Stage 2: Cover & CTR
            if ctr is not None:
                if not has_ctr_sample(m, thresholds):
                    add_finding(
                        "D_CTR_SAMPLE_MISSING", "P2", "cover_ctr", wk, plat,
                        f"cover_ctr_pct={ctr}%, impressions={imp}",
                        "曝光分母缺失或样本不足，补录后再判断封面表现",
                        {"cover_ctr_pct": ctr, "impressions": imp},
                    )
                    rec_codes.append("D_CTR_SAMPLE_MISSING")
                else:
                    plat_med_ctr = medians.get(plat, {}).get("ctr")
                    is_abs_low = ctr < thresholds["cover_ctr_min_pct"]
                    is_rel_low = bool(
                        plat_med_ctr
                        and plat_med_ctr > 0
                        and ctr <= plat_med_ctr * (1.0 - thresholds["cover_ctr_relative_drop_ratio"])
                    )
                    if is_abs_low or is_rel_low:
                        reason_parts = [f"cover_ctr_pct={ctr}%"]
                        if is_abs_low:
                            reason_parts.append(f"<{thresholds['cover_ctr_min_pct']}%")
                        if is_rel_low:
                            reason_parts.append(f"低于平台中位 {plat_med_ctr}% ≥30%")
                        add_finding(
                            "D_LOW_COVER_CTR",
                            "P0" if ctr < float(thresholds.get("cover_ctr_p0_pct", 3.0)) else "P1",
                            "cover_ctr",
                            wk,
                            plat,
                            ", ".join(reason_parts) + f", impressions={imp}",
                            "重做高反差视觉主体封面（160px 缩略图盲测可见主物+大字≤15字），避免淡白纯字卡",
                            {"cover_ctr_pct": ctr, "platform_median_ctr": plat_med_ctr, "cover_style": rec.get("cover_style")},
                        )
                        rec_codes.append("D_LOW_COVER_CTR")

                        weak_marker = _contains_any_marker(rec.get("cover_style"), WEAK_COVER_MARKERS)
                        if weak_marker:
                            add_finding(
                                "D_WEAK_THUMBNAIL_STYLE",
                                "P1",
                                "cover_ctr",
                                wk,
                                plat,
                                f"cover_style={rec.get('cover_style')!r} 命中低反差特征 {weak_marker!r} 且 CTR={ctr}%",
                                "将封面主体改为高对比器物/前后对比画面，并做 160px 缩略图清晰度校验",
                                {"cover_style": rec.get("cover_style"), "marker": weak_marker},
                            )
                            rec_codes.append("D_WEAK_THUMBNAIL_STYLE")
                    elif ctr >= thresholds["winning_ctr_pct"] and has_ctr_sample(m, thresholds, winning=True):
                        winning_genes.append(
                            {
                                "gene_type": "HIGH_CTR_COVER",
                                "work_key": wk,
                                "platform": plat,
                                "evidence": f"cover_ctr_pct={ctr}%, impressions={imp}, cover_style={rec.get('cover_style')}",
                                "cover_style": rec.get("cover_style"),
                                "metric_value": ctr,
                            }
                        )

            # Stage 3: First 2-3s Hook
            early_bad = False
            if b2 is not None and b2 >= thresholds["bounce_2s_high_pct"]:
                early_bad = True
                add_finding(
                    "D_HIGH_EARLY_BOUNCE",
                    "P0" if b2 >= float(thresholds.get("bounce_2s_p0_pct", 58.0)) else "P1",
                    "hook_2_3s",
                    wk,
                    plat,
                    f"bounce_2s_pct={b2}% (>= {thresholds['bounce_2s_high_pct']}%), hook_type={rec.get('hook_type')}",
                    "改为 0 秒直给结果/反差钩子，删去片名卡与慢热铺垫",
                    {"bounce_2s_pct": b2, "hook_type": rec.get("hook_type")},
                )
                rec_codes.append("D_HIGH_EARLY_BOUNCE")
            elif b3 is not None and b3 >= thresholds["bounce_3s_high_pct"]:
                early_bad = True
                add_finding(
                    "D_HIGH_EARLY_BOUNCE",
                    "P0" if b3 >= float(thresholds.get("bounce_3s_p0_pct", 60.0)) else "P1",
                    "hook_2_3s",
                    wk,
                    plat,
                    f"bounce_3s_pct={b3}% (>= {thresholds['bounce_3s_high_pct']}%), hook_type={rec.get('hook_type')}",
                    "将前 3 秒改为直白结论/翻车对比开场，标题承诺在首帧兑现",
                    {"bounce_3s_pct": b3, "hook_type": rec.get("hook_type")},
                )
                rec_codes.append("D_HIGH_EARLY_BOUNCE")

            slow_marker = _contains_any_marker(rec.get("hook_type"), SLOW_HOOK_MARKERS)
            if slow_marker:
                add_finding(
                    "D_SLOW_HOOK_PATTERN",
                    "P1" if early_bad else "P2",
                    "hook_2_3s",
                    wk,
                    plat,
                    f"hook_type={rec.get('hook_type')!r} 命中慢热/回顾特征 {slow_marker!r}",
                    "禁用『回顾上期/片名卡静停』开场，改为前 2s 内直接亮出反差或结果",
                    {"hook_type": rec.get("hook_type"), "marker": slow_marker},
                )
                rec_codes.append("D_SLOW_HOOK_PATTERN")

            if (views or 0) >= float(thresholds.get("winning_hook_min_views", 100.0)):
                if b2 is not None and b2 <= thresholds["winning_bounce_2s_max_pct"]:
                    winning_genes.append(
                        {
                            "gene_type": "STRONG_2S_HOOK",
                            "work_key": wk,
                            "platform": plat,
                            "evidence": f"bounce_2s_pct={b2}%, hook_type={rec.get('hook_type')}",
                            "hook_type": rec.get("hook_type"),
                            "metric_value": b2,
                        }
                    )
                elif b3 is not None and b3 <= thresholds["winning_bounce_3s_max_pct"]:
                    winning_genes.append(
                        {
                            "gene_type": "STRONG_3S_HOOK",
                            "work_key": wk,
                            "platform": plat,
                            "evidence": f"bounce_3s_pct={b3}%, hook_type={rec.get('hook_type')}",
                            "hook_type": rec.get("hook_type"),
                            "metric_value": b3,
                        }
                    )

            # Stage 4: Retention & Duration Variant
            if bucket == "short" and comp is not None and comp < thresholds["completion_short_min_pct"]:
                add_finding(
                    "D_LOW_COMPLETION",
                    "P1",
                    "retention_duration",
                    wk,
                    plat,
                    f"bucket=short ({dur}s), completion_rate_pct={comp}% (<{thresholds['completion_short_min_pct']}%)",
                    "超短版 (<=75s) 若完播偏低且信息量不足，建议升级为 2-3 分钟强冷开场精华版",
                    {"duration_bucket": bucket, "duration_sec": dur, "completion_rate_pct": comp},
                )
                rec_codes.append("D_LOW_COMPLETION")
            elif bucket == "mid_highlight" and comp is not None and comp < thresholds["completion_mid_min_pct"]:
                add_finding(
                    "D_LOW_COMPLETION",
                    "P1",
                    "retention_duration",
                    wk,
                    plat,
                    f"bucket=mid_highlight ({dur}s), completion_rate_pct={comp}% (<{thresholds['completion_mid_min_pct']}%)",
                    "排查中段 15-45s 是否信息密度下降或镜头停滞，压缩铺垫并每 6-8s 给一次视觉变化",
                    {"duration_bucket": bucket, "duration_sec": dur, "completion_rate_pct": comp},
                )
                rec_codes.append("D_LOW_COMPLETION")
            elif bucket == "full_long":
                if awp is not None and awp < thresholds["avg_watch_pct_long_min"]:
                    add_finding(
                        "D_LOW_COMPLETION",
                        "P2",
                        "retention_duration",
                        wk,
                        plat,
                        f"bucket=full_long ({dur}s), avg_watch_pct={awp}% (<{thresholds['avg_watch_pct_long_min']}%)",
                        "长片补章节锚点与阶段成果预告，把核心干货前移到前 90 秒",
                        {"duration_bucket": bucket, "duration_sec": dur, "avg_watch_pct": awp},
                    )
                    rec_codes.append("D_LOW_COMPLETION")
                elif comp is not None and comp < thresholds["completion_long_min_pct"]:
                    add_finding(
                        "D_LOW_COMPLETION",
                        "P2",
                        "retention_duration",
                        wk,
                        plat,
                        f"bucket=full_long ({dur}s), completion_rate_pct={comp}% (<{thresholds['completion_long_min_pct']}%)",
                        "竖版/信息流平台避免直接投长横版，优先另剪 2-3 分钟竖屏精华版",
                        {"duration_bucket": bucket, "duration_sec": dur, "completion_rate_pct": comp},
                    )
                    rec_codes.append("D_LOW_COMPLETION")

            # Duration variant mismatch check (driven by channel_dna preferred_aspect or vertical-feed defaults)
            pref_aspect = platform_aspects.get(plat)
            is_vertical_feed = (pref_aspect == "9:16") or (pref_aspect is None and plat in DEFAULT_VERTICAL_PLATFORMS)
            if is_vertical_feed and rec.get("aspect") == "16:9" and bucket == "full_long":
                add_finding(
                    "D_DURATION_VARIANT_MISMATCH",
                    "P1",
                    "retention_duration",
                    wk,
                    plat,
                    f"{plat} 发布 {rec.get('aspect')} 长版 ({dur}s)",
                    "竖屏信息流平台建议优先产出 9:16 的中短精华版，避免直接原封搬运横屏长片",
                    {"aspect": rec.get("aspect"), "duration_sec": dur, "duration_bucket": bucket},
                )
                rec_codes.append("D_DURATION_VARIANT_MISMATCH")

            # Stage 5: Engagement & Promotion Compliance
            missing_engagement = [key for key in _ENGAGEMENT_WEIGHTS if m.get(key) is None]
            denominator_missing = (views is None or views <= 0) and len(missing_engagement) < len(_ENGAGEMENT_WEIGHTS)
            if denominator_missing or ((views or 0) >= thresholds["winning_min_views"] and missing_engagement):
                add_finding(
                    "D_ENGAGEMENT_SAMPLE_MISSING", "P2", "engagement_compliance", wk, plat,
                    f"views={views}, missing engagement counters: {', '.join(missing_engagement)}",
                    "请补录本轮可用的互动计数。部分观测只计算有完整分子和分母的单项比率。",
                    {"missing_fields": missing_engagement},
                )
                rec_codes.append("D_ENGAGEMENT_SAMPLE_MISSING")
            if eng_rate is not None and (views or 0) >= thresholds["winning_min_views"]:
                if eng_rate < thresholds["engagement_weighted_min_pct"]:
                    add_finding(
                        "D_LOW_ENGAGEMENT",
                        "P2",
                        "engagement_compliance",
                        wk,
                        plat,
                        f"weighted_engagement_pct={eng_rate}% (likes={m.get('likes')}, favs={m.get('favorites')}, comments={m.get('comments')}, shares={m.get('shares')}, views={views})",
                        "增强可复现获得感（步骤清单/提示词卡片），片尾自然引导收藏与提问",
                        {"weighted_engagement_pct": eng_rate, "favorite_rate_pct": fav_rate},
                    )
                    rec_codes.append("D_LOW_ENGAGEMENT")

            if fav_rate is not None and (views or 0) >= thresholds["winning_min_views"]:
                if fav_rate >= thresholds["winning_favorite_rate_pct"]:
                    winning_genes.append(
                        {
                            "gene_type": "HIGH_FAVORITE_VALUE",
                            "work_key": wk,
                            "platform": plat,
                            "evidence": f"favorites={m.get('favorites')}/views={views} ({fav_rate}% >= {thresholds['winning_favorite_rate_pct']}%)",
                            "metric_value": fav_rate,
                            "title": title,
                        }
                    )

            if promotion_rejected(promo):
                reason = promo.get("reject_reason") or "平台标注不可投放"
                add_finding(
                    "D_PROMOTION_REJECTED",
                    "P0",
                    "engagement_compliance",
                    wk,
                    plat,
                    f"eligible={promo.get('eligible')}, reject_reason={reason!r}",
                    "将受限原因回流至合规词库（compliance_rules.json），下期发布前做洁净版预检",
                    {"eligible": promo.get("eligible"), "reject_reason": reason},
                )
                rec_codes.append("D_PROMOTION_REJECTED")

            # Primary bottleneck summary for cross-platform matrix
            if rec.get("observed_in_capture") is False:
                primary = "本轮未重采"
            elif "D_PROMOTION_REJECTED" in rec_codes:
                primary = "推广合规受限"
            elif "D_HIGH_EARLY_BOUNCE" in rec_codes:
                primary = "前2-3s钩子偏弱"
            elif "D_LOW_COVER_CTR" in rec_codes:
                primary = "封面/标题CTR偏低"
            elif "D_DURATION_VARIANT_MISMATCH" in rec_codes:
                primary = "时长/画幅口径错配"
            elif "D_COLD_START_STALL" in rec_codes or "D_MISSING_HOT_KEYWORDS" in rec_codes:
                primary = "冷启动/热词不足"
            elif "D_LOW_COMPLETION" in rec_codes:
                primary = "中段留存/完播偏低"
            elif "D_CTR_SAMPLE_MISSING" in rec_codes or "D_ENGAGEMENT_SAMPLE_MISSING" in rec_codes:
                primary = "样本/分母不足"
            elif "D_LOW_ENGAGEMENT" in rec_codes:
                primary = "互动转化偏弱"
            else:
                primary = "表现健康"

            matrix_rows.append(
                {
                    "platform": plat,
                    "platform_label": PLATFORM_LABELS.get(plat, plat),
                    "format_variant": rec.get("format_variant") or f"{rec.get('aspect')}_{bucket}",
                    "duration_sec": dur,
                    "views": views,
                    "cover_ctr_pct": ctr,
                    "bounce_2s_pct": b2,
                    "bounce_3s_pct": b3,
                    "completion_rate_pct": comp,
                    "avg_watch_pct": awp,
                    "favorite_rate_pct": fav_rate,
                    "like_rate_pct": like_rate,
                    "comment_rate_pct": comment_rate,
                    "weighted_engagement_pct": eng_rate,
                    "missing_engagement_fields": missing_engagement,
                    "primary_bottleneck": primary,
                    "codes": rec_codes,
                }
            )

        cross_platform_matrix.append(
            {
                "work_key": wk,
                "canonical_title": title_canonical,
                "platforms": matrix_rows,
            }
        )

    # Account-level duration variant comparison (short <75s vs mid_highlight 120-240s)
    duration_comparison: list[dict[str, Any]] = []
    for plat, buckets in plat_duration_stats.items():
        short_items = [x for x in buckets.get("short", []) if x.get("views") is not None]
        mid_items = [x for x in buckets.get("mid_highlight", []) if x.get("views") is not None]
        if short_items and mid_items:
            short_med_views = round(float(statistics.median([x["views"] for x in short_items])), 1)
            mid_med_views = round(float(statistics.median([x["views"] for x in mid_items])), 1)
            duration_comparison.append(
                {
                    "platform": plat,
                    "short_count": len(short_items),
                    "short_median_views": short_med_views,
                    "mid_count": len(mid_items),
                    "mid_median_views": mid_med_views,
                    "winner": "mid_highlight" if mid_med_views >= short_med_views else "short",
                }
            )
            if mid_med_views > short_med_views * float(thresholds.get("duration_winner_ratio", 1.5)):
                add_finding(
                    "D_DURATION_VARIANT_MISMATCH",
                    "P1",
                    "retention_duration",
                    "__account__",
                    plat,
                    f"{PLATFORM_LABELS.get(plat, plat)} 中长精华版(75-240s)中位播放 {mid_med_views} 明显高于超短版(<=75s) {short_med_views}",
                    "优先主推 2-3 分钟强冷开场精华版，减少 <=75s 超短切条占比",
                    {"platform": plat, "short_median_views": short_med_views, "mid_median_views": mid_med_views},
                )

    sev_counts = {"P0": 0, "P1": 0, "P2": 0}
    for f in findings:
        if f["severity"] in sev_counts:
            sev_counts[f["severity"]] += 1

    # Deduplicate/sort findings by severity then stage
    sev_order = {"P0": 0, "P1": 1, "P2": 2}
    findings.sort(key=lambda item: (sev_order.get(item["severity"], 9), item["stage"], item["work_key"], item["platform"]))

    return {
        "schema_version": "1.0",
        "generated_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "source_capture_id": snapshot.get("capture_id"),
        "source_captured_at": snapshot.get("captured_at"),
        "thresholds": thresholds,
        "platform_medians": medians,
        "duration_comparison": duration_comparison,
        "summary": {
            "works_analyzed": len(target_works),
            "records_analyzed": sum(len(w.get("records", [])) for w in target_works),
            "severity_counts": sev_counts,
            "winning_genes_count": len(winning_genes),
        },
        "findings": findings,
        "winning_genes": winning_genes,
        "cross_platform_matrix": cross_platform_matrix,
    }


def render_diagnosis_markdown(diag: dict[str, Any]) -> str:
    s = diag["summary"]
    sc = s["severity_counts"]
    lines: list[str] = [
        f"# 线上数据 5 环节诊断报告（{diag.get('source_capture_id') or 'unknown'}）",
        "",
        f"- 诊断时间：{diag['generated_at']}",
        f"- 样本规模：{s['works_analyzed']} 部作品 / {s['records_analyzed']} 条平台记录",
        f"- 问题统计：**P0 {sc['P0']}** / **P1 {sc['P1']}** / **P2 {sc['P2']}**",
        f"- 爆款基因（WINNING_GENE）：**{s['winning_genes_count']}** 条",
        "",
        "## 一、跨平台分诊矩阵",
        "",
    ]
    for entry in diag.get("cross_platform_matrix", []):
        lines.append(f"### {entry['canonical_title']} (`{entry['work_key']}`)")
        lines.append("")
        lines.append("| 平台 | 版本口径 | 播放 | CTR | 2s/3s 跳出 | 完播/均看比 | 收藏率 | 核心瓶颈 |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---|")
        for r in entry["platforms"]:
            views = "-" if r["views"] is None else str(r["views"])
            ctr = "-" if r["cover_ctr_pct"] is None else f"{r['cover_ctr_pct']}%"
            if r["bounce_2s_pct"] is not None:
                bounce = f"2s:{r['bounce_2s_pct']}%"
            elif r["bounce_3s_pct"] is not None:
                bounce = f"3s:{r['bounce_3s_pct']}%"
            else:
                bounce = "-"
            if r["completion_rate_pct"] is not None:
                ret = f"完:{r['completion_rate_pct']}%"
            elif r["avg_watch_pct"] is not None:
                ret = f"均:{r['avg_watch_pct']}%"
            else:
                ret = "-"
            fav = "-" if r["favorite_rate_pct"] is None else f"{r['favorite_rate_pct']}%"
            lines.append(
                f"| {r['platform_label']} | `{r['format_variant']}` | {views} | {ctr} | {bounce} | {ret} | {fav} | {r['primary_bottleneck']} |"
            )
        lines.append("")

    lines.append("## 二、已验证爆款基因（KEEP & DOUBLE DOWN）")
    lines.append("")
    if diag.get("winning_genes"):
        for g in diag["winning_genes"]:
            lines.append(
                f"- **`{g['gene_type']}`** [{PLATFORM_LABELS.get(g['platform'], g['platform'])}] `{g['work_key']}`：{g['evidence']}"
            )
    else:
        lines.append("- 当前样本尚无达到爆款基因阈值的记录。")
    lines.append("")

    lines.append("## 三、瓶颈归因明细（按严重级排序）")
    lines.append("")
    if diag.get("findings"):
        for f in diag["findings"]:
            plat_label = PLATFORM_LABELS.get(f["platform"], f["platform"])
            lines.append(
                f"- **[{f['severity']}] `{f['code']}`** ({plat_label} / `{f['work_key']}`)：{f['evidence']} → **建议**：{f['action']}"
            )
    else:
        lines.append("- 未检测到显著瓶颈问题。")

    if diag.get("duration_comparison"):
        lines.extend(["", "## 四、同时长口径账号级对比", ""])
        for dc in diag["duration_comparison"]:
            lines.append(
                f"- **{PLATFORM_LABELS.get(dc['platform'], dc['platform'])}**：超短版(<=75s) {dc['short_count']} 条中位播 `{dc['short_median_views']}` vs 精华版(75-240s) {dc['mid_count']} 条中位播 `{dc['mid_median_views']}` → 胜出：`{dc['winner']}`"
            )

    return "\n".join(lines) + "\n"


def run_diagnose(
    data_dir: Path | None = None,
    *,
    snapshot_path: Path | None = None,
    work_key: str | None = None,
    required_keywords: list[str] | None = None,
    thresholds_override: dict[str, float] | None = None,
    profile_dir: Path | None = None,
    out_json: Path | None = None,
    out_md: Path | None = None,
) -> dict[str, Any]:
    target_snap = snapshot_path or ((data_dir / "latest" / "summary.json") if data_dir else None)
    if target_snap is None:
        raise ValueError("Must provide either data_dir or snapshot_path")
    snapshot = load_snapshot(target_snap)
    diag = diagnose_snapshot(
        snapshot,
        work_key_filter=work_key,
        required_keywords=required_keywords,
        thresholds_override=thresholds_override,
        profile_dir=profile_dir,
    )
    if out_json:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(diag, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if out_md:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(render_diagnosis_markdown(diag), encoding="utf-8")
    return diag
