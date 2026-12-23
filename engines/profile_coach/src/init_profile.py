"""Initialize a new creator-dna/v1 profile from a community preset."""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Optional

from .validator import REPO_ROOT, validate_profile

COMMUNITY_DIR = REPO_ROOT / "community-profiles"
PRIVATE_SUBDIRS = ("corpus", "voice", "avatar", "analytics")


def ensure_private_skeleton(target_dir: Path) -> Path:
    private_dir = target_dir / "private"
    private_dir.mkdir(parents=True, exist_ok=True)
    for sub in PRIVATE_SUBDIRS:
        sd = private_dir / sub
        sd.mkdir(parents=True, exist_ok=True)
        gk = sd / ".gitkeep"
        if not gk.exists():
            gk.write_text("", encoding="utf-8")
    readme = private_dir / "README.md"
    if not readme.exists():
        readme.write_text(
            "# Local Private Layer\n\n"
            "This directory stores local-only assets (raw corpus, reference media, model weight pointers, "
            "and creator-supplied analytics exports).\n"
            "It is never included when exporting or sharing a `public/` style pack.\n",
            encoding="utf-8",
        )
    return private_dir


def _slugify_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9-]+", "-", raw.strip().lower()).strip("-")
    if len(cleaned) < 2:
        return "my-creator-profile"
    return cleaned[:48].rstrip("-")


def init_profile(
    target_dir: Path,
    preset: str = "tech-warm-paper",
    profile_id: Optional[str] = None,
    display_name: Optional[str] = None,
    niche: Optional[str] = None,
    tagline: Optional[str] = None,
    language: Optional[str] = None,
    avatar_mode: Optional[str] = None,
    bg_color: Optional[str] = None,
    accent_color: Optional[str] = None,
) -> Dict[str, Any]:
    preset_public = COMMUNITY_DIR / preset / "public"
    if not preset_public.is_dir():
        available = sorted(p.name for p in COMMUNITY_DIR.iterdir() if p.is_dir()) if COMMUNITY_DIR.is_dir() else []
        raise ValueError(f"Unknown preset '{preset}'. Available: {available}")

    target_dir = target_dir.resolve()
    public_dir = target_dir / "public"
    public_dir.mkdir(parents=True, exist_ok=True)

    for src in sorted(preset_public.glob("*.json")):
        shutil.copy2(src, public_dir / src.name)

    today = dt.date.today().isoformat()

    # Customize profile.json
    prof_path = public_dir / "profile.json"
    prof = json.loads(prof_path.read_text(encoding="utf-8"))
    prof["profile_id"] = _slugify_id(profile_id or target_dir.name)
    if display_name:
        prof["display_name"] = display_name[:64]
    if niche:
        prof["niche"] = niche[:80]
    if tagline:
        prof["tagline"] = tagline[:160]
    if language in {"zh-CN", "en-US", "bilingual"}:
        prof["language"] = language
    prof["version"] = "1.0.0"
    prof["updated_at"] = today
    prof["notes"] = f"Initialized from community preset '{preset}'."
    prof_path.write_text(json.dumps(prof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Customize avatar mode if requested
    if avatar_mode:
        eg_path = public_dir / "edit_grammar.json"
        eg = json.loads(eg_path.read_text(encoding="utf-8"))
        if avatar_mode == "none":
            eg["avatar_policy"] = {
                "mode": "none",
                "target_ratio": 0.0,
                "max_ratio": 0.0,
                "fullscreen_open_sec": 0.0,
                "fullscreen_open_max_sec": 0.0,
                "circle_pip_enabled": False,
                "circle_diameter_px": 0,
                "circle_cooldown_sec": 0.0,
                "silent_listen_enabled": False,
            }
        elif avatar_mode == "circle_only":
            eg["avatar_policy"] = {
                "mode": "circle_only",
                "target_ratio": 0.08,
                "max_ratio": 0.15,
                "fullscreen_open_sec": 0.0,
                "fullscreen_open_max_sec": 0.0,
                "circle_pip_enabled": True,
                "circle_diameter_px": 252,
                "circle_cooldown_sec": 18.0,
                "silent_listen_enabled": False,
            }
        elif avatar_mode == "hybrid_restrained":
            eg["avatar_policy"] = {
                "mode": "hybrid_restrained",
                "target_ratio": 0.10,
                "max_ratio": 0.15,
                "fullscreen_open_sec": 2.5,
                "fullscreen_open_max_sec": 3.5,
                "circle_pip_enabled": True,
                "circle_diameter_px": 252,
                "circle_cooldown_sec": 18.0,
                "silent_listen_enabled": False,
            }
        else:
            raise ValueError(f"Unsupported avatar_mode: {avatar_mode}")
        eg_path.write_text(json.dumps(eg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Customize brand palette colors if requested
    if bg_color or accent_color:
        bv_path = public_dir / "brand_visual.json"
        bv = json.loads(bv_path.read_text(encoding="utf-8"))
        if bg_color:
            bv["palette"]["bg"] = bg_color
        if accent_color:
            bv["palette"]["accent"] = accent_color
        bv_path.write_text(json.dumps(bv, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    ensure_private_skeleton(target_dir)
    validation = validate_profile(target_dir)
    return {
        "ok": validation["ok"],
        "target_dir": str(target_dir),
        "preset": preset,
        "profile_id": prof["profile_id"],
        "validation": validation,
    }
