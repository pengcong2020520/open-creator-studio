"""Lossless review copies for localized edits. Call only with resolved, licensed inputs."""
from __future__ import annotations

import math
import sys
import wave
from array import array
from bisect import bisect_left, bisect_right
from pathlib import Path

from .editing import subtitle_lint_and_emit
from .workbench_media import LOCAL, inspect_media, probe, require, run, scan_output


RATE = 48000
FF = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n"]
AAC = ["-c:a", "aac", "-b:a", "192k", "-ar", str(RATE)]
LOSSLESS = ["-c:v", "libx264", "-preset", "veryfast", "-qp", "0", "-bf", "0",
            "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", "-enc_time_base:v", "1:1000000",
            "-video_track_timescale", "1000000"]


def playback_filter(duration, *, normalize=True):
    # Reset the concatenated time base after compensating for limiter lookahead.
    level = "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000," if normalize and duration >= 400 else ""
    return level + f"alimiter=limit=0.84:level=0:latency=1,asetpts=N/SR/TB,atrim=end_sample={duration * 48}"


def pcm(path: Path, channels: int, *, formats=LOCAL[-1], gain_db=0, limit_ms=None):
    limit = ["-t", str(limit_ms / 1000)] if limit_ms else []
    raw = run([*FF, "-protocol_whitelist", "file", "-format_whitelist", formats, "-i", str(path),
               "-map", "0:a:0", *limit, "-af", f"volume={gain_db}dB", "-ac", str(channels),
               "-ar", str(RATE), "-f", "s16le", "pipe:1"])
    samples = array("h", raw)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def wav(path, samples, channels):
    if sys.byteorder != "little":
        samples = samples[:]
        samples.byteswap()
    with wave.open(str(path), "wb") as stream:
        stream.setparams((channels, 2, RATE, 0, "NONE", ""))
        stream.writeframes(samples.tobytes())


def measured_take(path):
    """Read a freshly authorized PCM take. The caller binds this clock to its digest."""
    try:
        with wave.open(str(path), "rb") as stream:
            channels, width, rate, count, _, _ = stream.getparams()
            require(count > 0 and len(stream.readframes(count)) == count * channels * width, "TRUNCATED_TAKE")
    except (EOFError, wave.Error) as exc:
        raise ValueError("INVALID_TAKE") from exc
    duration = round(count * 1000 / rate)
    return dict(source_samples=[0, count], sample_rate=rate, channels=channels, bit_depth=width * 8,
                duration_ms=duration, source_ms=[0, duration])


def timing_proposal(sentences, index, length, locks, duration):
    """Spend only known gaps. Propose absolute positions on the current editing timeline."""
    line = sentences[index]
    start, end = line["output_ms"]
    following = sentences[index + 1:]
    next_start = following[0]["output_ms"][0] if following else duration
    next_lock = min([duration, *(p for p in locks if p >= end)])
    available = min(next_start, next_lock) - end
    extra = start + length - end
    used = min(max(extra, 0), available)
    result = dict(output_ms=[start, end], proposed_ms=[start, start + length], delta_ms=extra,
                  available_ms=available, consumed_ms=used, overflow_ms=max(0, extra - used),
                  next_lock_ms=next_lock, moves=[])
    if line["on_camera"] is not False:
        return dict(result, conflict="LIP_SYNC_REQUIRED")
    if any(start <= point < end for point in locks):
        return dict(result, conflict="CHECK_WORD_ANCHOR")
    cursor = start + length
    if cursor > next_lock:
        return dict(result, conflict="LOCKED_TIMING")
    moves = []
    for row in following:
        a, b = row["output_ms"]
        offset = cursor - a
        if offset <= 0:
            break
        if row.get("movable") is not True or row["on_camera"] is not False or b + offset > next_lock:
            return dict(result, conflict="LOCKED_TIMING")
        moves.append(dict(segment_id=row["segment_id"], sentence_id=row["sentence_id"],
                          from_ms=[a, b], to_ms=[a + offset, b + offset]))
        cursor = b + offset
    return dict(result, moves=moves)


def quiet(samples):
    return bool(samples) and sum(x * x for x in samples) <= len(samples) * 104 ** 2


def voice_fit(stem, patch, line, locks, stride):
    """Never squeeze the following action, truncate a tail or replace a speaking face."""
    start, end = line["output_ms"]
    length = math.ceil(len(patch) / stride)
    limit = min(t for t in locks if t >= end)
    available = 0
    for ms in range(end, min(limit, end + line["pause_ms"])):
        if not quiet(stem[ms * stride:(ms + 1) * stride]):
            break
        available += 1
    extra = max(0, length - (end - start))
    result = dict(duration_ms=length, available_ms=available, extra_ms=extra,
                  overflow_ms=max(0, extra - available), next_lock_ms=limit,
                  quiet_head=quiet(patch[:10 * stride]), quiet_tail=quiet(patch[-10 * stride:]),
                  original_edges_quiet=quiet(stem[start*stride:(start+10)*stride])
                  and quiet(stem[(end-10)*stride:end*stride]), on_camera=line["on_camera"])
    if result["overflow_ms"]:
        result["conflict"] = "LOCKED_TIMING"
    elif line["on_camera"]:
        result["conflict"] = "LIP_SYNC_REQUIRED"
    elif any(start <= p < end for p in line.get("action_points_ms", [])):
        result["conflict"] = "CHECK_WORD_ANCHOR"
    elif quiet(patch) or not all(result[k] for k in ("quiet_tail", "quiet_head", "original_edges_quiet")):
        result["conflict"] = "CHECK_AUDIO_BOUNDARY"
    return result


def duck(bed, interval, stride, *, floor_gain=0, attack_ms=8, release_ms=8):
    """Keep the original mute by default. A positive floor fades smoothly in dB."""
    start, end = interval
    require(all(type(v) is int and v > 0 for v in (attack_ms, release_ms))
            and type(floor_gain) in (float, int) and 0 <= floor_gain <= 1, "INVALID_DUCK_ENVELOPE")
    samples = (end - start) * 48
    scale = min(48, samples / (attack_ms + release_ms))
    attack, release = attack_ms * scale, release_ms * scale
    for n in range(samples):
        t = min(1, n / attack, (samples - 1 - n) / release)
        gain = floor_gain ** (t * t * (3 - 2 * t)) if floor_gain else 1 - t
        i = start * stride + n * (stride // 48)
        for j in range(i, i + stride // 48):
            bed[j] = round(bed[j] * gain)


def mix(stem, bed, first, last):
    if bed is None:
        return stem[first:last]
    require(len(stem) == len(bed), "BED_COVERAGE")
    mixed = array("h")
    for i in range(first, last):
        value = stem[i] + bed[i]
        require(-32768 < value < 32767, "MIX_CLIPPING")
        mixed.append(value)
    return mixed


def subtitles(lines, *, preserve_text=False):
    if not lines:
        return b""
    rows = [{"start_s": line["output_ms"][0] / 1000, "end_s": line["output_ms"][1] / 1000,
             "text": line["caption"]} for line in lines]
    result = subtitle_lint_and_emit(rows, preserve_text=preserve_text)
    require(result["ok"], "CAPTION_TIMING_OR_TEXT")
    require(preserve_text or result["srt_text"].splitlines()[2::4] == [row["text"] for row in rows],
            "CAPTION_NORMALIZATION_REQUIRED")
    return result["srt_text"].strip().encode() + b"\n"


def no_subtitle_stream(path):
    streams = probe(path, "stream=codec_type")["streams"]
    require(all(s["codec_type"] != "subtitle" for s in streams), "EXISTING_SUBTITLE_TRACK")


def _times(source):
    frames = probe(source, "frame=best_effort_timestamp_time", "-select_streams", "v:0", "-show_frames")["frames"]
    times = [round(float(f["best_effort_timestamp_time"]) * 1e6) for f in frames]
    require(times and all(a < b for a, b in zip(times, times[1:])), "INVALID_PICTURE_CLOCK")
    return times


def picture_patch(path, source, source_ms, size, box=None):
    start, end = source_ms
    times = _times(source)
    lo, hi = [bisect_left(times, times[0] + t * 1000) for t in (start, end)]
    require(lo < hi and times[lo] == times[0] + start * 1000, "PICTURE_NOT_FRAME_ALIGNED")
    tail = times[0] + end * 1000 - times[hi - 1]
    filters = f"trim=start_frame={lo}:end_frame={hi},setpts=PTS-STARTPTS"
    if box:
        x, y, w, h = box
        require(w > 0 and h > 0 and x >= 0 and y >= 0 and x + w <= size[0] and y + h <= size[1]
                and w * size[1] == h * size[0] and all(n % 2 == 0 for n in box), "INVALID_FOCUS_BOX")
        filters += f",crop={w}:{h}:{x}:{y}"
    filters += (f",scale={size[0]}:{size[1]}:force_original_aspect_ratio=decrease,"
                f"pad={size[0]}:{size[1]}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    run([*FF, *LOCAL, "-i", str(source), "-map", "0:v:0", "-vf", filters, *LOSSLESS,
         "-bsf:v", f"setts=duration='if(eq(N,{hi-lo-1}),{tail},DURATION)'",
         "-map_metadata", "-1", "-map_chapters", "-1", str(path)])
    frames = probe(path, "frame=best_effort_timestamp_time,duration_time,pkt_duration_time",
                   "-select_streams", "v:0", "-show_frames")["frames"]
    require(frames, "EMPTY_PICTURE")
    last = frames[-1]
    tail = float(last.get("duration_time") or last.get("pkt_duration_time", 0))
    duration = float(last["best_effort_timestamp_time"]) + tail
    require(abs(round(duration * 1000) - (end - start)) <= 1, "PICTURE_NOT_FRAME_ALIGNED")


def mux(dest, before, audio, captions, picture, interval, times, duration, *,
        marker="ocs-cut-v1:preview:repair", playback=False):
    args = [*FF, "-filter_complex_threads", "1", *LOCAL, "-i", str(before)]
    inputs = 1
    if picture:
        start, end = interval
        tail_us = duration * 1000 - times[-1]
        args += [*LOCAL, "-i", str(picture)]
        inputs += 1
        graph = (f"[1:v]setpts=PTS+{start}/1000/TB[patch];"
                 f"[0:v][patch]overlay=enable='gte(t,{start/1000})*lt(t,{end/1000})'[v]")
        video_map = ["-filter_complex", graph, "-map", "[v]", *LOSSLESS,
                     "-bsf:v", f"setts=duration='if(eq(N,{len(times)-1}),{tail_us},DURATION)'"]
    else:
        video_map = ["-map", "0:v:0", "-c:v", "copy"]
    if audio:
        args += ["-f", "wav", "-i", str(audio)]
        codec = [*AAC, "-af", playback_filter(duration)] if playback else ["-c:a", "alac"]
        audio_map = ["-map", f"{inputs}:a:0", *codec]
        inputs += 1
    else:
        audio_map = ["-map", "0:a:0?" if playback else "0:a:0", "-c:a", "copy"]
    subtitle_map = []
    if captions:
        args += ["-f", "srt", "-i", str(captions)]
        subtitle_map = ["-map", f"{inputs}:s:0", "-c:s", "mov_text", "-disposition:s:0", "default"]
    run([*args, *video_map, *audio_map, *subtitle_map, "-map_metadata", "-1", "-map_chapters", "-1",
         "-metadata", f"comment={marker}", "-movflags", "+faststart", str(dest)],
        "PREVIEW_ENCODE_FAILED")


def frame_hashes(path):
    raw = run([*FF, *LOCAL, "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough",
               "-f", "framehash", "-hash", "sha256", "pipe:1"])
    return [line.rsplit(b",", 1)[1].strip() for line in raw.splitlines() if not line.startswith(b"#")]


def verify(before, after, duration, channels, expected_mix, captions, visual_ms, sound_ms, times, picture):
    """Check all decoded pictures, all PCM samples and the embedded caption track."""
    info, pts, _ = inspect_media(after)
    require(pts == times and info["duration_ms"] == duration and info["channels"] == channels
            and abs(info["audio_duration_ms"] - duration) <= 1, "CLOCK_CHANGED")
    old, new = frame_hashes(before), frame_hashes(after)
    require(len(pts) == len(old) == len(new), "FRAME_COUNT_CHANGED")
    lo, hi = (bisect_left(pts, ms * 1000) for ms in visual_ms)
    require(old[:lo] == new[:lo] and old[hi:] == new[hi:], "UNRELATED_FRAME_CHANGED")
    if picture:
        patch_pts = _times(picture)
        patch = frame_hashes(picture)
        require(hi > lo and patch_pts[0] == 0 and len(patch) == len(patch_pts), "MISSING_PICTURE")
        expected = [patch[bisect_right(patch_pts, t - pts[lo]) - 1] for t in pts[lo:hi]]
        require(new[lo:hi] == expected, "WRONG_PICTURE")
    stride = channels * 48
    a, b = (ms * stride for ms in sound_ms)
    current = pcm(after, channels)
    previous = pcm(before, channels)
    require(len(current) == duration * stride and len(previous) >= duration * stride
            and current[:a] == previous[:a] and current[b:] == previous[b:len(current)], "OTHER_SOUND_CHANGED")
    require(expected_mix is None or current == expected_mix, "MIX_MISMATCH")
    if captions:
        actual = run([*FF, *LOCAL, "-i", str(after), "-map", "0:s:0", "-f", "srt", "pipe:1"])
        require(actual.replace(b"\r\n", b"\n").strip() == captions.strip(), "CAPTION_MISMATCH")
    return dict(frame_count=len(pts), frames_outside_match=len(pts) - hi + lo,
                changed_frames=sum(x != y for x, y in zip(old, new)),
                audio_frames_outside_match=(len(current) - b + a) // channels,
                caption_readback=bool(captions), scan=scan_output(after), independent_review="pending")


def cover(source, at_us, target):
    times = _times(source)
    frame = bisect_right(times, times[0] + at_us) - 1
    require(frame >= 0, "COVER_OUTSIDE_SHOT")
    run([*FF, *LOCAL, "-i", str(source), "-vf", f"select=eq(n\\,{frame})", "-map", "0:v:0", "-frames:v", "1",
         "-map_metadata", "-1", "-c:v", "png", str(target)])
    require(target.is_file() and target.stat().st_size > 0, "MISSING_COVER_FRAME")
    return times[frame] - times[0]
