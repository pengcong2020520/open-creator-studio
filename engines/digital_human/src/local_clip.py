"""Adapt one permitted local video excerpt to one pinned WAV. No face generation."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import wave
from fractions import Fraction
from pathlib import Path

from .digital_human import PIPELINE_VERSION, _inspect_wav_silence_gate, compute_face_centered_square_crop


def version() -> str:
    missing = [tool for tool in ("ffmpeg", "ffprobe") if not shutil.which(tool)]
    if missing:
        raise ValueError("缺少本地片段适配工具 " + ", ".join(missing))
    tool = subprocess.run(["ffmpeg", "-version"], env={"PATH": os.environ["PATH"]},
                          check=True, timeout=10, capture_output=True)
    return f"clip@1/{PIPELINE_VERSION}/" + tool.stdout.decode().split()[2]


def adapt(source: Path, audio: Path, selection: dict, size: list, output: Path) -> dict:
    """Keep the selected picture only and preserve the exact PCM track, including its tail."""
    start, end = selection["source_ms"]
    filters = ["setpts=PTS-STARTPTS"]
    if selection["layout"] == "square":
        crop = compute_face_centered_square_crop(*size)
        filters.append(crop["ffmpeg_crop_filter"])
        size = [crop["crop_w"], crop["crop_h"]]
    elif selection["layout"] != "full":
        raise ValueError("片段适配只支持原构图或居中方形")
    common = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file"]
    env = {"HOME": str(output.parent), "TMPDIR": str(output.parent), "PATH": os.environ["PATH"]}
    options = dict(cwd=output.parent, env=env, capture_output=True, check=True, timeout=120)
    subprocess.run([*common, "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi",
                    "-ss", f"{start / 1000:.3f}", "-t", f"{(end - start) / 1000:.3f}", "-i", source,
                    "-f", "wav", "-i", audio, "-map", "0:v:0", "-map", "1:a:0",
                    "-map_metadata", "-1", "-map_chapters", "-1", "-vf", ",".join(filters),
                    "-c:v", "libx264", "-c:a", "copy", "-n", output], **options)
    probe = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-count_frames",
                            "-show_entries", "stream=codec_type,width,height,duration,start_time,"
                            "avg_frame_rate,nb_read_frames", "-of", "json", output], **options)
    video, track = json.loads(probe.stdout)["streams"]
    if (video["codec_type"] != "video" or track["codec_type"] != "audio"
            or [video["width"], video["height"]] != size
            or any(float(s["start_time"]) != 0 for s in (video, track))
            or int(video["nb_read_frames"]) < 1 or video["avg_frame_rate"] in ("0", "0/0")):
        raise ValueError("出镜片段的尺寸、帧数或起点有误")
    try:
        fps = float(Fraction(video["avg_frame_rate"]))
    except ZeroDivisionError as exc:
        raise ValueError("无法核对出镜帧率") from exc
    duration = round(float(video["duration"]) * 1000)
    if (fps <= 0 or abs(duration - (end - start)) > 1000 / fps
            or round(float(track["duration"]) * 1000) != end - start):
        raise ValueError("画面与最终句音时长不符，保留原件")
    with wave.open(str(audio), "rb") as wav:
        pcm = wav.readframes(wav.getnframes())
        raw = "s16le" if wav.getsampwidth() == 2 else "s24le"
    recovered = subprocess.run([*common, "-i", output, "-map", "0:a:0", "-c:a", "copy",
                                "-f", raw, "pipe:1"], **options)
    if recovered.stdout != pcm:
        raise ValueError("出镜片段回读的音轨与最终句音不同")
    gate = _inspect_wav_silence_gate(audio, fps=fps)
    return {"size": size, "duration_ms": end - start, "video_duration_ms": duration,
            "source_ms": [start, end], "frames": int(video["nb_read_frames"]), "pcm_verified": True,
            "layout": selection["layout"], "mode": "local_clip", "face_generated": False,
            "gated_frames": gate["gated_frames"], "warning": gate["warning"]}
