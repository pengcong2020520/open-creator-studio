"""BYOD data-collection guide generator (zero-crawler policy)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .constants import TEMPLATES_DIR, is_valid_platform

GUIDE_FILE = TEMPLATES_DIR / "capture_guide_by_platform.json"


def load_guide_catalog(path: Path | None = None) -> dict[str, Any]:
    target = path or GUIDE_FILE
    return json.loads(target.read_text(encoding="utf-8"))


def parse_platforms_arg(raw: str | None) -> list[str]:
    catalog = load_guide_catalog()
    known = list((catalog.get("platforms") or {}).keys())
    if not raw or raw.strip().lower() == "all":
        return known
    items = [p.strip().lower() for p in raw.split(",") if p.strip()]
    unknown = [p for p in items if p not in known and not is_valid_platform(p)]
    if unknown:
        raise ValueError(f"Unsupported platform(s): {', '.join(unknown)}. Known guides: {', '.join(known)}")
    # Preserve order without duplicates
    seen: set[str] = set()
    result: list[str] = []
    for p in items:
        if p not in seen:
            seen.add(p)
            result.append(p)
    return result


def build_guide(platforms: list[str] | None = None, fmt: str = "md") -> str | dict[str, Any]:
    catalog = load_guide_catalog()
    known = list((catalog.get("platforms") or {}).keys())
    selected = platforms or known
    filtered_platforms: dict[str, Any] = {}
    for p in selected:
        if p in catalog["platforms"]:
            filtered_platforms[p] = catalog["platforms"][p]
        elif is_valid_platform(p):
            filtered_platforms[p] = {
                "display_name": p,
                "recommended_screenshots": [
                    {
                        "name": "Analytics Overview",
                        "path_hint": "Creator Analytics -> Video Overview & Retention",
                        "captures": ["impressions", "views", "cover_ctr_pct", "avg_watch_sec", "completion_rate_pct", "likes", "favorites", "comments", "shares"],
                    }
                ],
                "core_metrics": ["impressions", "views", "cover_ctr_pct", "avg_watch_sec", "completion_rate_pct", "favorites"],
                "extraction_mapping": {
                    "Impressions": "metrics.impressions",
                    "Views": "metrics.views",
                    "CTR": "metrics.cover_ctr_pct",
                    "Average watch time": "metrics.avg_watch_sec",
                    "Completion rate": "metrics.completion_rate_pct",
                },
                "pitfalls": ["Only extract visible metrics; leave missing fields as null."],
                "extraction_prompt_template": f"Extract visible metrics for platform='{p}' into flat JSON records with null for missing fields.",
            }
        else:
            raise ValueError(f"Platform invalid or missing in guide catalog: {p}")

    payload: dict[str, Any] = {
        "schema_version": catalog.get("schema_version", "1.0"),
        "byod_policy": catalog["byod_policy"],
        "quick_templates": {
            "json_template": str(TEMPLATES_DIR / "quick_input_template.json"),
            "csv_template": str(TEMPLATES_DIR / "quick_input_template.csv"),
        },
        "platforms": filtered_platforms,
    }

    if fmt == "json":
        return payload

    lines: list[str] = [
        "# BYOD 线上数据收数指南（0 爬虫自带数据模式）",
        "",
        f"> **数据原则**：{payload['byod_policy']}",
        "",
        "## 两种最省事的数据喂入方式（任选其一，缺失字段留空/`null` 即可）",
        "",
        "1. **推荐：直接截 2 张后台图贴给宿主 Agent** — 宿主 Agent 多模态读数后，按下方映射生成扁平 JSON，再交给 `retro.sh ingest` 入库。",
        f"2. **备用：导 CSV / 口述数字 / 填模板** — 参考 `{payload['quick_templates']['csv_template']}` 或 `{payload['quick_templates']['json_template']}`。",
        "",
    ]

    for key, info in filtered_platforms.items():
        lines.append(f"## {info['display_name']} (`{key}`)")
        lines.append("")
        lines.append("### 只需截这 2 张后台图")
        for idx, shot in enumerate(info["recommended_screenshots"], start=1):
            caps = "、".join(shot["captures"])
            lines.append(f"{idx}. **{shot['name']}**（{shot['path_hint']}）：{caps}")
        lines.append("")
        lines.append(f"**6 个核心指标**：`{'`, `'.join(info['core_metrics'])}`")
        lines.append("")
        lines.append("### 字段抽取映射表（宿主 Agent 读图用）")
        lines.append("| 后台页面文案 | 标准 JSON 字段 |")
        lines.append("|---|---|")
        for label, field in info["extraction_mapping"].items():
            lines.append(f"| {label} | `{field}` |")
        lines.append("")
        lines.append("### 读数防坑提醒")
        for tip in info["pitfalls"]:
            lines.append(f"- {tip}")
        lines.append("")
        lines.append("### 给宿主 Agent 的抽取规范")
        lines.append(f"> {info['extraction_prompt_template']}")
        lines.append("")

    lines.extend(
        [
            "## 下一步命令",
            "```bash",
            "./retro.sh ingest --data_dir <数据目录> --input <byod.json 或 byod.csv>",
            "./retro.sh diagnose --data_dir <数据目录> --out_json <diagnosis.json> --out_md <diagnosis.md>",
            "./retro.sh evolve --diagnosis <diagnosis.json> --out_dir <evolve_out>",
            "```",
        ]
    )
    return "\n".join(lines) + "\n"
