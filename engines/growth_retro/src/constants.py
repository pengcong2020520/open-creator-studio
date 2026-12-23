"""Shared constants, enums, thresholds, and safety whitelists."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIR = PROJECT_ROOT / "schemas"
TEMPLATES_DIR = PROJECT_ROOT / "templates"

PLATFORMS: tuple[str, ...] = (
    "bilibili",
    "douyin",
    "xiaohongshu",
    "wechat_channels",
    "youtube",
)

PLATFORM_LABELS: dict[str, str] = {
    "bilibili": "B站",
    "douyin": "抖音",
    "xiaohongshu": "小红书",
    "wechat_channels": "视频号",
    "youtube": "YouTube",
}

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
    "cold_start_min_views": 300.0,
    "cold_start_min_impressions": 500.0,
    "cover_ctr_min_pct": 4.0,
    "cover_ctr_relative_drop_ratio": 0.30,
    "cover_ctr_min_impressions": 100.0,
    "bounce_2s_high_pct": 50.0,
    "bounce_3s_high_pct": 55.0,
    "completion_short_min_pct": 15.0,
    "completion_mid_min_pct": 8.0,
    "completion_long_min_pct": 1.5,
    "avg_watch_pct_long_min": 22.0,
    "short_max_sec": 75.0,
    "mid_min_sec": 75.0,
    "mid_max_sec": 240.0,
    "engagement_weighted_min_pct": 2.5,
    "winning_favorite_rate_pct": 3.5,
    "winning_min_views": 50.0,
    "winning_ctr_pct": 8.0,
    "winning_ctr_min_impressions": 500.0,
    "winning_bounce_2s_max_pct": 30.0,
    "winning_bounce_3s_max_pct": 25.0,
}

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

WEAK_COVER_MARKERS: tuple[str, ...] = (
    "纯文字",
    "白底文字",
    "淡白",
    "低反差",
    "ppt",
    "text_only",
    "plain_white",
    "low_contrast",
)

SLOW_HOOK_MARKERS: tuple[str, ...] = (
    "回顾",
    "上期",
    "之前我",
    "片名卡",
    "慢热",
    "recap",
    "previous",
    "intro_card",
    "title_card",
)
