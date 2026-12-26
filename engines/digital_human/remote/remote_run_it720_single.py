#!/usr/bin/env python3
"""Foreground single-chunk InfiniteTalk 14B 720P runner with 87f WAV tail-padding & exact trim-back."""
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
from typing import Any, Dict, Tuple

PIPELINE_VERSION = "v2.3_silence_gated"
SINGLE_CHUNK_MAX_FRAMES = 81
TARGET_PAD_FRAMES = 87


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_wav_duration_sec(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        return float(w.getnframes()) / float(max(1, sr))


def prepare_padded_speech_for_it720(
    in_wav: Path,
    out_wav: Path,
    frame_num: int = SINGLE_CHUNK_MAX_FRAMES,
    fps: int = 25,
    pad_frames: int = TARGET_PAD_FRAMES,
) -> Dict[str, Any]:
    """
    Tail-pad short WAV openings (<= frame_num) with digital silence to pad_frames
    to run cleanly in a single chunk.
    """
    with wave.open(str(in_wav), "rb") as w:
        n_ch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        n_frames = w.getnframes()
        raw = w.readframes(n_frames)

    orig_dur_sec = float(n_frames) / float(max(1, sr))
    orig_video_frames = max(1, int(math.ceil(orig_dur_sec * fps)))
    needs_pad = int(orig_dur_sec * fps) <= frame_num
    pad_samples = 0

    if needs_pad:
        target_samples = int(math.ceil(pad_frames * sr / float(fps)))
        if n_frames < target_samples:
            pad_samples = target_samples - n_frames

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wo:
        wo.setnchannels(n_ch)
        wo.setsampwidth(sw)
        wo.setframerate(sr)
        wo.writeframes(raw)
        if pad_samples > 0:
            wo.writeframes(b"\x00" * (pad_samples * n_ch * sw))

    padded_dur_sec = float(n_frames + pad_samples) / float(max(1, sr))
    return {
        "orig_duration_sec": round(orig_dur_sec, 4),
        "orig_video_frames": orig_video_frames,
        "frame_num": frame_num,
        "padded_for_single_chunk": pad_samples > 0,
        "padded_duration_sec": round(padded_dur_sec, 4),
        "padded_video_frames": int(round(padded_dur_sec * fps)),
        "pad_samples_added": pad_samples,
        "out_wav": str(out_wav),
    }


def trim_and_remux_original_audio(
    generated_mp4: Path,
    original_audio_wav: Path,
    output_mp4: Path,
    exact_dur_sec: float,
) -> None:
    """Trim padding and encode the original WAV losslessly into the MP4 container."""
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_mp4.with_suffix(".tmp.mp4")
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(generated_mp4),
        "-i", str(original_audio_wav),
        "-t", f"{exact_dur_sec:.4f}",
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "alac", "-movflags", "+faststart",
        str(tmp_out),
    ]
    subprocess.run(cmd, check=True)
    os.replace(tmp_out, output_mp4)


def run_it720_single(
    image_path: Path,
    audio_wav: Path,
    out_mp4: Path,
    meta_json: Path,
    generator_cmd: str = "",
    fps: int = 25,
    frame_num: int = SINGLE_CHUNK_MAX_FRAMES,
    pad_frames: int = TARGET_PAD_FRAMES,
) -> Dict[str, Any]:
    os.environ["TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD"] = "1"
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    padded_wav = out_mp4.with_suffix(".padded.wav")
    pad_info = prepare_padded_speech_for_it720(audio_wav, padded_wav, frame_num=frame_num, fps=fps, pad_frames=pad_frames)
    raw_mp4 = out_mp4.with_suffix(".raw_padded.mp4")

    if not generator_cmd:
        raise RuntimeError(
            "Provide --generator-cmd pointing to your local InfiniteTalk 14B inference script "
            "(accepts --image, --audio, --output, --frame_num)."
        )
    if raw_mp4.exists() or out_mp4.exists():
        raise ValueError("Use a fresh output directory for each render")
    cmd = shlex.split(generator_cmd) + [
        "--image", str(image_path),
        "--audio", str(padded_wav),
        "--output", str(raw_mp4),
        "--frame_num", str(frame_num),
        "--max_frames_num", str(frame_num),
    ]
    subprocess.run(cmd, check=True)
    if not raw_mp4.is_file() or not raw_mp4.stat().st_size:
        raise RuntimeError("InfiniteTalk produced no video")
    trim_and_remux_original_audio(raw_mp4, audio_wav, out_mp4, pad_info["orig_duration_sec"])

    audio_sha = sha256_file(audio_wav)
    image_sha = sha256_file(image_path)
    meta = {
        "pipeline_version": PIPELINE_VERSION,
        "engine": "infinitetalk_14b_720p_single_chunk",
        "audio_sha256": audio_sha,
        "image_sha256": image_sha,
        "pad_info": pad_info,
        "output_mp4": str(out_mp4),
        "output_sha256": sha256_file(out_mp4),
    }
    meta_json.parent.mkdir(parents=True, exist_ok=True)
    tmp_meta = meta_json.with_suffix(".json.tmp")
    tmp_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_meta, meta_json)
    return meta


def main() -> int:
    p = argparse.ArgumentParser(description="InfiniteTalk 14B 720P single-chunk runner")
    p.add_argument("--image", required=True)
    p.add_argument("--audio", required=True)
    p.add_argument("--out-mp4", required=True)
    p.add_argument("--meta-json", required=True)
    p.add_argument("--generator-cmd", default="")
    p.add_argument("--fps", type=int, default=int(os.environ.get("OCS_AVATAR_FPS", "25")))
    p.add_argument("--frame-num", type=int, default=int(os.environ.get("OCS_IT720_FRAME_NUM", str(SINGLE_CHUNK_MAX_FRAMES))))
    p.add_argument("--pad-frames", type=int, default=int(os.environ.get("OCS_IT720_PAD_FRAMES", str(TARGET_PAD_FRAMES))))
    args = p.parse_args()
    meta = run_it720_single(
        Path(args.image),
        Path(args.audio),
        Path(args.out_mp4),
        Path(args.meta_json),
        generator_cmd=args.generator_cmd,
        fps=args.fps,
        frame_num=args.frame_num,
        pad_frames=args.pad_frames,
    )
    print(json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
