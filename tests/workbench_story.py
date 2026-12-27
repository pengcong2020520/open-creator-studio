"""Make and measure two identity-free visual stimuli. No scripts or verdicts are generated."""
from __future__ import annotations

from array import array
from pathlib import Path
import subprocess


def make_pair(folder: Path):
    """Same tone and markers. Vary only the delay of one rectangle."""
    paths = []
    for index, delay in enumerate((0, 0.5)):
        grid = ("color=white:s=320x180:r=24:d=6,"
                "drawbox=x=24:y=60:w=90:h=60:c=gray:t=3,"
                "drawbox=x=206:y=60:w=90:h=60:c=gray:t=3,"
                "drawbox=x=28:y=64:w=82:h=52:c=blue:t=fill:enable='between(t,2,4)',"
                f"drawbox=x=210:y=64:w=82:h=52:c=teal:t=fill:enable='between(t,{2+delay},4)'")
        target = folder / f"signal-{index + 1}.mov"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", grid,
                        "-f", "lavfi", "-i", "sine=f=640:r=48000:d=6",
                        "-af", "volume=0:enable='not(between(t,2,2.25))'", "-c:v", "mpeg4",
                        "-c:a", "pcm_s16le", target], check=True, timeout=30)
        paths.append(target)
    return paths


def measure(path):
    """Decode center pixels and audio independently of the generation parameters."""
    def decode(*args):
        return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", path,
                                        *args, "pipe:1"], timeout=30)

    pixels = decode("-an", "-pix_fmt", "gray", "-f", "rawvideo")
    pcm = decode("-vn", "-ar", "48000", "-ac", "1", "-f", "s16le")
    wave = array("h", pcm)
    starts = [next(i for i, level in enumerate(pixels[90 * 320 + x::320 * 180]) if level < 190)
              for x in (70, 250)]
    return {"onsets_ms": [round(i / 24 * 1000) for i in starts],
            "tone_ms": round(next(i for i, v in enumerate(wave) if abs(v) > 200) / 48)}, pcm
