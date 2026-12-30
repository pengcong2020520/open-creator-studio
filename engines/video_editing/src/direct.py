"""Small local cuts on explicitly authorized files. No project or saved edit list."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from array import array
from fractions import Fraction
from pathlib import Path

from engines.path_checks import protect_inputs
from . import repair_media as media
from .workbench_media import LOCAL, MARK, MediaError, Parser, dimensions, probe, require, run, scan_output


def local(path, suffixes=None):
    require(".." not in path.parts and not re.match(r"^[\w+.-]+:", str(path)), "INVALID_PATH")
    path = path.absolute()
    for part in (path, *path.parents):
        require(not part.is_symlink() or str(part) in ("/tmp", "/var"), "LINKED_PATH")
    # Registered copies must stay on the versioned path, even after a grant is revoked.
    require(not any(os.path.lexists(p / ".工作台.json") or os.path.lexists(p / "本期.md")
                    for p in path.parents), "USE_WORKBENCH")
    if suffixes:
        require(path.suffix.lower() in suffixes and path.is_file()
                and path.stat().st_nlink == 1 and path.stat().st_size > 0, "INVALID_INPUT")
    return path.resolve()


def seconds(value):
    require(re.fullmatch(r"(?:\d+\.?\d{0,3}|\.\d{1,3})", value), "INVALID_TIME")
    return int(Fraction(value) * 1000)


def source_info(path):
    data = probe(path, "stream=codec_type,width,height,avg_frame_rate,r_frame_rate,duration,start_time:"
                 "stream_disposition=attached_pic:stream_side_data=rotation:format=duration:format_tags=comment")
    video = [s for s in data["streams"] if s["codec_type"] == "video"]
    audio = [s for s in data["streams"] if s["codec_type"] == "audio"]
    require(len(video) == 1 and not video[0]["disposition"]["attached_pic"], "EXPECTED_ONE_VIDEO")
    require(len(audio) <= 1, "AMBIGUOUS_AUDIO")
    require(not data["format"].get("tags", {}).get("comment", "").startswith(MARK + ":preview:"),
            "PREVIEW_IS_NOT_SOURCE")
    v = video[0]
    rotation = next((s["rotation"] for s in v.get("side_data_list", []) if "rotation" in s), 0)
    require(rotation % 90 == 0 and 0 < min(v["width"], v["height"]) and
            max(v["width"], v["height"]) <= 8192, "INVALID_GEOMETRY")
    duration = float(v.get("duration") or data["format"]["duration"])
    if v["avg_frame_rate"] != v["r_frame_rate"] or not v.get("duration"):
        # The VFR stream duration can omit the last frame. Probe only tail packet times.
        start = float(v.get("start_time", 0))
        tail = probe(path, "packet=pts_time,duration_time", "-select_streams", "v:0",
                     "-read_intervals", f"{max(0, start + duration - 2)}%")
        ends = [float(p["pts_time"]) + float(p["duration_time"]) - start
                for p in tail.get("packets", []) if "pts_time" in p and "duration_time" in p]
        if ends:
            duration = max(ends)
    rate = Fraction(v["avg_frame_rate"]).limit_denominator(1001)
    require(0 < rate <= 240 and duration > 0, "INVALID_CLOCK")
    return round(duration * 1000), dimensions(dict(v, rotation=rotation % 360), None), rate, bool(audio)


# A tiny monochrome clock also works on FFmpeg builds without drawtext or system fonts.
DIGITS = ("75557", "26227", "71747", "71717", "55711", "74717", "74757", "71111", "75757", "75717",
          "02020", "00002")


def clock(path, start, rate, count):
    with path.open("xb") as stream:
        for n in range(count):
            ms = start + round(n * 1000 / rate)
            h, rem = divmod(ms, 3600000)
            m, rem = divmod(rem, 60000)
            s, ms = divmod(rem, 1000)
            stamp = f"{h:02}:{m:02}:{s:02}.{ms:03}"
            glyphs = [DIGITS["0123456789:.".index(c)] for c in stamp]
            width = len(stamp) * 4 + 2
            stream.write(bytes(width))
            for y in range(5):
                stream.write(b"\0" + bytes(255 if int(g[y]) & bit else 0
                                           for g in glyphs for bit in (4, 2, 1, 0)) + b"\0")
            stream.write(bytes(width))
    return width


def encode(command, dest, size, rate):
    if sys.platform == "darwin":
        try:
            if b"h264_videotoolbox" in run(["ffmpeg", "-hide_banner", "-encoders"]):
                bitrate = max(500000, round(size[0] * size[1] * rate / 6))
                run([*command, "-c:v", "h264_videotoolbox", "-b:v", str(bitrate), str(dest)], "HARDWARE_ENCODE")
                return "h264_videotoolbox"
        except MediaError:
            dest.unlink(missing_ok=True)  # Only the private, incomplete encode.
    run([*command, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(dest)], "ENCODE_FAILED")
    return "libx264"


def cut(clips, info, dest, peek, mute, mixing):
    _, size, rate, _ = info[clips[0][0]]
    w, h = size
    sound = not mute and any(info[path][3] for path, _, _ in clips)
    command = [*media.FF, "-filter_complex_threads", "1"]
    graph = []
    elapsed = frames = 0
    for i, (path, start, end) in enumerate(clips):
        length = end - start
        elapsed += length
        # Round cumulative boundaries so many fractional cuts cannot accumulate drift.
        count = round(elapsed * rate / 1000) - frames
        require(count > 0, "SUBFRAME_CLIP")
        frames += count
        command += [*LOCAL, "-ss", str(start / 1000), "-t", str(length / 1000), "-i", str(path)]
        graph.append(f"[{i}:v:0]fps={rate}:start_time=0:eof_action=pass,tpad=stop_mode=clone:stop=1,"
                     f"trim=end_frame={count},scale={w}:{h}:force_original_aspect_ratio=decrease,"
                     f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[v{i}]")
        if sound:
            audio = (f"[{i}:a:0]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo,apad"
                     if info[path][3] else "anullsrc=r=48000:cl=stereo")
            graph.append(f"{audio},atrim=end_sample={length * 48},asetpts=PTS-STARTPTS[a{i}]")
    n = len(clips)
    # The overlay and pictures must have exactly the same time base, even at fractional rates.
    video = "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,settb={1/rate},setpts=N"
    if peek:
        raw = dest.parent / "clock.gray"
        width = clock(raw, clips[0][1], rate, frames)
        scale = max(1, min(w // width, h // 7, max(2, w // 270)))
        require(w >= width and h >= 7, "TOO_SMALL_FOR_CLOCK")
        command += ["-f", "rawvideo", "-pixel_format", "gray", "-video_size", f"{width}x7",
                    "-framerate", str(rate), "-i", str(raw)]
        graph += [video + "[picture]", f"[1:v]scale=iw*{scale}:ih*{scale}:flags=neighbor[clock]"]
        video = "[picture][clock]overlay=x=0:y=H-h"
    graph.append(video + "[video]")
    tracks = []
    if sound:
        audio = "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1"
        filters = "asetpts=N/SR/TB" if mixing else media.playback_filter(elapsed, normalize=not peek)
        graph.append(f"{audio},{filters}[audio]")
        tracks = ["-map", "[audio]", *(["-c:a", "alac"] if mixing else media.AAC)]
    marker = f"{MARK}:preview:peek" if peek else "ocs-render"
    command += ["-filter_complex", ";".join(graph), "-map", "[video]", *tracks, "-r", str(rate),
                "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1",
                "-metadata", f"comment={marker}", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    return encode(command, dest, size, rate), sound, rate, frames


def soundtrack(source, sound, voice, bed, duration):
    total = duration * 96  # 48 kHz stereo, measured in milliseconds.

    def track(path, formats, gain):
        samples = media.pcm(path, 2, formats=formats, gain_db=gain, limit_ms=duration + 1)
        require(samples, "EMPTY_AUDIO")
        if path == voice:
            require(len(samples) <= total, "VOICE_TOO_LONG")
        length = (len(samples) + 95) // 96
        del samples[total:]
        samples.extend(array("h", [0]) * (total - len(samples)))
        return samples, length

    original = track(source, LOCAL[-1], -9 if voice else -3)[0] if sound else array("h", [0]) * total
    if bed:
        background, _ = track(bed, "wav,aac,mov,mp4,m4a,3gp,3g2,mj2,flac,mp3,ogg", -18)
        original = media.mix(original, background, 0, total)
    if voice:
        speech, length = track(voice, "wav", -6)
        media.duck(original, [0, length], 96, floor_gain=0.32, attack_ms=20, release_ms=80)
        original = media.mix(speech, original, 0, total)
    path = source.parent / "mix.wav"
    media.wav(path, original, 2)
    return path


def captions(path, duration):
    def timestamp(value):
        require(re.fullmatch(r"\d{2,}:[0-5]\d:[0-5]\d,\d{3}", value), "INVALID_SRT")
        h, m, s, ms = map(int, re.split("[:,]", value))
        return ((h * 60 + m) * 60 + s) * 1000 + ms

    lines = []
    for block in re.split(r"\n[ \t]*\n+", path.read_text(encoding="utf-8-sig").strip()):
        fields = block.splitlines()
        require(len(fields) >= 3 and fields[0].isdigit(), "INVALID_SRT")
        interval = [timestamp(t) for t in re.split(r"\s*-->\s*", fields[1])]
        require(len(interval) == 2 and interval[1] <= duration, "CAPTION_OUT_OF_RANGE")
        lines.append(dict(output_ms=interval, caption="\n".join(fields[2:])))
    return media.subtitles(lines, preserve_text=True)


def verify(path, duration, sound, rate, count, srt):
    streams = probe(path, "stream=codec_type,duration,start_time,nb_frames")["streams"]
    video, = [s for s in streams if s["codec_type"] == "video"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    video_ms = round(float(video["duration"]) * 1000)
    require(int(video["nb_frames"]) == count and len(audio) == int(sound), "STREAM_MISMATCH")
    require(all(abs(float(s["start_time"])) <= .001 for s in [video, *audio]), "START_MISMATCH")
    audio_ms = round(float(audio[0]["duration"]) * 1000) if sound else None
    require(abs(video_ms - duration) <= 500 / rate + 1 and
            (not sound or abs(audio_ms - duration) <= 2), "TIMING_MISMATCH")
    if sound:
        scan = scan_output(path)
        require(not scan["clipping_risk"], "CLIPPING_RISK")
    else:
        run([*media.FF, *LOCAL, "-i", str(path), "-map", "0:v:0", "-f", "null", "-"])
        scan = {}
    if srt:
        actual = run([*media.FF, *LOCAL, "-i", str(path), "-map", "0:s:0", "-f", "srt", "pipe:1"])
        require(actual.replace(b"\r\n", b"\n").strip() == srt.strip(), "CAPTION_MISMATCH")
    return dict(video_ms=video_ms, audio_ms=audio_ms, frames=count, scan=scan, captions=bool(srt))


def identity(path):
    st = path.lstat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def execute(args):
    peek = args.action == "peek"
    if peek:
        args.clip = [(args.source, args.start, args.end)]
    elif args.source:
        args.clip = [(args.source, *pair) for pair in args.segment or [(None, None)]]
    else:
        require(not args.segment, "SEGMENT_NEEDS_SOURCE")
    clips = [(local(Path(p), {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}), a, b)
             for p, a, b in args.clip]
    voice = local(args.voice, {".wav"}) if args.voice else None
    bed = local(args.bed, {".wav", ".m4a", ".flac", ".mp3", ".aac", ".ogg"}) if args.bed else None
    caption = local(args.srt, {".srt"}) if args.srt else None
    files = {p for p, _, _ in clips}
    inputs = {p: identity(p) for p in (*files, voice, bed, caption) if p}
    out = local(args.out / "peek.mp4" if peek else args.out)
    require(out.suffix.lower() == ".mp4" and 0 <= args.frames <= 64, "INVALID_OUTPUT")
    stills = [local(out.parent / f"frame-{i+1:03}.png") for i in range(args.frames)]
    try:
        protect_inputs([out, *stills], inputs)
    except ValueError:
        raise MediaError("PROTECTED_INPUT") from None
    require(not any(os.path.lexists(p) for p in (out, *stills)), "OUTPUT_EXISTS")
    info = {p: source_info(p) for p in files}
    clips = [(p, seconds(a), seconds(b)) if a is not None else (p, 0, info[p][0]) for p, a, b in clips]
    require(all(0 <= a < b <= info[p][0] for p, a, b in clips), "INVALID_RANGE")
    duration = sum(b - a for _, a, b in clips)
    srt = captions(caption, duration) if caption else None
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as scratch:
        stage = Path(scratch)
        base = stage / "base.mp4"
        encoder, sound, rate, count = cut(clips, info, base, peek, args.mute, bool(voice or bed))
        video = base
        if voice or bed or srt:
            audio = soundtrack(base, sound, voice, bed, duration) if voice or bed else None
            text = stage / "captions.srt" if srt else None
            if text:
                text.write_bytes(srt)
            video = stage / "render.mp4"
            media.mux(video, base, audio, text, None, None, None, duration, marker="ocs-render", playback=True)
            sound = sound or bool(audio)
        check = verify(video, duration, sound, rate, count, srt)
        if stills:
            require(len(stills) <= count, "TOO_MANY_STILLS")
            select = "+".join(f"eq(n,{round(i*(count-1)/max(1,len(stills)-1))})" for i in range(len(stills)))
            run([*media.FF, *LOCAL, "-i", str(video), "-vf", f"select='{select}'", "-fps_mode", "passthrough",
                 "-frames:v", str(len(stills)), "-c:v", "png", str(stage / "frame-%03d.png")])
        require(all(identity(p) == before for p, before in inputs.items()), "INPUT_CHANGED")
        for still in stills:
            os.link(stage / still.name, still)
        os.link(video, out)
    return dict(ok=True, output=str(out), encoder=encoder, source_ms=[[a, b] for _, a, b in clips],
                timecode=peek, stills=list(map(str, stills)), **check)


def main(action, argv):
    parser = Parser(prog=f"ocs {action}", description=__doc__, allow_abbrev=False)
    parser.set_defaults(action=action, frames=0, voice=None, bed=None, srt=None)
    parser.add_argument("--out", type=Path, required=True, help="new MP4 file" if action == "render" else "directory")
    parser.add_argument("--mute", action="store_true", help="omit source sound")
    if action == "peek":
        parser.add_argument("--source", required=True)
        parser.add_argument("--start", required=True, help="source seconds")
        parser.add_argument("--end", required=True, help="source seconds")
        parser.add_argument("--frames", type=int, nargs="?", const=3, help="save N evenly spaced PNGs (default 3)")
    else:
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--source", help="one video, full duration unless --segment is supplied")
        group.add_argument("--clip", nargs=3, action="append", metavar=("FILE", "START", "END"),
                           help="repeat in playback order, times in seconds")
        parser.add_argument("--segment", nargs=2, action="append", metavar=("START", "END"),
                            help="repeat for --source in playback order, times in seconds")
        parser.add_argument("--voice", type=Path, help="authorized WAV starting at the first output frame")
        parser.add_argument("--bed", type=Path, help="authorized background audio")
        parser.add_argument("--srt", type=Path, help="UTF-8 subtitles on the output clock")
    try:
        result = execute(parser.parse_args(argv))
    except MediaError as exc:
        result = dict(ok=False, error=str(exc))
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, RuntimeError):
        result = dict(ok=False, error="INVALID_INPUT_OR_OUTPUT")
    except OSError:
        result = dict(ok=False, error="LOCAL_IO_ERROR")
    print(json.dumps(result, allow_nan=False))
    return 0 if result["ok"] else 1
