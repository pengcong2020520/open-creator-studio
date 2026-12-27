"""Create reviewable, reversible patches on a verified workbench preview."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
import time
from array import array
from copy import deepcopy
from pathlib import Path

from engines.profile_coach.src.transactions import directory_lock
from engines.video_editing.src import repair_media as media
from engines.video_editing.src.workbench_media import require
from . import assets, edit, receipts, storage
from .storage import Project, digest, encode, fingerprint, local, name, save


FIELDS = {
    "reset": set(),
    "prepare": {"lines", "locks_ms", "burned_ms", "bed"},
    "audio": {"line_id", "asset"},
    "caption": {"line_id", "caption"},
    "picture": {"shot_id", "asset", "source_ms", "reason"},
    "focus": {"shot_id", "box", "reason"},
    "original": {"shot_id", "reason"},
    "mix": {"duck_ms"},
    "cover": {"shot_id", "at_ms"},
}


def _live(source, timeline):
    refs = {source: "video"}
    for item in timeline["lines"]:
        if "voice" in item:
            refs[item["voice"]] = "audio"
    if timeline["bed"]:
        refs[timeline["bed"]["asset"]] = "audio"
    for item in timeline["pictures"].values():
        if "asset" in item:
            refs[item["asset"]] = "video"
    return refs


def _grants(project, refs, pinned):
    """Check every grant from the project catalog BEFORE resolve reads any media."""
    bindings = {}
    for ref, category in refs.items():
        require(re.fullmatch(r"A[0-9a-f]{12}@[1-9][0-9]*", ref) and category in ("audio", "video"),
                "INVALID_REFERENCE")
        rows = [r for r in assets.records(project, category)[2] if r["ref"] == ref]
        require(len(rows) == 1 and rows[0]["status"] == "online", "OFFLINE")
        item = rows[0]
        grant = item.get("grant") or {}
        require(grant.get("use") in ("preview", "final") and grant.get("project") == project.data["id"]
                and grant.get("ref") == ref and grant.get("category") == category and grant.get("permit")
                and grant.get("sha256") == item["sha256"] and grant.get("kind") in assets.KINDS,
                "MISSING_PERMISSION")
        binding = dict(category=category, sha256=item["sha256"], grant=digest(encode(grant)),
                       kind=grant["kind"], use=grant["use"])
        require(ref not in pinned or binding == pinned[ref], "PERMISSION_CHANGED")
        bindings[ref] = binding
    return bindings


def _inputs(project, request, prior):
    plan, preview = project.data["plan"], project.data["preview"]
    require(plan and preview and plan["file"] == f"剪辑/{plan['digest']}.json"
            and re.fullmatch("[0-9a-f]{64}", plan["digest"]), "NEED_VERIFIED_PREVIEW")
    pinned = prior["inputs"] if prior else {}
    refs = {plan["asset"]: "video"}
    if prior:
        require(prior["project"] == project.data["id"] and prior["plan"] == plan["digest"]
                and prior["source_preview"] == preview["sha256"], "STALE_REPAIR")
        refs = _live(plan["asset"], prior["timeline"])
        require(prior["timeline_digest"] == digest(encode(prior["timeline"]))
                and refs == {k: v["category"] for k, v in pinned.items()}, "REPAIR_STATE_CHANGED")
    if request["op"] in ("picture", "audio"):
        require(request["op"] == "audio" or not request["asset"].startswith("Q"), "INVALID_REFERENCE")
        refs[request["asset"]] = "video" if request["op"] == "picture" else "audio"
    if request.get("bed"):
        require(not request["bed"]["asset"].startswith("Q"), "INVALID_REFERENCE")
        refs[request["bed"]["asset"]] = "audio"
    # The sentence service is the only authority for Q references. Do not register its WAV
    # again as an ordinary asset, which would lose the identity permit and approval checks.
    takes = {ref for ref in refs if ref.startswith("Q")}
    bindings = _grants(project, {ref: category for ref, category in refs.items() if ref not in takes}, pinned)
    take_paths = {}
    if takes:
        from . import revision
        for ref in sorted(takes):
            binding, path = revision.resolve_take(project, ref, prior, request)
            bindings[ref] = binding
            if path:
                take_paths[ref] = path
    require(preview["grant"] == bindings[plan["asset"]]["grant"], "PERMISSION_CHANGED")
    if request["op"] == "cover":
        picture = prior["timeline"]["pictures"].get(request["shot_id"])
        source = bindings.get(picture.get("asset") if picture else plan["asset"], {})
        require(source.get("kind") == "diagram" and source.get("use") == "final", "COVER_NOT_CLEARED")
    original, _, note = edit.active(project)
    paths = {plan["asset"]: original, **take_paths}
    for ref, category in refs.items():
        if ref != plan["asset"] and ref not in takes:
            paths[ref] = assets.resolve(project, ref, category, grant_sha256=bindings[ref]["grant"])[0]
    return note, bindings, paths


def _check_files(project, prior):
    def checked(label):
        item = prior["files"][label]
        require(re.fullmatch(r"预览/局改/[0-9a-f]{64}/[a-z]+\.[a-z0-9]+", item["file"])
                and Path(item["file"]).stem == label, "BAD_PATCH_PATH")
        file = local(project.folder, item["file"])
        require(file.is_file() and fingerprint(file) == item["sha256"], "PATCH_CHANGED")
        return file

    patch = checked("patch")
    record = json.loads(patch.read_bytes())
    outputs = {k: v["sha256"] for k, v in prior["files"].items() if k != "patch"}
    require(record["outputs"] == outputs and
            encode(record) == encode({k: v for k, v in prior.items() if k not in ("timeline", "files", "metrics")}),
            "REPAIR_STATE_CHANGED")
    return {"patch": patch, **{key: checked(key) for key in outputs}}


def _span(shot):
    return [round(1000 * shot[key]) for key in ("t_start", "t_end")]


def _shot(note, key):
    match = [s for s in note["shots"] if s["shot_id"] == key]
    require(len(match) == 1, "UNKNOWN_SHOT")
    return match[0]


def _overlap(a, b):
    return max(a[0], b[0]) < min(a[1], b[1])


def _framing(crop, interval, references, duration):
    """Check only the declared rectangles during their overlap with the proposed crop."""
    require(isinstance(references, list), "INVALID_REFERENCES")
    left, top, width, height = crop
    checked, missing = [], []
    for item in references:
        require(isinstance(item, dict) and set(item) == {"label", "output_ms", "box"},
                "INVALID_REFERENCE_REGION")
        label = name(item["label"])
        span = assets.intervals([item["output_ms"]], duration)[0]
        box = item["box"]
        require(isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box)
                and min(box[:2]) >= 0 and min(box[2:]) > 0, "INVALID_REFERENCE_REGION")
        if _overlap(span, interval):
            checked.append(label)
            x, y, w, h = box
            if x < left or y < top or x + w > left + width or y + h > top + height:
                overlap = [max(span[0], interval[0]), min(span[1], interval[1])]
                missing.append(dict(label=label, output_ms=overlap, box=box))
    status = "cropped" if missing else "declared_in_frame" if checked else "unassessed"
    return dict(status=status, checked=checked, missing=missing)


def _captions(timeline):
    for row in timeline["lines"]:
        require(not any(_overlap(row["output_ms"], span) for span in timeline["burned_ms"]),
                "EMBEDDED_TEXT_OVERLAP")
    return media.subtitles(timeline["lines"])


def _prepare(note, request):
    duration = note["duration_ms"]
    lines = request.get("lines", [])
    require(isinstance(lines, list), "INVALID_LINES")
    if lines:
        assets.intervals([line["output_ms"] for line in lines], duration)
    for line in lines:
        require(set(line) <= {"line_id", "shot_id", "text", "caption", "output_ms", "pause_ms", "on_camera", "movable"}
                and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", line["line_id"]), "INVALID_LINE")
        shot = _shot(note, line["shot_id"])
        require(edit.contains([_span(shot)], line["output_ms"]), "LINE_OUTSIDE_SHOT")
        for k in ("text", "caption"):
            name(line[k])
            require(not re.search(r"[<>\\{}]", line[k]), "INVALID_TEXT")
        require(type(line["pause_ms"]) is int and line["pause_ms"] >= 0
                and type(line["on_camera"]) is bool and type(line.get("movable", False)) is bool, "INVALID_ANCHORS")
    require(len({line["line_id"] for line in lines}) == len(lines), "DUPLICATE_LINE")
    burned = request.get("burned_ms", [])
    require(isinstance(burned, list), "INVALID_TEXT_WINDOWS")
    if burned:
        assets.intervals(burned, duration)
    locks = request.get("locks_ms", [])
    require(isinstance(locks, list) and all(type(n) is int and 0 <= n <= duration for n in locks),
            "INVALID_LOCKS")
    anchors = [out for source, out in receipts.anchors(note) if source in note["action_points_ms"]]
    bed = request.get("bed")
    if bed is not None:
        require(set(bed) == {"asset", "gain_db"} and type(bed["gain_db"]) in (int, float)
                and -96 <= bed["gain_db"] <= 0, "INVALID_BED")
    return dict(lines=deepcopy(lines), locks_ms=sorted(set(locks + anchors)), burned_ms=burned,
                bed=bed, duck_ms=[], pictures={})


def _change(note, timeline, request):
    op = request["op"]
    change = {"op": op, "output_ms": [0, note["duration_ms"]]}
    if op in ("caption", "audio"):
        lines = [r for r in timeline["lines"] if r["line_id"] == request["line_id"]]
        require(len(lines) == 1, "UNKNOWN_LINE")
        line = lines[0]
        change.update(shot_id=line["shot_id"], line_id=line["line_id"], output_ms=line["output_ms"][:])
        if op == "caption":
            line["caption"] = name(request["caption"])
            require(not re.search(r"[<>\\{}]", line["caption"]), "INVALID_TEXT")
    elif op == "mix":
        require(timeline["bed"], "NO_BED_TRACK")
        span = assets.intervals([request["duck_ms"]], note["duration_ms"])[0]
        assets.intervals(sorted([*timeline["duck_ms"], span]), note["duration_ms"])
        timeline["duck_ms"].append(span)
        change.update(output_ms=span)
    elif op in ("picture", "focus", "original", "cover"):
        sid = request["shot_id"]
        span = _span(_shot(note, sid))
        change.update(shot_id=sid, output_ms=span)
        if op == "cover":
            at = request["at_ms"]
            require(type(at) is int and span[0] <= at < span[1], "COVER_OUTSIDE_SHOT")
            change["at_ms"] = at
        else:
            change["reason"] = name(request["reason"])
            if op == "focus" and "output_ms" in request:
                section = assets.intervals([request["output_ms"]], note["duration_ms"])[0]
                require(edit.contains([span], section), "FOCUS_OUTSIDE_SHOT")
                require(sid not in timeline["pictures"], "RESTORE_SHOT_FIRST")
                change["output_ms"] = section
            if op == "picture":
                source = request["source_ms"]
                require(isinstance(source, list) and len(source) == 2, "INVALID_SOURCE_RANGE")
                assets.intervals([source], source[1])
                require(source[1] - source[0] == span[1] - span[0], "DURATION_CONFLICT")
            if op in ("picture", "focus"):
                shot = _shot(note, sid)
                start = shot["source_in_ms"] - span[0]
                source_span = [start + t for t in change["output_ms"]]
                require(not any(_overlap(source_span, p) for p in note["operations"]), "PROTECTED_EVIDENCE")
            if op == "focus":
                require(isinstance(request["box"], list) and len(request["box"]) == 4 and
                        all(type(x) is int for x in request["box"]), "INVALID_FOCUS_BOX")
                change["box"] = request["box"]
                change["framing"] = _framing(request["box"], change["output_ms"],
                                             request.get("keep_visible", []), note["duration_ms"])
            if op == "original":
                timeline["pictures"].pop(sid, None)
            else:
                timeline["pictures"][sid] = request
    if "shot_id" in change:
        shot = _shot(note, change["shot_id"])
        delta = shot["source_in_ms"] - _span(shot)[0]
        change["original_source_ms"] = [p + delta for p in change["output_ms"]]
        change["action_points_ms"] = [p for p in timeline["locks_ms"]
                                      if change["output_ms"][0] <= p < change["output_ms"][1]]
    return change


def _sound(before, paths, old, timeline, change, request, duration, channels, stage):
    """Reuse unmodified stems. Recompute only the affected sample range."""
    op, stride = change["op"], channels * 48
    total = duration * stride
    if op == "prepare":
        stem = media.pcm(before, channels)[:total]
        bed = None
        if timeline["bed"]:
            settings = timeline["bed"]
            bed = media.pcm(paths[settings["asset"]], channels, formats=assets.FORMATS["audio"],
                            limit_ms=duration, gain_db=settings["gain_db"])
    else:
        stem = media.pcm(old["stem"], channels, formats="wav")
        bed = media.pcm(old["bed"], channels, formats="wav") if "bed" in old else None
    require(len(stem) == total and (bed is None or len(bed) == total), "TRACK_LENGTH")
    if op == "audio":
        patch = media.pcm(paths[request["asset"]], channels, formats=assets.FORMATS["audio"])
        require(patch, "EMPTY_PATCH")
        media.wav(stage / "replacement.wav", patch, channels)
        lines = timeline["lines"]
        line = next(r for r in lines if r["line_id"] == request["line_id"])
        start, end = line["output_ms"]
        if change.get("moves"):
            from . import revision
            revision.move_following(stem, stride, lines, change)
        locks = [duration, *timeline["locks_ms"], *(r["output_ms"][0] for r in lines)]
        for span in timeline["burned_ms"] + timeline["duck_ms"]:
            locks.extend(span)
        locks.append(change["shot_end_ms"])
        target = dict(line, action_points_ms=change["action_points_ms"])
        fit = media.voice_fit(stem, patch, target, locks, stride)
        change.update(fit=fit, asset=request["asset"], source_ms=[0, fit["duration_ms"]],
                      proposed_ms=[start, start + fit["duration_ms"]])
        if "conflict" in fit:
            change["choices"] = ["保留原段", "另录等长句并复核气口", "人工复核锚点与出镜依赖"]
            return None
        stop = end + fit["extra_ms"]
        count = (stop - start) * stride
        stem[start * stride:stop * stride] = patch + array("h", [0]) * (count - len(patch))
        line.setdefault("original_ms", [start, end])
        line["pause_ms"] -= stop - end
        line.update(output_ms=[start, stop], voice=request["asset"])
        if request["asset"].startswith("Q"):
            line["output_ms"][1] = start + fit["duration_ms"]
            line["pause_ms"] += stop - line["output_ms"][1]
        if change.get("moves"):
            stop = max(stop, change["moves"][-1]["to_ms"][1])
        change["output_ms"][1] = stop
        change["original_source_ms"][1] += stop - end
    if op == "mix":
        media.duck(bed, change["output_ms"], stride)
    if op in ("prepare", "audio"):
        media.wav(stage / "stem.wav", stem, channels)
    if bed is not None and op in ("prepare", "mix"):
        media.wav(stage / "bed.wav", bed, channels)
    first, last = (ms * stride for ms in change["output_ms"])
    section = media.mix(stem, bed, first, last)
    if op == "prepare":
        return section
    if op == "mix":
        media.wav(stage / "replacement.wav", section, channels)
    mixed = media.pcm(before, channels)
    mixed[first:last] = section
    return mixed


def _build(project, stage, old, paths, note, timeline, change, request):
    op = change["op"]
    duration = note["duration_ms"]
    p1 = local(project.folder, project.data["preview"]["file"])
    before = old.get("preview", p1)
    interval = change["output_ms"]
    started = time.monotonic()
    info, times, _ = media.inspect_media(before)
    channels = info["channels"]
    require(channels in (1, 2) and info["duration_ms"] == duration, "UNSUPPORTED_PREVIEW")
    if op == "cover":
        item = timeline["pictures"].get(change["shot_id"])
        if item is None:
            item = dict(asset=note["source"], source_ms=change["original_source_ms"])
        at = max(t for t in times if t <= change["at_ms"] * 1000)
        source_us = (item["source_ms"][0] - interval[0]) * 1000 + at
        actual_us = media.cover(paths[item["asset"]], source_us, stage / "cover.png")
        change.update(asset=item["asset"], source_frame_us=actual_us, output_frame_us=at)
        return {"independent_review": "pending"}, {"local_ms": _elapsed(started), "encode_ms": 0, "mux_ms": 0}

    audio, picture, mixed = None, None, None
    sound_ms, visual_ms = [0, 0], [0, 0]
    if op == "prepare" and timeline["lines"]:
        media.no_subtitle_stream(paths[note["source"]])
    if op in ("prepare", "mix", "audio"):
        if op == "audio":
            change["shot_end_ms"] = _span(_shot(note, change["shot_id"]))[1]
        mixed = _sound(before, paths, old, timeline, change, request, duration, channels, stage)
        if mixed is None:
            return {}, {"local_ms": _elapsed(started), "encode_ms": 0, "mux_ms": 0}
        sound_ms = interval
        audio = stage / "mix.wav"
        media.wav(audio, mixed, channels)
    if op in ("picture", "original", "focus"):
        require(interval[0] * 1000 in times and (interval[1] == duration or interval[1] * 1000 in times),
                "NOT_FRAME_ALIGNED")
        source, source_ms = p1, interval
        if op == "picture":
            source = paths[request["asset"]]
            source_ms = request["source_ms"]
            meta = assets.inspect_media(source, "video")
            require(source_ms[1] <= meta["duration_ms"], "PICTURE_OUT_OF_RANGE")
            if timeline["lines"]:
                media.no_subtitle_stream(source)
            change.update(asset=request["asset"], source_ms=source_ms)
        picture = stage / "replacement.mp4"
        media.picture_patch(picture, source, source_ms, (info["width"], info["height"]), request.get("box"))
        visual_ms = interval
    captions = _captions(timeline)
    if captions:
        save(stage / "captions.srt", captions)
    if op == "caption":
        line = next(r for r in timeline["lines"] if r["line_id"] == change["line_id"])
        save(stage / "replacement.srt", media.subtitles([line]))
    local_ms = _elapsed(started)
    dest = stage / "preview.mp4"
    start = time.monotonic()
    media.mux(dest, before, audio, stage / "captions.srt" if captions else None, picture,
              interval, times, duration)
    mux_ms = _elapsed(start)
    if audio:
        audio.unlink()
    verified = media.verify(before, dest, duration, channels, mixed, captions, visual_ms, sound_ms, times, picture)
    return verified, dict(local_ms=local_ms, encode_ms=mux_ms if picture or audio else 0, mux_ms=mux_ms,
                          video_reencoded=bool(picture), audio_reencoded=bool(audio))


def _elapsed(start):
    return round((time.monotonic() - start) * 1000)


def _publish(project, stage, prior, record, conflict):
    files = {}
    if prior and not conflict:
        preserve = ("stem", "bed", "preview", "captions") if record["change"]["op"] == "cover" else ("stem", "bed")
        files.update({k: v for k, v in prior["files"].items() if k in preserve})
    hashes = {p.name: fingerprint(p) for p in stage.iterdir()}
    replacement = next((key for key in hashes if key.startswith("replacement.")), None)
    if replacement:
        record["handoff"] = dict(file=replacement, sha256=hashes[replacement],
                                 timing="output_ms" if replacement.endswith(".srt") else "starts_at_zero",
                                 blocked=bool(conflict))
    record["outputs"] = {**{k: v["sha256"] for k, v in files.items()},
                         **{Path(k).stem: v for k, v in hashes.items()}}
    save(stage / "patch.json", encode(record))
    hashes["patch.json"] = fingerprint(stage / "patch.json")
    folder = local(project.folder, "预览/局改/" + digest(encode(hashes)))
    for filename, sha in hashes.items():
        file = local(folder, filename)
        if folder.exists():
            require(file.is_file() and fingerprint(file) == sha, "EXISTING_PATCH_CHANGED")
        files[file.stem] = dict(file=str(file.relative_to(project.folder)), sha256=sha)
    if not folder.exists():
        folder.parent.mkdir(exist_ok=True)
        stage.rename(folder)
    return files


def _impact(change, timeline, note, conflict):
    """Bind review scope to actual output ranges, even for a mix spanning cuts."""
    start, end = change["output_ms"]
    parts = []
    for shot in note["shots"]:
        a, b = _span(shot)
        if _overlap([a, b], [start, end]):
            x, y = max(start, a), min(end, b)
            delta = shot["source_in_ms"] - a
            parts.append(dict(shot_id=shot["shot_id"], source_ms=[x+delta, y+delta], output_ms=[x, y]))
    tracks = {"prepare": ["subtitle", "foreground"], "caption": ["subtitle"], "audio": ["foreground", "mix"],
              "picture": ["video"], "original": ["video"], "focus": ["video"], "mix": ["bed", "mix"],
              "cover": ["cover"]}[change["op"]]
    if change["op"] == "prepare" and timeline["bed"]:
        tracks += ["bed", "mix"]
    if change.get("fit", {}).get("extra_ms"):
        tracks.append("subtitle")
    return dict(parts=parts, changed_tracks=[] if conflict else tracks,
                related_lines=[r["line_id"] for r in timeline["lines"] if _overlap([start, end], r["output_ms"])],
                review_ms=[max(0, start - 250), min(note["duration_ms"], end + 250)])


def apply(project: Project, request: dict, *, proposal=None):
    """Run under the existing workbench project lock. Commit candidates only."""
    project.unchanged()
    require(isinstance(request, dict) and request.get("op") in FIELDS, "INVALID_REPAIR")
    op = request["op"]
    extra = {"output_ms", "keep_visible"} if op == "focus" else set()
    require(set(request) <= FIELDS[op] | {"op"} | extra and
            (op == "prepare" or FIELDS[op] <= request.keys()), "INVALID_REQUEST")
    prior = project.data.get("repairs")
    if op == "reset":
        if not prior:
            return dict(ok=True, status="reused", base=project.base, repairs=None)
        restored = project.commit(reason="repairs", repairs=None, confirmed=None, delivery=None, package=None)
        return dict(ok=True, status="reset", base=restored["base"], snapshot=restored["snapshot"], repairs=None)
    if op == "prepare" and prior and prior["plan"] != (project.data["plan"] or {}).get("digest"):
        prior = None
    require(prior or op == "prepare", "NEED_PREPARATION")
    capabilities = edit.capabilities()
    if not capabilities["render"]:
        return dict(ok=False, status="plan_only", error="NEED_MEDIA_TOOLS", plan=project.data["plan"],
                    missing=[k for k, v in capabilities.get("available", {}).items() if not v],
                    base=project.base, native="replacement_only")
    note, inputs, paths = _inputs(project, request, prior)
    if project.data.get("arrangement"):
        from . import revision
        revision.validate_request(project, note, request, proposal)
    old = _check_files(project, prior) if prior else {}
    key = digest(encode(request))
    if prior and prior["request"] == key:
        return dict(ok=True, status="reused", base=project.base, repairs=prior, encode_ms=0, local_ms=0,
                    mux_ms=0, video_reencoded=False, audio_reencoded=False)
    require(not prior or op != "prepare", "RESTORE_BEFORE_REPREPARING")
    timeline = deepcopy(prior["timeline"]) if prior else _prepare(note, request)
    change = _change(note, timeline, request)
    if proposal:
        change.update(moves=proposal["moves"], timeline_before=proposal["timeline_digest"])
        target = next(row for row in timeline["lines"] if row["line_id"] == change["line_id"])
        if target["text"] != proposal["display_text"]:
            require(target["caption"] == target["text"], "CHECK_MANUAL_CAPTION")
            target.update(text=proposal["display_text"], caption=proposal["display_text"])
    if change.get("framing", {}).get("missing"):
        project.unchanged()
        return dict(ok=False, status="conflict", error="FOCUS_CROPS_REFERENCE", base=project.base,
                    change=change, choices=["保留当前画面", "调整裁切框或放大时段"])
    with tempfile.TemporaryDirectory(dir=project.folder, prefix=".repair-") as tmp:
        stage = Path(tmp)
        checks, metrics = _build(project, stage, old, paths, note, timeline, change, request)
        conflict = change.get("fit", {}).get("conflict")
        live = _live(note["source"], timeline)
        binding = dict(format=1, project=project.data["id"], based_on=project.base,
                       platform=note["platform"], plan=project.data["plan"]["digest"],
                       source_preview=project.data["preview"]["sha256"], request=key,
                       inputs={ref: row for ref, row in inputs.items() if conflict or ref in live})
        record = dict(**binding, change=change, checks=checks, native="replacement_only",
                      impact=_impact(change, timeline, note, conflict), timeline_digest=digest(encode(timeline)),
                      status="conflict" if conflict else "pending_review")
        require(inputs == _inputs(project, request, prior)[1], "INPUT_CHANGED")
        if prior:
            _check_files(project, prior)
        project.unchanged()
        files = _publish(project, stage, prior, record, conflict)
        if conflict:
            return dict(ok=False, status="conflict", error=conflict, base=project.base,
                        change=change, files=files, **metrics)
        item = dict(**record, timeline=timeline, files=files, metrics=metrics)
        committed = project.commit(reason="repairs", repairs=item, confirmed=None, delivery=None, package=None)
    return dict(ok=True, status="pending_review", base=committed["base"], snapshot=committed["snapshot"],
                repairs=item, **metrics)


def execute(root, project_id, base, request):
    require(isinstance(base, str) and base, "MISSING_BASE")
    root = storage.root_for(Path(root))
    with directory_lock(storage.locate(root, project_id)):
        return apply(Project(root, project_id, base), request)


def plan_voice(project: Project, handoff: dict, *, check_voice, read_timeline):
    """Propose absolute edits under the project lock. Both callbacks are trusted services.

    A voice handoff cannot authorize reading a take, provide its own timeline, or
    advance the project. The caller checks the current base again before applying.
    """
    project.unchanged()
    key, base = project.data["id"], project.base
    require((handoff["project"], handoff["base"]) == (key, base), "STALE_HANDOFF")
    sid, segment = handoff["sentence_id"], handoff["segment_id"]
    item = project.data.get("voice", {}).get(sid)
    require(item and item["action"] == "voice" and item["project"] == key and
            (item["sentence_id"], item["segment_id"]) == (sid, segment) and
            encode(item) == encode(handoff["artifact"]), "STALE_TAKE")
    view = read_timeline(project)
    view_sha = digest(encode(view))
    require((view["project"], view["base"]) == (key, base), "STALE_TIMELINE")
    rows, duration, locks = view["sentences"], view["duration_ms"], view["locks_ms"]
    assets.intervals([row["output_ms"] for row in rows], duration)
    require(isinstance(locks, list) and all(type(t) is int and 0 <= t <= duration for t in locks),
            "INVALID_LOCKS")
    ids = [row["sentence_id"] for row in rows]
    require(len(ids) == len(set(ids)) and sid in ids, "UNKNOWN_LINE")
    index = ids.index(sid)
    line = rows[index]
    require(line["segment_id"] == segment, "STALE_TIMELINE")
    before = item.get("replaces")
    require(before, "NEED_PREVIOUS_TAKE")
    after = {k: item[k] for k in ("ref", "sha256")}
    current = {k: line["voice"][k] for k in after}
    replay = current == after
    require(replay or current == {k: before[k] for k in after}, "STALE_PREVIOUS_TAKE")

    # No media path is resolved before the main service has repeated its real permission checks.
    checked = check_voice(project, sid, item["ref"])
    require(checked.get("ok") is True and checked.get("action") == "check"
            and checked.get("status") == "checked", "VOICE_NOT_CLEARED")
    fields = ("project", "base", "sentence_id", "segment_id", "arrangement", "artifact",
              "repair", "alignment", "display_text", "review")
    require(all(encode(checked[k]) == encode(handoff[k]) for k in fields), "STALE_HANDOFF")
    patch = checked["repair"]
    require(patch["before"] == before and patch["after"] == after, "WRONG_TAKE_BINDING")
    require(re.fullmatch(r"配音/[0-9a-f]{64}/[0-9a-f]{64}\.wav", item["file"]), "BAD_TAKE_PATH")
    path = local(project.folder, item["file"])
    require(fingerprint(path) == item["sha256"], "TAKE_CHANGED")
    measured = media.measured_take(path)
    require(encode(measured) == encode({k: item[k] for k in measured}), "WRONG_TAKE_CLOCK")
    start, end = patch["output_ms"]
    length = measured["duration_ms"]
    require(patch["delta_ms"] == length - before["duration_ms"]
            and patch["proposed_ms"] == [start, start + length], "WRONG_TAKE_CLOCK")
    if "original_ms" in line:
        # The local edit may have consumed an authorised gap or moved this sentence already.
        require(line["original_ms"] == patch["output_ms"], "STALE_TIMELINE")
        live_start, live_end = line["output_ms"]
        require(live_end - live_start == (length if replay else before["duration_ms"]), "WRONG_TAKE_CLOCK")
    else:
        require(end - start == before["duration_ms"], "WRONG_TAKE_CLOCK")
        require(line["output_ms"] == patch["proposed_ms" if replay else "output_ms"], "STALE_TIMELINE")
    project.unchanged()
    require(digest(encode(read_timeline(project))) == view_sha, "STALE_TIMELINE")
    result = dict(project=key, base=base, timeline_digest=view_sha, segment_id=segment, sentence_id=sid,
                  before=before, after=after, source_ms=measured["source_ms"], alignment=checked["alignment"],
                  affected=patch["affected"], consumers=patch["consumers"], independent_review="pending",
                  changed_downstream=[])
    if replay:
        return dict(result, ok=True, status="reused", output_ms=line["output_ms"], delta_ms=0, moves=[])
    proposal = media.timing_proposal(rows, index, length, locks, duration)
    if "conflict" in proposal:
        return dict(result, **proposal, ok=False, status="conflict", error=proposal["conflict"])
    return dict(result, **proposal, ok=True, status="proposed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("root", "id", "base", "request"):
        parser.add_argument("--" + argument, required=True)
    args = parser.parse_args(argv)
    try:
        result = execute(args.root, args.id, args.base, json.loads(args.request))
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, RuntimeError,
            subprocess.SubprocessError) as exc:
        result = {"ok": False, "error": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
