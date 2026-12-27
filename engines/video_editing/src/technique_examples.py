"""Two original timing exercises. No fonts, recordings or user input are read."""
from __future__ import annotations

import math
import random
import subprocess
from array import array

from . import repair_media as media
from . import technique_art as art
from . import technique_effects as effects

W, H, FPS, LENGTH = art.W, art.H, 20, 6000
REPLAY_MS, PULSE_MS = 3400, 100
ARRIVALS = {"race": (1450, 1800), "meter": (1750, 1300)}
SHAPES = ("圆球", "菱形")


def make_source(pair, material, method, replay_ms, opening):
    """The trigger times drive both the position of the gate lights and the PCM pulses."""
    times = ARRIVALS[material]
    if (type(replay_ms) is not int or replay_ms % (1000 // FPS)
            or replay_ms <= max(times) + 250 or replay_ms + max(times) + 250 > LENGTH):
        raise ValueError("复看切点需落在画面帧上，且两遍都要能看完亮灯")
    events = [(shape, t + offset) for offset in (0, replay_ms) for shape, t in zip(SHAPES, times)]
    foreground = array("h", [0]) * (48 * LENGTH)
    for _, t in events:
        for i in range(PULSE_MS * 48):
            envelope = min(1, i / 240, (PULSE_MS * 48 - 1 - i) / 480)
            foreground[t * 48 + i] = round(7300 * envelope * math.sin(2 * math.pi * 960 * i / 48000))
    rng = random.Random(23)
    bed = array("h", (rng.randrange(-3350, 3351) for _ in foreground)) if method == "duck" else None
    sound = pair.parent / "sound.wav"
    media.wav(sound, media.mix(foreground, bed, 0, len(foreground)), 1)
    original = pair / "original.mp4"
    with subprocess.Popen([*media.FF, "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W * art.SCALE}x{H * art.SCALE}",
                           "-r", str(FPS), "-i", "pipe:0", "-f", "wav", "-i", str(sound),
                           "-filter_threads", "1", "-vf", f"scale={W}:{H}:flags=area",
                           "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "14",
                           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                           "-metadata", f"comment={effects.MARKER}", str(original)],
                          stdin=subprocess.PIPE, stderr=subprocess.DEVNULL) as encoder:
        for ms in range(0, LENGTH, 1000 // FPS):
            encoder.stdin.write(art.draw(material, method, times, ms, replay_ms, opening))
        encoder.stdin.close()
        if encoder.wait(timeout=90):
            raise ValueError("无法编码测试信号")
    return sorted(events, key=lambda pair: pair[1]), foreground, bed


def listening_envelope(stem, bed, events, window):
    """For this exercise aim for background RMS a tenth of the cue, with no boost."""
    def energy(track):
        return sum(v * v for _, ms in events for v in track[ms * 48:(ms + PULSE_MS) * 48])

    head = events[0][1] - window[0]
    tail = window[1] - events[1][1] - PULSE_MS
    cue, noise = energy(stem), energy(bed)
    if not cue or not noise or min(head, tail) <= 0:
        raise ValueError("请检查两条练习音轨和提示音前后的渐变余量")
    gain = min(1.0, math.sqrt(cue / noise) / 10)
    return dict(floor_gain=round(gain, 6), attack_ms=head, release_ms=tail)


def build(pair, method, variant, material, *, replay_ms=REPLAY_MS, opening="先看一次"):
    events, stem, bed = make_source(pair, material, method, replay_ms, opening)
    original, target = pair / "original.mp4", pair / "effect.mp4"
    lead = events[0][0]
    winner = SHAPES.index(lead)
    race = material == "race"
    markers = [art.marker(material, i) for i in range(len(SHAPES))]
    x, y = markers[winner]
    window = [900, 2150]
    replay_window = [replay_ms + t for t in window]
    plan = dict(method=method, window_ms=window, decision="apply")
    if method == "focus":
        # Preserve the shape, finish line and lamp together. The close-up starts
        # when the moving object reaches the inset, never during the first run.
        box = [412, y - 115, 320, 180] if race else [x - 192, 38, 384, 216]
        replay_window[0] = replay_ms + events[0][1] - 250
        refs = []
        for label, (cx, cy) in zip(SHAPES, markers):
            if variant == "compare" or label == lead:
                bounds = [art.FINISH_X-32, cy-34, 154, 68] if race else [cx-55, cy-31, 110, 130]
                refs.append(dict(label=label, box=bounds, output_ms=replay_window))
        plan = effects.focus(box, replay_window, refs, LENGTH)
        if plan["decision"] == "keep_original":
            plan["reason"] = "放大会看不到另一边。保留全景，方便一起看。"
        else:
            plan.update(target=lead, context="再看一次，留意形状和终点线。", title_strip=True)
    elif method == "guide":
        plan.update(boxes=[[cx-38, cy-38, 76, 76] for cx, cy in markers], dark_ink=race)
    elif method == "elide":
        plan["window_ms"] = [2400, replay_ms]
    elif method == "reveal":
        plan.update(effects.revelation(variant, events[1][1] + 250, replay_ms, LENGTH))
        if plan["decision"] != "keep_original":
            plan.update(first=lead, difference_ms=events[1][1] - events[0][1], title_strip=True)
    elif method == "corners":
        plan.update(window_ms=replay_window, target=lead, box=[x-38, y-38, 76, 76], dark_ink=race)
    elif method == "dip":
        # Finish fading in before the second run starts moving.
        half = min(art.START_MS, replay_ms - (events[1][1] + 250))
        plan.update(cut_ms=replay_ms, window_ms=[replay_ms - half, replay_ms + half])
        events.insert(2, ("回看", replay_ms))
    elif method == "duck":
        plan.update(windows_ms=[window, replay_window], envelope=listening_envelope(stem, bed, events, window),
                    mix_source="separate_stems")
    elif method == "isolate":
        region = [48, y-46, 672, 90] if race else [x-58, 86, 116, 264]
        plan.update(box=region, window_ms=[replay_ms + 400, replay_ms + 2200], silhouette=True)
    else:
        raise ValueError("未知演示方法")
    panel = pair.parent / "answer.ppm"
    if plan.get("title_strip") or plan.get("silhouette"):
        art.panel(panel, material, method, winner)
    return effects.render(original, target, plan, events, answer=panel, stem=stem, bed=bed)
