"""Self-loop growth roadmap & profile patch generator (with pure-stdlib script diff analysis)."""

from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from engines.path_checks import protect_inputs
from engines.profile_coach.src.transactions import locked_profile, profile_base

from .constants import EVOLVE_POLICY
from .receipts import read_receipts, receipt_key

_HEADING_RE = re.compile(r"^\s*#{1,6}\s+.*$", re.MULTILINE)
_DIRECTOR_TAG_RE = re.compile(r"【[^】]*】")
_TIMESTAMP_RE = re.compile(r"\[?\b\d{1,2}:\d{2}(?::\d{2})?(?:\s*[-–~]\s*\d{1,2}:\d{2}(?::\d{2})?)?\b\]?")
_CLAUSE_SPLIT_RE = re.compile(r"[。！？!?；;，,、：:\n]+")
_CLEAN_RE = re.compile(r"[\s，,、：:\"'“”‘’（）()\[\]【】《》—…·`*_#]+")
_LOG_MARKER = "## 四、历史迭代日志"
_MAX_PHRASE_LEN = 12


def _sanitize_script_text(text: str) -> str:
    """Strip Markdown headings, 【director tags】, and timestamps before diffing."""
    cleaned = _HEADING_RE.sub("", text)
    cleaned = _DIRECTOR_TAG_RE.sub("", cleaned)
    cleaned = _TIMESTAMP_RE.sub("", cleaned)
    return cleaned


def _extract_segments(text: str) -> list[str]:
    sanitized = _sanitize_script_text(text)
    parts: list[str] = []
    for raw in _CLAUSE_SPLIT_RE.split(sanitized):
        cleaned = _CLEAN_RE.sub("", raw).strip()
        if len(cleaned) >= 2:
            parts.append(cleaned)
    return parts


def _normalize_phrase(text: str) -> str:
    return _CLEAN_RE.sub("", text).strip()


def _extract_short_phrases(segments: list[str], other_segments: list[str]) -> list[str]:
    """Extract concise oral clichés / filler phrases (2..12 chars) not present in other_segments."""
    other_joined = " ".join(_normalize_phrase(s) for s in other_segments)
    candidates: Counter[str] = Counter()
    order: list[str] = []

    for seg in segments:
        norm = _normalize_phrase(seg)
        if not norm or norm in other_joined:
            continue
        if 2 <= len(norm) <= _MAX_PHRASE_LEN:
            if norm not in candidates:
                order.append(norm)
            candidates[norm] += 1
        else:
            # For longer clauses, only extract known short oral/transition lead-ins or concise substrings
            lead = norm[:6]
            if len(lead) >= 2 and lead not in other_joined:
                if lead not in candidates:
                    order.append(lead)
                candidates[lead] += 1

    # Prioritize repeated phrases, preserving appearance order
    ranked = sorted(order, key=lambda p: (-candidates[p], len(p)))
    return [p for p in ranked if 2 <= len(p) <= _MAX_PHRASE_LEN][:12]


def analyze_script_diff(draft_text: str, final_text: str) -> dict[str, Any]:
    """Compare creator's AI draft vs hand-edited final script using difflib."""
    draft_segs = _extract_segments(draft_text)
    final_segs = _extract_segments(final_text)

    matcher = difflib.SequenceMatcher(None, draft_segs, final_segs)
    removed_segs: list[str] = []
    added_segs: list[str] = []
    replaced_pairs: list[dict[str, str]] = []
    changed_blocks = 0

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        changed_blocks += 1
        old_chunk = draft_segs[i1:i2]
        new_chunk = final_segs[j1:j2]
        if tag == "delete":
            removed_segs.extend(old_chunk)
        elif tag == "insert":
            added_segs.extend(new_chunk)
        elif tag == "replace":
            for o in old_chunk:
                if o not in new_chunk:
                    removed_segs.append(o)
            for n in new_chunk:
                if n not in old_chunk:
                    added_segs.append(n)
            if old_chunk and new_chunk:
                replaced_pairs.append(
                    {
                        "before": "，".join(old_chunk)[:120],
                        "after": "，".join(new_chunk)[:120],
                    }
                )

    removed_short = _extract_short_phrases(removed_segs, final_segs)
    added_short = _extract_short_phrases(added_segs, draft_segs)

    starter_counter: Counter[str] = Counter()
    for p in added_segs:
        if len(p) >= 2:
            starter_counter[p[:2]] += 1

    draft_len = max(1, len(_normalize_phrase(_sanitize_script_text(draft_text))))
    final_len = len(_normalize_phrase(_sanitize_script_text(final_text)))

    return {
        "changed_blocks": changed_blocks,
        "draft_clauses": len(draft_segs),
        "final_clauses": len(final_segs),
        "compression_ratio": round(final_len / draft_len, 3),
        "removed_phrases": removed_short,
        "added_phrases": added_short,
        "replaced_pairs": replaced_pairs[:10],
        "frequent_added_starters": [k for k, v in starter_counter.most_common(5) if v >= 2],
    }


def _read_profile_json(profile_dir: Path | None, filename: str) -> dict[str, Any]:
    if not profile_dir:
        return {}
    path = profile_dir / filename
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _get_by_path(data: dict[str, Any], json_path: str) -> Any:
    cur: Any = data
    for part in json_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _group_findings(diag: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for f in diag.get("findings", []):
        grouped.setdefault(f["code"], []).append(f)
    return grouped


def _build_log_entry(
    diag: dict[str, Any],
    patch_id: str,
    changes_count: int,
    script_diff: dict[str, Any] | None = None,
) -> str:
    cap_id = diag.get("source_capture_id") or "unknown"
    ts = diag.get("generated_at") or dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")
    genes = diag.get("winning_genes") or []
    sc = diag["summary"]["severity_counts"]
    lines = [
        f"### 迭代记录 · `{cap_id}`（{ts}）",
        f"- 诊断汇总：P0 `{sc['P0']}` / P1 `{sc['P1']}` / P2 `{sc['P2']}`，爆款基因 `{len(genes)}` 条，待审补丁 `{changes_count}` 条（`{patch_id}`）。",
    ]
    if script_diff:
        lines.append(
            f"- 口播亲改 Diff：变更块 `{script_diff['changed_blocks']}`，压缩比 `{script_diff['compression_ratio']}`，候选删词 `{len(script_diff['removed_phrases'])}` 条，候选新增表达 `{len(script_diff['added_phrases'])}` 条。"
        )
    return "\n".join(lines)


def _merge_iteration_logs(prior_logs_text: str, new_entry: str, cap_id: str) -> str:
    """Insert or replace iteration log entry for cap_id (idempotent for same capture_id)."""
    if not prior_logs_text.strip():
        return new_entry

    # Split existing log text into sections beginning with "### 迭代记录 ·"
    parts = re.split(r"(?=^### 迭代记录 · )", prior_logs_text.strip(), flags=re.MULTILINE)
    target_prefix = f"### 迭代记录 · `{cap_id}`"
    kept: list[str] = []
    for part in parts:
        stripped = part.strip()
        if not stripped:
            continue
        if stripped.startswith(target_prefix):
            continue
        kept.append(stripped)

    return "\n\n".join([new_entry] + kept)


def _is_creator_dna_v1(profile_dir: Path | None) -> bool:
    if not profile_dir:
        return False
    prof = profile_dir / "profile.json"
    if not prof.exists():
        return False
    try:
        return json.loads(prof.read_text(encoding="utf-8")).get("schema_version") == "creator-dna/v1"
    except json.JSONDecodeError:
        return False


@locked_profile
def generate_profile_patch(
    diag: dict[str, Any],
    *,
    profile_dir: Path | None = None,
    script_diff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a creator-reviewable profile_patch.json from quantitative diagnosis and optional script diff."""
    now = dt.datetime.now(dt.timezone.utc).astimezone()
    ts_iso = now.isoformat(timespec="seconds")
    patch_id = f"patch_{now.strftime('%Y%m%d_%H%M%S')}"
    grouped = _group_findings(diag)
    patterns = EVOLVE_POLICY["public_patterns"]
    genes = [g for g in diag.get("winning_genes") or [] if g.get("gene_type") in patterns]
    # Only fixed vocabulary goes into shareable files. Evidence stays in the review workspace.
    public_patterns = list(dict.fromkeys(patterns[g["gene_type"]][1] for g in genes))
    v1_mode = _is_creator_dna_v1(profile_dir)

    channel_dna = _read_profile_json(profile_dir, "channel_dna.json")
    brand_visual = _read_profile_json(profile_dir, "brand_visual.json")
    edit_grammar = _read_profile_json(profile_dir, "edit_grammar.json")
    style_dna = _read_profile_json(profile_dir, "style_dna.json")
    compliance = _read_profile_json(profile_dir, "compliance_rules.json")

    cap_id_str = str(diag.get("source_capture_id") or "").strip()
    if not cap_id_str:
        source = {k: diag.get(k) for k in ("findings", "winning_genes", "summary")}
        cap_id_str = hashlib.sha256(json.dumps(source, sort_keys=True, allow_nan=False).encode()).hexdigest()
    applied = read_receipts(profile_dir)
    changes: list[dict[str, Any]] = []
    seq = 1

    def add_change(
        target_file: str,
        json_path: str,
        op: str,
        before: Any,
        after: Any,
        confidence: str,
        evidence: list[str],
        rationale: str,
        risk_note: str | None = None,
    ) -> None:
        nonlocal seq
        candidate = {
            "id": f"C{seq:02d}", "target_file": target_file, "json_path": json_path, "op": op,
            "before": before, "after": after, "confidence": confidence, "evidence": evidence,
            "rationale": rationale, "risk_note": risk_note,
        }
        if receipt_key(cap_id_str, candidate) not in applied:
            changes.append(candidate)
        seq += 1

    # 1. Missing hot keywords -> channel_dna.json
    kw_findings = grouped.get("D_MISSING_HOT_KEYWORDS") or []
    if kw_findings:
        missing_union: list[str] = []
        for f in kw_findings:
            for kw in f.get("detail", {}).get("missing_keywords", []):
                kws = str(kw).strip()[:40]
                if kws and kws not in missing_union:
                    missing_union.append(kws)
        if v1_mode:
            existing_kw = list(channel_dna.get("title_keywords") or [])
            room = max(0, 24 - len(existing_kw))
            to_add = [k for k in missing_union if k not in existing_kw][:room]
            if to_add:
                add_change(
                    "channel_dna.json",
                    "title_keywords",
                    "append_unique",
                    existing_kw,
                    to_add,
                    "high",
                    [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in kw_findings[:5]],
                    "补齐搜索与推荐平台标题中的赛道核心热词要求，避免冷启动漏标",
                    "仅作为标题自检提醒，勿为塞词牺牲语义自然度",
                )
        else:
            add_change(
                "channel_dna.json",
                "title_rules.must_include_any_keywords",
                "append_unique",
                _get_by_path(channel_dna, "title_rules.must_include_any_keywords"),
                missing_union,
                "high",
                [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in kw_findings[:5]],
                "补齐搜索与推荐平台标题中的赛道核心热词要求，避免冷启动漏标",
                "仅作为标题自检提醒，勿为塞词牺牲语义自然度",
            )

    # 2. Duration variant mismatch -> channel_dna.json (legacy) / roadmap & insight (creator-dna/v1)
    dur_findings = grouped.get("D_DURATION_VARIANT_MISMATCH") or []
    if dur_findings and not v1_mode:
        add_change(
            "channel_dna.json",
            "format_priority.vertical_target_sec",
            "set",
            _get_by_path(channel_dna, "format_priority.vertical_target_sec"),
            dict(EVOLVE_POLICY.get("vertical_target_sec") or {"min": 120, "max": 240, "avoid_under_sec": 75}),
            "high" if len(dur_findings) >= 2 else "medium",
            [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in dur_findings[:5]],
            "竖版/信息流平台优先产出中短精华版，减少超短切条或直接搬运横屏长片",
        )

    # 3. Low CTR / weak cover style -> brand_visual.json
    ctr_findings = (grouped.get("D_LOW_COVER_CTR") or []) + (grouped.get("D_WEAK_THUMBNAIL_STYLE") or [])
    cover_tight = int(EVOLVE_POLICY.get("cover_max_words_tight", 15))
    if ctr_findings:
        if v1_mode:
            add_change(
                "brand_visual.json",
                "cover_grammar.max_words",
                "set",
                _get_by_path(brand_visual, "cover_grammar.max_words"),
                cover_tight,
                "high" if any(f["severity"] == "P0" for f in ctr_findings) else "medium",
                [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in ctr_findings[:5]],
                f"将封面大字上限收紧至 ≤{cover_tight} 字以提升缩略图辨识度",
            )
            add_change(
                "brand_visual.json",
                "cover_grammar.highlight_model_or_topic_keyword",
                "set",
                _get_by_path(brand_visual, "cover_grammar.highlight_model_or_topic_keyword"),
                True,
                "high" if any(f["severity"] == "P0" for f in ctr_findings) else "medium",
                [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in ctr_findings[:5]],
                "封面突出核心模型或主题关键词，强化信息流第一眼抓力",
            )
        else:
            add_change(
                "brand_visual.json",
                "cover_gates",
                "merge_dict",
                _get_by_path(brand_visual, "cover_gates"),
                {
                    "require_high_contrast_subject": True,
                    "forbid_plain_text_only_card": True,
                    "thumbnail_160px_readability_check": True,
                    "max_headline_chars": cover_tight,
                },
                "high" if any(f["severity"] == "P0" for f in ctr_findings) else "medium",
                [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in ctr_findings[:5]],
                "低 CTR 封面须升级为高反差视觉主体并强制通过缩略图清晰度检查",
            )

    # Preserve the legacy positive-capture guard until a per-rule receipt exists.
    existing_vg_top = dict(channel_dna.get("viral_genes") or {})
    capture_ref = hashlib.sha256(cap_id_str.encode("utf-8")).hexdigest()

    def applied_setting(target, field):
        change = {"target_file": target, "json_path": field, "op": "set"}
        return receipt_key(cap_id_str, change) in applied

    legacy_applied = (existing_vg_top.get("last_capture_id") in (cap_id_str, capture_ref)
                      and not applied_setting("channel_dna.json", "viral_genes"))

    # 4. High early bounce / slow hook -> edit_grammar.json + style_dna.json narrative_logic
    hook_findings = (grouped.get("D_HIGH_EARLY_BOUNCE") or []) + (grouped.get("D_SLOW_HOOK_PATTERN") or [])
    default_title_hold = float(EVOLVE_POLICY.get("default_title_hold_sec", 2.0))
    max_title_hold_cap = float(EVOLVE_POLICY.get("max_title_hold_cap_sec", 4.0))
    hook_rotation = list(EVOLVE_POLICY.get("hook_style_rotation") or ["provocative_stat_punch", "pain_point_question"])
    if hook_findings:
        if v1_mode:
            cur_hold = _get_by_path(edit_grammar, "cold_open.title_hold_sec")
            new_max_hold = max(float(cur_hold) if isinstance(cur_hold, (int, float)) else 1.5, default_title_hold)
            add_change(
                "edit_grammar.json",
                "cold_open.hook_at_zero_sec",
                "set",
                _get_by_path(edit_grammar, "cold_open.hook_at_zero_sec"),
                True,
                "high" if any(f["severity"] == "P0" for f in hook_findings) else "medium",
                [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in hook_findings[:5]],
                "将开场锁定为 0 秒直给结果/反差冲突，消除慢热铺垫",
            )
            add_change(
                "edit_grammar.json",
                "cold_open.max_title_hold_sec",
                "set",
                _get_by_path(edit_grammar, "cold_open.max_title_hold_sec"),
                round(min(max_title_hold_cap, new_max_hold), 2),
                "high" if any(f["severity"] == "P0" for f in hook_findings) else "medium",
                [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in hook_findings[:5]],
                "收紧开场标题停留上限，加速进入实质画面",
            )
            cur_nl = dict(style_dna.get("narrative_logic") or {})
            cur_hook_style = cur_nl.get("hook_style")
            next_hook_style = hook_rotation[0] if cur_hook_style != hook_rotation[0] else hook_rotation[-1]
            if isinstance(style_dna.get("narrative_logic"), dict) and not legacy_applied:
                add_change(
                    "style_dna.json",
                    "narrative_logic.hook_style",
                    "set",
                    cur_hook_style,
                    next_hook_style,
                    "high",
                    [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in hook_findings[:5]],
                    "前 2-3s 跳出偏高，切换更锐利的钩子策略以提升开场留存",
                )
        else:
            add_change(
                "edit_grammar.json",
                "opening_hook_rules",
                "merge_dict",
                _get_by_path(edit_grammar, "opening_hook_rules"),
                {
                    "zero_second_result_hook": True,
                    "forbid_recap_opening": True,
                    "max_title_hold_sec": default_title_hold,
                    "first_3s_visual_change_required": True,
                },
                "high" if any(f["severity"] == "P0" for f in hook_findings) else "medium",
                [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in hook_findings[:5]],
                "将开场锁定为 0 秒直给结果/反差冲突，消除片名静帧和回顾式慢热开场",
            )

    # 4b. Low retention / slow pacing -> evolve edit_grammar.motion_fx_profile & max_static_hold_sec
    retention_findings = (
        (grouped.get("D_LOW_RETENTION") or [])
        + (grouped.get("D_LOW_COMPLETION") or [])
        + (grouped.get("D_WEAK_MID_RETENTION") or [])
        + hook_findings
    )
    fx_step = float(EVOLVE_POLICY.get("fx_density_step", 0.18))
    fx_cap = float(EVOLVE_POLICY.get("fx_density_cap", 0.92))
    static_trigger = float(EVOLVE_POLICY.get("static_hold_trigger_sec", 3.5))
    static_step = float(EVOLVE_POLICY.get("static_hold_step_sec", 1.0))
    static_floor = float(EVOLVE_POLICY.get("static_hold_floor_sec", 3.0))
    if v1_mode and retention_findings and not legacy_applied:
        cur_fx = _get_by_path(edit_grammar, "motion_fx_profile")
        if isinstance(cur_fx, dict):
            old_ratio = float(cur_fx.get("fx_density_ratio", 0.4))
            new_ratio = round(min(fx_cap, old_ratio + fx_step), 2)
            if new_ratio > old_ratio:
                add_change(
                    "edit_grammar.json",
                    "motion_fx_profile.fx_density_ratio",
                    "set",
                    cur_fx.get("fx_density_ratio"),
                    new_ratio,
                    "high",
                    [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in retention_findings[:4]],
                    "提升动效/视觉变化密度以拉升前段与中段留存",
                )
        old_static = _get_by_path(edit_grammar, "shot_rhythm.max_static_hold_sec")
        if isinstance(old_static, (int, float)) and old_static > static_trigger:
            add_change(
                "edit_grammar.json",
                "shot_rhythm.max_static_hold_sec",
                "set",
                old_static,
                round(max(static_floor, float(old_static) - static_step), 2),
                "medium",
                [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in retention_findings[:4]],
                "缩短单镜静图最大停留时长，保持画面推进感",
            )

    # 5. Promotion rejected -> compliance_rules.json (optional sidecar allowed in public/)
    promo_findings = grouped.get("D_PROMOTION_REJECTED") or []
    if promo_findings:
        reasons = ["投放前复核平台推广资格与限制条件"]
        add_change(
            "compliance_rules.json",
            "promotion_block_reasons",
            "append_unique",
            _get_by_path(compliance, "promotion_block_reasons"),
            reasons,
            "high",
            [f"{f['work_key']}@{f['platform']}: {f['evidence']}" for f in promo_findings[:5]],
            "将平台推广受限原因回流至发布前合规预检规则，降低下期被拒投风险",
        )

    # 6. Winning genes -> channel_dna.json viral_genes (generation++) + style_dna.json benchmark_insights (v1)
    if genes:
        if v1_mode:
            existing_vg = dict(channel_dna.get("viral_genes") or {})
            if not legacy_applied:
                prev_gen = int(existing_vg.get("generation", 0))
                next_gen = prev_gen + 1

                new_hooks = list(existing_vg.get("winning_hook_patterns") or [])
                new_titles = list(existing_vg.get("winning_title_formulas") or [])
                new_angles = list(existing_vg.get("proven_topic_angles") or [])

                buckets = {"hook": new_hooks, "title": new_titles, "angle": new_angles}
                for g in genes:
                    kind, pattern = patterns[g["gene_type"]]
                    if pattern not in buckets[kind]:
                        buckets[kind].append(pattern)

                # Expand effective fx range slightly upward when retention/hook fixes fired
                raw_fx_ratio = _get_by_path(edit_grammar, "motion_fx_profile.fx_density_ratio")
                cur_fx_ratio = 0.4 if raw_fx_ratio is None else float(raw_fx_ratio)
                fx_band_half = float(EVOLVE_POLICY.get("fx_density_band_half", 0.10))
                increase = retention_findings and not applied_setting("edit_grammar.json", "motion_fx_profile.fx_density_ratio")
                target_fx = min(fx_cap, cur_fx_ratio + (fx_step if increase else 0.0))
                fx_range = [round(max(0.05, target_fx - fx_band_half), 2), round(min(0.95, target_fx + fx_band_half), 2)]
                opt_dur = list(existing_vg.get("optimal_duration_sec") or EVOLVE_POLICY.get("default_optimal_duration_sec") or [180, 420])
                avatar_pol = edit_grammar.get("avatar_policy") if isinstance(edit_grammar.get("avatar_policy"), dict) else {}
                if existing_vg.get("effective_avatar_ratio_range"):
                    av_range = list(existing_vg["effective_avatar_ratio_range"])
                elif avatar_pol.get("mode") == "none":
                    av_range = [0.0, 0.0]
                elif avatar_pol.get("max_ratio") is not None:
                    av_range = [0.0, float(avatar_pol["max_ratio"])]
                else:
                    av_range = list(EVOLVE_POLICY.get("default_avatar_ratio_range") or [0.0, 0.12])

                updated_vg = {
                    "generation": next_gen,
                    "last_capture_id": capture_ref,
                    "winning_hook_patterns": new_hooks[:20],
                    "winning_title_formulas": new_titles[:20],
                    "proven_topic_angles": new_angles[:20],
                    "optimal_duration_sec": opt_dur,
                    "effective_fx_density_range": fx_range,
                    "effective_avatar_ratio_range": av_range,
                }
                add_change(
                    "channel_dna.json",
                    "viral_genes",
                    "set",
                    existing_vg or None,
                    updated_vg,
                    "high",
                    [f"{g['gene_type']}:{g['platform']}:{g['work_key']} ({g['evidence']})" for g in genes[:6]],
                    f"从高表现样本提炼个人爆款基因并进化至 generation={next_gen}，供下游选题/写稿/导演/质检消费",
                )

            existing_insights = list(style_dna.get("benchmark_insights") or [])
            if len(existing_insights) < 20:
                insight = {
                    "label": f"复盘模式_{capture_ref[:12]}",
                    "category": "retro_winning_gene",
                    "narrative_logic": ["延续已验证的高留存与高收藏表达结构"],
                    "pacing_pattern": "保持前 2-3 秒强钩子与高密度信息推进节奏",
                    "data_patterns": public_patterns,
                    "growth_direction": "将高表现结构沉淀为系列化复用模板",
                    "adopted_at": now.date().isoformat(),
                }
                add_change(
                    "style_dna.json",
                    "benchmark_insights",
                    "append_unique",
                    existing_insights,
                    [insight],
                    "medium",
                    [g["evidence"] for g in genes[:6]],
                    "按 creator-dna/v1 契约将高表现基因沉淀进 style_dna.json.benchmark_insights",
                )
        else:
            top_genes = public_patterns
            add_change(
                "channel_dna.json",
                "validated_winning_genes",
                "append_unique",
                _get_by_path(channel_dna, "validated_winning_genes"),
                top_genes,
                "medium",
                [g["evidence"] for g in genes[:6]],
                "沉淀本轮高收藏/高 CTR/低跳出爆款基因，供下游选题与导演优先复用",
            )

    # 7. Script hand-edit diff -> style_dna.json (concise <=12-char phrases only)
    if script_diff and script_diff.get("changed_blocks", 0) > 0:
        if script_diff.get("removed_phrases"):
            if v1_mode:
                cur_cliches = list(_get_by_path(style_dna, "deai_rules.banned_cliches") or [])
                room = max(0, 40 - len(cur_cliches))
                add_phrases = [p for p in script_diff["removed_phrases"][:10] if p not in cur_cliches][:room]
                if add_phrases:
                    add_change(
                        "style_dna.json",
                        "deai_rules.banned_cliches",
                        "append_unique",
                        cur_cliches,
                        add_phrases,
                        "high",
                        [
                            f"script_diff: changed_blocks={script_diff['changed_blocks']}, compression_ratio={script_diff['compression_ratio']}"
                        ],
                        "从创作者亲改口播 Diff 中提炼被删短口癖/过渡套话（≤12字），纳入 deai_rules.banned_cliches",
                        "请人工剔除属于特定题材而非通用套话的短语后再确认应用",
                    )
            else:
                add_change(
                    "style_dna.json",
                    "deai_banned_phrases",
                    "append_unique",
                    _get_by_path(style_dna, "deai_banned_phrases"),
                    script_diff["removed_phrases"][:10],
                    "high",
                    [
                        f"script_diff: changed_blocks={script_diff['changed_blocks']}, compression_ratio={script_diff['compression_ratio']}"
                    ],
                    "从创作者亲改口播 Diff 中提炼被删短口癖/过渡套话（≤12字），建议纳入去 AI 味词表",
                    "请人工剔除属于特定题材而非通用套话的短语后再确认应用",
                )
        if script_diff.get("added_phrases"):
            if v1_mode:
                cur_catch = list(_get_by_path(style_dna, "colloquial_markers.catchphrases") or [])
                room = max(0, 24 - len(cur_catch))
                add_phrases = [p for p in script_diff["added_phrases"][:10] if p not in cur_catch][:room]
                if add_phrases:
                    add_change(
                        "style_dna.json",
                        "colloquial_markers.catchphrases",
                        "append_unique",
                        cur_catch,
                        add_phrases,
                        "medium",
                        [f"script_diff: added {len(script_diff['added_phrases'])} short phrase(s)"],
                        "从创作者终稿中提炼亲手补入的短口语偏好（≤12字），沉淀进 colloquial_markers.catchphrases",
                        "应用前请确认不含一次性的事实数字或临时口误",
                    )
            else:
                add_change(
                    "style_dna.json",
                    "preferred_spoken_patterns",
                    "append_unique",
                    _get_by_path(style_dna, "preferred_spoken_patterns"),
                    script_diff["added_phrases"][:10],
                    "medium",
                    [f"script_diff: added {len(script_diff['added_phrases'])} short phrase(s)"],
                    "从创作者终稿中提炼亲手补入的短口语偏好（≤12字），沉淀为个人风格 DNA",
                    "应用前请确认不含一次性的事实数字或临时口误",
                )

    # 8. Always include a growth_roadmap.md patch entry so target profile dir is only updated via apply-patch
    counts = diag["summary"]["severity_counts"]
    public_summary = {
        "source_capture_id": capture_ref,
        "generated_at": ts_iso,
        "winning_genes": public_patterns,
        "summary": {"severity_counts": {k: int(counts[k]) for k in ("P0", "P1", "P2")}},
    }
    roadmap_entry = _build_log_entry(public_summary, patch_id, len(changes) + 1)
    add_change(
        "growth_roadmap.md",
        "iteration_log",
        "append_markdown_section",
        None,
        roadmap_entry,
        "high",
        [f"capture_id={diag.get('source_capture_id') or 'unknown'}"],
        "将本轮复盘迭代日志通过 apply-patch 安全备份后写入 growth_roadmap.md（避免绕过 patcher 直写目标目录）",
    )

    summary_text = (
        f"基于快照 {diag.get('source_capture_id') or 'unknown'} 生成 {len(changes)} 条待审阅演进补丁"
        + ("（含口播亲改 Diff）" if script_diff else "")
        + "；须创作者确认后执行 apply-patch。"
    )

    return {
        "schema_version": "1.0",
        **({"profile_base": profile_base({"profile.json": _read_profile_json(profile_dir, "profile.json")})}
           if v1_mode else {}),
        "patch_id": patch_id,
        "generated_at": ts_iso,
        "source_capture_id": cap_id_str,
        "requires_user_approval": True,
        "summary": summary_text,
        "changes": changes,
    }


def build_growth_roadmap(
    diag: dict[str, Any],
    patch: dict[str, Any],
    *,
    existing_roadmap_text: str | None = None,
    script_diff: dict[str, Any] | None = None,
) -> str:
    """Render or incrementally append to growth_roadmap.md (idempotent per capture_id)."""
    grouped = _group_findings(diag)
    genes = diag.get("winning_genes") or []
    ts = diag.get("generated_at") or dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")
    cap_id = diag.get("source_capture_id") or "unknown"

    stop_items: list[str] = []
    for code in (
        "D_PROMOTION_REJECTED",
        "D_HIGH_EARLY_BOUNCE",
        "D_LOW_COVER_CTR",
        "D_WEAK_THUMBNAIL_STYLE",
        "D_DURATION_VARIANT_MISMATCH",
        "D_MISSING_HOT_KEYWORDS",
        "D_SLOW_HOOK_PATTERN",
    ):
        fs = grouped.get(code)
        if not fs:
            continue
        top = fs[0]
        stop_items.append(f"- **`{code}`**（{len(fs)} 处命中）：{top['evidence']} → 停止做法并改为：{top['action']}")

    keep_items: list[str] = []
    for g in genes[:8]:
        keep_items.append(f"- **`{g['gene_type']}`** (`{g['work_key']}` / `{g['platform']}`)：{g['evidence']}")

    # Sequential numbering (实验 1/2/3) with no skipped letters
    raw_experiments: list[tuple[str, str]] = []
    if "D_HIGH_EARLY_BOUNCE" in grouped or "D_SLOW_HOOK_PATTERN" in grouped:
        raw_experiments.append(
            (
                "前 2–3 秒钩子",
                "下期直接用结果对比/翻车现场 0 秒开场（取消回顾式与片名卡静帧）。**验真指标**：抖音/小红书 `bounce_2s_pct <= 40%` 或 B站 `bounce_3s_pct <= 30%`。",
            )
        )
    if "D_LOW_COVER_CTR" in grouped or "D_WEAK_THUMBNAIL_STYLE" in grouped:
        raw_experiments.append(
            (
                "封面主体与 160px 盲测",
                "改用高反差器物/前后对照主图 + ≤15 字粗标。**验真指标**：小红书/YouTube `cover_ctr_pct >= 5.5%`（曝光 ≥500）。",
            )
        )
    if "D_DURATION_VARIANT_MISMATCH" in grouped:
        raw_experiments.append(
            (
                "竖屏时长档位",
                "信息流平台改发 9:16 的 2–3 分钟强冷开场精华版，停发 <=75s 超短版。**验真指标**：同平台中位播放与完播率较上期提升 ≥30%。",
            )
        )
    if "D_PROMOTION_REJECTED" in grouped:
        raw_experiments.append(
            (
                "推广合规洁净版预检",
                "发布前按已回流的受限词清单复核标题/正文/字幕/片尾。**验真指标**：`promotion_audit.eligible == true`。",
            )
        )
    if "D_MISSING_HOT_KEYWORDS" in grouped:
        raw_experiments.append(
            (
                "搜索热词前置",
                "在标题前半段补齐赛道与具体工具热词。**验真指标**：冷启动 72h 播放较账号近 3 期中位提升 ≥25%。",
            )
        )
    if not raw_experiments:
        raw_experiments.append(
            (
                "放大已验证优势",
                "沿用当前高表现封面与开场结构，保持 2–3 个平台对照记录并补齐曝光/CTR 分母。**验真指标**：收藏率维持 ≥3.5%。",
            )
        )
    experiments = [
        f"{idx}. **实验 {idx}（{label}）**：{desc}"
        for idx, (label, desc) in enumerate(raw_experiments[:3], start=1)
    ]

    log_entry = _build_log_entry(diag, patch["patch_id"], len(patch.get("changes", [])), script_diff=script_diff)

    prior_logs = ""
    if existing_roadmap_text and _LOG_MARKER in existing_roadmap_text:
        prior_logs = existing_roadmap_text.split(_LOG_MARKER, 1)[1].strip()
    merged_logs = _merge_iteration_logs(prior_logs, log_entry, cap_id)

    lines: list[str] = [
        "# 爆款自循环迭代路谱（Growth Roadmap）",
        "",
        f"> 最近更新：{ts} ｜ 快照基准：`{cap_id}` ｜ 补丁单：`{patch['patch_id']}`（待创作者确认后应用）",
        "",
        "## 一、本轮已证伪坑点（STOP DOING）",
        "",
    ]
    lines.extend(stop_items or ["- 本轮暂无需要立即叫停的高危坑点。"])
    lines.extend(["", "## 二、本轮已验证爆款基因（KEEP & DOUBLE DOWN）", ""])
    lines.extend(keep_items or ["- 本轮尚无达到爆款基因阈值的样本，建议继续积累并补齐缺失指标。"])
    lines.extend(["", "## 三、下 1–3 期唯一优先攻坚实验（NEXT EXPERIMENTS）", ""])
    lines.extend(experiments)

    if script_diff:
        lines.extend(
            [
                "",
                "### 附：本轮口播初稿 vs 亲改终稿 Diff 提炼（≤12 字短语）",
                f"- 变更块：`{script_diff['changed_blocks']}` ｜ 字数比：`{script_diff['compression_ratio']}`",
                f"- 建议剔除套话：{' / '.join(script_diff['removed_phrases'][:6]) or '无'}",
                f"- 新增口语习惯：{' / '.join(script_diff['added_phrases'][:6]) or '无'}",
            ]
        )

    lines.extend(["", _LOG_MARKER, "", merged_logs])
    return "\n".join(lines) + "\n"


def run_evolve(
    diagnosis_path: Path,
    out_dir: Path,
    *,
    profile_dir: Path | None = None,
    roadmap_path: Path | None = None,
    script_draft: Path | None = None,
    script_final: Path | None = None,
) -> dict[str, Any]:
    """Generate profile_patch.json and out_dir/growth_roadmap.md.

    Note: --roadmap_path is strictly READ-ONLY historical input. Updates to any target
    profile directory's growth_roadmap.md must go through apply-patch --confirm.
    """
    # Both generated files may contain unredacted, per-work evidence.
    outputs = [out_dir / "profile_patch.json", out_dir / "growth_roadmap.md"]
    public_roots = [profile_dir] if profile_dir else []
    for folder in (out_dir.resolve(), *out_dir.resolve().parents):
        if folder.name == "public" and (folder / "profile.json").is_file():
            public_roots.append(folder)
    protect_inputs(outputs, [diagnosis_path, roadmap_path, script_draft, script_final],
                   readonly_dirs=public_roots)
    diag = json.loads(diagnosis_path.read_text(encoding="utf-8"))

    script_diff: dict[str, Any] | None = None
    if bool(script_draft) != bool(script_final):
        raise ValueError("Provide both --script_draft and --script_final together")
    if script_draft and script_final:
        script_diff = analyze_script_diff(
            script_draft.read_text(encoding="utf-8"),
            script_final.read_text(encoding="utf-8"),
        )

    patch = generate_profile_patch(diag, profile_dir=profile_dir, script_diff=script_diff)

    # Strictly read-only load of existing roadmap history (prioritize explicit --roadmap_path, else out_dir copy)
    history_source = roadmap_path if roadmap_path is not None else (out_dir / "growth_roadmap.md")
    existing_roadmap = history_source.read_text(encoding="utf-8") if history_source.exists() else None
    roadmap_text = build_growth_roadmap(
        diag,
        patch,
        existing_roadmap_text=existing_roadmap,
        script_diff=script_diff,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    patch_path = out_dir / "profile_patch.json"
    patch_path.write_text(json.dumps(patch, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    out_roadmap_path = out_dir / "growth_roadmap.md"
    out_roadmap_path.write_text(roadmap_text, encoding="utf-8")

    result: dict[str, Any] = {
        "ok": True,
        "patch_id": patch["patch_id"],
        "changes_count": len(patch["changes"]),
        "patch_path": str(patch_path),
        "roadmap_path": str(out_roadmap_path),
        "roadmap_history_source": str(history_source) if existing_roadmap is not None else None,
        "script_diff_summary": {
            "changed_blocks": script_diff["changed_blocks"],
            "removed_count": len(script_diff["removed_phrases"]),
            "added_count": len(script_diff["added_phrases"]),
        }
        if script_diff
        else None,
    }
    if script_diff:
        diff_path = out_dir / "script_diff_report.json"
        diff_path.write_text(json.dumps(script_diff, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result["script_diff_path"] = str(diff_path)
    return result
