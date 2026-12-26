"""Synthetic reference frames, audio and measured avatar clips."""
from __future__ import annotations

import hashlib
import json
import subprocess
import wave
from pathlib import Path

from engines.video_editing.src.master_checks import media_duration


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_inputs(plan_path, folder):
    (folder / "images").mkdir(parents=True, exist_ok=True)
    (folder / "audio").mkdir(exist_ok=True)
    png = subprocess.check_output(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=32x32",
                                   "-frames:v", "1", "-threads", "1", "-f", "image2pipe", "-c:v", "png", "-"])
    for item in json.loads(plan_path.read_text(encoding="utf-8"))["segments"]:
        sid = item["id"]
        (folder / "images" / (sid + "_ref.png")).write_bytes(png)
        with wave.open(str(folder / "audio" / (sid + ".wav")), "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            f.writeframes(bytes(2 * round(item["duration_sec"] * 16000)))
    return folder


def measured_segment(plan_path, folder):
    make_inputs(plan_path, folder)
    segment = json.loads(plan_path.read_text(encoding="utf-8"))["segments"][0]
    audio = folder / "audio" / (segment["id"] + ".wav")
    video = folder / "rendered.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=teal:s=128x704:r=25:d={segment['duration_sec']}", "-c:v", "mpeg4", str(video)], check=True)
    delta = abs(media_duration(video, "v:0") - media_duration(audio, "a:0"))
    return audio, video, dict(
        segment_id=segment["id"], plan_sha256=digest(plan_path), audio_sha256=digest(audio),
        video_sha256=digest(video), duration_delta_sec=delta, iod_ratio=0.18, pause_mar_p95=0.07,
        silence_leaks=0, av_lag_frames=0, fps=25, height_px=704, aspect_distortion=0,
        loudnorm_before_silence_gate=True, alphamerge_at_t0_before_setpts=True,
    )
