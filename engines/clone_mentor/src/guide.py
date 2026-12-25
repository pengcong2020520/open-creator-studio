"""Preflight recording & shooting checklist generator (L0 / L1 / L2 tiers) loaded from templates/."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def _load_guide_template(language: Optional[str] = None) -> Dict[str, Any]:
    lang = (language or "zh-CN").strip()
    candidates = [TEMPLATES_DIR / f"guide_{lang}.json"]
    if "-" in lang:
        base = lang.split("-", 1)[0].lower()
        for fp in sorted(TEMPLATES_DIR.glob(f"guide_{base}-*.json")):
            candidates.append(fp)
    elif lang.lower().startswith("en"):
        candidates.append(TEMPLATES_DIR / "guide_en-US.json")
    candidates.append(TEMPLATES_DIR / "guide_zh-CN.json")
    for fp in candidates:
        if fp.is_file():
            return json.loads(fp.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"No guide template found under {TEMPLATES_DIR}")


_DEFAULT_GUIDE = _load_guide_template("zh-CN")
TIERS: Dict[str, Dict[str, Any]] = dict(_DEFAULT_GUIDE.get("tiers") or {})
EXISTING_VIDEO_REUSE_GUIDE: List[str] = list(_DEFAULT_GUIDE.get("existing_video_reuse_guide") or [])


def build_guide(
    tier: str = "L1",
    include_reuse_guide: bool = True,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    tpl = _load_guide_template(language)
    tiers = tpl.get("tiers") or {}
    key = tier.upper()
    if key not in tiers:
        raise ValueError(f"Unsupported tier '{tier}'. Choose from: {sorted(tiers.keys())}")
    info = tiers[key]
    return {
        "ok": True,
        "language": tpl.get("language", language or "zh-CN"),
        "note": tpl.get("note", ""),
        "tier": key,
        "name": info["name"],
        "gpu_required": info["gpu_required"],
        "estimated_time": info["estimated_time"],
        "best_for": info["best_for"],
        "pipeline": info["pipeline"],
        "checklist": info["checklist"],
        "existing_video_reuse_guide": list(tpl.get("existing_video_reuse_guide") or []) if include_reuse_guide else [],
        "core_rules": list(tpl.get("core_rules") or []),
    }


def render_guide_markdown(guide: Dict[str, Any]) -> str:
    is_en = str(guide.get("language") or "").lower().startswith("en")
    lines = [
        (f"# Recording & Cloning Preflight Checklist · {guide['name']}" if is_en else f"# 录制与克隆准备检查单 · {guide['name']}"),
        "",
    ]
    if guide.get("note"):
        lines.extend([f"> {guide['note']}", ""])
    lines.extend([
        f"- **{'Recommended Compute' if is_en else '推荐算力'}**：{guide['gpu_required']}",
        f"- **{'Estimated Time' if is_en else '预计耗时'}**：{guide['estimated_time']}",
        f"- **{'Best For' if is_en else '适用场景'}**：{guide['best_for']}",
        f"- **{'Reference Pipeline' if is_en else '推荐管线'}**：{guide['pipeline']}",
        "",
        "## Preflight Checklist" if is_en else "## 开拍前硬检查项",
        "",
    ])
    for item in guide["checklist"]:
        lines.append(f"- [ ] **[{item['category']}]** {item['item']}")
    lines.extend(["", "## Core Engineering Rules" if is_en else "## 核心工程准则", ""])
    for rule in guide["core_rules"]:
        lines.append(f"- {rule}")
    if guide.get("existing_video_reuse_guide"):
        lines.extend(["", "## Reusing Existing Footage" if is_en else "## 存量视频免重录筛选指南", ""])
        for tip in guide["existing_video_reuse_guide"]:
            lines.append(f"- {tip}")
    return "\n".join(lines) + "\n"
