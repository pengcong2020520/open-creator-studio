"""Local measurement and optional single-variable cue experiment, never a project render."""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

from .library import require
from .storage import digest, fingerprint


def _execute(command, remaining):
    # No network, shell, arbitrary filter input or background process. Honour stop between chunks.
    remaining()
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        try:
            while True:
                try:
                    out, _ = process.communicate(timeout=min(remaining(), 0.25))
                    require(process.returncode == 0, "实验解码或试剪失败，请检查媒体与 FFmpeg")
                    return out
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def _input(path, window):
    start, stop = window
    return ["ffmpeg", "-nostdin", "-loglevel", "error", "-xerror", "-protocol_whitelist", "file",
            "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi",
            "-ss", f"{start}ms", "-t", f"{stop-start}ms", "-i", path, "-map_metadata", "-1"]


def measure(path, window, access, remaining):
    """Only the authorized streams in the requested interval, no inferences about human perception."""
    result = {}
    for channel, index in (("video", "v"), ("audio", "a")):
        if access in (channel, "both"):
            data = _execute([*_input(path, window), "-map", f"0:{index}:0", "-f", "framehash", "-"], remaining)
            blocks = [line.split(b",") for line in data.splitlines() if not line.startswith(b"#")]
            require(blocks, "获准区间内没有可解码的信号")
            result[channel] = {"blocks": len(blocks), "sha256": digest(data)}
    return result


def _hashes(path, duration, channel, remaining):
    command = [*_input(path, [0, duration]), "-map", "0:" + channel + ":0"]
    if channel == "a":
        data = _execute([*command, "-f", "hash", "-"], remaining)
        return data.decode().strip()
    data = _execute([*command, "-f", "framehash", "-"], remaining)
    return [line.split(b",")[-1].strip() for line in data.splitlines() if not line.startswith(b"#")]


def compare(path: Path, permitted, size, cue, stage, remaining):
    """Only the onset of the same marker varies. The control and trial share a 25 fps clock."""
    require(isinstance(cue, dict) and cue.keys() == {"original_ms", "variant_ms", "end_ms", "box"},
            "需要原版、试版的提示起点、共同终点和标注区域")
    times = [cue[k] for k in ("original_ms", "variant_ms", "end_ms")]
    a, b, end = times
    box = cue["box"]
    require(isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box + times),
            "标注坐标、时间须为整数")
    x, y, w, h = box
    start, stop = permitted["source_ms"]
    length = stop - start
    require(0 <= min(a, b) < max(a, b) < end <= length and 0 <= x < x + w <= size[0]
            and 0 <= y < y + h <= size[1], "标注须位于授权区间和可见画面内，两个时点须不同")
    with_audio = permitted["access"] == "both"
    outputs, frames, sound = {}, [], []
    for label, at in (("original", a), ("variant", b)):
        dest = stage / (label + ".mp4")
        # Integer frame boundaries avoid a decimal seconds comparison at a seam.
        first, last = math.ceil(at / 40), math.ceil(end / 40)
        filters = (f"fps=25,drawbox=x={x}:y={y}:w={w}:h={h}:color=yellow:t=fill:"
                   f"enable='between(n,{first},{last - 1})'")
        streams = ["-map", "0:a:0", "-c:a", "alac"] if with_audio else ["-an"]
        _execute([*_input(path, [start, stop]), "-map", "0:v:0", "-vf", filters, "-c:v", "libx264",
                  "-crf", "0", "-threads", "1", *streams, "-n", dest], remaining)
        frames.append(_hashes(dest, length, "v", remaining))
        if with_audio:
            sound.append(_hashes(dest, length, "a", remaining))
        outputs[label] = {"file": dest.name, "sha256": fingerprint(dest)}
    require(len(frames[0]) == len(frames[1]) and abs(len(frames[0])*40-length) <= 40,
            "画面时钟或区间不完整")
    changed = [i*40 for i, (x, y) in enumerate(zip(*frames)) if x != y]
    require(changed and all(min(a, b) <= ms < max(a, b) for ms in changed), "未测得独立的提示时点差异")
    require(not with_audio or (sound[0] == sound[1] and sound[0].startswith("SHA256=")), "两版音轨不一致")
    return {"clips": outputs, "cue": cue, "changed_frames": len(changed), "fps": 25,
            "first_changed_ms": changed[0], "last_changed_ms": changed[-1],
            "same_audio": True if with_audio else None, "listening": "unverified"}
