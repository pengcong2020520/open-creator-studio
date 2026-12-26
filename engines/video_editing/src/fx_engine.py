"""DNA-driven FX tagging, native transparent RGBA generation, Shotcraft adapter & ffmpeg timeline insertion."""
from __future__ import annotations

import hashlib
import json
import math
import re
import struct
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ENGINE_ROOT = Path(__file__).resolve().parents[1]
RECIPES_CATALOG_PATH = ENGINE_ROOT / "recipes" / "catalog.json"

MAX_CANVAS_W = 4096
MAX_CANVAS_H = 4096
MAX_CANVAS_PIXELS = 4096 * 2160
MAX_FPS = 60
MAX_CLIP_DURATION_SEC = 60.0
MIN_CLIP_DURATION_SEC = 0.05
MAX_CLIP_FRAMES = 1800
MAX_TOTAL_PIXEL_FRAMES = 4096 * 2160 * 300
TRANSPARENT_PIX_FMTS = {"argb", "rgba", "bgra", "yuva420p", "gbrap", "yuva444p", "yuva422p"}


def _load_recipe_config(catalog_path: Path = RECIPES_CATALOG_PATH) -> Dict[str, Any]:
    return json.loads(catalog_path.read_text(encoding="utf-8"))


_CATALOG_CFG = _load_recipe_config()
LOCAL_RECIPE_CATALOG: List[Dict[str, Any]] = list(_CATALOG_CFG.get("recipes") or [])
RECIPE_BY_ID: Dict[str, Dict[str, Any]] = {c["recipe_card_id"]: c for c in LOCAL_RECIPE_CATALOG}
SFX_CUE_TO_FILE: Dict[str, str] = dict(_CATALOG_CFG.get("sfx_cue_to_file") or {})
_DEFAULTS = dict(_CATALOG_CFG.get("defaults") or {})
DEFAULT_SUBTITLE_SAFE_Y_RATIO = float(_DEFAULTS.get("subtitle_safe_y_ratio", 0.85185185))
DEFAULT_SFX_PEAK = float(_DEFAULTS.get("sfx_peak_amplitude", 0.18))
DEFAULT_SFX_MIX_VOLUME = float(_DEFAULTS.get("sfx_mix_volume", 0.22))


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def validate_canvas_spec(
    width: Any,
    height: Any,
    fps: Any = None,
    duration_sec: Any = None,
) -> Tuple[int, int]:
    """Validate canvas dimensions, optional FPS & duration against hard OOM/DoS bounds."""
    if not _is_strict_int(width) or not _is_strict_int(height):
        raise ValueError(f"Canvas width/height must be integers, got ({width!r}, {height!r})")
    if width < 64 or width > MAX_CANVAS_W or height < 64 or height > MAX_CANVAS_H:
        raise ValueError(f"Canvas dimensions ({width}x{height}) out of allowed bounds [64..{MAX_CANVAS_W}]x[64..{MAX_CANVAS_H}]")
    if width * height > MAX_CANVAS_PIXELS:
        raise ValueError(f"Canvas pixel count {width*height} exceeds max {MAX_CANVAS_PIXELS} (4096x2160)")
    if fps is not None:
        if not _is_strict_int(fps) or fps < 1 or fps > MAX_FPS:
            raise ValueError(f"FPS must be an integer in [1, {MAX_FPS}], got {fps!r}")
    if duration_sec is not None:
        if not _is_finite_number(duration_sec):
            raise ValueError(f"Duration must be a finite number, got {duration_sec!r}")
        dur = float(duration_sec)
        if dur < MIN_CLIP_DURATION_SEC or dur > MAX_CLIP_DURATION_SEC:
            raise ValueError(f"Clip duration {dur}s out of bounds [{MIN_CLIP_DURATION_SEC}, {MAX_CLIP_DURATION_SEC}]")
        if fps is not None:
            frames = _frame_count(dur, fps)
            if frames > MAX_CLIP_FRAMES:
                raise ValueError(f"Clip frame count {frames} exceeds max {MAX_CLIP_FRAMES}")
    return width, height


def _safe_resolve_under(root: Path, rel_path: str) -> Optional[Path]:
    """Return resolved path strictly inside root, rejecting absolute paths, '..' and symlink escapes."""
    raw = str(rel_path or "").strip()
    if not raw:
        return None
    p = Path(raw)
    if p.is_absolute() or ".." in p.parts:
        return None
    root_res = root.resolve()
    try:
        candidate = (root_res / p).resolve()
    except OSError:
        return None
    if not candidate.is_relative_to(root_res):
        return None
    return candidate


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_hex_rgb(color: str, default: Tuple[int, int, int] = (128, 128, 128)) -> Tuple[int, int, int]:
    s = str(color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    return default


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def _resolve_public_dir(profile_dir: Path) -> Path:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p
    return p / "public"


def _load_profile_fx_context(profile_dir: Path) -> Dict[str, Any]:
    pub = _resolve_public_dir(profile_dir)
    bv = json.loads((pub / "brand_visual.json").read_text(encoding="utf-8"))
    eg = json.loads((pub / "edit_grammar.json").read_text(encoding="utf-8"))
    prof = json.loads((pub / "profile.json").read_text(encoding="utf-8"))
    mf = dict(eg.get("motion_fx_profile") or {})
    pal = dict(bv.get("palette") or {})
    card_style = dict(bv.get("card_surface_style") or {})
    avatar_policy = dict(eg.get("avatar_policy") or {})
    subtitle_style = dict(bv.get("subtitle_style") or {})

    accent_hex = str(pal.get("accent") or "")
    accent_soft_hex = str(pal.get("accent_soft") or accent_hex)
    highlight_hex = str(pal.get("highlight") or accent_soft_hex or accent_hex)
    focus_hex = str(pal.get("focus_ring") or pal.get("accent_bright") or accent_hex)
    accent_bright_hex = str(pal.get("accent_bright") or accent_hex)
    text_primary_hex = str(pal.get("text_primary") or accent_hex)

    return {
        "profile_id": str(prof.get("profile_id") or "default"),
        "polarity": str(bv.get("polarity") or "light"),
        "palette": pal,
        "accent_hex": accent_hex,
        "accent_soft_hex": accent_soft_hex,
        "highlight_hex": highlight_hex,
        "focus_hex": focus_hex,
        "accent_bright_hex": accent_bright_hex,
        "text_primary_hex": text_primary_hex,
        "forbid_left_accent_stripe": bool(card_style.get("forbid_left_accent_stripe", False)),
        "avatar_policy": avatar_policy,
        "subtitle_style": subtitle_style,
        "fx_family": str(mf.get("fx_family") or "neutral"),
        "highlight_style": str(mf.get("highlight_style") or ""),
        "transition_style": str(mf.get("transition_style") or "clean_cut"),
        "subtitle_motion": str(mf.get("subtitle_motion") or ""),
        "bgm_energy": str(mf.get("bgm_energy") or ""),
        "cue_tag_map": dict(mf.get("cue_tag_map") or {}),
    }


def _is_dark_family(fx_family: str, polarity: str) -> bool:
    fam = fx_family.lower()
    return polarity == "dark" or any(k in fam for k in ("cyber", "kinetic", "dark", "neon", "glitch"))


def select_local_recipe(
    fx_tag: str,
    fx_recipe_hint: str,
    fx_family: str,
    polarity: str = "light",
) -> Dict[str, Any]:
    hint = str(fx_recipe_hint or "").strip()
    if hint in RECIPE_BY_ID:
        return RECIPE_BY_ID[hint]
    dark = _is_dark_family(fx_family, polarity)
    want_style = "kinetic_cyber" if dark else "editorial_clean"

    candidates = [c for c in LOCAL_RECIPE_CATALOG if want_style in c["styles"]]
    tag_l = str(fx_tag or "").lower()
    for c in candidates:
        if c["fx_tag"] == tag_l:
            return c
    if any(k in hint.lower() for k in ("highlight", "marker", "yellow", "underline")):
        return RECIPE_BY_ID["kinetic_typography_pop" if dark else "yellow_highlighter"]
    if any(k in hint.lower() for k in ("glitch", "terminal", "code", "scan")):
        return RECIPE_BY_ID["terminal_glitch_accent" if dark else "editorial_callout"]
    if any(k in hint.lower() for k in ("focus", "zoom", "cursor", "redbox")):
        return RECIPE_BY_ID["pulse_border_focus" if dark else "cursor_focus_zoom"]
    if any(k in hint.lower() for k in ("digit", "metric", "stat", "number")):
        return RECIPE_BY_ID["metric_digit_roll"]
    if any(k in hint.lower() for k in ("split", "compare", "before")):
        return RECIPE_BY_ID["before_after_split"]
    if any(k in hint.lower() for k in ("wipe", "chapter", "title")):
        return RECIPE_BY_ID["chapter_wipe"]
    return candidates[0] if candidates else LOCAL_RECIPE_CATALOG[0]


def load_shotcraft_library(lib_path: Path) -> List[Dict[str, Any]]:
    fp = Path(lib_path).resolve()
    if not fp.is_file():
        raise FileNotFoundError(f"Shotcraft library JSON not found: {fp}")
    payload = json.loads(fp.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        raw_cards = payload
    elif isinstance(payload, dict) and isinstance(payload.get("cards"), list):
        raw_cards = payload["cards"]
    else:
        raise ValueError("Shotcraft library JSON must contain a 'cards' list.")

    cards: List[Dict[str, Any]] = []
    for c in raw_cards:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        styles = c.get("styles") if isinstance(c.get("styles"), list) else []
        tags = c.get("tags") if isinstance(c.get("tags"), list) else []
        cards.append({
            "name": str(c["name"]),
            "category": str(c.get("category") or ""),
            "summary": str(c.get("summary") or ""),
            "use": str(c.get("use") or ""),
            "tags": [str(t) for t in tags],
            "duration": str(c.get("duration") or ""),
            "energy": str(c.get("energy") or ""),
            "styles": [str(s.get("key") if isinstance(s, dict) else s) for s in styles],
            "source": str(c.get("source") or ""),
        })
    return cards


def match_shotcraft_card(
    cards: List[Dict[str, Any]],
    fx_tag: str,
    fx_recipe: str,
    fx_family: str,
    polarity: str = "light",
    used_names: Optional[set] = None,
) -> Optional[Dict[str, Any]]:
    if not cards:
        return None
    dark = _is_dark_family(fx_family, polarity)
    want_tokens = set(re.findall(r"[a-z0-9]+", f"{fx_tag} {fx_recipe} {fx_family}".lower()))
    kw_cfg = (_CATALOG_CFG.get("match_keywords") or {}).get("dark" if dark else "light") or {}
    want_tokens.update(str(t).lower() for t in (kw_cfg.get("en") or []))
    pos_cjk = tuple(str(t) for t in (kw_cfg.get("cjk") or []))

    used = used_names if used_names is not None else set()
    best_score = -10**9
    best_card: Optional[Dict[str, Any]] = None
    for c in cards:
        hay_en = f"{c['name']} {c['category']} {' '.join(c['styles'])} {' '.join(c.get('tags') or [])}".lower()
        hay_text = f"{c['summary']} {c.get('use') or ''} {c['energy']}"
        score = 0
        for tok in want_tokens:
            if len(tok) >= 3 and tok in hay_en:
                score += 4
        for kw in pos_cjk:
            if kw in hay_text:
                score += 1
        if c["name"] in used:
            score -= 6
        if score > best_score:
            best_score = score
            best_card = c
    if best_card is None:
        return None
    if used_names is not None:
        used_names.add(best_card["name"])
    return {
        "name": best_card["name"],
        "category": best_card["category"],
        "summary": best_card["summary"][:120],
        "duration": best_card["duration"],
        "energy": best_card["energy"][:60],
        "source": best_card["source"],
        "match_score": best_score,
    }


def _resolve_safe_bounds(
    width: int,
    height: int,
    avatar_policy: Optional[Dict[str, Any]] = None,
    subtitle_style: Optional[Dict[str, Any]] = None,
) -> Tuple[int, int, int]:
    """Compute bottom caption limit and avatar exclusion corner dynamically from DNA."""
    sub_ratio = DEFAULT_SUBTITLE_SAFE_Y_RATIO
    if isinstance(subtitle_style, dict):
        pos = str(subtitle_style.get("position") or "")
        if pos == "lower_third":
            sub_ratio = 0.80
        elif pos == "top_safe":
            sub_ratio = 0.96
    bottom_limit = int(math.floor(height * sub_ratio))

    # Avatar PiP exclusion rectangle derived from circle_diameter_px & circle_position_norm
    ap = avatar_policy if isinstance(avatar_policy, dict) else {}
    diam = int(ap.get("circle_diameter_px") or 0)
    margin = int(_DEFAULTS.get("avatar_safe_margin_px", 24))
    pos_norm = ap.get("circle_position_norm")
    if diam > 0 and isinstance(pos_norm, list) and len(pos_norm) == 2:
        cx = float(pos_norm[0]) * width
        cy = float(pos_norm[1]) * height
        rad = (diam * (height / 1080.0)) / 2.0
        avatar_x_limit = int(math.ceil(cx + rad + margin))
        avatar_y_limit = int(math.floor(cy - rad - margin))
    elif diam > 0:
        rad_w = (diam * (height / 1080.0))
        avatar_x_limit = int(math.ceil(rad_w + margin * 2.5))
        avatar_y_limit = int(math.floor(height - rad_w - margin * 3.0))
    else:
        avatar_x_limit = int(math.ceil(width * 0.1615))
        avatar_y_limit = int(math.floor(height * 0.7037))
    return bottom_limit, avatar_x_limit, avatar_y_limit


def compute_safe_zone(
    box_norm: List[float],
    width: int = 1920,
    height: int = 1080,
    has_avatar_circle: bool = False,
    avatar_policy: Optional[Dict[str, Any]] = None,
    subtitle_style: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    width, height = validate_canvas_spec(width, height)
    nx, ny, nw, nh = (list(box_norm) + [0.2, 0.3, 0.5, 0.12])[:4]
    x = max(24, int(round(nx * width)))
    y = max(24, int(round(ny * height)))
    w = max(80, min(width - x - 24, int(round(nw * width))))
    h = max(24, min(height - y - 24, int(round(nh * height))))

    bottom_limit, avatar_x_limit, avatar_y_limit = _resolve_safe_bounds(
        width, height, avatar_policy=avatar_policy, subtitle_style=subtitle_style
    )

    if y + h > bottom_limit:
        if h < bottom_limit - 24:
            y = max(24, bottom_limit - h - 8)
        else:
            h = max(24, bottom_limit - y - 8)

    if has_avatar_circle and x < avatar_x_limit and (y + h) > avatar_y_limit:
        shift_x = avatar_x_limit + 12
        if shift_x + 80 < width - 24:
            w = min(w, width - shift_x - 24)
            x = shift_x

    return {
        "x": x,
        "y": y,
        "w": w,
        "h": h,
        "canvas_width": width,
        "canvas_height": height,
        "avoids_bottom_caption": (y + h) <= bottom_limit,
        "avoids_avatar_circle": (not has_avatar_circle) or not (x < avatar_x_limit and (y + h) > avatar_y_limit),
    }


def check_safe_zone_box(
    box: Any,
    width: int = 1920,
    height: int = 1080,
    has_avatar_circle: bool = False,
    avatar_policy: Optional[Dict[str, Any]] = None,
    subtitle_style: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, List[str]]:
    width, height = validate_canvas_spec(width, height)
    if not isinstance(box, dict):
        return (False, ["safe_zone_not_dict"])
    for key in ("x", "y", "w", "h"):
        if key not in box or not _is_finite_number(box[key]):
            return (False, [f"safe_zone_missing_or_invalid:{key}"])
    x = float(box["x"])
    y = float(box["y"])
    w = float(box["w"])
    h = float(box["h"])
    violations: List[str] = []
    if w <= 0 or h <= 0:
        violations.append(f"non_positive_box_size:w={w},h={h}")
    if x < 0 or y < 0:
        violations.append(f"negative_box_origin:x={x},y={y}")
    if x + w > width or y + h > height:
        violations.append(f"box_outside_canvas:x2={x+w},y2={y+h},canvas={width}x{height}")

    bottom_limit, avatar_x_limit, avatar_y_limit = _resolve_safe_bounds(
        width, height, avatar_policy=avatar_policy, subtitle_style=subtitle_style
    )

    if y + h > bottom_limit:
        violations.append(f"bottom_caption_overlap:y2={int(y+h)}>{bottom_limit}")
    if has_avatar_circle and x < avatar_x_limit and (y + h) > avatar_y_limit:
        violations.append(f"avatar_circle_overlap:x={int(x)}<{avatar_x_limit},y2={int(y+h)}>{avatar_y_limit}")
    return (len(violations) == 0, violations)


def _probe_media(path: Path, *, count_frames: bool = False) -> Dict[str, Any]:
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        *(["-count_frames"] if count_frames else []), "-show_format", "-show_streams", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path}: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    streams = list(data.get("streams") or [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format") or {}
    return {
        "duration": float((v_stream or {}).get("duration") or fmt.get("duration") or 0.0),
        "frame_count": int((v_stream or {}).get("nb_read_frames") or 0),
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
        "width": int((v_stream or {}).get("width") or 0),
        "height": int((v_stream or {}).get("height") or 0),
        "pix_fmt": str((v_stream or {}).get("pix_fmt") or ""),
        "codec_name": str((v_stream or {}).get("codec_name") or ""),
    }


def _fill_rect_rgba(
    buf: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    rgba: Tuple[int, int, int, int],
) -> None:
    x0 = max(0, min(width, x0))
    x1 = max(0, min(width, x1))
    y0 = max(0, min(height, y0))
    y1 = max(0, min(height, y1))
    if x1 <= x0 or y1 <= y0:
        return
    span = bytes(rgba) * (x1 - x0)
    stride = width * 4
    off0 = x0 * 4
    off1 = x1 * 4
    for y in range(y0, y1):
        base = y * stride
        buf[base + off0 : base + off1] = span


def _stroke_rect_rgba(
    buf: bytearray,
    width: int,
    height: int,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    thickness: int,
    rgba: Tuple[int, int, int, int],
) -> None:
    t = max(1, thickness)
    _fill_rect_rgba(buf, width, height, x0, y0, x1, y0 + t, rgba)
    _fill_rect_rgba(buf, width, height, x0, y1 - t, x1, y1, rgba)
    _fill_rect_rgba(buf, width, height, x0, y0, x0 + t, y1, rgba)
    _fill_rect_rgba(buf, width, height, x1 - t, y0, x1, y1, rgba)


def _render_fx_frame(
    recipe_id: str,
    width: int,
    height: int,
    box: Dict[str, Any],
    progress: float,
    accent_rgb: Tuple[int, int, int],
    *,
    highlight_rgb: Optional[Tuple[int, int, int]] = None,
    focus_rgb: Optional[Tuple[int, int, int]] = None,
    bright_rgb: Optional[Tuple[int, int, int]] = None,
    forbid_left_accent_stripe: bool = False,
) -> bytearray:
    buf = bytearray(width * height * 4)
    x = int(box["x"])
    y = int(box["y"])
    w = int(box["w"])
    h = int(box["h"])
    e = _ease_out_cubic(min(1.0, progress / 0.55))
    fade_out = 1.0 if progress < 0.85 else max(0.0, (1.0 - progress) / 0.15)
    alpha_scale = max(0.0, min(1.0, fade_out))

    hl_r, hl_g, hl_b = highlight_rgb or accent_rgb
    fc_r, fc_g, fc_b = focus_rgb or accent_rgb
    br_r, br_g, br_b = bright_rgb or accent_rgb
    ar, ag, ab = accent_rgb

    rid = str(recipe_id or "yellow_highlighter")
    if rid == "yellow_highlighter":
        cur_w = int(round(w * e))
        a_main = int(round(225 * alpha_scale))
        a_edge = int(round(135 * alpha_scale))
        stroke_h = min(h, max(10, min(14, int(round(h * 0.42)))))
        uy = y + h - stroke_h
        strips = 4
        sh = max(2, stroke_h // strips)
        for s_idx in range(strips):
            sy = uy + s_idx * sh
            sy_end = min(y + h, sy + sh) if s_idx < strips - 1 else (y + h)
            wave_off = int(round(math.sin((progress * 5.0) + s_idx * 0.8) * max(1, min(3, stroke_h // 6))))
            col = (hl_r, hl_g, hl_b, a_main if 0 < s_idx < strips - 1 else a_edge)
            _fill_rect_rgba(buf, width, height, x, sy + wave_off, x + cur_w, sy_end + wave_off, col)
        if 0.05 < e < 0.99:
            nib_w = max(3, min(6, width // 260))
            _fill_rect_rgba(buf, width, height, x + cur_w - nib_w, uy - 2, x + cur_w + nib_w, y + h + 2, (br_r, br_g, br_b, int(round(235 * alpha_scale))))
    elif rid in ("kinetic_typography_pop", "terminal_glitch_accent", "neon_progress_bar", "pulse_border_focus"):
        pulse = 0.82 + 0.18 * math.sin(progress * math.pi * 6.0)
        t = max(3, min(6, int(round(min(width, height) * 0.0045))))
        border_a = int(round(240 * alpha_scale * pulse))
        arm_x = max(18, min(w // 3, int(round(w * 0.14 * (0.4 + 0.6 * e)))))
        arm_y = max(18, min(h // 3, int(round(h * 0.24 * (0.4 + 0.6 * e)))))
        _fill_rect_rgba(buf, width, height, x, y, x + arm_x, y + t, (ar, ag, ab, border_a))
        _fill_rect_rgba(buf, width, height, x, y, x + t, y + arm_y, (ar, ag, ab, border_a))
        _fill_rect_rgba(buf, width, height, x + w - arm_x, y, x + w, y + t, (ar, ag, ab, border_a))
        _fill_rect_rgba(buf, width, height, x + w - t, y, x + w, y + arm_y, (ar, ag, ab, border_a))
        _fill_rect_rgba(buf, width, height, x, y + h - t, x + arm_x, y + h, (ar, ag, ab, border_a))
        _fill_rect_rgba(buf, width, height, x, y + h - arm_y, x + t, y + h, (ar, ag, ab, border_a))
        _fill_rect_rgba(buf, width, height, x + w - arm_x, y + h - t, x + w, y + h, (ar, ag, ab, border_a))
        _fill_rect_rgba(buf, width, height, x + w - t, y + h - arm_y, x + w, y + h, (ar, ag, ab, border_a))
        bar_h = max(3, t)
        cur_w = max(12, int(round(w * e)))
        _fill_rect_rgba(buf, width, height, x, y + h - bar_h, x + cur_w, y + h, (hl_r, hl_g, hl_b, int(round(205 * alpha_scale))))
        if rid == "terminal_glitch_accent":
            shift = int(round(math.sin(progress * 26.0) * max(3, width * 0.004)))
            g_w = max(24, int(round(w * 0.24)))
            _fill_rect_rgba(buf, width, height, x + shift, y, x + shift + g_w, y + bar_h, (br_r, br_g, br_b, int(round(220 * alpha_scale))))
    elif rid in ("cursor_focus_zoom", "chapter_wipe"):
        pad = int(round((1.0 - e) * max(8, width * 0.012)))
        t = max(3, min(5, min(width, height) // 200))
        if rid == "chapter_wipe":
            cur_w = int(round(w * e))
            bar_h = max(5, min(10, h // 8))
            _fill_rect_rgba(buf, width, height, x, y, x + cur_w, y + bar_h, (ar, ag, ab, int(round(235 * alpha_scale))))
            _fill_rect_rgba(buf, width, height, x, y + h - bar_h, x + cur_w, y + h, (ar, ag, ab, int(round(215 * alpha_scale))))
        else:
            fx0, fy0, fx1, fy1 = max(0, x - pad), max(0, y - pad), min(width, x + w + pad), min(height, y + h + pad)
            _stroke_rect_rgba(buf, width, height, fx0, fy0, fx1, fy1, t, (fc_r, fc_g, fc_b, int(round(235 * alpha_scale))))
            corner = max(14, min(w, h) // 5)
            _fill_rect_rgba(buf, width, height, fx0, fy0, fx0 + corner, fy0 + t * 2, (ar, ag, ab, int(round(245 * alpha_scale))))
            _fill_rect_rgba(buf, width, height, fx1 - corner, fy1 - t * 2, fx1, fy1, (ar, ag, ab, int(round(245 * alpha_scale))))
    else:
        # editorial_callout / metric_digit_roll / before_after_split: ZERO interior washout!
        # Respect card_surface_style.forbid_left_accent_stripe from DNA.
        cur_w = max(16, int(round(w * e)))
        t = max(3, min(6, width // 320))
        if not forbid_left_accent_stripe:
            _fill_rect_rgba(buf, width, height, x, y, x + t * 2, y + h, (ar, ag, ab, int(round(240 * alpha_scale))))
        _fill_rect_rgba(buf, width, height, x, y + h - t, x + cur_w, y + h, (ar, ag, ab, int(round(225 * alpha_scale))))
        _fill_rect_rgba(buf, width, height, x, y, x + cur_w, y + t, (ar, ag, ab, int(round(125 * alpha_scale))))
        if rid == "before_after_split" and cur_w > w // 2:
            mid = x + w // 2
            _fill_rect_rgba(buf, width, height, mid - 2, y, mid + 2, y + min(14, h), (ar, ag, ab, int(round(235 * alpha_scale))))
            _fill_rect_rgba(buf, width, height, mid - 2, max(y, y + h - 14), mid + 2, y + h, (ar, ag, ab, int(round(235 * alpha_scale))))

    return buf


def _render_native_mov(
    recipe_id: str,
    out_mov: Path,
    width: int,
    height: int,
    fps: int,
    duration_sec: float,
    box: Dict[str, Any],
    accent_rgb: Tuple[int, int, int],
    *,
    highlight_rgb: Optional[Tuple[int, int, int]] = None,
    focus_rgb: Optional[Tuple[int, int, int]] = None,
    bright_rgb: Optional[Tuple[int, int, int]] = None,
    forbid_left_accent_stripe: bool = False,
) -> Dict[str, Any]:
    total_frames = _frame_count(duration_sec, fps)
    out_mov.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgba",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-c:v", "qtrle", "-pix_fmt", "argb", "-an",
        str(out_mov),
    ]
    with tempfile.TemporaryFile() as errors, subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errors) as proc:
        assert proc.stdin is not None
        try:
            for f_idx in range(total_frames):
                prog = f_idx / max(1, total_frames - 1)
                frame = _render_fx_frame(
                    recipe_id, width, height, box, prog, accent_rgb,
                    highlight_rgb=highlight_rgb,
                    focus_rgb=focus_rgb,
                    bright_rgb=bright_rgb,
                    forbid_left_accent_stripe=forbid_left_accent_stripe,
                )
                proc.stdin.write(frame)
            proc.stdin.close()
        except BrokenPipeError:
            pass
        rc = proc.wait()
        errors.seek(0)
        stderr_bytes = errors.read()
    if rc != 0:
        raise RuntimeError(f"ffmpeg native FX render failed ({recipe_id}): {stderr_bytes.decode('utf-8', 'replace')}")

    info = _probe_media(out_mov)
    if not info["has_video"] or info["pix_fmt"] not in TRANSPARENT_PIX_FMTS:
        raise RuntimeError(f"Rendered FX clip lacks valid alpha video stream: {info}")
    return {
        "frame_count": total_frames,
        "pix_fmt": info["pix_fmt"],
        "codec_name": info["codec_name"],
        "duration_sec": round(info["duration"], 3),
        "bytes": out_mov.stat().st_size,
        "sha256": _sha256_file(out_mov),
    }


def _synthesize_sfx_wavs(
    sfx_dir: Path,
    sample_rate: int = 44100,
    peak: float = DEFAULT_SFX_PEAK,
) -> Dict[str, str]:
    """Synthesize gentle, click-free SFX WAVs using pure stdlib."""
    sfx_dir.mkdir(parents=True, exist_ok=True)

    def write_wav(name: str, samples: List[float]) -> str:
        fp = sfx_dir / name
        with wave.open(str(fp), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            frames = bytearray()
            for v in samples:
                clamped = max(-0.98, min(0.98, v))
                frames.extend(struct.pack("<h", int(round(clamped * 32767.0))))
            wf.writeframes(bytes(frames))
        return str(fp)

    out: Dict[str, str] = {}
    n = int(sample_rate * 0.09)
    out["clean_click"] = write_wav(
        "soft_click.wav",
        [peak * math.exp(-i / (sample_rate * 0.012)) * math.sin(2 * math.pi * 1180 * i / sample_rate) * min(1.0, i / 40.0) for i in range(n)],
    )
    n = int(sample_rate * 0.28)
    out["soft_highlighter"] = write_wav(
        "soft_highlighter.wav",
        [peak * 0.65 * math.sin(math.pi * i / n) * math.sin(2 * math.pi * (380 + 260 * i / n) * i / sample_rate) for i in range(n)],
    )
    n = int(sample_rate * 0.30)
    out["kinetic_whoosh"] = write_wav(
        "gentle_whoosh.wav",
        [peak * 0.72 * (math.sin(math.pi * i / n) ** 1.4) * (0.6 * math.sin(2 * math.pi * (240 + 480 * i / n) * i / sample_rate) + 0.4 * math.sin(2 * math.pi * (120 + 240 * i / n) * i / sample_rate)) for i in range(n)],
    )
    n = int(sample_rate * 0.35)
    out["subtle_chime"] = write_wav(
        "warm_chime.wav",
        [peak * 0.7 * math.exp(-i / (sample_rate * 0.12)) * min(1.0, i / 120.0) * (0.7 * math.sin(2 * math.pi * 660 * i / sample_rate) + 0.3 * math.sin(2 * math.pi * 990 * i / sample_rate)) for i in range(n)],
    )
    return out


def _frame_count(duration: float, fps: int) -> int:
    return max(3, math.ceil(duration * fps - 1e-8))


def render_budget(shots: list[dict], width: int, height: int, fps: int) -> dict:
    """Compute exact native work and contiguous, independently resumable batches."""
    validate_canvas_spec(width, height, fps=fps)
    batches = []
    items = []
    seen = set()
    for shot in shots:
        if not shot.get("fx_enabled"):
            continue
        sid = str(shot.get("shot_id") or f"shot_{len(items)+1:02d}")
        if sid in seen:
            raise ValueError(f"Duplicate FX shot ID: {sid}")
        seen.add(sid)
        start, end = shot.get("t_start"), shot.get("t_end")
        if not _is_finite_number(start) or not _is_finite_number(end) or not 0 <= start < end:
            raise ValueError(f"Shot {sid} has invalid timestamp interval: [{start}, {end}]")
        duration = round(end - start, 3)
        validate_canvas_spec(width, height, fps=fps, duration_sec=duration)
        frames = _frame_count(duration, fps)
        cost = frames * width * height
        if cost > MAX_TOTAL_PIXEL_FRAMES:
            raise ValueError(f"Shot {sid} needs {cost} pixel-frames > {MAX_TOTAL_PIXEL_FRAMES}. "
                             "Split the shot or reduce resolution or fps before rendering.")
        if not batches or batches[-1]["pixel_frames"] + cost > MAX_TOTAL_PIXEL_FRAMES:
            batches.append({"batch_index": len(batches) + 1, "pixel_frames": 0, "shot_ids": []})
        batches[-1]["shot_ids"].append(sid)
        batches[-1]["pixel_frames"] += cost
        items.append({"shot_id": sid, "frame_count": frames, "batch_index": len(batches)})
    return {"width": width, "height": height, "fps": fps, "limit_per_batch": MAX_TOTAL_PIXEL_FRAMES,
            "total_frames": sum(r["frame_count"] for r in items),
            "total_pixel_frames": sum(b["pixel_frames"] for b in batches), "shots": items, "batches": batches}


def _save_progress(path: Path, manifest: dict) -> None:
    manifest["rendered_count"] = sum(c["status"] == "rendered" for c in manifest["clips"])
    manifest["complete"] = manifest["planned_count"] == manifest["rendered_count"]
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    Path(f.name).replace(path)


def generate_fx_assets(
    profile_dir: Path,
    fx_plan: Dict[str, Any],
    out_dir: Path,
    backend: str = "native",
    shotcraft_dir: Optional[Path] = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 25,
    render_sfx: bool = False,
    fallback_native: bool = False,
    sfx_peak: float = DEFAULT_SFX_PEAK,
    batch_index: Optional[int] = None,
    resume: bool = False,
) -> Dict[str, Any]:
    if backend not in ("native", "remotion-shotcraft"):
        raise ValueError(f"Unsupported FX backend: {backend}")
    width, height = validate_canvas_spec(width, height, fps=fps)

    out_dir = Path(out_dir).resolve()
    effective_backend = backend
    shotcraft_cards: List[Dict[str, Any]] = []
    sc_root: Optional[Path] = None
    has_node_modules = False
    if backend == "remotion-shotcraft":
        if shotcraft_dir is None:
            raise ValueError("--shotcraft-dir is required when --backend remotion-shotcraft.")
        sc_root = Path(shotcraft_dir).resolve()
        if out_dir == sc_root or out_dir.is_relative_to(sc_root):
            raise ValueError(f"Refusing to write FX outputs inside read-only shotcraft directory: {out_dir}")
        lib_fp = sc_root / "gallery" / "api" / "library.json"
        if not sc_root.is_dir() or not lib_fp.is_file():
            raise FileNotFoundError(f"Invalid shotcraft directory (missing gallery/api/library.json): {sc_root}")
        shotcraft_cards = load_shotcraft_library(lib_fp)
        has_node_modules = (sc_root / "node_modules").is_dir()
        if fallback_native and not has_node_modules:
            effective_backend = "remotion-shotcraft->native-fallback"

    ctx = _load_profile_fx_context(profile_dir)
    accent_rgb = _parse_hex_rgb(ctx["accent_hex"])
    highlight_rgb = _parse_hex_rgb(ctx["highlight_hex"], default=accent_rgb)
    focus_rgb = _parse_hex_rgb(ctx["focus_hex"], default=accent_rgb)
    bright_rgb = _parse_hex_rgb(ctx["accent_bright_hex"], default=accent_rgb)
    forbid_stripe = bool(ctx.get("forbid_left_accent_stripe", False))
    avatar_policy = ctx.get("avatar_policy")
    subtitle_style = ctx.get("subtitle_style")

    clips_dir = out_dir / "clips"
    enabled_shots = [s for s in (fx_plan.get("shots") or []) if bool(s.get("fx_enabled", False))]
    budget = render_budget(enabled_shots, width, height, fps)
    batch_count = len(budget["batches"])
    if batch_index is not None and not (_is_strict_int(batch_index) and 1 <= batch_index <= batch_count):
        raise ValueError(f"Batch index must be in [1, {batch_count}]")
    if batch_count > 1 and batch_index is None and not resume and effective_backend != "remotion-shotcraft":
        raise ValueError(f"FX needs {budget['total_pixel_frames']} pixel-frames across {batch_count} batches. "
                         f"Select --batch-index 1..{batch_count} or --resume. {budget['batches']}")
    sfx_map: Dict[str, str] = {}
    clips: List[Dict[str, Any]] = []
    remotion_commands: List[Dict[str, Any]] = []
    used_sc_names: set = set()

    for idx, s in enumerate(enabled_shots, start=1):
        sid = str(s.get("shot_id") or f"shot_{idx:02d}")
        safe_sid = re.sub(r"[^A-Za-z0-9_-]", "_", sid)
        t_start = float(s["t_start"])
        dur = round(s["t_end"] - t_start, 3)

        recipe_id = str(s.get("recipe_card_id") or s.get("fx_recipe") or select_local_recipe(
            str(s.get("fx_tag") or ""),
            str(s.get("fx_recipe") or ""),
            ctx["fx_family"],
            ctx["polarity"],
        )["recipe_card_id"])
        recipe_meta = RECIPE_BY_ID.get(recipe_id) or select_local_recipe(
            str(s.get("fx_tag") or ""), recipe_id, ctx["fx_family"], ctx["polarity"]
        )
        recipe_id = recipe_meta["recipe_card_id"]
        sfx_cue = str(s.get("sfx_cue") or recipe_meta["sfx_cue"])
        has_avatar = bool(s.get("has_avatar_circle", False))
        raw_sz = s.get("target_box") if s.get("target_box") is not None else s.get("safe_zone")
        if raw_sz is not None:
            if not isinstance(raw_sz, dict):
                raise ValueError(f"Shot {sid} target_box/safe_zone must be an object with x,y,w,h")
            if int(raw_sz.get("canvas_width", width)) == width and int(raw_sz.get("canvas_height", height)) == height:
                sz_ok, sz_viols = check_safe_zone_box(
                    raw_sz, width=width, height=height, has_avatar_circle=has_avatar,
                    avatar_policy=avatar_policy, subtitle_style=subtitle_style,
                )
                if not sz_ok:
                    raise ValueError(f"Shot {sid} target_box/safe_zone invalid: {sz_viols}")
                box = {
                    "x": int(round(float(raw_sz["x"]))),
                    "y": int(round(float(raw_sz["y"]))),
                    "w": int(round(float(raw_sz["w"]))),
                    "h": int(round(float(raw_sz["h"]))),
                    "canvas_width": width,
                    "canvas_height": height,
                    "avoids_bottom_caption": True,
                    "avoids_avatar_circle": True,
                }
            else:
                box = compute_safe_zone(
                    recipe_meta["box_norm"], width=width, height=height, has_avatar_circle=has_avatar,
                    avatar_policy=avatar_policy, subtitle_style=subtitle_style,
                )
        else:
            box = compute_safe_zone(
                recipe_meta["box_norm"], width=width, height=height, has_avatar_circle=has_avatar,
                avatar_policy=avatar_policy, subtitle_style=subtitle_style,
            )

        clip_entry: Dict[str, Any] = {
            "shot_id": sid,
            "start_sec": round(t_start, 3),
            "end_sec": round(t_start + dur, 3),
            "duration_sec": dur,
            "recipe_card_id": recipe_id,
            "fx_family": ctx["fx_family"],
            "has_avatar_circle": has_avatar,
            "safe_zone": box,
            "sfx_cue": sfx_cue,
            "sfx_path": sfx_map.get(sfx_cue) if render_sfx else None,
        }

        clip_filename = f"{idx:03d}_{safe_sid}_{recipe_id}.mov"
        if backend == "remotion-shotcraft" and effective_backend != "remotion-shotcraft->native-fallback":
            matched = s.get("shotcraft_match") or match_shotcraft_card(
                shotcraft_cards, str(s.get("fx_tag") or ""), recipe_id, ctx["fx_family"], ctx["polarity"], used_names=used_sc_names
            )
            src_rel = str((matched or {}).get("source") or "")
            assert sc_root is not None
            resolved_src = _safe_resolve_under(sc_root, src_rel)
            src_ok = bool(resolved_src is not None and resolved_src.is_file())
            clip_entry["shotcraft_match"] = matched
            clip_entry["source_exists"] = src_ok
            clip_entry["status"] = "remotion_plan_ready"
            clip_entry["path"] = None
            comp_name = re.sub(r"[^A-Za-z0-9_-]", "", str((matched or {}).get("name") or recipe_id))
            remotion_commands.append({
                "shot_id": sid,
                "composition": comp_name,
                "source_exists": src_ok,
                "cmd": [
                    "npx", "remotion", "render", comp_name,
                    str(clips_dir / clip_filename),
                    f"--props={out_dir / 'remotion_fx_props.json'}",
                    "--codec=prores", "--prores-profile=4444",
                ],
            })
        else:
            clip_entry.update(status="pending", path=str(clips_dir / clip_filename),
                              batch_index=budget["shots"][idx - 1]["batch_index"])
        clips.append(clip_entry)

    out_dir.mkdir(parents=True, exist_ok=True)
    if render_sfx:
        sfx_map = _synthesize_sfx_wavs(out_dir / "sfx", peak=sfx_peak)
        for clip in clips:
            sound = sfx_map.get(clip["sfx_cue"])
            if sound:
                clip.update(sfx_path=sound, sfx_sha256=_sha256_file(Path(sound)))

    props_path: Optional[str] = None
    if backend == "remotion-shotcraft":
        props = {
            "schema_version": "1.0",
            "profile_id": ctx["profile_id"],
            "theme_tokens": {
                "polarity": ctx["polarity"],
                "accent_hex": ctx["accent_hex"],
                "fx_family": ctx["fx_family"],
                "highlight_style": ctx["highlight_style"],
            },
            "node_modules_present": has_node_modules,
            "commands": remotion_commands,
        }
        pp = out_dir / "remotion_fx_props.json"
        pp.write_text(json.dumps(props, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        props_path = str(pp)

    manifest = {
        "schema_version": "1.0",
        "profile_id": ctx["profile_id"],
        "fx_family": ctx["fx_family"],
        "backend": effective_backend,
        "width": width,
        "height": height,
        "fps": fps,
        "planned_count": len(enabled_shots),
        "rendered_count": 0,
        "sfx_files": sfx_map,
        "remotion_props_path": props_path,
        "clips": clips,
    }
    mf_path = out_dir / "fx_manifest.json"
    fingerprint = hashlib.sha256(json.dumps([ctx, effective_backend, clips, budget, "native-v2"],
                                            sort_keys=True, allow_nan=False).encode()).hexdigest()
    manifest["render_key"] = fingerprint
    manifest["render_budget"] = budget
    if (resume or batch_index is not None) and mf_path.is_file():
        cached = json.loads(mf_path.read_text(encoding="utf-8"))
        if cached.get("render_key") != fingerprint:
            raise ValueError("FX inputs changed since checkpoint. Use a new output directory.")
        prior = {c["shot_id"]: c for c in cached["clips"]}
        for clip in clips:
            old = prior.get(clip["shot_id"])
            if (old and old.get("status") == "rendered" and old.get("path") == clip["path"]
                    and Path(clip["path"]).is_file() and old.get("sha256") == _sha256_file(Path(clip["path"]))):
                clip.update({k: old[k] for k in ("frame_count", "sha256", "pix_fmt", "codec_name", "bytes", "duration_sec")})
                clip["status"] = "rendered"

    _save_progress(mf_path, manifest)
    selected = batch_index or next((c["batch_index"] for c in clips if c["status"] == "pending"), None)
    for clip in clips:
        if clip["status"] != "pending" or clip["batch_index"] != selected:
            continue
        meta = _render_native_mov(
            clip["recipe_card_id"], Path(clip["path"]), width, height, fps,
            clip["duration_sec"], clip["safe_zone"], accent_rgb, highlight_rgb=highlight_rgb,
            focus_rgb=focus_rgb, bright_rgb=bright_rgb, forbid_left_accent_stripe=forbid_stripe,
        )
        clip.update(meta, status="rendered")
        _save_progress(mf_path, manifest)
    return {"ok": True, "manifest_path": str(mf_path), "manifest": manifest}


def verify_rendered_clip(clip: dict, fps: int) -> dict:
    path = Path(clip["path"]).resolve()
    if not path.is_file() or _sha256_file(path) != clip.get("sha256"):
        raise ValueError(f"E_FX_DIGEST_MISMATCH: {path.name}")
    info = _probe_media(path, count_frames=True)
    if (not info["has_video"] or info["pix_fmt"] not in TRANSPARENT_PIX_FMTS
            or info["pix_fmt"] != clip.get("pix_fmt")):
        raise ValueError(f"E_FX_ALPHA_MISSING: {path.name}")
    span = round(clip["end_sec"] - clip["start_sec"], 3)
    validate_canvas_spec(info["width"], info["height"], fps=fps, duration_sec=span)
    frames = _frame_count(span, fps)
    if (not _is_strict_int(clip.get("frame_count")) or frames != clip["frame_count"]
            or info["frame_count"] != frames or not math.isclose(info["duration"], frames / fps, abs_tol=0.003)
            or not _is_finite_number(clip.get("duration_sec"))
            or abs(info["duration"] - clip["duration_sec"]) > 0.003):
        raise ValueError(f"E_FX_FRAME_MISMATCH: {path.name}, expected {frames} frames for {span}s")
    return info


def _scale_box(box: dict, cw: int, ch: int, width: int, height: int) -> dict:
    if (not isinstance(box, dict) or box.get("canvas_width", cw) != cw or box.get("canvas_height", ch) != ch
            or not all(_is_finite_number(box.get(k)) for k in ("x", "y", "w", "h"))):
        return {}
    return {key: box[key] * (width / cw if key in ("x", "w") else height / ch) for key in ("x", "y", "w", "h")}


def verify_fx_report_files(report: dict, plan: Optional[dict] = None) -> None:
    """Repeat file and interval checks when an independent reviewer consumes a report."""
    output = Path(report["out_video"])
    if not output.is_file() or _sha256_file(output) != report["output_sha256"]:
        raise ValueError("Output hash no longer matches")
    entries = report["resolutions_verified"]
    if not isinstance(entries, list) or len(entries) != report["inserted_count"]:
        raise ValueError("Incomplete clip evidence")
    expected = {s["shot_id"]: s for s in (plan or {}).get("shots", []) if s.get("fx_enabled")}
    ids = set()
    for row in entries:
        sid = row["shot_id"]
        if not sid or sid in ids:
            raise ValueError("Missing or duplicate FX shot ID")
        ids.add(sid)
        verify_rendered_clip(row, row["fps"])
        if expected:
            shot = expected[sid]
            if any(abs(shot["t_" + t] - row[t + "_sec"]) > 0.001 for t in ("start", "end")):
                raise ValueError("FX interval differs from plan")
    if expected and set(expected) != ids:
        raise ValueError("FX coverage differs from plan")


def insert_fx_into_video(
    base_video: Path,
    fx_manifest: Dict[str, Any],
    out_video: Path,
    out_report: Path,
    mix_sfx: bool = False,
    plan_only: bool = False,
    profile_dir: Optional[Path] = None,
    sfx_volume: Optional[float] = None,
) -> Dict[str, Any]:
    from engines.path_checks import protect_inputs

    base_fp = Path(base_video).resolve()
    if not base_fp.is_file():
        raise FileNotFoundError(f"Base video not found: {base_fp}")
    assets = [Path(c[k]) for c in fx_manifest.get("clips") or []
              for k in ("path", "sfx_path") if c.get(k)]
    protect_inputs([Path(out_video), Path(out_report)], [base_fp, *assets])
    out_vid = Path(out_video).resolve()
    out_rep = Path(out_report).resolve()

    avatar_policy: Optional[Dict[str, Any]] = None
    subtitle_style: Optional[Dict[str, Any]] = None
    if profile_dir is not None:
        ctx = _load_profile_fx_context(profile_dir)
        avatar_policy = ctx.get("avatar_policy")
        subtitle_style = ctx.get("subtitle_style")

    eff_sfx_vol = float(sfx_volume if sfx_volume is not None else DEFAULT_SFX_MIX_VOLUME)

    base_info = _probe_media(base_fp)
    if not base_info["has_video"]:
        raise RuntimeError(f"Base video has no video stream: {base_fp}")
    base_dur = float(base_info["duration"])
    if not math.isfinite(base_dur) or base_dur <= 0.0:
        raise ValueError(f"Base video duration invalid: {base_dur!r}")
    width = base_info["width"] or int(fx_manifest.get("width") or 1920)
    height = base_info["height"] or int(fx_manifest.get("height") or 1080)
    validate_canvas_spec(width, height)

    all_clips = list(fx_manifest.get("clips") or [])
    planned_count = fx_manifest.get("planned_count", len(all_clips))
    if not _is_strict_int(planned_count) or planned_count < 0:
        raise ValueError("Invalid planned_count")
    rendered_clips = [c for c in all_clips if c.get("status") == "rendered" and c.get("path")]

    safe_zone_violations: List[Dict[str, Any]] = []
    valid_clips: List[Dict[str, Any]] = []
    resolutions_verified: List[Dict[str, Any]] = []
    for c in rendered_clips:
        clip_fp = Path(str(c["path"])).resolve()
        if not clip_fp.is_file():
            raise FileNotFoundError(f"Rendered FX clip missing: {clip_fp}")
        s_raw = c.get("start_sec", 0.0)
        e_raw = c.get("end_sec", 0.0)
        if not _is_finite_number(s_raw) or not _is_finite_number(e_raw):
            raise ValueError(f"FX clip {c.get('shot_id')} has non-finite timestamps: ({s_raw!r}, {e_raw!r})")
        s_t = float(s_raw)
        e_t = float(e_raw)
        if s_t < -0.001 or e_t <= s_t or e_t > base_dur + 0.05:
            raise ValueError(
                f"FX clip {c.get('shot_id')} interval [{s_t}, {e_t}] outside base video duration [0, {base_dur:.3f}]"
            )
        s_t = max(0.0, s_t)
        clip_info = verify_rendered_clip(c, fx_manifest.get("fps"))
        cw = clip_info["width"]
        ch = clip_info["height"]
        if (cw, ch) != (fx_manifest.get("width"), fx_manifest.get("height")):
            raise ValueError("E_FX_RESOLUTION_MISMATCH: FX canvas differs from manifest")
        if mix_sfx and c.get("sfx_path") and _sha256_file(Path(c["sfx_path"])) != c.get("sfx_sha256"):
            raise ValueError("E_FX_SFX_MISMATCH: sound effect has changed")
        box = _scale_box(c.get("safe_zone"), cw, ch, width, height)
        sz_ok, viols = check_safe_zone_box(
            box, width=width, height=height, has_avatar_circle=bool(c.get("has_avatar_circle", False)),
            avatar_policy=avatar_policy, subtitle_style=subtitle_style,
        )
        if not sz_ok:
            safe_zone_violations.append({"shot_id": c.get("shot_id"), "violations": viols})
        scaled = (cw > 0 and ch > 0 and (cw != width or ch != height))
        resolutions_verified.append({
            "shot_id": c.get("shot_id"),
            "clip_size": f"{cw}x{ch}",
            "base_size": f"{width}x{height}",
            "scaled_to_base": scaled,
            "scaled_box": box,
            "path": str(clip_fp),
            "start_sec": s_t,
            "end_sec": e_t,
            "fps": fx_manifest["fps"],
            "sha256": c["sha256"],
            "duration_sec": clip_info["duration"],
            "frame_count": clip_info["frame_count"],
            "pix_fmt": clip_info["pix_fmt"],
        })
        valid_clips.append({**c, "start_sec": s_t, "end_sec": e_t, "resolved_path": str(clip_fp), "needs_scale": scaled})

    inserted_count = len(valid_clips)
    safe_zone_ok = len(safe_zone_violations) == 0
    preflight_error: Optional[str] = None
    if (planned_count != inserted_count or planned_count != len(all_clips)
            or len({c.get("shot_id") for c in valid_clips}) != inserted_count):
        preflight_error = f"E_FX_NOT_INSERTED: planned_count={planned_count} but only {inserted_count} rendered FX clips available"
    elif not safe_zone_ok and not plan_only:
        preflight_error = f"E_FX_SAFE_ZONE_VIOLATION: {len(safe_zone_violations)} FX clips violate safe zone"

    if preflight_error is not None:
        report = {
            "schema_version": "1.0",
            "ok": False,
            "error": preflight_error,
            "profile_id": str(fx_manifest.get("profile_id") or (profile_dir.name if profile_dir else "unknown")),
            "backend": str(fx_manifest.get("backend") or "native"),
            "plan_only": plan_only,
            "base_video": str(base_fp),
            "out_video": str(out_vid),
            "planned_count": planned_count,
            "inserted_count": inserted_count,
            "sfx_mixed_count": 0,
            "insert_ratio": round(inserted_count / max(1, planned_count), 3) if planned_count > 0 else 0.0,
            "safe_zone_ok": safe_zone_ok,
            "safe_zone_violations": safe_zone_violations,
            "resolutions_verified": resolutions_verified,
            "video_stream_ok": False,
            "duration_diff_sec": 0.0,
            "output_sha256": "",
            "ffmpeg_cmd": [],
        }
        out_rep.parent.mkdir(parents=True, exist_ok=True)
        out_rep.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"ok": False, "report_path": str(out_rep), "report": report}

    inputs: List[str] = ["-i", str(base_fp)]
    filter_parts: List[str] = []
    cur_v = "0:v"
    for idx, c in enumerate(valid_clips, start=1):
        inputs.extend(["-i", c["resolved_path"]])
        s_t = float(c["start_sec"])
        e_t = float(c["end_sec"])
        fx_lbl = f"fx{idx}"
        out_lbl = f"v{idx}"
        scale_expr = f",scale={width}:{height}:flags=lanczos" if c.get("needs_scale") else ""
        filter_parts.append(f"[{idx}:v]setpts=PTS-STARTPTS+{s_t:.3f}/TB{scale_expr}[{fx_lbl}]")
        filter_parts.append(f"[{cur_v}][{fx_lbl}]overlay=0:0:enable='between(t,{s_t:.3f},{e_t:.3f})':eof_action=pass[{out_lbl}]")
        cur_v = out_lbl

    audio_map: Optional[str] = None
    sfx_inputs: List[Tuple[int, float]] = []
    if mix_sfx:
        next_idx = 1 + len(valid_clips)
        for c in valid_clips:
            sp = c.get("sfx_path")
            if sp and Path(str(sp)).is_file():
                inputs.extend(["-i", str(Path(str(sp)).resolve())])
                sfx_inputs.append((next_idx, max(0.0, float(c["start_sec"]))))
                next_idx += 1

        if sfx_inputs:
            mix_labels: List[str] = []
            if base_info["has_audio"]:
                mix_labels.append("[0:a]")
            else:
                filter_parts.append(f"anullsrc=channel_layout=stereo:sample_rate=44100,atrim=0:{base_dur:.3f}[abase]")
                mix_labels.append("[abase]")
            for s_i, (inp_idx, s_t) in enumerate(sfx_inputs, start=1):
                delay_ms = int(round(s_t * 1000.0))
                lbl = f"sfx{s_i}"
                filter_parts.append(f"[{inp_idx}:a]adelay={delay_ms}|{delay_ms},volume={eff_sfx_vol:.3f}[{lbl}]")
                mix_labels.append(f"[{lbl}]")
            filter_parts.append(f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0[aout]")
            audio_map = "[aout]"
        elif base_info["has_audio"]:
            audio_map = "0:a"
    elif base_info["has_audio"]:
        audio_map = "0:a"

    cmd: List[str] = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs]
    if filter_parts:
        cmd.extend(["-filter_complex", ";".join(filter_parts)])
        cmd.extend(["-map", f"[{cur_v}]" if cur_v != "0:v" else "0:v"])
    else:
        cmd.extend(["-map", "0:v"])
    if audio_map is not None:
        cmd.extend(["-map", audio_map, "-c:a", "aac", "-b:a", "192k"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "veryfast", "-movflags", "+faststart", str(out_vid)])

    video_stream_ok = False
    duration_diff = 0.0
    out_sha = None
    if not plan_only:
        out_vid.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg fx-insert failed: {proc.stderr.strip()}")
        out_info = _probe_media(out_vid)
        video_stream_ok = out_info["has_video"] and out_vid.stat().st_size > 0
        duration_diff = round(abs(out_info["duration"] - base_dur), 3)
        if not video_stream_ok or duration_diff > 0.2:
            raise RuntimeError(f"fx-insert verification failed: video_ok={video_stream_ok}, duration_diff={duration_diff}s")
        out_sha = _sha256_file(out_vid)

    inserted_count = len(valid_clips)
    safe_zone_ok = len(safe_zone_violations) == 0
    insert_ratio = round(inserted_count / max(1, planned_count), 3) if planned_count > 0 else 1.0
    report = {
        "schema_version": "1.0",
        "ok": safe_zone_ok and (plan_only or (video_stream_ok and duration_diff <= 0.2)),
        "profile_id": str(fx_manifest.get("profile_id") or (profile_dir.name if profile_dir else "unknown")),
        "backend": str(fx_manifest.get("backend") or "native"),
        "plan_only": plan_only,
        "base_video": str(base_fp),
        "out_video": str(out_vid),
        "planned_count": planned_count,
        "inserted_count": inserted_count,
        "sfx_mixed_count": len(sfx_inputs),
        "insert_ratio": insert_ratio,
        "safe_zone_ok": safe_zone_ok,
        "safe_zone_violations": safe_zone_violations,
        "resolutions_verified": resolutions_verified,
        "video_stream_ok": video_stream_ok,
        "duration_diff_sec": duration_diff,
        "output_sha256": out_sha or "",
        "ffmpeg_cmd": cmd,
    }
    out_rep.parent.mkdir(parents=True, exist_ok=True)
    out_rep.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": report["ok"], "report_path": str(out_rep), "report": report}
