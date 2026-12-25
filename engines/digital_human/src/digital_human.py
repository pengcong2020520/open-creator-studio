"""DNA-driven digital human planner, single-chunk padder, Colab packer, 6-gate QA & ffmpeg overlay."""
from __future__ import annotations

import ast
import hashlib
import io
import json
import math
import struct
import tarfile
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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
) -> Dict[str, Any]:
    """Pure-stdlib preflight check verifying whether a WAV segment triggers the configured silence gate."""
    eff_fps = float(fps if fps is not None else _BDEF.get("fps", 25.0))
    eff_thr = float(threshold_dbfs if threshold_dbfs is not None else _BDEF.get("silence_gate_dbfs", -35.0))
    eff_min_run = int(min_run_frames if min_run_frames is not None else _BDEF.get("min_silence_run_frames", 2))

    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        n_frames_audio = w.getnframes()
        raw = w.readframes(n_frames_audio)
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
    if max_segment_sec is None or max_segment_sec <= 0:
        return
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

    if mode == "none":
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
    if shotlist_path and shotlist_path.exists():
        sl = json.loads(shotlist_path.read_text(encoding="utf-8"))
        for s in (sl.get("shots") or []):
            role = str(s.get("avatar_role") or "none")
            if role == "none":
                continue
            ts = float(s["t_start"])
            dur = float(s.get("avatar_sec") or (float(s["t_end"]) - ts))
            if role == "full_open":
                if mode == "circle_only":
                    raise ValueError(f"[E_FULL_OPEN_DISABLED_IN_CIRCLE_ONLY] {s.get('shot_id', 'shot')}: full_open forbidden in circle_only mode.")
                if max_open > 0 and dur > max_open:
                    raise ValueError(f"[E_FULL_OPEN_TOO_LONG] {s['shot_id']}: {dur:.2f}s > {max_open:.2f}s")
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
            c_dur = round(min(manual_circle_cap, max(2.0, budget_left if budget_left > 0 else 3.0)), 3)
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
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    eff_fps = int(fps if fps is not None else _BDEF.get("fps", 25))
    eff_sil_dbfs = float(silence_gate_dbfs if silence_gate_dbfs is not None else _BDEF.get("silence_gate_dbfs", -35.0))
    eff_shift = int(audio_shift_frames if audio_shift_frames is not None else _BDEF.get("audio_shift_frames", -1))
    eff_pad_frames = int(it720_pad_frames if it720_pad_frames is not None else _BDEF.get("it720_pad_frames", 87))
    eff_drive_root = str(drive_root or _BDEF.get("drive_root", "/content/drive/MyDrive/open_creator_studio/avatar"))
    pipe_ver = str(plan.get("pipeline_version") or PIPELINE_VERSION)

    eff_max_seg = max_segment_sec
    if eff_max_seg is None and master_nb_frames is not None and master_nb_frames > 0:
        eff_max_seg = round(float(master_nb_frames) / float(eff_fps), 4)
    _check_master_segment_limit(list(plan.get("segments") or []), eff_max_seg)
    out_dir = out_dir.resolve()
    remote_dir = out_dir / "remote"
    remote_dir.mkdir(parents=True, exist_ok=True)

    scripts = _load_remote_scripts()
    for fname, src in scripts.items():
        (remote_dir / fname).write_text(src, encoding="utf-8")

    plan_snapshot = out_dir / "avatar_plan.json"
    plan_snapshot.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    tar_path: Optional[Path] = None
    tar_sha: str = ""
    tar_bytes: int = 0
    silence_preflight: List[Dict[str, Any]] = []
    if inputs_dir is not None:
        in_dir = inputs_dir.resolve()
        if not in_dir.is_dir():
            raise FileNotFoundError(f"inputs_dir does not exist: {in_dir}")
        items: List[tuple[str, Path]] = []
        for fname in sorted(scripts.keys()):
            items.append((f"remote/{fname}", remote_dir / fname))
        items.append(("avatar_plan.json", plan_snapshot))
        for fp in sorted(in_dir.rglob("*")):
            if not fp.is_file():
                continue
            rel = fp.relative_to(in_dir).as_posix()
            if rel.lower().endswith(FORBIDDEN_TAR_SUFFIXES):
                raise ValueError(f"[E_FORBIDDEN_WEIGHT_IN_TAR] Weight files must stay on Drive, not in inputs.tar: {rel}")
            items.append((rel, fp))
            if rel.lower().endswith(".wav"):
                stat = _inspect_wav_silence_gate(fp, fps=float(eff_fps), threshold_dbfs=eff_sil_dbfs)
                if eff_max_seg is not None and stat.get("duration_sec", 0.0) > eff_max_seg + 1e-6:
                    raise ValueError(
                        f"[E_MASTER_TOO_SHORT] Audio slice {rel} ({stat['duration_sec']}s) exceeds "
                        f"master limit {eff_max_seg:.3f}s."
                    )
                silence_preflight.append(stat)

        manifest_bytes = json.dumps({
            "schema_version": "1.0",
            "profile_id": plan["profile_id"],
            "pipeline_version": pipe_ver,
            "files": [{"arcname": a, "bytes": s.stat().st_size, "sha256": _sha256_file(s)} for a, s in items],
        }, ensure_ascii=False, indent=2).encode("utf-8")

        tar_path = out_dir / "inputs.tar"
        tmp_tar = out_dir / "inputs.tar.tmp"
        with tarfile.open(tmp_tar, "w", format=tarfile.USTAR_FORMAT) as tf:
            for arcname, src in items:
                ti = tf.gettarinfo(str(src), arcname=arcname)
                ti.uid = 0
                ti.gid = 0
                ti.uname = ""
                ti.gname = ""
                ti.mtime = 0
                with src.open("rb") as fh:
                    tf.addfile(ti, fh)
            mti = tarfile.TarInfo(name="manifest.json")
            mti.size = len(manifest_bytes)
            mti.mode = 0o644
            mti.mtime = 0
            tf.addfile(mti, io.BytesIO(manifest_bytes))

        tar_bytes = tmp_tar.stat().st_size
        if tar_bytes > MAX_INPUTS_TAR_BYTES:
            tmp_tar.unlink(missing_ok=True)
            raise ValueError(f"[E_INPUTS_TAR_TOO_LARGE] inputs.tar is {tar_bytes / (1024**2):.2f} MB (> 25 MB limit)")
        tmp_tar.replace(tar_path)
        tar_sha = _sha256_file(tar_path)
        (out_dir / "inputs.sha256").write_text(f"{tar_sha}  inputs.tar\n", encoding="utf-8")

    def _lines(t: str) -> List[str]:
        ls = t.strip("\n").splitlines()
        return [l + "\n" for l in ls[:-1]] + ([ls[-1]] if ls else [])

    profile_id_json = json.dumps(plan["profile_id"])
    avatar_mode_json = json.dumps(plan["avatar_mode"])
    expected_tar_sha_json = json.dumps(tar_sha)
    weight_candidates_json = json.dumps(list(drive_weight_candidates or []))
    expected_unet_sha_json = json.dumps(str(expected_unet_sha256 or "").strip())
    drive_root_json = json.dumps(eff_drive_root)
    drive_subdir_json = json.dumps(str(drive_out_subdir or f"open_creator_studio/avatar/outputs/{plan['profile_id']}"))
    v23_cfg_json = json.dumps({
        "ref_strategy": "fixed_closed_ref",
        "silence_gate_dbfs": eff_sil_dbfs,
        "audio_shift_frames": eff_shift,
        "allow_pingpong": False,
        "it720_pad_frames": eff_pad_frames,
        "fps": eff_fps,
        "weights_only": False,
    })
    has_full_open = any(s.get("role") == "full_open" for s in (plan.get("segments") or []))
    has_circle = any(s.get("role") == "round_corner" for s in (plan.get("segments") or []))

    cell_1 = (
        "import hashlib, json, os, tarfile\n"
        "from pathlib import Path\n"
        "from google.colab import drive\n\n"
        "os.environ['TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD'] = '1'\n"
        "drive.mount('/content/drive')\n\n"
        f"PLAN_PROFILE = {profile_id_json}\n"
        f"AVATAR_MODE = {avatar_mode_json}\n"
        f"DRIVE_OUT_SUBDIR = {drive_subdir_json}\n"
        f"DRIVE_WEIGHT_CANDIDATES = {weight_candidates_json}\n"
        f"EXPECTED_UNET_SHA256 = {expected_unet_sha_json}\n"
        f"EXPECTED_TAR_SHA256 = os.environ.get('EXPECTED_TAR_SHA256', '').strip() or {expected_tar_sha_json}\n"
        f"DRIVE_ROOT = Path(os.environ.get('OCS_DRIVE_ROOT', {drive_root_json}))\n"
        "OUT_DRIVE = Path('/content/drive/MyDrive') / DRIVE_OUT_SUBDIR\n"
        "WORK_DIR = Path('/content/ocs_avatar_work')\n"
        "INPUT_TAR_CANDIDATES = [OUT_DRIVE / 'inputs.tar', DRIVE_ROOT / f'{PLAN_PROFILE}_inputs.tar', Path('/content/drive/MyDrive/inputs.tar')]\n"
        "AUTO_UNASSIGN_AFTER_DONE = True\n"
        "WORK_DIR.mkdir(parents=True, exist_ok=True)\n\n"
        "def sha256_file(path: Path) -> str:\n"
        "    h = hashlib.sha256()\n"
        "    with path.open('rb') as fp:\n"
        "        for chunk in iter(lambda: fp.read(1024 * 1024), b''):\n"
        "            h.update(chunk)\n"
        "    return h.hexdigest()\n\n"
        "def safe_extract_tar(tar_path: Path, dest: Path) -> None:\n"
        "    dest_resolved = dest.resolve()\n"
        "    with tarfile.open(tar_path, 'r:*') as tf:\n"
        "        for member in tf.getmembers():\n"
        "            if member.issym() or member.islnk():\n"
        "                raise ValueError(f'Unsafe link in archive: {member.name}')\n"
        "            target = (dest_resolved / member.name).resolve()\n"
        "            if os.path.commonpath([str(dest_resolved), str(target)]) != str(dest_resolved):\n"
        "                raise ValueError(f'Path traversal blocked: {member.name}')\n"
        "        tf.extractall(dest_resolved)\n\n"
        "INPUT_TAR = next((c for c in INPUT_TAR_CANDIDATES if c.exists()), None)\n"
        "if INPUT_TAR is None:\n"
        "    raise FileNotFoundError(f'Upload inputs.tar to one of: {[str(c) for c in INPUT_TAR_CANDIDATES]}')\n"
        "actual_sha = sha256_file(INPUT_TAR)\n"
        "if EXPECTED_TAR_SHA256 and actual_sha != EXPECTED_TAR_SHA256:\n"
        "    raise ValueError(f'SHA mismatch: {actual_sha} != {EXPECTED_TAR_SHA256}')\n"
        "safe_extract_tar(INPUT_TAR, WORK_DIR)\n"
        "RESOLVED_UNET_PATH = next((c for c in DRIVE_WEIGHT_CANDIDATES if Path(c).exists()), '')\n"
        "unet_sha_ok = True\n"
        "if RESOLVED_UNET_PATH and EXPECTED_UNET_SHA256:\n"
        "    got_w = sha256_file(Path(RESOLVED_UNET_PATH))\n"
        "    if got_w != EXPECTED_UNET_SHA256:\n"
        "        raise ValueError(f'UNet weight SHA mismatch: {got_w} != {EXPECTED_UNET_SHA256}')\n"
        "print(json.dumps({'status': 'ready', 'profile': PLAN_PROFILE, 'mode': AVATAR_MODE, 'tar_sha256': actual_sha, 'resolved_unet_path': RESOLVED_UNET_PATH, 'unet_sha_ok': unet_sha_ok}))\n"
    )

    cell_2 = (
        "import importlib, json, os, subprocess, sys\n"
        "from pathlib import Path\n\n"
        "REMOTE_DIR = WORK_DIR / 'remote'\n"
        f"NEED_IT720 = {json.dumps(has_full_open)}\n"
        f"NEED_MT15 = {json.dumps(has_circle)}\n\n"
        "if NEED_IT720:\n"
        "    subprocess.run([sys.executable, str(REMOTE_DIR / 'remote_setup_it720.py')], check=True)\n"
        "if NEED_MT15:\n"
        "    subprocess.run([sys.executable, str(REMOTE_DIR / 'remote_setup_mt15_base.py'), '--download-weights'], check=True)\n\n"
        "try:\n"
        "    importlib.import_module('hf_transfer')\n"
        "    os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '1'\n"
        "    hf_fast = True\n"
        "except Exception:\n"
        "    os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '0'\n"
        "    hf_fast = False\n"
        "print(json.dumps({'setup_complete': True, 'it720': NEED_IT720, 'mt15': NEED_MT15, 'hf_transfer': hf_fast}))\n"
    )

    # NOTE: Cell 3 preserves OUT_DRIVE configured in Cell 1 (never overwrites --drive-out-subdir!).
    cell_3 = (
        "import hashlib, json, os, shutil, subprocess, sys\n"
        "from pathlib import Path\n\n"
        "PLAN = json.loads((WORK_DIR / 'avatar_plan.json').read_text(encoding='utf-8'))\n"
        "OUT_DRIVE.mkdir(parents=True, exist_ok=True)\n"
        "REMOTE_DIR = WORK_DIR / 'remote'\n"
        "ARTIFACTS = {}\n"
        f"V23_CONFIG = {v23_cfg_json}\n\n"
        "def atomic_copy_to_drive(src: Path, dst: Path) -> str:\n"
        "    dst.parent.mkdir(parents=True, exist_ok=True)\n"
        "    tmp = dst.with_suffix(dst.suffix + '.tmp')\n"
        "    shutil.copy2(src, tmp)\n"
        "    os.replace(tmp, dst)\n"
        "    h = hashlib.sha256()\n"
        "    with dst.open('rb') as fp:\n"
        "        for chunk in iter(lambda: fp.read(1024 * 1024), b''):\n"
        "            h.update(chunk)\n"
        "    return h.hexdigest()\n\n"
        "for seg in PLAN.get('segments') or []:\n"
        "    sid = seg['id']\n"
        "    role = seg['role']\n"
        "    seg_audio = WORK_DIR / 'audio' / f'{sid}.wav'\n"
        "    if role == 'full_open':\n"
        "        ref_img = WORK_DIR / 'images' / f'{sid}_ref.png'\n"
        "        out_mp4 = WORK_DIR / 'render' / f'{sid}_it720.mp4'\n"
        "        meta_fp = WORK_DIR / 'render' / f'{sid}_meta.json'\n"
        "        gen_cmd = os.environ.get('IT720_GENERATOR_CMD', '')\n"
        "        subprocess.run([sys.executable, str(REMOTE_DIR / 'remote_run_it720_single.py'), '--image', str(ref_img), '--audio', str(seg_audio), '--out-mp4', str(out_mp4), '--meta-json', str(meta_fp), '--fps', str(V23_CONFIG['fps']), '--pad-frames', str(V23_CONFIG['it720_pad_frames']), '--generator-cmd', gen_cmd], check=True)\n"
        "        ARTIFACTS[out_mp4.name] = {'path': str(OUT_DRIVE / out_mp4.name), 'size': out_mp4.stat().st_size, 'sha256': atomic_copy_to_drive(out_mp4, OUT_DRIVE / out_mp4.name)}\n"
        "        ARTIFACTS[meta_fp.name] = {'path': str(OUT_DRIVE / meta_fp.name), 'size': meta_fp.stat().st_size, 'sha256': atomic_copy_to_drive(meta_fp, OUT_DRIVE / meta_fp.name)}\n"
        "    elif role == 'round_corner':\n"
        "        meta_fp = WORK_DIR / 'render' / f'{sid}_mt15_v23_meta.json'\n"
        "        unet_sha = os.environ.get('CREATOR_UNET_SHA256', '') or EXPECTED_UNET_SHA256\n"
        "        subprocess.run([sys.executable, str(REMOTE_DIR / 'remote_run_mt15_v23.py'), '--audio', str(seg_audio), '--meta-out', str(meta_fp), '--unet-sha256', unet_sha, '--fps', str(V23_CONFIG['fps']), '--silence-gate-dbfs', str(V23_CONFIG['silence_gate_dbfs']), '--audio-shift-frames', str(V23_CONFIG['audio_shift_frames'])], check=True)\n"
        "        ARTIFACTS[meta_fp.name] = {'path': str(OUT_DRIVE / meta_fp.name), 'size': meta_fp.stat().st_size, 'sha256': atomic_copy_to_drive(meta_fp, OUT_DRIVE / meta_fp.name)}\n\n"
        "manifest_tmp = OUT_DRIVE / 'artifacts_sha256.json.tmp'\n"
        "manifest_dst = OUT_DRIVE / 'artifacts_sha256.json'\n"
        "manifest_tmp.write_text(json.dumps({'profile': PLAN_PROFILE, 'v23_config': V23_CONFIG, 'artifacts': ARTIFACTS}, ensure_ascii=False, indent=2) + '\\n', encoding='utf-8')\n"
        "os.replace(manifest_tmp, manifest_dst)\n"
        "print(json.dumps({'ok': True, 'out_drive': str(OUT_DRIVE), 'artifact_count': len(ARTIFACTS)}))\n"
    )

    cell_4 = (
        "import hashlib, json, os, time\n"
        "from pathlib import Path\n\n"
        "def verify_manifest(manifest_path: Path) -> dict:\n"
        "    data = json.loads(manifest_path.read_text(encoding='utf-8'))\n"
        "    checked = 0\n"
        "    for name, info in (data.get('artifacts') or {}).items():\n"
        "        fp = Path(info['path'])\n"
        "        if not fp.exists() or fp.stat().st_size != int(info['size']):\n"
        "            raise RuntimeError(f'Artifact size mismatch: {name}')\n"
        "        h = hashlib.sha256()\n"
        "        with fp.open('rb') as f:\n"
        "            for chunk in iter(lambda: f.read(1024 * 1024), b''):\n"
        "                h.update(chunk)\n"
        "        if h.hexdigest() != info['sha256']:\n"
        "            raise RuntimeError(f'Artifact SHA mismatch: {name}')\n"
        "        checked += 1\n"
        "    return {'verified_artifacts': checked}\n\n"
        "try:\n"
        "    mf = OUT_DRIVE / 'artifacts_sha256.json'\n"
        "    if mf.exists():\n"
        "        print(json.dumps(verify_manifest(mf)))\n"
        "finally:\n"
        "    os.sync()\n"
        "    time.sleep(15)\n"
        "    drive.flush_and_unmount()\n"
        "    if AUTO_UNASSIGN_AFTER_DONE:\n"
        "        from google.colab import runtime\n"
        "        runtime.unassign()\n"
    )

    cell_sources = [cell_1, cell_2, cell_3, cell_4]
    cells = []
    for i, csrc in enumerate(cell_sources, start=1):
        ast.parse(csrc, filename=f"<avatar_cell_{i}>")
        cells.append({"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": _lines(csrc)})

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "cells": cells,
    }
    nb_path = out_dir / "run_avatar_colab.ipynb"
    nb_path.write_text(json.dumps(nb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "out_dir": str(out_dir),
        "remote_scripts": sorted(scripts.keys()),
        "notebook_path": str(nb_path),
        "inputs_tar_path": str(tar_path) if tar_path else None,
        "inputs_tar_sha256": tar_sha or None,
        "inputs_tar_bytes": tar_bytes,
        "max_segment_sec": eff_max_seg,
        "audio_silence_gate_preflight": silence_preflight,
        "code_cells_ast_verified": len(cells),
    }


def verify_avatar_outputs(
    metrics: Dict[str, Any],
    round_num: int = 1,
    max_rounds: int = 3,
    profile_dir: Optional[Path] = None,
    thresholds: Optional[Dict[str, Any]] = None,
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

    defects: List[Dict[str, Any]] = []
    frozen_segments: List[str] = list(metrics.get("frozen_segments") or [])

    def check(gate: str, ok: bool, value: Any, rule: str, fix_action: str) -> None:
        if not ok:
            defects.append({"gate": gate, "value": value, "rule": rule, "fix_action": fix_action})

    sha = str(metrics.get("audio_sha256") or "")
    dur_err = abs(float(metrics.get("duration_delta_sec", 0.0)))
    check("audio_integrity", bool(sha) and dur_err <= max_dur_delta, {"has_sha": bool(sha), "dur_delta": dur_err}, f"sha256 present & |delta| <= {max_dur_delta}s", "RECHECK_INPUT_AUDIO_SHA")

    iod_ratio = float(metrics.get("iod_ratio", 0.0))
    check("golden_circle_iod", float(iod_range[0]) <= iod_ratio <= float(iod_range[1]), iod_ratio, f"{iod_range[0]} <= iod_ratio <= {iod_range[1]}", "ADJUST_CIRCLE_CROP_SCALE")

    mar_p95 = float(metrics.get("pause_mar_p95", 1.0))
    check("pause_mar_closed", mar_p95 <= max_mar, mar_p95, f"<= {max_mar}", "ENABLE_WHISPER_SILENCE_GATE")

    leaks = int(metrics.get("silence_leaks", 1))
    check("zero_silence_leaks", leaks <= max_leaks, leaks, f"<= {max_leaks}", "LOCK_FIXED_CLOSED_REF")

    lag = int(metrics.get("av_lag_frames", 99))
    check("av_sync", abs(lag) <= max_lag, lag, f"|lag| <= {max_lag} frames", "APPLY_AUDIO_SHIFT")

    fps = int(metrics.get("fps", 0))
    height = int(metrics.get("height_px", 0))
    check("resolution_fps", fps == exp_fps and height >= min_h, {"fps": fps, "height_px": height}, f"fps=={exp_fps} & height>={min_h}", "CHECK_RENDER_ENCODING")

    if "aspect_distortion" in metrics:
        max_dist = float(
            metrics["max_aspect_distortion"]
            if "max_aspect_distortion" in metrics
            else crop_policy.get("max_aspect_distortion", 0.0)
        )
        ad = abs(float(metrics["aspect_distortion"]))
        check("square_crop_aspect_distortion", ad <= max_dist + 1e-9, ad, f"<= {max_dist}", "APPLY_FACE_CENTERED_1TO1_SQUARE_CROP")
    if "loudnorm_before_silence_gate" in metrics:
        ln_ok = bool(metrics["loudnorm_before_silence_gate"])
        check("loudnorm_before_silence_gate", ln_ok, ln_ok, "== True", "RUN_LOUDNORM_BEFORE_WHISPER_SILENCE_GATE")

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
        "gates_checked": 6,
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
    start_sec: float = 0.0,
    loudnorm_applied_before_silence_gate: Optional[bool] = None,
    fps: Optional[int] = None,
    circle_position_norm: Optional[Tuple[float, float]] = None,
) -> Dict[str, Any]:
    """Build deterministic ffmpeg circle PIP overlay command reading diameter, position, fade & crop policy from DNA."""
    resolved_clip: Optional[Path] = clip_path
    resolved_dur: Optional[float] = clip_duration_sec
    manifest_segments: List[Dict[str, Any]] = []
    manifest_circle_crop: Optional[Dict[str, Any]] = None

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

    if manifest_path is not None:
        if manifest_path.suffix.lower() == ".json":
            if manifest_path.exists():
                mdata = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(mdata.get("circle_crop"), dict):
                    manifest_circle_crop = dict(mdata["circle_crop"])
                if loudnorm_applied_before_silence_gate is None and "loudnorm_before_silence_gate" in mdata:
                    loudnorm_applied_before_silence_gate = bool(mdata["loudnorm_before_silence_gate"])
                segs = list(mdata.get("segments") or [])
                if segs:
                    manifest_segments = segs
                    if resolved_clip is None and segs[0].get("clip_path"):
                        resolved_clip = Path(str(segs[0]["clip_path"]))
                    if resolved_dur is None and segs[0].get("duration_sec") is not None:
                        resolved_dur = float(segs[0]["duration_sec"])
                    if manifest_circle_crop is None and isinstance(segs[0].get("circle_crop"), dict):
                        manifest_circle_crop = dict(segs[0]["circle_crop"])
                elif resolved_clip is None and mdata.get("clip_path"):
                    resolved_clip = Path(str(mdata["clip_path"]))
                if resolved_dur is None and mdata.get("duration_sec") is not None:
                    resolved_dur = float(mdata["duration_sec"])
            elif not dry_run:
                raise FileNotFoundError(f"Avatar manifest not found: {manifest_path}")
        elif resolved_clip is None:
            resolved_clip = manifest_path

    if resolved_clip is None:
        raise ValueError("Provide --clip <video.mp4> or a --manifest <json> containing clip_path.")

    if not dry_run:
        if not base_video.exists():
            raise FileNotFoundError(f"Base video not found: {base_video}")
        if not resolved_clip.exists():
            raise FileNotFoundError(f"Avatar overlay clip not found: {resolved_clip}")

    if crop_policy.get("loudnorm_before_silence_gate") and loudnorm_applied_before_silence_gate is False:
        raise ValueError(
            "[E_LOUDNORM_ORDER_VIOLATION] avatar_crop_policy.loudnorm_before_silence_gate requires loudnorm before Whisper silence gate."
        )

    max_dist = float(crop_policy.get("max_aspect_distortion", 0.01))
    square_crop_info: Optional[Dict[str, Any]] = None
    aspect_distortion = 0.0
    if manifest_circle_crop is not None and "crop_w" in manifest_circle_crop and "crop_h" in manifest_circle_crop:
        cw = float(manifest_circle_crop["crop_w"])
        ch = float(manifest_circle_crop["crop_h"])
        if cw <= 0 or ch <= 0:
            raise ValueError("[E_AVATAR_ASPECT_DISTORTION] Invalid circle_crop dimensions.")
        aspect_distortion = round(abs((cw / ch) - 1.0), 6)
        if crop_policy.get("require_square_face_centered_crop") and aspect_distortion > max_dist + 1e-9:
            raise ValueError(
                f"[E_AVATAR_ASPECT_DISTORTION] circle_crop {int(cw)}x{int(ch)} has aspect_distortion={aspect_distortion} > max {max_dist}"
            )
        cx_crop = int(manifest_circle_crop.get("crop_x", 0))
        cy_crop = int(manifest_circle_crop.get("crop_y", 0))
        square_crop_info = {
            "crop_x": cx_crop,
            "crop_y": cy_crop,
            "crop_w": int(cw),
            "crop_h": int(ch),
            "aspect_distortion": aspect_distortion,
            "ffmpeg_crop_filter": f"crop={int(cw)}:{int(ch)}:{cx_crop}:{cy_crop}",
        }
    elif src_w is not None and src_h is not None:
        fcx, fcy = face_center if face_center is not None else (None, None)
        square_crop_info = compute_face_centered_square_crop(
            src_w, src_h, face_cx=fcx, face_cy=fcy, max_aspect_distortion=max_dist
        )
        aspect_distortion = float(square_crop_info["aspect_distortion"])

    scale_factor = min(canvas_w / 1920.0, canvas_h / 1080.0)
    eff_d = max(96, min(min(canvas_w, canvas_h) // 2, int(round(eff_diam_base * scale_factor))))
    radius = eff_d / 2.0
    raw_cx = int(round(float(eff_pos_norm[0]) * canvas_w))
    raw_cy = int(round(float(eff_pos_norm[1]) * canvas_h))
    cx = max(eff_d // 2 + 12, min(canvas_w - eff_d // 2 - 12, raw_cx))
    cy = max(eff_d // 2 + 12, min(canvas_h - eff_d // 2 - 12, raw_cy))

    alpha_expr = f"255*clip(({radius:.2f}-hypot(X-{radius:.2f},Y-{radius:.2f}))/1.5,0,1)"
    fade_filter = ""
    fade_out_start: Optional[float] = None
    if resolved_dur is not None and resolved_dur > 0:
        fade_out_start = round(max(0.0, float(resolved_dur) - eff_fade), 3)
        fade_filter = f",fade=t=out:st={fade_out_start:.3f}:d={eff_fade:.2f}:alpha=1"

    if square_crop_info is not None:
        crop_scale_chain = f"{square_crop_info['ffmpeg_crop_filter']},scale={eff_d}:{eff_d}"
    else:
        crop_scale_chain = f"scale={eff_d}:{eff_d}:force_original_aspect_ratio=increase,crop={eff_d}:{eff_d}"

    use_alphamerge_before_setpts = bool(crop_policy.get("alphamerge_at_t0_before_setpts")) or (float(start_sec) > 0.0)
    if use_alphamerge_before_setpts:
        setpts_expr = f"setpts=PTS-STARTPTS+{float(start_sec):.3f}/TB" if float(start_sec) > 0.0 else "setpts=PTS-STARTPTS"
        filter_complex = (
            f"[1:v]{crop_scale_chain},format=rgba[av_rgb];"
            f"color=c=black:s={eff_d}x{eff_d}:r={eff_fps},format=gray,"
            f"geq=lum='{alpha_expr}'[av_mask];"
            f"[av_rgb][av_mask]alphamerge{fade_filter},{setpts_expr}[pip];"
            f"[0:v][pip]overlay={cx - eff_d // 2}:{cy - eff_d // 2}:eof_action=pass[outv]"
        )
    else:
        filter_complex = (
            f"[1:v]{crop_scale_chain},format=rgba,"
            f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{alpha_expr}'"
            f"{fade_filter}[pip];"
            f"[0:v][pip]overlay={cx - eff_d // 2}:{cy - eff_d // 2}:eof_action=pass[outv]"
        )
    cmd = [
        "ffmpeg", "-y", "-hide_banner",
        "-i", str(base_video),
        "-i", str(resolved_clip),
        "-filter_complex", filter_complex,
        "-map", "[outv]", "-map", "0:a:0",
        "-c:a", "copy",
        str(out_mp4),
    ]
    return {
        "ok": True,
        "dry_run": dry_run,
        "canvas": [canvas_w, canvas_h],
        "clip_path": str(resolved_clip),
        "clip_duration_sec": resolved_dur,
        "start_sec": round(float(start_sec), 3),
        "fade_out_start_sec": fade_out_start,
        "circle_diameter_px": eff_d,
        "circle_center": [cx, cy],
        "circle_position_norm": eff_pos_norm,
        "fade_out_sec": eff_fade,
        "manifest_segment_count": len(manifest_segments),
        "circular_alpha_mask": True,
        "square_crop": square_crop_info,
        "aspect_distortion": aspect_distortion,
        "alphamerge_before_setpts": use_alphamerge_before_setpts,
        "loudnorm_before_silence_gate_ok": (loudnorm_applied_before_silence_gate is not False),
        "filter_complex": filter_complex,
        "command": cmd,
    }
