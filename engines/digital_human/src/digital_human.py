"""DNA-driven digital human planner, single-chunk padder, Colab packer, 6-gate QA & ffmpeg overlay."""
from __future__ import annotations

import ast
import hashlib
import inspect
import io
import json
import math
import re
import struct
import subprocess
import tarfile
import tempfile
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engines.colab import protected_run
from engines.path_checks import protect_inputs

from .avatar_runtime import render_avatar_run
from .plan_validation import number, require_positive, validate_avatar_plan

ENGINE_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DEFAULTS_PATH = ENGINE_ROOT / "presets" / "backend_defaults.json"
REMOTE_SCRIPTS_DIR = ENGINE_ROOT / "remote"
REMOTE_SCRIPT_NAMES = (
    "remote_setup_it720.py",
    "remote_setup_mt15_base.py",
    "remote_run_it720_single.py",
    "remote_run_mt15_v23.py",
)

FORBIDDEN_TAR_SUFFIXES = (".pth", ".safetensors", ".ckpt", ".pt", ".onnx", ".gguf", ".bin")
MAX_INPUTS_TAR_BYTES = 25 * 1024 * 1024


def _load_backend_defaults() -> Dict[str, Any]:
    return json.loads(BACKEND_DEFAULTS_PATH.read_text(encoding="utf-8"))


_BDEF = _load_backend_defaults()
PIPELINE_VERSION = str(_BDEF.get("pipeline_version", "v2.3_silence_gated"))
FPS = int(_BDEF.get("fps", 25))
IT720_CHUNK_LIMIT = int(_BDEF.get("it720_chunk_limit", 81))
IT720_PAD_FRAMES = int(_BDEF.get("it720_pad_frames", 87))


def _resolve_profile_paths(profile_dir: Path) -> tuple[Path, Path]:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p, p.parent / "private"
    return p / "public", p / "private"


def _load_registry_overrides(priv_dir: Path) -> Dict[str, Any]:
    fp = priv_dir / "avatar" / "avatar_registry.json"
    if fp.is_file():
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def prepare_padded_speech_for_it720(
    orig_duration_sec: float,
    fps: int = FPS,
    chunk_limit: int = IT720_CHUNK_LIMIT,
    pad_frames: int = IT720_PAD_FRAMES,
) -> Dict[str, Any]:
    """Tail-pad short openings (<= chunk_limit) with silence to pad_frames for single-chunk rendering."""
    if orig_duration_sec <= 0:
        raise ValueError("orig_duration_sec must be > 0")
    orig_frames = int(math.ceil(orig_duration_sec * fps))
    needs_pad = orig_frames <= chunk_limit
    padded_frames = pad_frames if needs_pad else orig_frames
    pad_frames_added = max(0, padded_frames - orig_frames)
    return {
        "orig_duration_sec": round(orig_duration_sec, 4),
        "orig_frames": orig_frames,
        "chunk_limit_frames": chunk_limit,
        "needs_pad": needs_pad,
        "padded_frames": padded_frames,
        "pad_frames_added": pad_frames_added,
        "pad_sec_added": round(pad_frames_added / float(fps), 4),
        "trim_back_sec": round(orig_duration_sec, 4),
    }


def _inspect_wav_silence_gate(
    wav_path: Path,
    fps: Optional[float] = None,
    threshold_dbfs: Optional[float] = None,
    min_run_frames: Optional[int] = None,
    data: Optional[bytes] = None,
) -> Dict[str, Any]:
    """Pure-stdlib preflight check verifying whether a WAV segment triggers the configured silence gate."""
    eff_fps = float(fps if fps is not None else _BDEF.get("fps", 25.0))
    eff_thr = float(threshold_dbfs if threshold_dbfs is not None else _BDEF.get("silence_gate_dbfs", -35.0))
    eff_min_run = int(min_run_frames if min_run_frames is not None else _BDEF.get("min_silence_run_frames", 2))

    with wave.open(io.BytesIO(data) if data is not None else str(wav_path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        n_frames_audio = w.getnframes()
        raw = w.readframes(n_frames_audio)
        if not n_frames_audio or len(raw) != n_frames_audio * sw * ch:
            raise ValueError("Empty or truncated WAV input")
    if sw == 2:
        total = len(raw) // 2
        ints = struct.unpack(f"<{total}h", raw[:total * 2])
        scale = 32768.0
    elif sw == 3:
        ints_list: List[int] = []
        for i in range(0, len(raw) - 2, 3):
            v = raw[i] | (raw[i + 1] << 8) | (raw[i + 2] << 16)
            if v & 0x800000:
                v -= 0x1000000
            ints_list.append(v)
        ints = ints_list
        scale = 8388608.0
    elif sw == 4:
        total = len(raw) // 4
        ints = struct.unpack(f"<{total}i", raw[:total * 4])
        scale = 2147483648.0
    else:
        return {"file": wav_path.name, "error": f"unsupported_bit_depth_{sw * 8}", "gated_frames": 0}

    frames = len(ints) // max(1, ch)
    mono = [sum(ints[f * ch + c] for c in range(ch)) / (ch * scale) for f in range(frames)]
    dur_s = frames / float(max(1, sr))
    n_vid = max(1, int(round(dur_s * eff_fps)))
    dbs: List[float] = []
    for i in range(n_vid):
        s0 = int(round(i * sr / eff_fps))
        s1 = min(len(mono), int(round((i + 1) * sr / eff_fps)))
        if s1 <= s0:
            dbs.append(-120.0)
        else:
            seg = mono[s0:s1]
            rms = math.sqrt(sum(x * x for x in seg) / len(seg))
            dbs.append(20.0 * math.log10(max(rms, 1e-6)))
    raw_sil = [d < eff_thr for d in dbs]
    gated = 0
    i = 0
    while i < n_vid:
        if raw_sil[i]:
            j = i
            while j < n_vid and raw_sil[j]:
                j += 1
            if (j - i) >= eff_min_run:
                gated += (j - i)
            i = j
        else:
            i += 1
    dbs_sorted = sorted(dbs)
    p5 = dbs_sorted[max(0, int(len(dbs_sorted) * 0.05))]
    return {
        "file": wav_path.name,
        "duration_sec": round(dur_s, 3),
        "video_frames": n_vid,
        "min_dbfs": round(dbs_sorted[0], 2),
        "p5_dbfs": round(p5, 2),
        "threshold_dbfs": eff_thr,
        "gated_frames": gated,
        "warning": (
            f"Pause floor exceeds {eff_thr:.1f} dBFS (0 gated frames); lower quiet room-tone floor."
            if gated == 0
            else None
        ),
    }


def compute_face_centered_square_crop(
    src_w: int,
    src_h: int,
    face_cx: Optional[float] = None,
    face_cy: Optional[float] = None,
    max_aspect_distortion: float = 0.0,
) -> Dict[str, Any]:
    """Compute a 1:1 face-centered square crop box for non-square avatar sources with zero aspect distortion."""
    if src_w <= 0 or src_h <= 0:
        raise ValueError(f"Invalid source dimensions: {src_w}x{src_h}")
    side = min(int(src_w), int(src_h))
    cx = float(src_w) / 2.0 if face_cx is None else float(face_cx)
    cy = float(src_h) / 2.0 if face_cy is None else float(face_cy)
    x = int(round(max(0.0, min(float(src_w - side), cx - side / 2.0))))
    y = int(round(max(0.0, min(float(src_h - side), cy - side / 2.0))))
    aspect_distortion = abs((float(side) / float(side)) - 1.0)
    if aspect_distortion > float(max_aspect_distortion) + 1e-9:
        raise ValueError(
            f"[E_AVATAR_ASPECT_DISTORTION] aspect_distortion={aspect_distortion:.6f} > max {max_aspect_distortion}"
        )
    return {
        "src_w": int(src_w),
        "src_h": int(src_h),
        "crop_x": x,
        "crop_y": y,
        "crop_w": side,
        "crop_h": side,
        "aspect_distortion": round(aspect_distortion, 6),
        "ffmpeg_crop_filter": f"crop={side}:{side}:{x}:{y}",
    }


def _resolve_avatar_crop_policy(eg: Dict[str, Any]) -> Dict[str, Any]:
    """Opt-in: return only avatar_crop_policy keys explicitly declared in DNA."""
    raw = eg.get("avatar_crop_policy")
    return dict(raw) if isinstance(raw, dict) else {}


def _check_master_segment_limit(segments: List[Dict[str, Any]], max_segment_sec: Optional[float]) -> None:
    if max_segment_sec is None:
        return
    require_positive("max_segment_sec", max_segment_sec)
    for seg in segments:
        if seg.get("role") == "round_corner":
            dur = float(seg.get("duration_sec", 0.0))
            if dur > max_segment_sec + 1e-6:
                raise ValueError(
                    f"[E_MASTER_TOO_SHORT] Segment {seg.get('id', '?')} duration {dur:.3f}s exceeds "
                    f"single-pass master limit {max_segment_sec:.3f}s. Trim slice or supply a longer master video."
                )


def plan_avatar(
    profile_dir: Path,
    total_duration_sec: float,
    shotlist_path: Optional[Path] = None,
    requested_full_open_sec: Optional[float] = None,
    request_manual_circle: bool = False,
    enable_silent_listen: bool = False,
    open_mode: str = "profile",
    max_segment_sec: Optional[float] = None,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    require_positive("total_duration_sec", total_duration_sec)
    if requested_full_open_sec is not None:
        require_positive("requested_full_open_sec", requested_full_open_sec)
    if max_segment_sec is not None:
        require_positive("max_segment_sec", max_segment_sec)
    if shotlist_path is not None and not shotlist_path.is_file():
        raise FileNotFoundError(f"Missing shotlist: {shotlist_path}")
    if open_mode not in {"profile", "hybrid_restrained", "circle_only", "none", "talking_head", "full_host", "custom"}:
        raise ValueError(f"Unsupported open_mode '{open_mode}'")

    pub, priv = _resolve_profile_paths(profile_dir)
    eg = json.loads((pub / "edit_grammar.json").read_text(encoding="utf-8"))
    prof = json.loads((pub / "profile.json").read_text(encoding="utf-8"))
    ap = eg["avatar_policy"]
    crop_policy = _resolve_avatar_crop_policy(eg)
    profile_mode = str(ap["mode"])
    if profile_mode == "none" and open_mode not in {"profile", "none"}:
        raise ValueError("[E_AVATAR_DISABLED_IN_PROFILE] edit_grammar.avatar_policy.mode == 'none' forbids avatar override.")
    mode = profile_mode if open_mode == "profile" else open_mode
    max_ratio = float(ap.get("max_ratio", 0.0))

    registry = _load_registry_overrides(priv)
    has_registry = bool(registry)
    engines_cfg = dict(_BDEF.get("engines") or {})
    if isinstance(registry.get("engines"), dict):
        engines_cfg.update(registry["engines"])
    eng_full = str(engines_cfg.get("full_open", "infinitetalk_14b_720p_single_chunk"))
    eng_circle = str(engines_cfg.get("round_corner", "musetalk15_v23_circle_pip"))
    eng_listen = str(engines_cfg.get("silent_listen", "closed_mouth_listen_atom"))
    pipe_ver = str(registry.get("pipeline_version") or PIPELINE_VERSION)
    eff_fps = int(registry.get("fps") or FPS)
    chunk_lim = int(registry.get("it720_chunk_limit") or IT720_CHUNK_LIMIT)
    pad_f = int(registry.get("it720_pad_frames") or IT720_PAD_FRAMES)

    place_cfg = dict(_BDEF.get("placement_defaults") or {})
    default_seg_cap = float(ap.get("circle_segment_max_sec") or place_cfg.get("segment_cap_sec", 12.0))
    manual_circle_cap = float(place_cfg.get("manual_circle_max_sec", 6.0))

    shots = []
    if shotlist_path is not None:
        sl = json.loads(shotlist_path.read_text(encoding="utf-8"))
        shots = sl.get("shots") if isinstance(sl, dict) else None
        if not isinstance(shots, list) or not shots or not all(isinstance(s, dict) for s in shots):
            raise ValueError("Missing or invalid shotlist entries")

    if mode == "none":
        if any(s.get("avatar_role", "none") != "none" for s in shots):
            raise ValueError("[E_AVATAR_DISABLED_IN_PROFILE] Inconsistent shotlist for mode none")
        if (requested_full_open_sec and requested_full_open_sec > 0) or request_manual_circle or enable_silent_listen:
            raise ValueError("[E_AVATAR_DISABLED_IN_PROFILE] edit_grammar.avatar_policy.mode == 'none' forbids avatar segments.")
        plan = {
            "schema_version": "1.0",
            "pipeline_version": pipe_ver,
            "profile_id": prof["profile_id"],
            "avatar_mode": "none",
            "total_duration_sec": round(total_duration_sec, 3),
            "avatar_duration_sec": 0.0,
            "avatar_ratio": 0.0,
            "max_ratio": 0.0,
            "silent_listen_enabled": False,
            "registry_loaded": has_registry,
            "avatar_crop_policy": crop_policy,
            "segments": [],
        }
        validate_avatar_plan(plan)
        if out_path is not None:
            out_path = out_path.resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return plan

    if enable_silent_listen and not ap.get("silent_listen_enabled", False):
        raise ValueError("[E_SILENT_LISTEN_DISABLED] silent_listen_enabled is false in edit_grammar.")

    max_open = float(ap.get("fullscreen_open_max_sec", 0.0))
    if mode == "circle_only":
        if requested_full_open_sec is not None and requested_full_open_sec > 0:
            raise ValueError("[E_FULL_OPEN_DISABLED_IN_CIRCLE_ONLY] circle_only mode forbids full_open segments.")
        open_sec = 0.0
    else:
        open_sec = float(requested_full_open_sec if requested_full_open_sec is not None else ap.get("fullscreen_open_sec", 0.0))
        if mode == "hybrid_restrained" and max_open > 0 and open_sec > max_open:
            raise ValueError(f"[E_FULL_OPEN_TOO_LONG] full_open {open_sec:.2f}s exceeds max {max_open:.2f}s.")

    segments: List[Dict[str, Any]] = []
    if shotlist_path is not None:
        seen_shots = set()
        for s in shots:
            role = str(s.get("avatar_role") or "none")
            if role == "none":
                continue
            if role not in {"full_open", "round_corner", "silent_listen"}:
                raise ValueError(f"Unsupported avatar role: {role}")
            if s.get("shot_id") in seen_shots:
                raise ValueError("Duplicate avatar shot")
            if s.get("shot_id"):
                seen_shots.add(s["shot_id"])
            ts, te = s.get("t_start"), s.get("t_end")
            if not number(ts) or not number(te) or not 0 <= ts < te <= total_duration_sec:
                raise ValueError("Avatar shot outside the program timeline")
            dur = s.get("avatar_sec", te - ts)
            require_positive("avatar_sec", dur)
            if dur > te - ts + 1e-6:
                raise ValueError("Avatar segment exceeds shot duration")
            if role == "full_open":
                if mode == "circle_only":
                    raise ValueError(f"[E_FULL_OPEN_DISABLED_IN_CIRCLE_ONLY] {s.get('shot_id', 'shot')}: full_open forbidden in circle_only mode.")
                if max_open > 0 and dur > max_open:
                    raise ValueError(f"[E_FULL_OPEN_TOO_LONG] {s.get('shot_id', 'shot')}: {dur:.2f}s > {max_open:.2f}s")
                pad_info = prepare_padded_speech_for_it720(dur, fps=eff_fps, chunk_limit=chunk_lim, pad_frames=pad_f)
                segments.append({
                    "id": f"AV_{len(segments) + 1:02d}",
                    "role": "full_open",
                    "t_start": round(ts, 3),
                    "t_end": round(ts + dur, 3),
                    "duration_sec": round(dur, 3),
                    "engine": eng_full,
                    "pad_to_frames": pad_info["padded_frames"],
                    "trim_back_sec": pad_info["trim_back_sec"],
                })
            elif role == "round_corner":
                segments.append({
                    "id": f"AV_{len(segments) + 1:02d}",
                    "role": "round_corner",
                    "t_start": round(ts, 3),
                    "t_end": round(ts + dur, 3),
                    "duration_sec": round(dur, 3),
                    "engine": eng_circle,
                    "pad_to_frames": None,
                    "trim_back_sec": None,
                })
            elif role == "silent_listen":
                if not ap.get("silent_listen_enabled", False):
                    raise ValueError(
                        f"[E_SILENT_LISTEN_DISABLED] {s.get('shot_id', 'shot')}: "
                        "silent_listen_enabled is false in edit_grammar."
                    )
                segments.append({
                    "id": f"AV_{len(segments) + 1:02d}",
                    "role": "silent_listen",
                    "t_start": round(ts, 3),
                    "t_end": round(ts + dur, 3),
                    "duration_sec": round(dur, 3),
                    "engine": eng_listen,
                    "pad_to_frames": None,
                    "trim_back_sec": None,
                })
        if request_manual_circle and not any(seg["role"] == "round_corner" for seg in segments):
            if not ap.get("circle_pip_enabled"):
                raise ValueError("[E_CIRCLE_PIP_DISABLED] circle_pip_enabled is false in edit_grammar.")
            budget_left = max(0.0, total_duration_sec * max_ratio - sum(s["duration_sec"] for s in segments))
            c_dur = math.floor(min(manual_circle_cap, budget_left) * 1000) / 1000
            c_start = round(total_duration_sec * 0.5, 3)
            segments.append({
                "id": f"AV_{len(segments) + 1:02d}",
                "role": "round_corner",
                "t_start": c_start,
                "t_end": round(c_start + c_dur, 3),
                "duration_sec": c_dur,
                "engine": eng_circle,
                "pad_to_frames": None,
                "trim_back_sec": None,
            })
    else:
        if mode in {"hybrid_restrained", "talking_head", "full_host"} and open_sec > 0:
            pad_info = prepare_padded_speech_for_it720(open_sec, fps=eff_fps, chunk_limit=chunk_lim, pad_frames=pad_f)
            segments.append({
                "id": "AV_01",
                "role": "full_open",
                "t_start": 0.0,
                "t_end": round(open_sec, 3),
                "duration_sec": round(open_sec, 3),
                "engine": eng_full,
                "pad_to_frames": pad_info["padded_frames"],
                "trim_back_sec": pad_info["trim_back_sec"],
            })
        if mode == "circle_only":
            target_budget = min(
                total_duration_sec * max_ratio,
                total_duration_sec * float(ap.get("target_ratio", 0.10)),
            )
            cooldown = float(ap.get("circle_cooldown_sec", 18.0))
            custom_anchors = ap.get("circle_anchors_norm")
            if isinstance(custom_anchors, list) and custom_anchors:
                anchors = [float(a) for a in custom_anchors]
            elif total_duration_sec >= 90.0 and target_budget >= 18.0:
                anchors = list(place_cfg.get("anchors_long", [0.22, 0.56, 0.88]))
            elif total_duration_sec >= 40.0 and target_budget >= 8.0:
                anchors = list(place_cfg.get("anchors_medium", [0.35, 0.78]))
            else:
                anchors = list(place_cfg.get("anchors_short", [0.50]))
            seg_cap = default_seg_cap if max_segment_sec is None else min(default_seg_cap, float(max_segment_sec))
            seg_dur = round(min(seg_cap, max(3.0, target_budget / float(len(anchors)))), 3)
            last_end = -cooldown
            for frac in anchors:
                c_start = round(max(last_end + cooldown, min(total_duration_sec - seg_dur, total_duration_sec * frac)), 3)
                if c_start + seg_dur > total_duration_sec:
                    continue
                if sum(s["duration_sec"] for s in segments) + seg_dur > total_duration_sec * max_ratio + 1e-6:
                    continue
                segments.append({
                    "id": f"AV_{len(segments) + 1:02d}",
                    "role": "round_corner",
                    "t_start": c_start,
                    "t_end": round(c_start + seg_dur, 3),
                    "duration_sec": seg_dur,
                    "engine": eng_circle,
                    "pad_to_frames": None,
                    "trim_back_sec": None,
                })
                last_end = c_start + seg_dur
        elif ap.get("circle_pip_enabled") or request_manual_circle:
            budget_left = max(0.0, total_duration_sec * float(ap.get("target_ratio", 0.10)) - sum(s["duration_sec"] for s in segments))
            if budget_left >= 3.0:
                c_dur = round(min(manual_circle_cap, budget_left), 3)
                c_start = round(total_duration_sec * 0.5, 3)
                segments.append({
                    "id": f"AV_{len(segments) + 1:02d}",
                    "role": "round_corner",
                    "t_start": c_start,
                    "t_end": round(c_start + c_dur, 3),
                    "duration_sec": c_dur,
                    "engine": eng_circle,
                    "pad_to_frames": None,
                    "trim_back_sec": None,
                })
            elif request_manual_circle:
                max_left = max(0.0, total_duration_sec * max_ratio - sum(s["duration_sec"] for s in segments))
                if max_left < 1.0:
                    raise ValueError(
                        f"[E_AVATAR_RATIO_TOO_HIGH] Cannot add manual circle segment within max_ratio={max_ratio:.3f}"
                    )
                c_dur = round(min(4.0, max_left), 3)
                c_start = round(total_duration_sec * 0.5, 3)
                segments.append({
                    "id": f"AV_{len(segments) + 1:02d}",
                    "role": "round_corner",
                    "t_start": c_start,
                    "t_end": round(c_start + c_dur, 3),
                    "duration_sec": c_dur,
                    "engine": eng_circle,
                    "pad_to_frames": None,
                    "trim_back_sec": None,
                })

    if request_manual_circle:
        segments.sort(key=lambda s: s["t_start"])
    _check_master_segment_limit(segments, max_segment_sec)
    if crop_policy:
        for seg in segments:
            if seg.get("role") == "round_corner":
                seg["crop_policy"] = dict(crop_policy)

    av_dur = round(sum(s["duration_sec"] for s in segments), 3)
    av_ratio = round(av_dur / max(0.001, total_duration_sec), 4)
    if av_ratio > max_ratio + 1e-6:
        raise ValueError(f"[E_AVATAR_RATIO_TOO_HIGH] avatar_ratio={av_ratio:.3f} > max_ratio={max_ratio:.3f}")

    plan = {
        "schema_version": "1.0",
        "pipeline_version": pipe_ver,
        "profile_id": prof["profile_id"],
        "avatar_mode": mode,
        "total_duration_sec": round(total_duration_sec, 3),
        "avatar_duration_sec": av_dur,
        "avatar_ratio": av_ratio,
        "max_ratio": max_ratio,
        "silent_listen_enabled": bool(enable_silent_listen),
        "registry_loaded": has_registry,
        "avatar_crop_policy": crop_policy,
        "segments": segments,
    }
    validate_avatar_plan(plan)
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return plan


def _load_remote_scripts() -> Dict[str, str]:
    scripts: Dict[str, str] = {}
    for fname in REMOTE_SCRIPT_NAMES:
        fp = REMOTE_SCRIPTS_DIR / fname
        if not fp.is_file():
            raise FileNotFoundError(f"Missing production remote script: {fp}")
        src = fp.read_text(encoding="utf-8")
        ast.parse(src, filename=fname)
        scripts[fname] = src
    return scripts


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def pack_avatar_bundle(
    plan_path: Path,
    out_dir: Path,
    inputs_dir: Optional[Path] = None,
    drive_weight_candidates: Optional[List[str]] = None,
    expected_unet_sha256: str = "",
    drive_out_subdir: str = "",
    max_segment_sec: Optional[float] = None,
    master_nb_frames: Optional[int] = None,
    fps: Optional[int] = None,
    silence_gate_dbfs: Optional[float] = None,
    audio_shift_frames: Optional[int] = None,
    it720_pad_frames: Optional[int] = None,
    drive_root: Optional[str] = None,
) -> Dict[str, Any]:
    if plan_path.is_symlink() or not plan_path.is_file() or plan_path.stat().st_size > MAX_INPUTS_TAR_BYTES:
        raise ValueError("Expected a regular avatar plan within the input budget")
    plan_bytes = plan_path.read_bytes()
    plan = json.loads(plan_bytes)
    validate_avatar_plan(plan)
    eff_fps = int(fps if fps is not None else _BDEF.get("fps", 25))
    eff_sil_dbfs = float(silence_gate_dbfs if silence_gate_dbfs is not None else _BDEF.get("silence_gate_dbfs", -35.0))
    eff_shift = int(audio_shift_frames if audio_shift_frames is not None else _BDEF.get("audio_shift_frames", -1))
    eff_pad_frames = int(it720_pad_frames if it720_pad_frames is not None else _BDEF.get("it720_pad_frames", 87))
    eff_drive_root = str(drive_root or _BDEF.get("drive_root", "/content/drive/MyDrive/open_creator_studio/avatar"))
    pipe_ver = str(plan.get("pipeline_version") or PIPELINE_VERSION)

    if max_segment_sec is not None:
        require_positive("max_segment_sec", max_segment_sec)
    if eff_fps <= 0 or eff_pad_frames <= 0 or not number(eff_sil_dbfs):
        raise ValueError("Invalid avatar frame rate, padding or silence threshold")
    eff_max_seg = max_segment_sec
    if master_nb_frames is not None:
        require_positive("master_nb_frames", master_nb_frames)
        limit = master_nb_frames / eff_fps
        eff_max_seg = min(eff_max_seg, limit) if eff_max_seg is not None else limit
    segments = plan["segments"]
    _check_master_segment_limit(segments, eff_max_seg)
    if any(s["role"] not in ("full_open", "round_corner") for s in segments):
        raise ValueError("No rendering backend configured for silent_listen")
    if expected_unet_sha256 and not re.fullmatch(r"[a-fA-F0-9]{64}", expected_unet_sha256):
        raise ValueError("Expected a 64-character UNet SHA-256")
    subdir = Path(drive_out_subdir or f"open_creator_studio/avatar/outputs/{plan['profile_id']}")
    if subdir.is_absolute() or ".." in subdir.parts or not re.fullmatch("[a-zA-Z0-9_.-]+", plan["profile_id"]):
        raise ValueError("Invalid profile or Drive output subdirectory")
    if out_dir.is_symlink():
        raise ValueError("Linked bundle directory")
    out_dir = out_dir.resolve()
    scripts = _load_remote_scripts()
    data = {f"remote/{name}": src.encode("utf-8") for name, src in scripts.items()}
    data["avatar_plan.json"] = plan_bytes
    pinned = {name: hashlib.sha256(value).hexdigest() for name, value in data.items()}
    required = {}
    for segment in segments:
        sid = segment["id"]
        required[f"audio/{sid}.wav"] = segment
        required[f"images/{sid}_ref.png"] = segment

    silence_preflight = []
    tar_sha = ""
    tar_bytes = 0
    tar_path = None
    if inputs_dir is not None:
        if not segments:
            raise ValueError("No avatar inputs required by this plan")
        if inputs_dir.is_symlink() or not inputs_dir.is_dir():
            raise ValueError("Expected a non-linked avatar input directory")
        source = inputs_dir.resolve()
        if out_dir.is_relative_to(source) or source.is_relative_to(out_dir):
            raise ValueError("Input and output directories overlap")
        for path in source.rglob("*"):
            if path.is_symlink():
                raise ValueError(f"Linked input: {path.name}")
            if path.name.lower().endswith(FORBIDDEN_TAR_SUFFIXES):
                raise ValueError("[E_FORBIDDEN_WEIGHT_IN_TAR] Store weights separately on Drive")
            if path.relative_to(source).as_posix() in {*data, "manifest.json"}:
                raise ValueError(f"Reserved bundle member: {path.name}")
        remaining = MAX_INPUTS_TAR_BYTES - sum(map(len, data.values()))
        for rel, segment in required.items():
            path = source / rel
            if not path.is_file() or path.stat().st_size == 0:
                raise ValueError(f"Missing or empty input: {rel}")
            if path.stat().st_size > remaining:
                raise ValueError("[E_INPUTS_TAR_TOO_LARGE] Inputs exceed tar budget")
            with path.open("rb") as fp:
                blob = fp.read(remaining + 1)
            remaining -= len(blob)
            if remaining < 0:
                raise ValueError("[E_INPUTS_TAR_TOO_LARGE] Inputs exceed tar budget")
            if rel.endswith(".wav"):
                stat = _inspect_wav_silence_gate(path, fps=eff_fps, threshold_dbfs=eff_sil_dbfs, data=blob)
                if stat.get("error") or abs(stat["duration_sec"] - segment["duration_sec"]) > 1 / eff_fps:
                    raise ValueError(f"Audio duration or format does not match {segment['id']}")
                silence_preflight.append(stat)
            else:
                if not blob.startswith(b"\x89PNG\r\n\x1a\n") or len(blob) < 32:
                    raise ValueError(f"Expected a PNG reference: {rel}")
                w, h = struct.unpack(">II", blob[16:24])
                if min(w, h) < 1 or w * h > 4096 * 4096:
                    raise ValueError(f"Invalid image size: {rel}")
                subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-f", "image2pipe", "-i", "pipe:0",
                                "-frames:v", "1", "-f", "null", "-"], input=blob, capture_output=True, check=True)
            data[rel] = blob

        manifest = {"schema_version": "1.0", "profile_id": plan["profile_id"],
                    "pipeline_version": pipe_ver, "files": [
                        {"arcname": name, "bytes": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
                        for name, blob in data.items()]}
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tf:
            for name, blob in [*data.items(), ("manifest.json", json.dumps(manifest).encode())]:
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(blob), 0o600
                tf.addfile(info, io.BytesIO(blob))
        tar_bytes = buffer.tell()
        if tar_bytes > MAX_INPUTS_TAR_BYTES:
            raise ValueError("[E_INPUTS_TAR_TOO_LARGE] Inputs and inventory exceed tar budget")
        tar_sha = hashlib.sha256(buffer.getbuffer()).hexdigest()
        tar_path = out_dir / "inputs.tar"

    config = dict(
        profile=plan["profile_id"], drive_root=eff_drive_root, drive_out_subdir=str(subdir),
        weight_candidates=list(drive_weight_candidates or []), weight_sha256=expected_unet_sha256.lower(),
        tar_sha256=tar_sha, pinned_files=pinned, members=list(pinned) + list(required), max_bytes=MAX_INPUTS_TAR_BYTES,
        need_it720=any(s["role"] == "full_open" for s in segments),
        need_mt15=any(s["role"] == "round_corner" for s in segments),
        v23=dict(ref_strategy="fixed_closed_ref", silence_gate_dbfs=eff_sil_dbfs, audio_shift_frames=eff_shift,
                 allow_pingpong=False, it720_pad_frames=eff_pad_frames, fps=eff_fps, weights_only=False),
    )
    source = protected_run([inspect.getsource(render_avatar_run), f"render_avatar_run({config!r})"])
    nb = {
        "nbformat": 4, "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "cells": [{"cell_type": "code", "id": "run-avatar", "execution_count": None,
                   "metadata": {}, "outputs": [], "source": source.splitlines(keepends=True)}],
    }
    nb_path = out_dir / "run_avatar_colab.ipynb"
    outputs = {out_dir / name: data[name] for name in pinned}
    if (out_dir / "avatar_plan.json") == plan_path.absolute() and not plan_path.is_symlink():
        del outputs[out_dir / "avatar_plan.json"]
    outputs[nb_path] = (json.dumps(nb, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if tar_path:
        outputs[tar_path] = buffer.getvalue()
        outputs[out_dir / "inputs.sha256"] = f"{tar_sha}  inputs.tar\n".encode()
    elif (out_dir / "inputs.tar").exists():
        raise ValueError("Use a separate template directory to avoid reusing an old inputs.tar")
    if (out_dir / "remote").is_symlink():
        raise ValueError("Linked remote script directory")
    protect_inputs(outputs, [plan_path], readonly_dirs=[REMOTE_SCRIPTS_DIR])
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir.parent) as stage:
        for dest, payload in outputs.items():
            pending = Path(stage) / dest.relative_to(out_dir)
            pending.parent.mkdir(parents=True, exist_ok=True)
            pending.write_bytes(payload)
        if not out_dir.exists():
            Path(stage).replace(out_dir)
        else:
            for dest in outputs:
                dest.parent.mkdir(parents=True, exist_ok=True)
                (Path(stage) / dest.relative_to(out_dir)).replace(dest)

    return {
        "ok": True,
        "bundle_status": "inputs_verified" if tar_path else ("template_only" if segments else "not_required"),
        "required_inputs": list(required),
        "required_backends": [name for role, name in (("full_open", "IT720_GENERATOR_CMD"),
                                                       ("round_corner", "MT15_GENERATOR_CMD"))
                              if any(s["role"] == role for s in segments)],
        "out_dir": str(out_dir),
        "remote_scripts": sorted(scripts),
        "notebook_path": str(nb_path),
        "inputs_tar_path": str(tar_path) if tar_path else None,
        "inputs_tar_sha256": tar_sha or None,
        "inputs_tar_bytes": tar_bytes,
        "max_segment_sec": eff_max_seg,
        "audio_silence_gate_preflight": silence_preflight,
        "code_cells_ast_verified": 1,
    }


def verify_avatar_outputs(
    metrics: Dict[str, Any],
    round_num: int = 1,
    max_rounds: int = 3,
    profile_dir: Optional[Path] = None,
    thresholds: Optional[Dict[str, Any]] = None,
    plan_path: Optional[Path] = None,
    audio_path: Optional[Path] = None,
    video_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run all 6 configurable digital human QA gates + 3-layer repair_feedback.json."""
    thr = dict(_BDEF.get("qa_thresholds") or {})
    if isinstance(thresholds, dict):
        thr.update(thresholds)

    crop_policy: Dict[str, Any] = {}
    if profile_dir is not None:
        pub, _ = _resolve_profile_paths(profile_dir)
        eg_fp = pub / "edit_grammar.json"
        if eg_fp.exists():
            eg = json.loads(eg_fp.read_text(encoding="utf-8"))
            crop_policy = _resolve_avatar_crop_policy(eg)

    max_dur_delta = float(thr.get("max_duration_delta_sec", 0.12))
    iod_range = list(thr.get("iod_ratio_range", [0.16, 0.21]))
    max_mar = float(thr.get("max_pause_mar_p95", 0.12))
    max_leaks = int(thr.get("max_silence_leaks", 0))
    max_lag = int(thr.get("max_av_lag_frames", 0))
    exp_fps = int(thr.get("expected_fps", 25))
    min_h = int(thr.get("min_height_px", 704))

    if not isinstance(metrics, dict):
        raise ValueError("Expected avatar measurements")
    defects: List[Dict[str, Any]] = []
    checks: List[Dict[str, Any]] = []
    frozen_segments: List[str] = list(metrics.get("frozen_segments") or [])
    measured = {}
    if plan_path is not None and audio_path is not None and video_path is not None:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        validate_avatar_plan(plan)
        if profile_dir is not None:
            profile = json.loads((pub / "profile.json").read_text(encoding="utf-8"))
            if plan["profile_id"] != profile["profile_id"]:
                raise ValueError("Avatar plan belongs to another profile")
        else:
            crop_policy = plan.get("avatar_crop_policy") or {}
        sid = metrics.get("segment_id")
        segment = next((s for s in plan["segments"] if s["id"] == sid), None)
        if not segment:
            raise ValueError("Metrics must identify a segment in this plan")
        with wave.open(str(audio_path), "rb") as src:
            frames = src.getnframes()
            if not frames or src.getframerate() <= 0:
                raise ValueError("Missing source audio")
            remaining = frames
            while remaining:
                count = min(65536, remaining)
                if len(src.readframes(count)) != count * src.getnchannels() * src.getsampwidth():
                    raise ValueError("Truncated source audio")
                remaining -= count
            audio_duration = frames / src.getframerate()
        info = subprocess.run([
            "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration,height,avg_frame_rate",
            "-of", "json", str(video_path.resolve()),
        ], capture_output=True, check=True, text=True)
        streams = json.loads(info.stdout)["streams"]
        if not streams:
            raise ValueError("Missing rendered video stream")
        stream = streams[0]
        numerator, denominator = map(int, stream["avg_frame_rate"].split("/"))
        measured = {
            "segment_id": sid, "plan_sha256": _sha256_file(plan_path), "audio_sha256": _sha256_file(audio_path),
            "video_sha256": _sha256_file(video_path), "audio_duration_sec": audio_duration,
            "video_duration_sec": float(stream["duration"]), "planned_duration_sec": segment["duration_sec"],
            "height_px": stream["height"], "fps": numerator / denominator if denominator else 0,
        }

    def check(gate: str, ok: bool, value: Any, rule: str, fix_action: str) -> None:
        if isinstance(value, float) and not math.isfinite(value):
            value = None
        checks.append({"gate": gate, "passed": ok})
        if not ok:
            defects.append({"gate": gate, "value": value, "rule": rule, "fix_action": fix_action})

    delta = metrics.get("duration_delta_sec")
    integrity = False
    if measured and number(delta):
        audio_duration = measured["audio_duration_sec"]
        video_duration = measured["video_duration_sec"]
        actual_delta = abs(audio_duration - video_duration)
        integrity = (
            video_duration > 0 and all(metrics.get(k) == measured[k] for k in ("audio_sha256", "video_sha256", "plan_sha256"))
            and max(actual_delta, abs(delta), abs(audio_duration - measured["planned_duration_sec"]),
                    abs(video_duration - measured["planned_duration_sec"])) <= max_dur_delta
            and abs(abs(delta) - actual_delta) <= 0.001
        )
    check("audio_integrity", integrity, measured or None, f"matching plan and original media, delta <= {max_dur_delta}s",
          "RECHECK_INPUT_AUDIO_SHA")

    iod_ratio = metrics.get("iod_ratio")
    check("golden_circle_iod", number(iod_ratio) and float(iod_range[0]) <= iod_ratio <= float(iod_range[1]),
          iod_ratio, f"{iod_range[0]} <= iod_ratio <= {iod_range[1]}", "ADJUST_CIRCLE_CROP_SCALE")
    mar = metrics.get("pause_mar_p95")
    check("pause_mar_closed", number(mar) and 0 <= mar <= max_mar, mar, f"0..{max_mar}", "ENABLE_WHISPER_SILENCE_GATE")
    leaks = metrics.get("silence_leaks")
    check("zero_silence_leaks", type(leaks) is int and 0 <= leaks <= max_leaks, leaks, f"0..{max_leaks}", "LOCK_FIXED_CLOSED_REF")
    lag = metrics.get("av_lag_frames")
    check("av_sync", type(lag) is int and abs(lag) <= max_lag, lag, f"|lag| <= {max_lag} frames", "APPLY_AUDIO_SHIFT")
    fps, height = metrics.get("fps"), metrics.get("height_px")
    check("resolution_fps", type(fps) is int and type(height) is int
          and fps == exp_fps == measured.get("fps") and height == measured.get("height_px") and height >= min_h,
          {"fps": fps, "height_px": height}, f"fps=={exp_fps} & height>={min_h}", "CHECK_RENDER_ENCODING")
    if "aspect_distortion" in metrics or crop_policy.get("require_square_face_centered_crop"):
        max_dist = float(crop_policy.get("max_aspect_distortion", 0.0))
        ad = metrics.get("aspect_distortion")
        check("square_crop_aspect_distortion", number(ad) and 0 <= ad <= max_dist + 1e-9,
              ad, f"0..{max_dist}", "APPLY_FACE_CENTERED_1TO1_SQUARE_CROP")
    for flag, action in (("loudnorm_before_silence_gate", "RUN_LOUDNORM_BEFORE_WHISPER_SILENCE_GATE"),
                         ("alphamerge_at_t0_before_setpts", "APPLY_ALPHA_BEFORE_TIMESTAMP_OFFSET")):
        if flag in metrics or crop_policy.get(flag):
            check(flag, metrics.get(flag) is True, metrics.get(flag), "== True", action)

    passed = len(defects) == 0
    tripped = (not passed) and (round_num >= max_rounds)

    repair_feedback = {
        "schema_version": "1.0",
        "round": round_num,
        "max_rounds": max_rounds,
        "status": "PASS" if passed else ("CIRCUIT_BREAKER_TRIPPED" if tripped else "REPAIR_REQUIRED"),
        "tripped_circuit_breaker": tripped,
        "frozen_segments": frozen_segments,
        "defects": defects,
    }
    return {
        "ok": passed,
        "gates_checked": len(checks),
        "checks": checks,
        "scope": "segment",
        "measured": measured,
        "defect_count": len(defects),
        "repair_feedback": repair_feedback,
    }


def build_compose_overlay_command(
    base_video: Path,
    manifest_path: Optional[Path] = None,
    out_mp4: Path = Path("out.mp4"),
    clip_path: Optional[Path] = None,
    clip_duration_sec: Optional[float] = None,
    canvas_w: int = 1920,
    canvas_h: int = 1080,
    diameter_px: Optional[int] = None,
    fade_sec: Optional[float] = None,
    dry_run: bool = True,
    profile_dir: Optional[Path] = None,
    src_w: Optional[int] = None,
    src_h: Optional[int] = None,
    face_center: Optional[Tuple[float, float]] = None,
    start_sec: Optional[float] = None,
    loudnorm_applied_before_silence_gate: Optional[bool] = None,
    fps: Optional[int] = None,
    circle_position_norm: Optional[Tuple[float, float]] = None,
) -> Dict[str, Any]:
    """Build deterministic ffmpeg circle PIP overlay command reading diameter, position, fade & crop policy from DNA."""
    ov_def = dict(_BDEF.get("overlay_defaults") or {})
    ap: Dict[str, Any] = {}
    crop_policy: Dict[str, Any] = {}
    if profile_dir is not None:
        pub, _ = _resolve_profile_paths(profile_dir)
        eg_fp = pub / "edit_grammar.json"
        if eg_fp.exists():
            eg_data = json.loads(eg_fp.read_text(encoding="utf-8"))
            ap = dict(eg_data.get("avatar_policy") or {})
            crop_policy = _resolve_avatar_crop_policy(eg_data)

    # Priority: explicit argument > DNA edit_grammar.avatar_policy > backend_defaults.json
    dna_diam = ap.get("circle_diameter_px")
    eff_diam_base = int(
        diameter_px
        if diameter_px is not None
        else (int(dna_diam) if (dna_diam is not None and int(dna_diam) > 0) else int(ov_def.get("circle_diameter_px", 252)))
    )
    eff_fade = float(
        fade_sec
        if fade_sec is not None
        else (float(ap["circle_fade_sec"]) if "circle_fade_sec" in ap else float(ov_def.get("circle_fade_sec", 0.24)))
    )
    eff_pos_norm = (
        list(circle_position_norm)
        if circle_position_norm is not None
        else (
            list(ap["circle_position_norm"])
            if (isinstance(ap.get("circle_position_norm"), list) and len(ap["circle_position_norm"]) == 2)
            else list(ov_def.get("circle_position_norm", [0.0916667, 0.7111111]))
        )
    )
    eff_fps = int(fps if fps is not None else _BDEF.get("fps", 25))

    from engines.video_editing.src.master_checks import media_duration

    manifest = {}
    if manifest_path is not None:
        if manifest_path.suffix.lower() == ".json":
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                raise ValueError("Avatar manifest must be an object")
        elif clip_path is None:
            clip_path = manifest_path
    entries = manifest.get("segments", [manifest])
    if not isinstance(entries, list) or not entries or not all(isinstance(e, dict) for e in entries):
        raise ValueError("Expected at least one avatar clip")
    if len(entries) > 1 and any(v is not None for v in (clip_path, clip_duration_sec, start_sec)):
        raise ValueError("Cannot override clip, duration or start for a multi-segment manifest")
    if any(e.get("role", "round_corner") not in {"full_open", "round_corner"} for e in entries):
        raise ValueError("Unsupported avatar overlay role")
    # A complete render inventory can also carry a fullscreen opening for the main video track.
    entries = [e for e in entries if e.get("role") != "full_open"]
    if not entries:
        raise ValueError("Manifest has no circle overlays")
    if not dry_run and not base_video.is_file():
        raise FileNotFoundError(f"Base video not found: {base_video}")
    base_duration = media_duration(base_video, "v:0") if not dry_run else None
    if not number(eff_fade) or eff_fade < 0 or min(canvas_w, canvas_h, eff_fps, eff_diam_base) <= 0:
        raise ValueError("Invalid overlay size, frame rate or fade duration")
    max_dist = float(crop_policy.get("max_aspect_distortion", 0.01))
    scale_factor = min(canvas_w / 1920.0, canvas_h / 1080.0)
    eff_d = min(min(canvas_w, canvas_h), max(96, min(min(canvas_w, canvas_h) // 2, int(round(eff_diam_base * scale_factor)))))
    radius = eff_d / 2.0
    raw_cx = int(round(float(eff_pos_norm[0]) * canvas_w))
    raw_cy = int(round(float(eff_pos_norm[1]) * canvas_h))
    cx = max(eff_d // 2 + 12, min(canvas_w - eff_d // 2 - 12, raw_cx))
    cy = max(eff_d // 2 + 12, min(canvas_h - eff_d // 2 - 12, raw_cy))
    alpha_expr = f"255*clip(({radius:.2f}-hypot(X-{radius:.2f},Y-{radius:.2f}))/1.5,0,1)"
    resolved = []
    inputs = [base_video]
    filters = []
    previous_end = 0
    previous = "0:v"
    for index, entry in enumerate(entries, 1):
        name = clip_path or entry.get("clip_path")
        if not name:
            raise ValueError(f"Missing clip_path for segment {index}")
        path = Path(name)
        if manifest_path and clip_path is None and not path.is_absolute():
            path = manifest_path.parent / path
        if not dry_run and not path.is_file():
            raise FileNotFoundError(f"Avatar overlay clip not found: {path}")
        inputs.append(path)
        start = start_sec if start_sec is not None else entry.get("t_start", entry.get("start_sec", 0))
        dur = clip_duration_sec if clip_duration_sec is not None else entry.get("duration_sec")
        if not number(start) or start < previous_end - 1e-6 or start < 0:
            raise ValueError(f"Invalid or overlapping start time in segment {index}")
        if dur is None and number(entry.get("t_end")):
            dur = entry["t_end"] - start
        if not dry_run:
            available = media_duration(path, "v:0")
            if dur is None:
                dur = available
            if not number(dur) or dur > available + 1 / eff_fps or start + dur > base_duration + 1 / eff_fps:
                raise ValueError(f"Avatar segment {index} exceeds the clip or base video")
        if dur is not None or len(entries) > 1:
            require_positive("duration_sec", dur)
            previous_end = start + dur
            if "t_end" in entry and clip_duration_sec is None and start_sec is None and (
                    not number(entry["t_end"]) or abs(entry["t_end"] - previous_end) > 0.001):
                raise ValueError(f"Contradictory end time for segment {index}")

        ordered = loudnorm_applied_before_silence_gate
        if ordered is None:
            ordered = entry.get("loudnorm_before_silence_gate", manifest.get("loudnorm_before_silence_gate"))
        if crop_policy.get("loudnorm_before_silence_gate") and ordered is not None and ordered is not True:
            raise ValueError("[E_LOUDNORM_ORDER_VIOLATION] Normalize loudness before applying the silence gate")
        crop = entry.get("circle_crop", manifest.get("circle_crop"))
        square = None
        if crop is not None:
            if not isinstance(crop, dict):
                raise ValueError("Invalid circle crop")
            x, y = crop.get("crop_x", 0), crop.get("crop_y", 0)
            w, h = crop.get("crop_w"), crop.get("crop_h")
            if any(type(v) is not int for v in (x, y, w, h)) or min(w, h) <= 0 or min(x, y) < 0:
                raise ValueError("[E_AVATAR_ASPECT_DISTORTION] Invalid circle_crop dimensions")
            distortion = abs(w / h - 1)
            if crop_policy.get("require_square_face_centered_crop") and distortion > max_dist + 1e-9:
                raise ValueError("[E_AVATAR_ASPECT_DISTORTION] Crop exceeds DNA bounds")
            square = dict(crop, aspect_distortion=distortion, ffmpeg_crop_filter=f"crop={w}:{h}:{x}:{y}")
        elif src_w is not None and src_h is not None:
            fcx, fcy = face_center if face_center is not None else (None, None)
            square = compute_face_centered_square_crop(src_w, src_h, face_cx=fcx, face_cy=fcy,
                                                       max_aspect_distortion=max_dist)
        chain = (f"{square['ffmpeg_crop_filter']},scale={eff_d}:{eff_d}" if square else
                 f"scale={eff_d}:{eff_d}:force_original_aspect_ratio=increase,crop={eff_d}:{eff_d}")
        trim = f"trim=duration={dur:.6f}," if dur is not None else ""
        fade_start = round(max(0.0, dur - eff_fade), 3) if dur is not None else None
        fade = (f",fade=t=out:st={fade_start:.3f}:d={min(eff_fade, dur):.3f}:alpha=1"
                if dur and eff_fade else "")
        out = "outv" if index == len(entries) else f"layer{index}"
        enable = f":enable='gte(t,{start:.6f})*lt(t,{start + dur:.6f})'" if dur else ""
        filters.extend([
            f"[{index}:v]{trim}{chain},format=rgba[rgb{index}]",
            f"color=c=black:s={eff_d}x{eff_d}:r={eff_fps},format=gray,geq=lum='{alpha_expr}'[mask{index}]",
            f"[rgb{index}][mask{index}]alphamerge=shortest=1{fade},setpts=PTS-STARTPTS+{start:.3f}/TB[pip{index}]",
            f"[{previous}][pip{index}]overlay={cx-eff_d//2}:{cy-eff_d//2}:eof_action=pass{enable}[{out}]",
        ])
        resolved.append({"clip_path": str(path), "clip_duration_sec": dur, "start_sec": round(start, 3),
                         "fade_out_start_sec": fade_start, "square_crop": square,
                         "aspect_distortion": square["aspect_distortion"] if square else 0.0,
                         "loudnorm_before_silence_gate_ok": ordered is not False})
        previous = out

    protect_inputs([out_mp4], inputs + ([manifest_path] if manifest_path else []))
    filter_complex = ";".join(filters)
    cmd = ["ffmpeg", "-y", "-hide_banner", *[arg for path in inputs for arg in ("-i", str(path))],
           "-filter_complex", filter_complex, "-map", "[outv]", "-map", "0:a:0?", "-c:a", "copy", str(out_mp4)]
    return {
        "ok": True,
        "dry_run": dry_run,
        "canvas": [canvas_w, canvas_h],
        **resolved[0],
        "segments": resolved,
        "circle_diameter_px": eff_d,
        "circle_center": [cx, cy],
        "circle_position_norm": eff_pos_norm,
        "fade_out_sec": eff_fade,
        "manifest_segment_count": len(resolved) if manifest_path else 0,
        "circular_alpha_mask": True,
        "alphamerge_before_setpts": True,
        "filter_complex": filter_complex,
        "command": cmd,
    }
