"""v2.3 digital human planner, 87f single-chunk padder, Colab packer, 6-gate QA & ffmpeg overlay."""
from __future__ import annotations

import ast
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

PIPELINE_VERSION = "v2.3_silence_gated"
FPS = 25
IT720_CHUNK_LIMIT = 81
IT720_PAD_FRAMES = 87


def _resolve_profile_paths(profile_dir: Path) -> tuple[Path, Path]:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p, p.parent / "private"
    return p / "public", p / "private"


def prepare_padded_speech_for_it720(orig_duration_sec: float, fps: int = FPS) -> Dict[str, Any]:
    """
    Tail-pad short openings (<= 81f) with silence to 87f (> 81f) so InfiniteTalk 14B 720P
    runs cleanly inside a single chunk, then trim back to exact original duration & remux original audio.
    """
    if orig_duration_sec <= 0:
        raise ValueError("orig_duration_sec must be > 0")
    orig_frames = int(math.ceil(orig_duration_sec * fps))
    needs_pad = orig_frames <= IT720_CHUNK_LIMIT
    padded_frames = IT720_PAD_FRAMES if needs_pad else orig_frames
    pad_frames_added = max(0, padded_frames - orig_frames)
    return {
        "orig_duration_sec": round(orig_duration_sec, 4),
        "orig_frames": orig_frames,
        "chunk_limit_frames": IT720_CHUNK_LIMIT,
        "needs_pad": needs_pad,
        "padded_frames": padded_frames,
        "pad_frames_added": pad_frames_added,
        "pad_sec_added": round(pad_frames_added / float(fps), 4),
        "trim_back_sec": round(orig_duration_sec, 4),
    }


def plan_avatar(
    profile_dir: Path,
    total_duration_sec: float,
    shotlist_path: Optional[Path] = None,
    requested_full_open_sec: Optional[float] = None,
    request_manual_circle: bool = False,
    enable_silent_listen: bool = False,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    pub, priv = _resolve_profile_paths(profile_dir)
    eg = json.loads((pub / "edit_grammar.json").read_text(encoding="utf-8"))
    prof = json.loads((pub / "profile.json").read_text(encoding="utf-8"))
    ap = eg["avatar_policy"]
    mode = str(ap["mode"])
    max_ratio = float(ap.get("max_ratio", 0.0))

    # Optional private registry metadata (never contains weights in repo)
    registry_fp = priv / "avatar" / "avatar_registry.json"
    has_registry = registry_fp.exists()

    if mode == "none":
        if (requested_full_open_sec and requested_full_open_sec > 0) or request_manual_circle or enable_silent_listen:
            raise ValueError("[E_AVATAR_DISABLED_IN_PROFILE] edit_grammar.avatar_policy.mode == 'none' forbids avatar segments.")
        plan = {
            "schema_version": "1.0",
            "pipeline_version": PIPELINE_VERSION,
            "profile_id": prof["profile_id"],
            "avatar_mode": "none",
            "total_duration_sec": round(total_duration_sec, 3),
            "avatar_duration_sec": 0.0,
            "avatar_ratio": 0.0,
            "max_ratio": 0.0,
            "silent_listen_enabled": False,
            "registry_loaded": has_registry,
            "segments": [],
        }
        if out_path is not None:
            out_path = out_path.resolve()
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return plan

    if enable_silent_listen and not ap.get("silent_listen_enabled", False):
        raise ValueError("[E_SILENT_LISTEN_DISABLED] silent_listen_enabled is false in edit_grammar.")

    max_open = float(ap.get("fullscreen_open_max_sec", 3.5))
    open_sec = float(requested_full_open_sec if requested_full_open_sec is not None else ap.get("fullscreen_open_sec", 2.5))
    if mode == "hybrid_restrained" and open_sec > max_open:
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
                if dur > max_open:
                    raise ValueError(f"[E_FULL_OPEN_TOO_LONG] {s['shot_id']}: {dur:.2f}s > {max_open:.2f}s")
                pad_info = prepare_padded_speech_for_it720(dur)
                segments.append({
                    "id": f"AV_{len(segments) + 1:02d}",
                    "role": "full_open",
                    "t_start": round(ts, 3),
                    "t_end": round(ts + dur, 3),
                    "duration_sec": round(dur, 3),
                    "engine": "infinitetalk_14b_720p_single_chunk",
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
                    "engine": "musetalk15_v23_circle_pip",
                    "pad_to_frames": None,
                    "trim_back_sec": None,
                })
    else:
        if mode == "hybrid_restrained" and open_sec > 0:
            pad_info = prepare_padded_speech_for_it720(open_sec)
            segments.append({
                "id": "AV_01",
                "role": "full_open",
                "t_start": 0.0,
                "t_end": round(open_sec, 3),
                "duration_sec": round(open_sec, 3),
                "engine": "infinitetalk_14b_720p_single_chunk",
                "pad_to_frames": pad_info["padded_frames"],
                "trim_back_sec": pad_info["trim_back_sec"],
            })
        if ap.get("circle_pip_enabled"):
            budget_left = max(0.0, total_duration_sec * float(ap.get("target_ratio", 0.10)) - sum(s["duration_sec"] for s in segments))
            if budget_left >= 3.0:
                c_dur = round(min(6.0, budget_left), 3)
                c_start = round(total_duration_sec * 0.5, 3)
                segments.append({
                    "id": f"AV_{len(segments) + 1:02d}",
                    "role": "round_corner",
                    "t_start": c_start,
                    "t_end": round(c_start + c_dur, 3),
                    "duration_sec": c_dur,
                    "engine": "musetalk15_v23_circle_pip",
                    "pad_to_frames": None,
                    "trim_back_sec": None,
                })

    av_dur = round(sum(s["duration_sec"] for s in segments), 3)
    av_ratio = round(av_dur / max(0.001, total_duration_sec), 4)
    if av_ratio > max_ratio + 1e-6:
        raise ValueError(f"[E_AVATAR_RATIO_TOO_HIGH] avatar_ratio={av_ratio:.3f} > max_ratio={max_ratio:.3f}")

    plan = {
        "schema_version": "1.0",
        "pipeline_version": PIPELINE_VERSION,
        "profile_id": prof["profile_id"],
        "avatar_mode": mode,
        "total_duration_sec": round(total_duration_sec, 3),
        "avatar_duration_sec": av_dur,
        "avatar_ratio": av_ratio,
        "max_ratio": max_ratio,
        "silent_listen_enabled": bool(enable_silent_listen),
        "registry_loaded": has_registry,
        "segments": segments,
    }
    if out_path is not None:
        out_path = out_path.resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return plan


def _remote_scripts() -> Dict[str, str]:
    return {
        "remote_setup_it720.py": (
            "import json\n"
            "def describe():\n"
            "    return {'engine': 'InfiniteTalk 14B 720P + FusionX 8-step LoRA', 'requires_vram_gb': 72}\n"
            "if __name__ == '__main__':\n"
            "    print(json.dumps(describe()))\n"
        ),
        "remote_run_it720_single.py": (
            "import math, json\n"
            "IT720_CHUNK_LIMIT = 81\n"
            "IT720_PAD_FRAMES = 87\n"
            "def prepare_padded_speech_for_it720(orig_dur_sec: float, fps: int = 25):\n"
            "    orig_frames = int(math.ceil(orig_dur_sec * fps))\n"
            "    padded = IT720_PAD_FRAMES if orig_frames <= IT720_CHUNK_LIMIT else orig_frames\n"
            "    assert padded > IT720_CHUNK_LIMIT or orig_frames > IT720_CHUNK_LIMIT\n"
            "    return {'orig_frames': orig_frames, 'padded_frames': padded, 'trim_back_sec': orig_dur_sec}\n"
            "if __name__ == '__main__':\n"
            "    print(json.dumps(prepare_padded_speech_for_it720(2.5)))\n"
        ),
        "remote_setup_mt15_base.py": (
            "import importlib, os, subprocess, sys, json\n"
            "def setup_deps(install: bool = False):\n"
            "    if install:\n"
            "        subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'transformers', 'diffusers', 'einops', 'hf_transfer'], check=True)\n"
            "    try:\n"
            "        importlib.import_module('hf_transfer')\n"
            "        os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '1'\n"
            "        fast = True\n"
            "    except Exception:\n"
            "        os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '0'\n"
            "        fast = False\n"
            "    return {'hf_transfer_enabled': fast}\n"
            "if __name__ == '__main__':\n"
            "    print(json.dumps(setup_deps(False)))\n"
        ),
        "remote_run_mt15_v23.py": (
            "import os, json\n"
            "os.environ['TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD'] = '1'\n"
            "V23_CONTRACT = {\n"
            "    'ref_strategy': 'fixed_closed_ref',\n"
            "    'whisper_silence_gate_dbfs': -35.0,\n"
            "    'zero_pad_sec': 2.0,\n"
            "    'min_silence_run_frames': 2,\n"
            "    'edge_enter_weight': 0.65,\n"
            "    'edge_exit_weight': 0.50,\n"
            "    'audio_shift_frames': -1,\n"
            "    'allow_pingpong': False,\n"
            "    'weights_only': False,\n"
            "}\n"
            "if __name__ == '__main__':\n"
            "    print(json.dumps(V23_CONTRACT))\n"
        ),
    }


def pack_avatar_bundle(plan_path: Path, out_dir: Path) -> Dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    out_dir = out_dir.resolve()
    remote_dir = out_dir / "remote"
    remote_dir.mkdir(parents=True, exist_ok=True)

    scripts = _remote_scripts()
    for fname, src in scripts.items():
        ast.parse(src, filename=fname)
        (remote_dir / fname).write_text(src, encoding="utf-8")

    # Build AST-verified Drive-persistent Colab Notebook (0 files.download, 0 cv2.addWeighted)
    def _lines(t: str) -> List[str]:
        ls = t.strip("\n").splitlines()
        return [l + "\n" for l in ls[:-1]] + ([ls[-1]] if ls else [])

    cell_sources = [
        "import os, json, time\nfrom pathlib import Path\nfrom google.colab import drive\n"
        "os.environ['TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD'] = '1'\n"
        "drive.mount('/content/drive')\n"
        f"PLAN_PROFILE = {json.dumps(plan['profile_id'])}\n"
        f"AVATAR_MODE = {json.dumps(plan['avatar_mode'])}\n"
        "print(json.dumps({'status': 'mounted', 'profile': PLAN_PROFILE, 'mode': AVATAR_MODE}))\n",
        "import importlib, os\n"
        "try:\n    importlib.import_module('hf_transfer')\n    os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '1'\n"
        "except Exception:\n    os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '0'\n"
        "V23_CONFIG = {'ref_strategy': 'fixed_closed_ref', 'silence_gate_dbfs': -35.0, 'audio_shift_frames': -1, 'allow_pingpong': False, 'it720_pad_frames': 87, 'weights_only': False}\n"
        "print(V23_CONFIG)\n",
        "try:\n    print('Run remote scripts from ./remote/ and persist outputs atomically to Drive.')\n"
        "finally:\n    os.sync()\n    time.sleep(15)\n    drive.flush_and_unmount()\n"
        "    from google.colab import runtime\n    runtime.unassign()\n",
    ]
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
        "code_cells_ast_verified": len(cells),
    }


def verify_avatar_outputs(
    metrics: Dict[str, Any],
    round_num: int = 1,
    max_rounds: int = 3,
) -> Dict[str, Any]:
    """Run all 6 executable digital human QA gates + 3-layer repair_feedback.json."""
    defects: List[Dict[str, Any]] = []
    frozen_segments: List[str] = list(metrics.get("frozen_segments") or [])

    def check(gate: str, ok: bool, value: Any, rule: str, fix_action: str) -> None:
        if not ok:
            defects.append({"gate": gate, "value": value, "rule": rule, "fix_action": fix_action})

    # 1. Non-empty audio_sha256 & duration match
    sha = str(metrics.get("audio_sha256") or "")
    dur_err = abs(float(metrics.get("duration_delta_sec", 0.0)))
    check("audio_integrity", bool(sha) and dur_err <= 0.12, {"has_sha": bool(sha), "dur_delta": dur_err}, "sha256 present & |delta| <= 0.12s", "RECHECK_INPUT_AUDIO_SHA")

    # 2. Golden circle framing iod/252 in [0.16, 0.21]
    iod_ratio = float(metrics.get("iod_ratio", 0.0))
    check("golden_circle_iod", 0.16 <= iod_ratio <= 0.21, iod_ratio, "0.16 <= iod/252 <= 0.21", "ADJUST_CIRCLE_CROP_SCALE")

    # 3. Pause MAR p95 <= 0.12
    mar_p95 = float(metrics.get("pause_mar_p95", 1.0))
    check("pause_mar_closed", mar_p95 <= 0.12, mar_p95, "<= 0.12", "ENABLE_WHISPER_MINUS35_SILENCE_GATE")

    # 4. Zero closed-mouth leaks
    leaks = int(metrics.get("silence_leaks", 1))
    check("zero_silence_leaks", leaks == 0, leaks, "== 0", "LOCK_FIXED_CLOSED_REF")

    # 5. AV sync == 0
    lag = int(metrics.get("av_lag_frames", 99))
    check("av_sync", abs(lag) == 0, lag, "== 0 frames", "APPLY_MINUS1F_AUDIO_SHIFT")

    # 6. Resolution & FPS
    fps = int(metrics.get("fps", 0))
    height = int(metrics.get("height_px", 0))
    check("resolution_fps", fps == 25 and height >= 704, {"fps": fps, "height_px": height}, "fps==25 & height>=704", "CHECK_RENDER_ENCODING")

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
    manifest_path: Path,
    out_mp4: Path,
    canvas_w: int = 1920,
    canvas_h: int = 1080,
    diameter_px: int = 252,
    fade_sec: float = 0.24,
    dry_run: bool = True,
) -> Dict[str, Any]:
    # Scale circle proportionally and clamp cleanly for non-1080p canvases
    scale_factor = min(canvas_w / 1920.0, canvas_h / 1080.0)
    eff_d = max(96, min(min(canvas_w, canvas_h) // 2, int(round(diameter_px * scale_factor))))
    cx = max(eff_d // 2 + 12, int(round(176 * scale_factor)))
    cy = min(canvas_h - eff_d // 2 - 12, int(round(768 * scale_factor)))

    filter_complex = (
        f"[1:v]scale={eff_d}:{eff_d}:force_original_aspect_ratio=increase,"
        f"crop={eff_d}:{eff_d},fade=t=out:st=2.0:d={fade_sec:.2f}:alpha=1[pip];"
        f"[0:v][pip]overlay={cx - eff_d // 2}:{cy - eff_d // 2}:eof_action=pass[outv]"
    )
    cmd = [
        "ffmpeg", "-y", "-hide_banner",
        "-i", str(base_video),
        "-i", str(manifest_path),
        "-filter_complex", filter_complex,
        "-map", "[outv]", "-map", "0:a",
        "-c:a", "copy",
        str(out_mp4),
    ]
    return {
        "ok": True,
        "dry_run": dry_run,
        "canvas": [canvas_w, canvas_h],
        "circle_diameter_px": eff_d,
        "circle_center": [cx, cy],
        "fade_out_sec": fade_sec,
        "filter_complex": filter_complex,
        "command": cmd,
    }
