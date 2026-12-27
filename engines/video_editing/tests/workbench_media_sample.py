"""Generate a local sync monitor, then measure preview and final signals independently."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from array import array
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "src" / "workbench_media.py"
PULSES = (500, 6500, 13500, 22500, 29000)
W, H = 512, 288
INK, MUTED, MINT, GOLD = (235, 245, 249), (137, 165, 189), (69, 231, 190), (255, 189, 86)
# Five columns of a small pixel font. No font files or screen capture required.
FONT = {
    "0": "3e5149453e", "1": "00427f4000", "2": "4261514946", "3": "2141454b31",
    "4": "1814127f10", "5": "2745454539", "6": "3c4a494930", "7": "0171090503",
    "8": "3649494936", "9": "064949291e", ":": "0036360000", ".": "0060600000",
    "A": "7e1111117e", "B": "7f49494936", "C": "3e41414122", "D": "7f4141221c",
    "E": "7f49494941", "G": "3e4149497a", "I": "00417f4100", "L": "7f40404040",
    "N": "7f0204087f", "O": "3e4141413e", "P": "7f09090906", "R": "7f09192946",
    "S": "4649494931", "T": "01017f0101", "U": "3f4040403f", "V": "1f2040201f",
    "W": "3f4038403f", "Y": "0708700807", " ": "0000000000",
}


def box(image, x, y, w, h, color):
    row = bytes(color) * w
    for j in range(y, y + h):
        i = 3 * (j * W + x)
        image[i:i + len(row)] = row


def label(image, text, x, y, color, size=2):
    for char in text:
        for i, bits in enumerate(bytes.fromhex(FONT[char])):
            for j in range(7):
                if bits & (1 << j):
                    box(image, x + size * i, y + size * j, size, size, color)
        x += size * 6


def monitor():
    image = bytearray(bytes((13, 23, 37)) * W * H)
    for i, height in enumerate((7, 20, 13, 24, 9)):
        box(image, 24 + i * 5, 32 - height // 2, 3, height, MINT)
    label(image, "SYNC LAB", 62, 25, INK)
    label(image, "SIGNAL", 351, 25, MUTED)
    box(image, 24, 64, 464, 141, (21, 37, 55))
    for x in range(40, 480, 24):
        box(image, x, 74, 1, 120, (33, 54, 71))
    for y in range(74, 195, 24):
        box(image, 40, y, 432, 1, (33, 54, 71))
    box(image, 40, 134, 432, 1, MUTED)
    label(image, "SOURCE", 24, 220, MUTED, 1)
    label(image, "EVENT", 260, 220, MUTED, 1)
    label(image, "STATE", 395, 220, MUTED, 1)
    return image


def picture(background, ms):
    image = background.copy()
    t = ms % 30000
    active = any(0 <= t - p < 150 for p in PULSES)
    waiting = 10000 <= t < 11500
    box(image, 440, 21, 48, 22, INK if active else (41, 62, 79))
    # Pause the sweep during a removable idle interval. The source clock keeps ticking.
    def xpos(when):
        return 40 + round(430 * (when - min(1500, max(0, when - 10000))) / 28500)

    head = xpos(t)
    box(image, 40, 133, head - 39, 3, MINT)
    for p in PULSES:
        x = xpos(p)
        if p <= t:
            for i, peak in enumerate((18, -45, 30, -15, 6)):
                if x + 2 * i <= head:
                    box(image, x + 2 * i, min(134, 134 + peak), 2, abs(peak), MINT)
        else:
            box(image, x, 131, 2, 7, MUTED)
    box(image, head, 74, 1, 120, GOLD)
    box(image, head - 3, 131, 7, 7, GOLD)
    label(image, f"{ms // 60000:02d}:{ms // 1000 % 60:02d}.{ms % 1000 // 100}", 24, 238, INK, 3)
    count = (ms // 30000) * len(PULSES) + sum(t >= p for p in PULSES)
    label(image, f"{count:02d}", 260, 238, MINT, 3)
    label(image, "PULSE" if active else "WAIT" if waiting else "READY", 395, 242, GOLD if waiting else MINT)
    return image


def make_recording(path, seconds):
    # Short gated test tones and a seeded noise floor. No microphone, speech or music.
    gates = "+".join(f"between(mod(t,30),{p / 1000},{p / 1000 + 0.12})" for p in PULSES)
    signal = (f"aevalsrc='0.45*sin(2*PI*910*t)*({gates})':s=48000:d={seconds}[pulse];"
              f"anoisesrc=r=48000:d={seconds}:a=0.008:seed=23[noise];"
              "[pulse][noise]amix=inputs=2:normalize=0")
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-n", "-f", "rawvideo", "-pixel_format", "rgb24",
           "-video_size", f"{W}x{H}", "-framerate", "20", "-i", "pipe:0", "-f", "lavfi", "-i", signal,
           "-vf", "select='not(eq(mod(n,5),3))',scale=iw*2:ih*2:flags=neighbor",
           "-fps_mode", "passthrough", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "18", "-c:a", "aac", "-b:a", "96k", str(path)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        background = monitor()
        for ms in range(0, seconds * 1000, 50):
            proc.stdin.write(picture(background, ms))
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("Could not generate the test recording")


def measure_events(path, expected):
    """Detect light transitions and sound onsets without using the cutter's mappings."""
    frames = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_frames", "-show_entries",
        "frame=best_effort_timestamp_time", "-of", "json", str(path),
    ]))["frames"]
    decode = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path)]
    light = subprocess.check_output([*decode, "-an", "-vf",
                                     "crop=8:8:iw*0.906:ih*0.11,scale=1:1,format=gray",
                                     "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"])
    if len(light) != len(frames):
        raise ValueError("Frame count changed during measurement")
    visual = [round(float(frames[i]["best_effort_timestamp_time"]) * 1000) for i, value in enumerate(light)
              if value > 180 and (i == 0 or light[i - 1] <= 180)]
    samples = array("h", subprocess.check_output([*decode, "-vn", "-ar", "8000", "-ac", "1",
                                                 "-f", "s16le", "pipe:1"]))
    if sys.byteorder != "little":
        samples.byteswap()
    sound = []
    for i, sample in enumerate(samples):
        if abs(sample) > 5000 and (not sound or i / 8 - sound[-1] > 200):
            sound.append(round(i / 8))
    if len(visual) != len(expected) or len(sound) != len(expected):
        raise ValueError("Missing or extra sync event")
    error = max(max(abs(x - t), abs(y - t), abs(x - y)) for t, x, y in zip(expected, visual, sound))
    if error > 2:
        raise ValueError("Sync event drift above 2 ms")
    return dict(expected_ms=expected, light_ms=visual, sound_ms=sound, max_error_ms=error)


def demo(folder, seconds):
    folder.mkdir(parents=True, exist_ok=False)
    source = folder / "signal.mp4"
    make_recording(source, seconds)
    cuts, points, targets = [], [], []
    start = 0
    for cycle in range(seconds // 30):
        base = cycle * 30000
        cuts.append([start, base + 10000])
        start = base + 11500
        for point in PULSES:
            points.append(base + point)
            targets.append(base + point - 1500 * (cycle + int(point >= 11500)))
    cuts.append([start, seconds * 1000])
    report = {"source": measure_events(source, points)}
    spec = dict(source=source.name, segments=cuts, action_points_ms=points, preview_max_edge=640)
    for mode in ("preview", "final"):
        spec["mode"] = mode
        if mode == "final":
            del spec["preview_max_edge"]
            spec["source_sha256"] = result["source_sha256"]
        request = folder / (mode + ".json")
        request.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
        proc = subprocess.run([sys.executable, "-B", str(CLI), "--request", str(request),
                               "--output-dir", str(folder / "renders")], capture_output=True, text=True)
        result = json.loads(proc.stdout)
        if proc.returncode:
            raise ValueError(result["error"])
        path = Path(result["output"])
        report[mode] = dict(output=str(path.relative_to(folder.resolve())), elapsed_ms=result["elapsed_ms"],
                            duration_ms=result["duration_ms"], events=measure_events(path, targets))
    (folder / "events.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seconds", type=int, choices=(30, 270), default=30)
    args = parser.parse_args()
    print(json.dumps(demo(args.output_dir, args.seconds)))
