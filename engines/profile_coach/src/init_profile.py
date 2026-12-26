"""Initialize a new creator-dna/v1 profile from a community preset."""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from .transactions import directory_lock, publish_directory
from .validator import REPO_ROOT, validate_profile

COMMUNITY_DIR = REPO_ROOT / "community-profiles"
PRESETS_DIR = Path(__file__).resolve().parent.parent / "presets"
AVATAR_PRESETS_PATH = PRESETS_DIR / "avatar_presets.json"
PRIVATE_SUBDIRS = ("corpus", "voice", "avatar", "analytics")


def load_avatar_presets() -> Dict[str, Dict[str, Any]]:
    if AVATAR_PRESETS_PATH.is_file():
        return json.loads(AVATAR_PRESETS_PATH.read_text(encoding="utf-8"))
    return {
        "none": {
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
    }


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
    if not preset or Path(preset).name != preset or preset in {".", ".."}:
        raise ValueError("Invalid preset name")
    preset_public = COMMUNITY_DIR / preset / "public"
    if not preset_public.is_dir():
        available = sorted(p.name for p in COMMUNITY_DIR.iterdir() if p.is_dir()) if COMMUNITY_DIR.is_dir() else []
        raise ValueError(f"Unknown preset '{preset}'. Available: {available}")

    if target_dir.is_symlink():
        raise ValueError("Symlink profile directory forbidden")
    target_dir = target_dir.resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    target_public = target_dir / "public"
    with directory_lock(target_dir), tempfile.TemporaryDirectory(dir=target_dir) as tmp:
        if target_public.is_symlink() or (target_public.exists() and any(target_public.iterdir())):
            raise ValueError("Profile is already initialized. Use import-pack to switch presets.")
        public_dir = Path(tmp) / "public"
        public_dir.mkdir()
        prof = _populate(public_dir, preset_public, preset, profile_id or target_dir.name,
                         display_name, niche, tagline, language, avatar_mode, bg_color, accent_color)
        validation = validate_profile(public_dir)
        validation["public_dir"] = str(target_public)
        if validation["ok"]:
            ensure_private_skeleton(target_dir)
            publish_directory(public_dir, target_public)
    return {
        "ok": validation["ok"], "target_dir": str(target_dir), "preset": preset,
        "profile_id": prof["profile_id"], "validation": validation,
    }


def _populate(public_dir, preset_public, preset, profile_id, display_name, niche, tagline,
              language, avatar_mode, bg_color, accent_color):
    for src in sorted(preset_public.glob("*.json")):
        if src.is_symlink():
            raise ValueError("Symlink members forbidden in preset")
        shutil.copy2(src, public_dir / src.name)

    today = dt.date.today().isoformat()

    # Customize profile.json
    prof_path = public_dir / "profile.json"
    prof = json.loads(prof_path.read_text(encoding="utf-8"))
    prof["profile_id"] = _slugify_id(profile_id)
    if display_name:
        prof["display_name"] = display_name[:64]
    if niche:
        prof["niche"] = niche[:80]
    if tagline:
        prof["tagline"] = tagline[:160]
    if language and str(language).strip():
        prof["language"] = str(language).strip()
    prof["version"] = "1.0.0"
    prof["updated_at"] = today
    prof["notes"] = f"Initialized from community preset '{preset}'."
    prof_path.write_text(json.dumps(prof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Customize avatar mode if requested (loaded from presets/avatar_presets.json)
    if avatar_mode:
        avatar_presets = load_avatar_presets()
        if avatar_mode not in avatar_presets:
            raise ValueError(
                f"Unsupported avatar_mode: {avatar_mode}. Available: {sorted(avatar_presets.keys())}"
            )
        eg_path = public_dir / "edit_grammar.json"
        eg = json.loads(eg_path.read_text(encoding="utf-8"))
        eg["avatar_policy"] = dict(avatar_presets[avatar_mode])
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

    return prof
