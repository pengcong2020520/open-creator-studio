"""Cut a local recording and its own sound. No editor or project database is opened."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from array import array
from bisect import bisect_left, bisect_right
from fractions import Fraction
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from engines.path_checks import protect_inputs


# No playlists, image sequences, network protocols or user-supplied FFmpeg options.
LOCAL = ["-protocol_whitelist", "file", "-format_whitelist",
         "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi"]
DECODE = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror", "-copyts", *LOCAL]
MARK = "ocs-cut-v1"


class MediaError(ValueError):
    """Only fixed codes leave the CLI. Tool diagnostics may contain local paths."""


def require(condition, code):
    if not condition:
        raise MediaError(code)


def run(command, code="DECODE_FAILED", *, diagnostics=False):
    try:
        process = subprocess.run(command, capture_output=True, timeout=1800, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise MediaError("TOOL_UNAVAILABLE") from None
    except subprocess.TimeoutExpired:
        raise MediaError("TOOL_TIMEOUT") from None
    require(process.returncode == 0, code)
    if diagnostics:
        return process.stderr.decode(errors="replace")
    if command[0] == "ffprobe":
        require(not process.stderr.strip(), code)
    return process.stdout


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def probe(path, entries, *options):
    return json.loads(run(["ffprobe", "-v", "error", *LOCAL, *options, "-show_entries", entries,
                           "-of", "json", str(path)], "PROBE_FAILED"))


def inspect_media(path):
    data = probe(path, "stream=codec_type,codec_name,width,height,sample_aspect_ratio,channels,"
                 "sample_rate,time_base,start_time,duration,avg_frame_rate:stream_disposition=attached_pic:"
                 "stream_tags=rotate:stream_side_data=rotation:format=duration,start_time:format_tags=comment")
    fmt = data["format"]
    marker = fmt.get("tags", {}).get("comment", "")
    video = [s for s in data["streams"] if s["codec_type"] == "video"]
    audio = [s for s in data["streams"] if s["codec_type"] == "audio"]
    require(len(video) == 1 and not video[0]["disposition"]["attached_pic"], "EXPECTED_ONE_VIDEO")
    require(len(audio) == 1, "EXPECTED_ONE_AUDIO")
    v, a = video[0], audio[0]
    rotation = next((s["rotation"] for s in v.get("side_data_list", []) if "rotation" in s),
                    v.get("tags", {}).get("rotate", 0))
    rotation = int(rotation) % 360
    require(rotation % 90 == 0, "UNSUPPORTED_ROTATION")
    width, height = v["width"], v["height"]
    require(0 < width <= 8192 and 0 < height <= 8192, "INVALID_GEOMETRY")
    require(v.get("sample_aspect_ratio", "1:1") in ("1:1", "0:1"), "NON_SQUARE_PIXELS")
    require(0 < int(a["sample_rate"]) and a["channels"] > 0, "INVALID_AUDIO")
    tb = Fraction(v["time_base"])
    require(tb > 0 and Fraction(a["time_base"]) > 0, "INVALID_TIME_BASE")
    # Decode presentation order, including B-frames. Never infer a frame index from average FPS.
    frames = probe(path, "frame=best_effort_timestamp,duration,pkt_duration", "-select_streams", "v:0",
                   "-show_frames")["frames"]
    require(frames, "EMPTY_VIDEO")
    origin = frames[0]["best_effort_timestamp"]
    pts = [round((f["best_effort_timestamp"] - origin) * tb * 1_000_000) for f in frames]
    steps = [b - a for a, b in zip(pts, pts[1:])]
    require(not steps or min(steps) > 0, "INVALID_TIMESTAMPS")
    start = float(origin * tb)
    last = frames[-1]
    tail = float((last.get("duration") or last.get("pkt_duration", 0)) * tb)
    # With reordered VFR frames stream.duration can end at the last *start*.
    duration = pts[-1] / 1e6 + tail if tail else float(v.get("duration") or fmt["duration"])
    require(duration > pts[-1] / 1e6, "INVALID_VIDEO_DURATION")
    audio_start = float(a.get("start_time", fmt.get("start_time", 0)))
    audio_duration = float(a.get("duration") or fmt["duration"])
    require(audio_duration > 0, "INVALID_AUDIO_DURATION")
    info = {
        "width": width, "height": height, "rotation": rotation,
        "video_codec": v["codec_name"], "audio_codec": a["codec_name"],
        "channels": a["channels"], "sample_rate": int(a["sample_rate"]),
        "video_time_base": v["time_base"], "audio_time_base": a["time_base"],
        "video_start_us": round(start * 1e6), "audio_start_us": round(audio_start * 1e6),
        "duration_ms": round(duration * 1000), "audio_duration_ms": round(audio_duration * 1000),
        "frames": len(pts), "avg_frame_rate": v["avg_frame_rate"],
        "variable_frame_intervals": bool(steps and max(steps) - min(steps) > max(2, float(tb) * 1e6)),
    }
    return info, pts, marker


def edit_list(segments, duration, actions):
    require(isinstance(segments, list) and 1 <= len(segments) <= 128, "INVALID_SEGMENTS")
    mapping, removed = [], []
    previous = cursor = 0
    for pair in segments:
        require(isinstance(pair, list) and len(pair) == 2 and all(type(x) is int for x in pair),
                "INVALID_SEGMENTS")
        start, end = pair
        require(previous <= start < end <= duration, "INVALID_RANGE")
        if start > previous:
            removed.append({"source_ms": [previous, start], "at_ms": cursor})
        mapping.append({"source_ms": pair, "output_ms": [cursor, cursor + end - start]})
        previous, cursor = end, cursor + end - start
    if previous < duration:
        removed.append({"source_ms": [previous, duration], "at_ms": cursor})
    require(isinstance(actions, list) and len(actions) <= 64 and all(type(p) is int for p in actions),
            "INVALID_ACTIONS")
    for point in actions:
        require(any(s <= point < e for s, e in segments), "ACTION_REMOVED")
    return mapping, removed, cursor


def video_plan(pts, mapping):
    """Clip the frame covering each in-point. Subtract removed time only once."""
    expected, selects, shifts = [], [], []
    last = -1
    for item in mapping:
        start, end = (x * 1000 for x in item["source_ms"])
        offset = item["output_ms"][0] * 1000
        lo = bisect_right(pts, start) - 1
        hi = bisect_left(pts, end)
        if last == lo:  # two retained intervals inside the same still frame
            lo += 1
        if lo >= hi:
            continue
        first, last = len(expected), hi - 1
        expected.extend(offset + max(0, p - start) for p in pts[lo:hi])
        selects.append(f"between(n,{lo},{hi - 1})")
        shifts.append(f"between(N,{first},{len(expected) - 1})*(max(PTS-{start},0)+{offset})")
    graph = ("[0:v:0]setpts=PTS-STARTPTS,settb=AVTB,"
             f"select='{'+'.join(selects)}',setpts='{'+'.join(shifts)}'")
    return expected, graph


def audio_graph(origin_us, ranges):
    """Keep audio relative to the first picture, including native stream offsets."""
    parts = [f"[0:a:0]asetpts=PTS-({origin_us}/1000000)/TB,aresample=48000:async=1:first_pts=0,"
             f"asplit={len(ranges)}" + "".join(f"[a{i}]" for i in range(len(ranges)))]
    for i, (start, end) in enumerate(ranges):
        parts.append(f"[a{i}]atrim=start_sample={start * 48}:end_sample={end * 48},"
                     f"asetpts=PTS-STARTPTS[p{i}]")
    parts.append("".join(f"[p{i}]" for i in range(len(ranges))) + f"concat=n={len(ranges)}:v=0:a=1[a]")
    return ";".join(parts)


def dimensions(info, limit):
    w, h = info["width"], info["height"]
    if info["rotation"] in (90, 270):
        w, h = h, w
    # YUV 4:2:0 requires even sides. Pad odd sources before any preview scaling.
    w, h = w + w % 2, h + h % 2
    ratio = min(1, (limit - limit % 2) / max(w, h)) if limit else 1
    return tuple(max(2, round(n * ratio / 2) * 2) for n in (w, h))


def encode(source, output, spec, info, graph, expected, duration, size, marker):
    # The muxer's guess for the last packet can extend a VFR shot beyond the out-point.
    tail = duration * 1000 - expected[-1]
    require(tail > 0, "INVALID_OUT_POINT")
    graph += f",pad=ceil(iw/2)*2:ceil(ih/2)*2,scale={size[0]}:{size[1]},setsar=1[v];"
    graph += audio_graph(info["video_start_us"], spec["segments"])
    run([*DECODE, "-v", "error", "-i", str(source), "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
         "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1", "-metadata", f"comment={marker}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-bf", "0",
         "-crf", "25" if spec["mode"] == "preview" else "18",
         "-fps_mode", "passthrough", "-enc_time_base:v", "1:1000000", "-video_track_timescale", "1000000",
         "-bsf:v", f"setts=duration='if(eq(N,{len(expected) - 1}),{tail},DURATION)'",
         "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-n", str(output)], "ENCODE_FAILED")


def thumbnails(path, frames):
    ids = sorted(set(frames))
    expression = "+".join(f"eq(n,{i})" for i in ids)
    raw = run([*DECODE, "-v", "error", "-i", str(path), "-map", "0:v:0", "-vf",
               f"select='{expression}',scale=32:18:flags=area,format=rgb24",
               "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"])
    stride = 32 * 18 * 3
    require(len(raw) == stride * len(ids), "MISSING_FRAME_SAMPLE")
    return {frame: raw[i * stride:(i + 1) * stride] for i, frame in enumerate(ids)}


def waveforms(path, origin, ranges):
    # Keep the cut clock here. Resampling concatenated windows would leak ringing
    # from a loud window into an otherwise silent neighbour.
    raw = run([*DECODE, "-v", "error", "-i", str(path), "-filter_complex", audio_graph(origin, ranges),
               "-map", "[a]", "-ac", "1", "-ar", "48000", "-f", "s16le", "pipe:1"])
    samples = array("h", raw)
    if sys.byteorder != "little":
        samples.byteswap()
    cursor = 0
    for start, end in ranges:
        count = (end - start) * 48
        require(cursor + count <= len(samples), "MISSING_AUDIO_SAMPLE")
        yield samples[cursor:cursor + count]
        cursor += count


def check_points(source, output, origin, mapping, source_pts, rendered_pts, actions):
    """Compare decoded pixels and sound with the original, including both ends."""
    points, input_windows, output_windows = [], [], []
    for point in sorted({mapping[0]["source_ms"][0], mapping[-1]["source_ms"][1] - 1, *actions}):
        row = next(m for m in mapping if m["source_ms"][0] <= point < m["source_ms"][1])
        start, end = row["source_ms"]
        offset = row["output_ms"][0] - start
        lo, hi = max(point - 120, start), min(point + 120, end)
        input_windows.append((lo, hi))
        output_windows.append((lo + offset, hi + offset))
        # Look up each side independently. A bad frame selection must not become its own reference.
        original_frame = bisect_right(source_pts, point * 1000) - 1
        frame = bisect_right(rendered_pts, (point + offset) * 1000) - 1
        points.append(dict(source_ms=point, output_ms=point + offset, source_frame=original_frame,
                           source_pts_us=source_pts[original_frame], output_frame=frame,
                           output_pts_us=rendered_pts[frame], audio_window_ms=hi - lo))
    original = thumbnails(source, [p["source_frame"] for p in points])
    rendered = thumbnails(output, [p["output_frame"] for p in points])
    for point, left, right in zip(points, waveforms(source, origin, input_windows),
                                  waveforms(output, 0, output_windows), strict=True):
        a, b = original[point["source_frame"]], rendered[point["output_frame"]]
        error = sum(abs(x - y) for x, y in zip(a, b)) / len(a)
        require(error <= 24, "PICTURE_MISMATCH")
        point["mean_rgb_error"] = round(error, 2)
        energy = sum(x * x for x in left)
        correlation = None
        if energy > len(left) * 32 ** 2:  # quiet windows carry too little evidence
            norm = math.sqrt(energy * sum(y * y for y in right))
            correlation = sum(x * y for x, y in zip(left, right)) / norm if norm else 0
            require(correlation >= 0.7, "AUDIO_MISMATCH")
            correlation = round(correlation, 4)
        point["audio_correlation"] = correlation
    return points


def scan_output(path):
    """Full decode. Dark frames, silence and high sample peaks are review cues only."""
    log = run([*DECODE, "-i", str(path), "-map", "0:v:0", "-map", "0:a:0",
               "-vf", "blackdetect=d=0.3", "-af", "silencedetect=noise=-50dB:d=0.5,"
               "astats=metadata=0:measure_overall=Peak_level:measure_perchannel=none",
               "-f", "null", "-"], diagnostics=True)
    black = re.findall(r"black_start:(\S+) black_end:(\S+)", log)
    starts = re.findall(r"silence_start:\s*(\S+)", log)
    ends = re.findall(r"silence_end:\s*(\S+)", log)
    peak = re.search(r"Peak level dB:\s*(\S+)", log)
    require(peak and len(starts) == len(ends), "SCAN_FAILED")
    level = float(peak.group(1))

    def intervals(pairs):
        return [[round(float(s) * 1000), round(float(e) * 1000)] for s, e in pairs]

    return dict(black_ms=intervals(black), silence_ms=intervals(zip(starts, ends)),
                sample_peak_dbfs=round(level, 3) if math.isfinite(level) else None,
                clipping_risk=level >= -0.1)


def verify(source, output, info, size, mapping, pts, expected, actions, duration, marker):
    rendered, times, tag = inspect_media(output)
    require(tag == marker and (rendered["width"], rendered["height"]) == size and
            not rendered["rotation"] and rendered["channels"] == info["channels"], "OUTPUT_MISMATCH")
    require(len(times) == len(expected), "FRAME_COUNT_MISMATCH")
    drift = max(abs(actual - planned) for actual, planned in zip(times, expected))
    require(drift <= 1 and abs(rendered["duration_ms"] - duration) <= 1
            and abs(rendered["audio_duration_ms"] - duration) <= 1
            and max(abs(rendered[k]) for k in ("audio_start_us", "video_start_us")) <= 1000, "TIMING_MISMATCH")
    anchors = check_points(source, output, info["video_start_us"], mapping, pts, times, actions)
    return dict(ok=True, source=info, output=rendered, max_frame_drift_us=drift, anchors=anchors,
                scan=scan_output(output), independent_review="pending")


def request_data(path):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "DUPLICATE_FIELD")
        return obj

    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 1_048_576, "INVALID_REQUEST")
    spec = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    required = {"source", "segments", "mode"}
    require(isinstance(spec, dict) and required <= spec.keys() <= required | {
        "source_sha256", "preview_max_edge", "action_points_ms"}, "INVALID_REQUEST")
    require(spec["mode"] in ("preview", "final"), "INVALID_MODE")
    if "preview_max_edge" in spec:
        value = spec["preview_max_edge"]
        require(spec["mode"] == "preview" and type(value) is int and 64 <= value <= 1920, "INVALID_PREVIEW_SIZE")
    raw = spec["source"]
    require(isinstance(raw, str) and raw.strip() and "\0" not in raw and not re.match(r"^[\w+.-]+:", raw),
            "INVALID_SOURCE")
    source = path.parent / raw
    require(not source.is_symlink() and ".." not in Path(raw).parts, "INVALID_SOURCE")
    if not Path(raw).is_absolute():
        require(source.resolve().is_relative_to(path.parent.resolve()), "INVALID_SOURCE")
    require(source.is_file(), "SOURCE_OFFLINE")
    require(not source.samefile(path) and source.stat().st_size > 0, "INVALID_SOURCE")
    return source.resolve(), spec


def render(request, output_dir):
    started = time.monotonic()
    source, spec = request_data(request)
    require(not output_dir.is_symlink() and (not output_dir.exists() or output_dir.is_dir()), "INVALID_OUTPUT")
    fingerprint = digest(source)
    require(spec.get("source_sha256", fingerprint) == fingerprint, "SOURCE_VERSION_MISMATCH")
    info, pts, tag = inspect_media(source)
    require(not tag.startswith(MARK + ":preview:"), "PREVIEW_IS_NOT_SOURCE")
    actions = spec.get("action_points_ms", [])
    mapping, removed, duration = edit_list(spec["segments"], info["duration_ms"], actions)
    offset = (info["audio_start_us"] - info["video_start_us"]) / 1000
    require(offset < mapping[-1]["source_ms"][1] <= offset + info["audio_duration_ms"] + 1,
            "INCOMPLETE_AUDIO")
    expected, graph = video_plan(pts, mapping)
    mode = spec["mode"]
    size = dimensions(info, spec.get("preview_max_edge", 960) if mode == "preview" else None)
    tools = [run([name, "-version"]).splitlines()[0].decode() for name in ("ffmpeg", "ffprobe")]
    dependencies = [digest(Path(__file__)), tools, fingerprint, mode, mapping, actions, size]
    key = hashlib.sha256(json.dumps(dependencies).encode()).hexdigest()
    marker = f"{MARK}:{mode}:{key}"
    output_dir.mkdir(parents=True, exist_ok=True)
    dest = output_dir.resolve() / f"{mode}-{key}"
    video, receipt = dest / "clip.mp4", dest / "report.json"
    require(not dest.is_symlink() and not video.is_symlink() and not receipt.is_symlink(), "INVALID_OUTPUT")
    try:
        protect_inputs([video, receipt], [source, request])
    except ValueError:
        raise MediaError("INVALID_OUTPUT") from None
    reused = dest.exists()
    render_ms = 0
    with tempfile.TemporaryDirectory(prefix=".cut-", dir=output_dir) as tmp:
        work = video if reused else Path(tmp) / video.name
        if reused:
            require(video.is_file() and receipt.is_file(), "INCOMPLETE_RESULT")
        else:
            begin = time.monotonic()
            encode(source, work, spec, info, graph, expected, duration, size, marker)
            render_ms = round((time.monotonic() - begin) * 1000)
        checks = verify(source, work, info, size, mapping, pts, expected, actions, duration, marker)
        report = dict(schema_version=1, mode=mode, source_sha256=fingerprint, output_sha256=digest(work),
                      duration_ms=duration, mapping=mapping, removed=removed,
                      removed_ms=info["duration_ms"] - duration, time_compressed=bool(removed),
                      downscaled=max(size) < max(info["width"], info["height"]), checks=checks)
        serialized = json.dumps(report, sort_keys=True, allow_nan=False, indent=2) + "\n"
        require(source.is_file() and not source.is_symlink() and digest(source) == fingerprint,
                "SOURCE_CHANGED")
        if reused:
            require(receipt.stat().st_size == len(serialized) and receipt.read_bytes() == serialized.encode(),
                    "RESULT_CHANGED")
        else:
            (Path(tmp) / receipt.name).write_text(serialized, encoding="utf-8")
            # Publish both files together. Existing nonempty revisions cannot be replaced.
            require(not dest.exists(), "RESULT_EXISTS")
            os.rename(tmp, dest)
    return dict(ok=True, output=str(video), **report, source_pinned="source_sha256" in spec,
                reused=reused, render_ms=render_ms, elapsed_ms=round((time.monotonic() - started) * 1000))


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise MediaError("INVALID_ARGUMENTS")


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    try:
        args = parser.parse_args(argv)
        result = render(args.request, args.output_dir)
    except MediaError as exc:
        result = dict(ok=False, error=str(exc))
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, RuntimeError):
        result = dict(ok=False, error="INVALID_DATA")
    except OSError:
        result = dict(ok=False, error="LOCAL_IO_ERROR")
    print(json.dumps(result, allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
