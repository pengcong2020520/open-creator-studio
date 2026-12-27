"""Replay confirmed local edits from full-resolution originals into an independent, pending master."""
from __future__ import annotations

from array import array
import json
from pathlib import Path
import tempfile
import time

from engines.video_editing.src import repair_media as media
from engines.video_editing.src.workbench_media import MARK, require
from . import assets, edit, receipts, repairs, revision
from .storage import digest, encode, fingerprint, local, save


def _binding(project):
    candidate = project.data["repairs"]
    return {"timeline": candidate["timeline_digest"], "patch": candidate["files"]["patch"]["sha256"],
            "inputs": digest(encode(candidate["inputs"])), "confirmed": project.data["confirmed"]}


def _audio(base, timeline, paths, channels, duration):
    """Work from the verified original cut. Neither proxy audio nor an unchecked stem is an input."""
    stride = channels * 48
    samples = duration * stride
    original = media.pcm(base, channels)[:samples]
    require(len(original) == samples, "TRACK_LENGTH")
    sound = original[:]
    changed = [line for line in timeline["lines"] if "voice" in line or "original_ms" in line]
    for line in changed:
        a, b = line.get("original_ms", line["output_ms"])
        sound[a*stride:b*stride] = array("h", [0]) * ((b-a)*stride)
    for line in changed:
        start, end = line["output_ms"]
        a, b = line.get("original_ms", line["output_ms"])
        if line.get("voice"):
            patch = media.pcm(paths[line["voice"]], channels, formats=assets.FORMATS["audio"])
        else:
            patch = original[a*stride:b*stride]
        require(0 < len(patch) <= (end-start)*stride, "TAKE_EXCEEDS_SLOT")
        sound[start*stride:start*stride+len(patch)] = patch
    if bed := timeline["bed"]:
        background = media.pcm(paths[bed["asset"]], channels, formats=assets.FORMATS["audio"],
                               gain_db=bed["gain_db"], limit_ms=duration)
        for interval in timeline["duck_ms"]:
            media.duck(background, interval, stride)
        sound = media.mix(sound, background, 0, samples)
    return sound


def _rebuild(project, note, paths, files, base, original, scratch, output, key):
    timeline = project.data["repairs"]["timeline"]
    duration = note["duration_ms"]
    info, times, _ = media.inspect_media(base)
    channels = info["channels"]
    size = info["width"], info["height"]
    audio = _audio(base, timeline, paths, channels, duration)
    require(audio == media.pcm(files["preview"], channels), "REBUILT_AUDIO_DIFFERS_FROM_CANDIDATE")
    mix = scratch / "mix.wav"
    media.wav(mix, audio, channels)
    captions = repairs._captions(timeline)
    caption_file = scratch / "captions.srt" if captions else None
    if captions:
        save(caption_file, captions)
    windows = [line["output_ms"] for line in timeline["lines"]] + timeline["duck_ms"]
    checks = []
    pictures = list(timeline["pictures"].items())
    marker = f"{MARK}:final:repair-{key}"
    # First restore the mix and captions. Rebuild each visual edit at original resolution.
    before = base
    for index, (sid, operation) in enumerate([(None, None), *pictures]):
        after = output if index == len(pictures) else scratch / f"step-{index}.mp4"
        picture, visual, sound = None, [0, 0], [0, duration]
        if operation:
            visual = operation.get("output_ms", repairs._span(repairs._shot(note, sid)))
            windows.append(visual)
            sound = [0, 0]
            source, span, box = base, visual, None
            if operation["op"] == "picture":
                source, span = paths[operation["asset"]], operation["source_ms"]
            else:
                width, height = project.data["preview"]["technical"]["size"]
                box = [round(pos * size[i % 2] / (width, height)[i % 2] / 2) * 2
                       for i, pos in enumerate(operation["box"])]
            picture = scratch / f"picture-{index}.mp4"
            media.picture_patch(picture, source, span, size, box)
        media.mux(after, before, mix if not index else None, caption_file, picture, visual, times, duration,
                  marker=marker)
        check = media.verify(before, after, duration, channels, audio, captions, visual, sound, times, picture)
        checks.append({"shot_id": sid, "visual_ms": visual, "sound_ms": sound, **check})
        before = after
    rendered, pts, tag = media.inspect_media(output)
    require(tag == marker and pts == times and (rendered["width"], rendered["height"]) == size
            and rendered["audio_codec"] == "alac" and rendered["video_codec"] == "h264", "REPAIR_OUTPUT_MISMATCH")
    # Only timing transfers from the cut. Its RGB and audio scores refer to the original, not the new mix.
    clock = original["checks"]
    anchors = [{k: a[k] for k in ("source_ms", "output_ms", "audio_window_ms")} for a in clock["anchors"]]
    review = dict(ok=True, output=rendered, source=clock["source"], max_frame_drift_us=clock["max_frame_drift_us"],
                  anchors=anchors, steps=checks, scan=checks[-1]["scan"], independent_review="pending")
    return dict(schema_version=1, mode="final", repair=_binding(project), original_cut=original,
                source_sha256=note["sha256"], output_sha256=fingerprint(output), checks=review,
                duration_ms=duration, mapping=note["mapping"], removed=note["removed"],
                removed_ms=note["removed_ms"], repair_windows_ms=windows, downscaled=False)


def saved(project, note, row):
    """Reopen only after the original, all edits and current permissions have been validated."""
    revision.current(project, final=True)
    binding = _binding(project)
    item = project.data["delivery"]
    root = f"交付/局改/{digest(encode(binding))}"
    require(item["file"] == root + "/clip.mp4" and item["report"] == root + "/report.json"
            and item["repair"] == binding, "WRONG_REPAIR_VERSION")
    video = local(project.folder, item["file"])
    raw = local(project.folder, item["report"]).read_bytes()
    report = json.loads(raw)
    require(digest(raw) == item["report_sha256"] and fingerprint(video) == item["sha256"] == report["output_sha256"]
            and report["repair"] == binding and report["mode"] == "final" and report["downscaled"] is False,
            "REPAIR_DELIVERY_CHANGED")
    receipts.check_report(report["original_cut"], "final", note, row["probe"])
    expected = receipts.binding(project, note, "final", report)
    checks = report["checks"]
    original = report["original_cut"]["checks"]
    require(all(item[k] == value for k, value in expected.items()) and checks["ok"] is True
            and checks["independent_review"] == "pending" and checks["steps"]
            and all(report[k] == note[k] for k in ("mapping", "duration_ms", "removed", "removed_ms"))
            and all(checks["output"][k] == original["output"][k] for k in ("width", "height", "frames", "channels"))
            and checks["output"]["audio_codec"] == "alac" and report["source_sha256"] == note["sha256"]
            and [[a["source_ms"], a["output_ms"]] for a in checks["anchors"]] == receipts.anchors(note),
            "REPAIR_REPORT_MISMATCH")
    return report


def render(project, source, row, note):
    start = time.monotonic()
    if project.data["delivery"]:
        report = saved(project, note, row)
        info, _, tag = media.inspect_media(local(project.folder, project.data["delivery"]["file"]))
        require(info == report["checks"]["output"] and tag == f"{MARK}:final:repair-{digest(encode(_binding(project)))}",
                "REPAIR_OUTPUT_MISMATCH")
        return {**project.status(), "status": "reused", "reused": True, "render_ms": 0}
    _, paths, files = revision.current(project, final=True)
    binding = _binding(project)
    key = digest(encode(binding))
    root = local(project.folder, f"交付/局改/{key}")
    with tempfile.TemporaryDirectory(dir=project.folder, prefix=".master-") as tmp:
        work = Path(tmp)
        stage = work / "master"
        stage.mkdir()
        cut = work / "cut"
        response = edit.encode_original(source, note, "final", work, cut)
        require(response.get("ok") is True, response.get("error", "ORIGINAL_RECONNECT_FAILED"))
        relative, original, _ = receipts.validate_output(response, cut, "final", note, row["probe"])
        report = _rebuild(project, note, paths, files, cut / relative, original, work, stage / "clip.mp4", key)
        raw = encode(report)
        save(stage / "report.json", raw)
        revision.current(project, final=True)
        project.unchanged()
        if root.exists():
            require(fingerprint(local(root, "clip.mp4")) == report["output_sha256"]
                    and local(root, "report.json").read_bytes() == raw, "EXISTING_MASTER_CHANGED")
        else:
            root.parent.mkdir(parents=True, exist_ok=True)
            stage.rename(root)
        elapsed = round((time.monotonic() - start) * 1000)
        result = dict(**receipts.binding(project, note, "final", report), repair=binding,
                      file=str((root / "clip.mp4").relative_to(project.folder)),
                      report=str((root / "report.json").relative_to(project.folder)),
                      report_sha256=digest(raw), sha256=report["output_sha256"], review={"state": "pending"},
                      confirmed=project.data["confirmed"], based_on=project.base, reused=False, render_ms=elapsed)
        return {**project.commit(reason="repair_final", delivery=result, package=None),
                "status": "exported", "reused": False, "render_ms": elapsed}
