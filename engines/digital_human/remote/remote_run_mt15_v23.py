#!/usr/bin/env python3
"""MuseTalk 1.5 v2.3 circle PIP runner (fixed_closed_ref + Whisper -35 dBFS gate + -1f shift)."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shlex
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

PIPELINE_VERSION = "v2.3_silence_gated"
DEFAULT_SILENCE_GATE_DBFS = -35.0
DEFAULT_MIN_SILENCE_FRAMES = 2
DEFAULT_EDGE_ENTER_WEIGHT = 0.65
DEFAULT_EDGE_EXIT_WEIGHT = 0.50
DEFAULT_AUDIO_SHIFT_FRAMES = -1
ZERO_WHISPER_PAD_SEC = 2.0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_wav_mono_float(audio_path: Path) -> Tuple[List[float], int]:
    with wave.open(str(audio_path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        raw = w.readframes(w.getnframes())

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
        raise ValueError(f"Unsupported WAV sample width: {sw * 8}-bit")

    frames = len(ints) // max(1, ch)
    mono = [sum(ints[f * ch + c] for c in range(ch)) / (ch * scale) for f in range(frames)]
    return mono, sr


def select_fixed_closed_ref(frame_mars: Sequence[float]) -> int:
    """Pick the frame index with minimum MAR (closed mouth) to prevent open-mouth reference leakage."""
    if not frame_mars:
        raise ValueError("frame_mars must be non-empty")
    return min(range(len(frame_mars)), key=lambda i: float(frame_mars[i]))


def shift_whisper_chunks(chunks: Sequence[Any], shift_frames: int = DEFAULT_AUDIO_SHIFT_FRAMES) -> List[Any]:
    """Shift Whisper feature sequence by frames (negative = lips lead audio, e.g. -1 = -40ms)."""
    n = len(chunks)
    if n == 0 or shift_frames == 0:
        return list(chunks)
    return [chunks[max(0, min(n - 1, i - shift_frames))] for i in range(n)]


def compute_silence_gate_weights(
    audio_path: Path,
    n_frames: int,
    fps: float = 25.0,
    threshold_dbfs: float = DEFAULT_SILENCE_GATE_DBFS,
    min_run_frames: int = DEFAULT_MIN_SILENCE_FRAMES,
    edge_enter_weight: float = DEFAULT_EDGE_ENTER_WEIGHT,
    edge_exit_weight: float = DEFAULT_EDGE_EXIT_WEIGHT,
) -> Tuple[List[float], List[Dict[str, Any]]]:
    """
    Per-frame Whisper silence feature gate weights (v2.3):
      - interior silence frames: w = 1.0
      - silence entry edge adjacent to prior speech: w = 0.65
      - silence exit edge adjacent to next speech: w = 0.50
      - active speech frames: w = 0.0
    """
    if n_frames <= 0:
        return [], []
    audio, sr = _read_wav_mono_float(audio_path)
    dbs: List[float] = []
    for i in range(n_frames):
        s0 = int(round(i * sr / float(fps)))
        s1 = min(len(audio), int(round((i + 1) * sr / float(fps))))
        if s1 <= s0:
            dbs.append(-120.0)
        else:
            seg = audio[s0:s1]
            rms = math.sqrt(sum(x * x for x in seg) / len(seg))
            dbs.append(20.0 * math.log10(max(rms, 1e-6)))

    raw_sil = [d < threshold_dbfs for d in dbs]
    keep_sil = [False] * n_frames
    runs: List[Dict[str, Any]] = []
    i = 0
    while i < n_frames:
        if raw_sil[i]:
            j = i
            while j < n_frames and raw_sil[j]:
                j += 1
            if (j - i) >= min_run_frames:
                for k in range(i, j):
                    keep_sil[k] = True
                runs.append({
                    "start_frame": i,
                    "end_frame": j - 1,
                    "n_frames": j - i,
                    "min_dbfs": round(min(dbs[i:j]), 2),
                })
            i = j
        else:
            i += 1

    weights = [0.0] * n_frames
    for r in runs:
        s, e = r["start_frame"], r["end_frame"]
        for k in range(s, e + 1):
            weights[k] = 1.0
        if s > 0 and not keep_sil[s - 1]:
            weights[s] = float(edge_enter_weight)
        if e + 1 < n_frames and not keep_sil[e + 1]:
            weights[e] = float(edge_exit_weight)
    return weights, runs


def apply_silence_feature_gate(
    whisper_chunks: Sequence[Sequence[float]],
    zero_whisper_chunk: Sequence[float],
    weights: Sequence[float],
) -> List[List[float]]:
    """Blend each Whisper feature vector toward the 2.0s zero-audio center chunk by weights[i]."""
    if len(whisper_chunks) != len(weights):
        raise ValueError(f"weights length {len(weights)} != chunks length {len(whisper_chunks)}")
    out: List[List[float]] = []
    for ch, w in zip(whisper_chunks, weights):
        wf = max(0.0, min(1.0, float(w)))
        out.append([(1.0 - wf) * float(a) + wf * float(b) for a, b in zip(ch, zero_whisper_chunk)])
    return out


def is_resume_cache_valid(meta_path: Path, expected_audio_sha: str, expected_unet_sha: str = "") -> bool:
    if not meta_path.exists():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return False
    if meta.get("pipeline_version") != PIPELINE_VERSION:
        return False
    if meta.get("ref_mode") != "fixed_closed_ref":
        return False
    if int(meta.get("audio_shift_frames", 99)) != DEFAULT_AUDIO_SHIFT_FRAMES:
        return False
    if float(meta.get("silence_gate_dbfs", 0.0)) != DEFAULT_SILENCE_GATE_DBFS:
        return False
    if meta.get("audio_sha256") != expected_audio_sha:
        return False
    if expected_unet_sha and meta.get("unet_sha256") != expected_unet_sha:
        return False
    return True


def build_v23_runtime_manifest(
    audio_wav: Path,
    fps: float = 25.0,
    unet_sha256: str = "",
    silence_gate_dbfs: float = DEFAULT_SILENCE_GATE_DBFS,
    min_silence_frames: int = DEFAULT_MIN_SILENCE_FRAMES,
    edge_enter_weight: float = DEFAULT_EDGE_ENTER_WEIGHT,
    edge_exit_weight: float = DEFAULT_EDGE_EXIT_WEIGHT,
    audio_shift_frames: int = DEFAULT_AUDIO_SHIFT_FRAMES,
    zero_whisper_pad_sec: float = ZERO_WHISPER_PAD_SEC,
    pipeline_version: str = PIPELINE_VERSION,
) -> Dict[str, Any]:
    os.environ["TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD"] = "1"
    audio, sr = _read_wav_mono_float(audio_wav)
    n_frames = max(1, int(round(len(audio) / float(max(1, sr)) * fps)))
    weights, runs = compute_silence_gate_weights(
        audio_wav,
        n_frames=n_frames,
        fps=fps,
        threshold_dbfs=silence_gate_dbfs,
        min_run_frames=min_silence_frames,
        edge_enter_weight=edge_enter_weight,
        edge_exit_weight=edge_exit_weight,
    )
    return {
        "pipeline_version": pipeline_version,
        "ref_mode": "fixed_closed_ref",
        "zero_liveportrait": True,
        "soft_gate": False,
        "allow_pingpong": False,
        "silence_gate_dbfs": silence_gate_dbfs,
        "zero_whisper_pad_sec": zero_whisper_pad_sec,
        "min_silence_run_frames": min_silence_frames,
        "edge_enter_weight": edge_enter_weight,
        "edge_exit_weight": edge_exit_weight,
        "audio_shift_frames": audio_shift_frames,
        "weights_only": False,
        "audio_sha256": sha256_file(audio_wav),
        "unet_sha256": unet_sha256,
        "n_frames": n_frames,
        "silence_runs": runs,
        "gate_weights": weights,
    }


def main() -> int:
    p = argparse.ArgumentParser(description="MuseTalk 1.5 v2.3 silence-gated circle runner")
    p.add_argument("--audio", required=True)
    p.add_argument("--meta-out", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--unet", required=True)
    p.add_argument("--unet-sha256", required=True)
    p.add_argument("--generator-cmd", required=True)
    p.add_argument("--out-mp4", required=True)
    p.add_argument("--fps", type=float, default=float(os.environ.get("OCS_AVATAR_FPS", "25.0")))
    p.add_argument("--silence-gate-dbfs", type=float, default=float(os.environ.get("OCS_SILENCE_GATE_DBFS", str(DEFAULT_SILENCE_GATE_DBFS))))
    p.add_argument("--min-silence-frames", type=int, default=int(os.environ.get("OCS_MIN_SILENCE_FRAMES", str(DEFAULT_MIN_SILENCE_FRAMES))))
    p.add_argument("--edge-enter-weight", type=float, default=float(os.environ.get("OCS_EDGE_ENTER_WEIGHT", str(DEFAULT_EDGE_ENTER_WEIGHT))))
    p.add_argument("--edge-exit-weight", type=float, default=float(os.environ.get("OCS_EDGE_EXIT_WEIGHT", str(DEFAULT_EDGE_EXIT_WEIGHT))))
    p.add_argument("--audio-shift-frames", type=int, default=int(os.environ.get("OCS_AUDIO_SHIFT_FRAMES", str(DEFAULT_AUDIO_SHIFT_FRAMES))))
    p.add_argument("--zero-whisper-pad-sec", type=float, default=float(os.environ.get("OCS_ZERO_WHISPER_PAD_SEC", str(ZERO_WHISPER_PAD_SEC))))
    p.add_argument("--pipeline-version", default=os.environ.get("OCS_PIPELINE_VERSION", PIPELINE_VERSION))
    args = p.parse_args()
    image, weight, output = Path(args.image), Path(args.unet), Path(args.out_mp4)
    if not weight.is_file() or not weight.stat().st_size or sha256_file(weight) != args.unet_sha256:
        raise ValueError("Invalid or missing UNet weight")
    if not image.is_file() or not image.stat().st_size or not args.generator_cmd.strip():
        raise ValueError("A reference image and a MuseTalk rendering adapter are required")
    if output.exists() or output.is_symlink():
        raise ValueError("Use a fresh output directory for each render")
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest = build_v23_runtime_manifest(
        Path(args.audio),
        fps=args.fps,
        unet_sha256=args.unet_sha256,
        silence_gate_dbfs=args.silence_gate_dbfs,
        min_silence_frames=args.min_silence_frames,
        edge_enter_weight=args.edge_enter_weight,
        edge_exit_weight=args.edge_exit_weight,
        audio_shift_frames=args.audio_shift_frames,
        zero_whisper_pad_sec=args.zero_whisper_pad_sec,
        pipeline_version=args.pipeline_version,
    )
    gate_file = output.with_suffix(".gate.json")
    gate_file.write_text(json.dumps(manifest, allow_nan=False), encoding="utf-8")
    cmd = shlex.split(args.generator_cmd) + [
        "--image", str(image), "--audio", args.audio, "--unet", str(weight),
        "--gate-json", str(gate_file), "--output", str(output), "--fps", str(args.fps),
    ]
    subprocess.run(cmd, check=True)
    if output.is_symlink() or not output.is_file() or not output.stat().st_size:
        raise RuntimeError("MuseTalk adapter produced no video")
    proc = subprocess.run([
        "ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
        "-show_entries", "stream=duration,nb_read_frames", "-of", "json", str(output),
    ], capture_output=True, text=True, check=True)
    streams = json.loads(proc.stdout)["streams"]
    if (not streams or abs(int(streams[0]["nb_read_frames"]) - manifest["n_frames"]) > 1
            or not math.isclose(float(streams[0]["duration"]), manifest["n_frames"] / args.fps, abs_tol=1 / args.fps)):
        raise ValueError("MuseTalk video does not cover its planned interval")
    manifest.update(image_sha256=sha256_file(image), output_sha256=sha256_file(output),
                    output_mp4=str(output), duration_sec=float(streams[0]["duration"]))
    mp = Path(args.meta_out)
    mp.parent.mkdir(parents=True, exist_ok=True)
    tmp = mp.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, mp)
    print(json.dumps({"ok": True, "n_frames": manifest["n_frames"], "silence_runs": len(manifest["silence_runs"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
