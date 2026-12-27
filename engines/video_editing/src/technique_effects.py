"""Small edits on a caller-owned, pre-cleared preview. No editor or network access."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from . import repair_media as media
from . import workbench_media as cut
from .workbench_media import require

MARKER = "ocs-cut-v1:preview:technique"


def revelation(context, observed_until, replay, duration):
    """Teaching cues precede the action. In a blind trial reserve time for a decision."""
    require(0 < observed_until < replay < duration, "INVALID_OBSERVATION")
    if context == "unmatched":
        return dict(decision="keep_original", window_ms=None, reason="还不确定两边能否公平比较。先看原画，不下结论。")
    require(context in ("teaching", "blind"), "UNKNOWN_CONTEXT")
    early = context == "teaching"
    return dict(decision="explain_first" if early else "delay_reveal",
                observed_until_ms=observed_until, window_ms=[0 if early else replay, duration])


def _box(box, size):
    require(len(box) == 4 and all(type(v) is int for v in box), "INVALID_REGION")
    x, y, w, h = box
    require(min(x, y) >= 0 and min(w, h) > 0 and x + w <= size[0] and y + h <= size[1], "INVALID_REGION")
    return x, y, w, h


def focus(box, window, references, duration):
    """Check the proposed composition against the caller's time-bound references."""
    from engines.workbench.repairs import _framing

    framing = _framing(box, window, references, duration)
    return dict(method="focus", box=box, window_ms=window, framing=framing,
                decision="keep_original" if framing["missing"] else "apply")


def _visual(source, target, plan, size, scratch, answer):
    method = plan["method"]
    start, end = (n / 1000 for n in plan["window_ms"])
    when = f"enable='gte(t,{start})*lt(t,{end})'"
    command = [*media.FF, "-filter_complex_threads", "1", *media.LOCAL, "-i", str(source)]
    if method in ("focus", "isolate", "corners"):
        x, y, w, h = _box(plan["box"], size)
    caption = method == "reveal" or (method == "focus" and plan.get("context"))
    strip = caption and plan.get("title_strip")
    matte = method == "isolate" and plan.get("silhouette")
    label = "[title]" if strip else "[1:v]"
    if matte or caption:
        require(answer and answer.is_file() and not answer.is_symlink(), "MISSING_CALLOUT")
        command += ["-protocol_whitelist", "file", "-f", "image2", "-pattern_type", "none",
                    "-c:v", "ppm", "-i", str(answer)]
    if method == "focus":
        require(w * size[1] == h * size[0] and not any(k % 2 for k in (x, y, w, h)), "INVALID_CROP")
        graph = f"[0:v]split[bg][roi];[roi]crop={w}:{h}:{x}:{y},scale={size[0]}:{size[1]}[detail];"
        if plan.get("context"):
            graph += f"[detail]{label}overlay[marked];"
        graph += f"[bg][{'marked' if plan.get('context') else 'detail'}]overlay={when}[v]"
    elif method == "guide":
        boxes = [_box(box, size) for box in plan["boxes"]]
        require(len(boxes) >= 2, "MISSING_REFERENCE")
        ink = "0x35316F" if plan.get("dark_ink") else "white"
        graph = "[0:v]" + ",".join(f"drawbox={x}:{y}:{w}:{h}:{ink}:t=4:{when}" for x, y, w, h in boxes) + "[v]"
    elif method == "corners":
        from .fx_engine import MAX_TOTAL_PIXEL_FRAMES, _render_fx_frame, validate_canvas_spec
        fps = 20
        validate_canvas_spec(*size, fps, end - start)
        frames = max(2, round((end - start) * fps))
        require(frames * size[0] * size[1] <= MAX_TOTAL_PIXEL_FRAMES, "REDUCE_PREVIEW")
        overlay = scratch / "corners.rgba"
        region = dict(x=x, y=y, w=w, h=h)
        ink = (53, 49, 111) if plan.get("dark_ink") else (255, 249, 165)
        with overlay.open("xb") as handle:
            for n in range(frames):
                handle.write(_render_fx_frame("pulse_border_focus", *size, region, n / (frames-1), ink))
        command += ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{size[0]}x{size[1]}",
                    "-r", str(fps), "-i", str(overlay)]
        graph = f"[1:v]setpts=PTS+{start}/TB[mask];[0:v][mask]overlay=eof_action=pass:{when}[v]"
    elif method == "reveal":
        position = "" if strip else "x=W/24:y=H-h-H/12:"
        graph = f"[0:v]{label}overlay={position}{when}[v]"
    elif method == "dip":
        mid = plan.get("cut_ms", sum(plan["window_ms"]) / 2) / 1000
        require(start < mid < end, "CUT_OUTSIDE_FADE")
        graph = (f"[0:v]fade=out:st={start}:d={mid-start}:enable='lt(t,{mid})',"
                 f"fade=in:st={mid}:d={end-mid}:enable='gte(t,{mid})'[v]")
    elif method == "isolate":
        crop = f"crop={w}:{h}:{x}:{y}"
        graph = f"[0:v]split[bg][fg];[bg]hue=s=0:{when}[gray];[fg]{crop}[color];"
        if matte:
            graph += (f"[1:v]scale={size[0]}:{size[1]}:flags=area,format=gray,{crop}[mask];"
                      "[color][mask]alphamerge[shape];")
        graph += f"[gray][{'shape' if matte else 'color'}]overlay={x}:{y}:{when}[v]"
    else:
        raise ValueError("UNKNOWN_TECHNIQUE")
    if strip:
        graph = f"[1:v]scale={size[0]}:-2:flags=area[title];" + graph
    cut.run([*command, "-filter_complex", graph, "-map", "[v]", "-map", "0:a:0",
             "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "14",
             "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", "-c:a", "copy",
             "-map_metadata", "-1", "-metadata", f"comment={MARKER}", "-movflags", "+faststart",
             str(target)], "TECHNIQUE_RENDER_FAILED")


def _duck(source, target, plan, duration, channels, scratch, stem, bed):
    require(stem is not None and bed is not None and len(stem) == len(bed) == duration * channels * 48,
            "NEED_SEPARATE_TRACKS")
    windows = plan["windows_ms"]
    cut.edit_list(windows, duration, [])
    bed = bed[:]
    for span in windows:
        media.duck(bed, span, channels * 48, **plan.get("envelope", {}))
    sound = scratch / "mix.wav"
    media.wav(sound, media.mix(stem, bed, 0, len(stem)), channels)
    cut.run([*media.FF, *media.LOCAL, "-i", str(source), "-f", "wav", "-i", str(sound),
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
             "-map_metadata", "-1", "-metadata", f"comment={MARKER}", "-movflags", "+faststart", str(target)])


def render(source: Path, target: Path, plan: dict, events, *, answer=None, stem=None, bed=None):
    """Apply a validated plan to a normalized MP4 in a new location. Times are relative to the preview."""
    require(source.is_file() and not source.is_symlink() and not target.exists() and not target.is_symlink(),
            "EXPECTED_NEW_PREVIEW")
    info, pts, source_tag = cut.inspect_media(source)
    size = info["width"], info["height"]
    duration = info["duration_ms"]
    require(not (info["rotation"] or info["video_start_us"] or info["audio_start_us"])
            and info["video_codec"] == "h264" and info["audio_codec"] == "aac"
            and info["sample_rate"] == 48000 and info["channels"] in (1, 2)
            and abs(info["audio_duration_ms"] - duration) <= 1, "NORMALIZE_FIRST")
    method = plan["method"]
    keep = plan.get("decision") == "keep_original"
    events = list(events)
    segments = [[0, duration]]
    if not keep and method != "duck":
        window = plan["window_ms"]
        cut.edit_list([window], duration, [])
        if method == "elide":
            segments = [[0, window[0]], [window[1], duration]]
    mapping, removed, length = cut.edit_list(segments, duration, [at for _, at in events])
    expected, graph = cut.video_plan(pts, mapping)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        scratch = Path(tmp)
        staged = scratch / "render.mp4"
        if keep:
            shutil.copyfile(source, staged)
        elif method == "elide":
            cut.encode(source, staged, {"segments": segments, "mode": "preview"}, info, graph,
                       expected, length, size, MARKER)
        elif method == "duck":
            _duck(source, staged, plan, duration, info["channels"], scratch, stem, bed)
        else:
            _visual(source, staged, plan, size, scratch, answer)
        effect, times, flag = cut.inspect_media(staged)
        require(flag == (source_tag if keep else MARKER) and times == expected
                and effect["duration_ms"] == length and abs(effect["audio_duration_ms"] - length) <= 1
                and (effect["width"], effect["height"]) == size, "DEMO_CLOCK_CHANGED")
        versions = {name: cut.run([name, "-version"]).split()[2].decode()
                    for name in ("ffmpeg", "ffprobe")}
        os.link(staged, target)
    event_map = [dict(label=label, source_ms=t, effect_ms=t - segment["source_ms"][0] + segment["output_ms"][0])
                 for label, t in events for segment in mapping
                 if segment["source_ms"][0] <= t < segment["source_ms"][1]]
    return dict(original=dict(duration_ms=duration, preview_ms=[0, duration]),
                effect=dict(duration_ms=length, preview_ms=[0, length]),
                mapping=mapping, removed=removed, sync="mapped" if removed else "same_clock",
                events=event_map, plan=plan, tools=versions,
                independent_review="pending")
