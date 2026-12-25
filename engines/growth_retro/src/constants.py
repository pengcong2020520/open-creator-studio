"""Shared constants, dynamic loaders from templates/, and safety whitelists."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIR = PROJECT_ROOT / "schemas"
TEMPLATES_DIR = PROJECT_ROOT / "templates"

PLATFORM_SLUG_RE = re.compile(r"^[a-z0-9_-]{2,32}$")


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _load_guide_platforms() -> tuple[tuple[str, ...], dict[str, str]]:
    catalog = _load_json(TEMPLATES_DIR / "capture_guide_by_platform.json")
    raw_plats = catalog.get("platforms") if isinstance(catalog.get("platforms"), dict) else {}
    keys = tuple(str(k).strip().lower() for k in raw_plats.keys() if str(k).strip())
    labels: dict[str, str] = {}
    for k, info in raw_plats.items():
        slug = str(k).strip().lower()
        disp = str((info or {}).get("display_name") or slug).strip()
        short = disp.split("（", 1)[0].split("(", 1)[0].strip()
        labels[slug] = short or disp
    return keys, labels


PLATFORMS, PLATFORM_LABELS = _load_guide_platforms()


def is_valid_platform(slug: str) -> bool:
    """Allow any lowercase platform slug matching creator-dna/v1 channel_dna pattern."""
    return bool(PLATFORM_SLUG_RE.fullmatch(slug.strip().lower()))


METRIC_KEYS: tuple[str, ...] = (
    "impressions",
    "views",
    "cover_ctr_pct",
    "avg_watch_sec",
    "avg_watch_pct",
    "completion_rate_pct",
    "bounce_2s_pct",
    "bounce_3s_pct",
    "retention_5s_pct",
    "retention_30s_pct",
    "guest_traffic_pct",
    "likes",
    "coins",
    "favorites",
    "comments",
    "shares",
    "danmaku",
    "new_followers",
)

PCT_METRIC_KEYS: frozenset[str] = frozenset(
    {
        "cover_ctr_pct",
        "avg_watch_pct",
        "completion_rate_pct",
        "bounce_2s_pct",
        "bounce_3s_pct",
        "retention_5s_pct",
        "retention_30s_pct",
        "guest_traffic_pct",
    }
)

DELTA_KEYS: tuple[str, ...] = (
    "views",
    "likes",
    "favorites",
    "comments",
    "new_followers",
)

DEFAULT_THRESHOLDS: dict[str, float] = {
    str(k): float(v)
    for k, v in _load_json(TEMPLATES_DIR / "default_thresholds.json").items()
    if isinstance(v, (int, float))
}

_MARKERS_CFG = _load_json(TEMPLATES_DIR / "markers.json")
WEAK_COVER_MARKERS: tuple[str, ...] = tuple(str(x) for x in (_MARKERS_CFG.get("weak_cover_markers") or ()))
SLOW_HOOK_MARKERS: tuple[str, ...] = tuple(str(x) for x in (_MARKERS_CFG.get("slow_hook_markers") or ()))
DEFAULT_VERTICAL_PLATFORMS: frozenset[str] = frozenset(
    str(x).strip().lower() for x in (_MARKERS_CFG.get("default_vertical_preferred_platforms") or ())
)

EVOLVE_POLICY: dict[str, Any] = _load_json(TEMPLATES_DIR / "evolve_policy.json")

# Only these files inside creator-profile/public/ may be touched by apply-patch.
ALLOWED_PROFILE_FILES: frozenset[str] = frozenset(
    {
        "channel_dna.json",
        "brand_visual.json",
        "edit_grammar.json",
        "style_dna.json",
        "compliance_rules.json",
        "growth_roadmap.md",
    }
)

FORBIDDEN_PATCH_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".mp4",
        ".mov",
        ".mkv",
        ".avi",
        ".wav",
        ".mp3",
        ".m4a",
        ".flac",
        ".pth",
        ".pt",
        ".safetensors",
        ".ckpt",
        ".onnx",
        ".bin",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
    }
)

FORBIDDEN_PRIVACY_KEYS: frozenset[str] = frozenset(
    {
        "phone",
        "mobile",
        "email",
        "id_card",
        "passport",
        "cookie",
        "cookies",
        "token",
        "access_token",
        "refresh_token",
        "session_id",
        "password",
        "api_key",
        "secret",
        "home_address",
        "address",
        "local_archive_dir",
        "private_corpus",
        "face_embedding",
        "voice_embedding",
    }
)
