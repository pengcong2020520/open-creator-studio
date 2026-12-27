"""Connect the editable script, live permits and the latest verified local cut."""
from __future__ import annotations

from array import array
import json
import time

from engines.video_editing.src import repair_media as media
from engines.video_editing.src.workbench_media import require
from . import assets, casting, direction, edit, repairs, story
from .storage import digest, encode, local, name


def _line(timeline, key):
    found = [row for row in timeline["lines"] if row["line_id"] == key]
    require(len(found) == 1, "UNKNOWN_LINE")
    return found[0]


def _approved(project, note):
    """Build timing metadata from the one approved draft. No second copy as user input."""
    _, draft = direction.current(project)
    rows = story.lines(draft)
    hand = direction.handoff(project, list(rows), "edit")
    result = []
    for row in hand["lines"]:
        key = row["id"]
        line = rows[key]
        span = line.get("output_ms")
        require(span and "on_camera" in line, "NEED_LINE_TIME_AND_CAMERA_STATE")
        shot = next((s for s in note["shots"] if edit.contains([repairs._span(s)], span)), None)
        require(shot, "LINE_OUTSIDE_SHOT")
        result.append(dict(line_id=key, shot_id=shot["shot_id"], output_ms=span,
                           text=line["text"], caption=line["text"], pause_ms=line.get("pause_ms", 0),
                           on_camera=line["on_camera"], movable=line.get("movable", False)))
    return result


def validate_request(project, note, request, proposal):
    """Also applies to the standalone adapter. A raw asset cannot replace an approved voice."""
    op = request["op"]
    if note.get("repair_base") and op == "prepare":
        require(request.get("lines") == _approved(project, note), "USE_APPROVED_LINES")
    if op == "audio":
        require(note.get("repair_base") and proposal and request["asset"] == proposal["after"]["ref"]
                and request["line_id"] == proposal["sentence_id"] and proposal["base"] == project.base,
                "USE_CONFIRMED_TAKE")


def _verify_previous(project, ref, binding, key):
    """An earlier take can be removed only while its previously pinned inputs are still permitted."""
    pin = binding["permit"]
    raw = local(project.root, f"档案/许可/{name(pin['ref'])}.json").read_bytes()
    record = json.loads(raw)
    require(digest(raw) == pin["sha256"] and record["ref"] == pin["ref"]
            and record["state"] == "active" and record["valid_from"] <= time.time() < record["expires"]
            and record["scope"]["project"] == project.data["id"] and record["scope"]["sentence_id"] == key
            and record["scope"]["platform"] == project.data["platform"]
            and record["scope"]["purpose"] == "voice", "REVOKED_PREVIOUS_TAKE")
    if source := record["scope"].get("asset"):
        assets.resolve(project, source["ref"], "audio", use="final", grant_sha256=source["grant"],
                       identity_use=True)
    current = project.data["voice"][key]
    old = current.get("replaces") or {}
    require(old.get("ref") == ref and old["sha256"] == binding["sha256"], "STALE_PREVIOUS_TAKE")


def resolve_take(project, ref, prior, request):
    pinned = prior["inputs"].get(ref) if prior else None
    key = pinned["line_id"] if pinned else request["line_id"]
    require(request.get("op") != "audio" or request.get("asset") != ref or request["line_id"] == key,
            "WRONG_TAKE_LINE")
    if (pinned and request.get("op") == "audio" and request.get("line_id") == key
            and request["asset"] != ref and request["asset"].startswith("Q")):
        _verify_previous(project, ref, pinned, key)
        return pinned, None
    result = casting.check_voice(project, key, ref)
    require(result.get("ok") and result["status"] == "checked", "VOICE_NOT_CLEARED")
    take = result["artifact"]
    binding = {"line_id": key, "category": "audio", "use": "final", "sha256": take["sha256"],
               "permit": take["inputs"]["permit"], "inputs_sha256": digest(encode(take["inputs"]))}
    require(not pinned or binding == pinned, "TAKE_DEPENDENCIES_CHANGED")
    return binding, local(project.folder, take["file"])


def _story_locked(project, note, timeline, *, final):
    pointer, draft = direction.current(project)
    lines = story.lines(draft)
    hand = direction.handoff(project, list(lines), "edit")
    if note.get("repair_base"):
        require([r["line_id"] for r in timeline["lines"]] == list(lines), "CHECK_CURRENT_LINE_ORDER")
    for target in hand["lines"]:
        key = target["id"]
        row = lines[key]
        if note.get("repair_base"):
            item = _line(timeline, key)
            require(row["text"] == item["text"] and row["on_camera"] == item["on_camera"]
                    and row["output_ms"] == item.get("original_ms", item["output_ms"])
                    and row.get("movable", False) == item.get("movable", False), "CHECK_CURRENT_LINE_INTENT")
            if row["audio"] == "voice" and final:
                require(item.get("voice", "").startswith("Q"), "MISSING_CONFIRMED_TAKE")
            if row["audio"] == "original":
                require("voice" not in item, "PRESERVE_ORIGINAL_SOUND")
            if row.get("portrait", {}).get("required") and final:
                checked = casting.check_records(project, key).get("portrait", {})
                require(checked.get("ok") and checked.get("artifact"), "PORTRAIT_NOT_CLEARED")
                # This editor does not composite a talking face into the source.
                raise ValueError("请交接已核验的出镜片段，在能复核口型的工程中完成合成")
            if target["shot"]:
                picture = timeline["pictures"].get(item["shot_id"], {})
                require(picture.get("source_ms") == target["shot"]["source_ms"]
                        and picture.get("asset") == target["shot"]["ref"],
                        "SHOT_CHOICE_NOT_APPLIED")
        for claim, source in zip(row["evidence"], target["sources"], strict=True):
            if final:
                require(source["use"] == "final", "NEED_FINAL_EVIDENCE_PERMISSION")
            if claim["type"] == "illustration":
                continue
            require(source["category"] == "video" and source["ref"] == note["source"]
                    and edit.contains(note["segments"], source["source_ms"]), "MISSING_VISIBLE_EVIDENCE")
            if claim["type"] == "operation":
                require(edit.contains(note["operations"], source["source_ms"]), "UNPROTECTED_OPERATION")
            for sid, picture in timeline["pictures"].items():
                shot = repairs._shot(note, sid)
                span = picture.get("output_ms", repairs._span(shot))
                offset = shot["source_in_ms"] - repairs._span(shot)[0]
                require(not repairs._overlap([p + offset for p in span], source["source_ms"]),
                        "PROTECTED_EVIDENCE")
    return pointer["digest"]


def current(project, *, final=False, replacing=None):
    prior = project.data.get("repairs")
    require(prior, "NEED_PREPARED_CANDIDATE")
    request = replacing or {"op": "inspect"}
    note, bindings, paths = repairs._inputs(project, request, prior)
    if final:
        require(all(value["use"] == "final" for value in bindings.values()), "NEED_FINAL_PERMISSION")
    if project.data.get("arrangement") and not replacing:
        _story_locked(project, note, prior["timeline"], final=final)
    files = repairs._check_files(project, prior)
    project.unchanged()
    return note, paths, files


def read_timeline(project, *, replacing=None):
    """This is a local timeline, never an inference about a native editor."""
    note, _, _ = current(project, replacing=replacing)
    candidate = project.data["repairs"]
    timeline = candidate["timeline"]
    locks = set(timeline["locks_ms"])
    locks.update(repairs._span(shot)[1] for shot in note["shots"])
    for edge in timeline["burned_ms"] + timeline["duck_ms"]:
        locks.update(edge)
    sentences = []
    for line in timeline["lines"]:
        key = line["line_id"]
        item = dict(sentence_id=key, segment_id=key.split("-")[0], output_ms=line["output_ms"],
                    on_camera=line["on_camera"], movable=line.get("movable", False))
        if "original_ms" in line:
            item["original_ms"] = line["original_ms"]
        if ref := line.get("voice"):
            item["voice"] = {"ref": ref, "sha256": candidate["inputs"][ref]["sha256"]}
        sentences.append(item)
    return dict(project=project.data["id"], base=project.base, duration_ms=note["duration_ms"],
                locks_ms=sorted(locks), sentences=sentences, patch=candidate["files"]["patch"]["sha256"])


def move_following(stem, stride, lines, change):
    """Apply explicit absolute offsets back to front. Never consume unmeasured sound."""
    for move in reversed(change["moves"]):
        line = next(row for row in lines if row["line_id"] == move["sentence_id"])
        a, b = move["from_ms"]
        x, y = move["to_ms"]
        require(line["output_ms"] == [a, b] and line.get("movable") is True and not line["on_camera"]
                and 0 < x - a == y - b and y <= change["shot_end_ms"], "CHECK_MANUAL_TIMING")
        require(media.quiet(stem[b*stride:y*stride]) and media.quiet(stem[a*stride:(a+10)*stride])
                and media.quiet(stem[(b-10)*stride:b*stride]), "CHECK_AUDIO_BOUNDARY")
        part = stem[a*stride:b*stride]
        stem[a*stride:b*stride] = array("h", [0]) * len(part)
        stem[x*stride:y*stride] = part
        line.setdefault("original_ms", [a, b])
        line.update(output_ms=[x, y], pause_ms=max(0, line["pause_ms"] - (x - a)))
    first = change["moves"][0]
    target = next(row for row in lines if row["line_id"] == change["line_id"])
    target["pause_ms"] += first["to_ms"][0] - first["from_ms"][0]


def _take(project, key, accept):
    item = project.data.get("voice", {}).get(key)
    require(item, "NEED_CURRENT_TAKE")
    hand = casting.check_voice(project, key, item["ref"])
    require(hand["ok"] and hand["status"] == "checked", "VOICE_NOT_CLEARED")
    direction.handoff(project, [key], "edit")
    request = dict(op="audio", asset=item["ref"], line_id=key)
    if not project.data.get("repairs"):
        return dict(ok=False, status="replacement_only", error="NEED_VERIFIED_LOCAL_TIMELINE",
                    base=project.base, artifact=item, repair=hand["repair"], review=hand["review"])

    def read(current_project):
        return read_timeline(current_project, replacing=request)

    view = read(project)
    index = next((i for i, r in enumerate(view["sentences"]) if r["sentence_id"] == key), None)
    require(index is not None, "UNKNOWN_LINE")
    row = view["sentences"][index]
    if "voice" in row and item.get("replaces"):
        proposal = repairs.plan_voice(project, hand, check_voice=casting.check_voice, read_timeline=read)
    elif row.get("voice") == hand["repair"]["after"]:
        return dict(ok=True, base=project.base, status="reused", delta_ms=0, moves=[])
    else:
        require("voice" not in row and row["output_ms"] == hand["repair"]["output_ms"], "STALE_TIMELINE")
        fit = media.timing_proposal(view["sentences"], index, item["duration_ms"], view["locks_ms"],
                                    view["duration_ms"])
        proposal = dict(project=project.data["id"], base=project.base, timeline_digest=digest(encode(view)),
                        sentence_id=key, after=hand["repair"]["after"], **fit, ok="conflict" not in fit,
                        status="conflict" if "conflict" in fit else "proposed")
    if not proposal["ok"]:
        return {**proposal, "error": proposal["conflict"], "replacement": item, "native": "replacement_only"}
    if proposal["status"] == "reused":
        return proposal
    # A timing proposal cannot carry forward movement rights removed in a later script.
    _, draft = direction.current(project)
    rows = story.lines(draft)
    for move in proposal["moves"]:
        following = move["sentence_id"]
        direction.handoff(project, [following], "edit")
        require(rows[following].get("movable") is True and rows[following]["on_camera"] is False,
                "CHECK_MANUAL_TIMING")
    # The final absolute positions may touch even when a measured gap existed before this take.
    if proposal["delta_ms"] > 0 and index + 1 < len(view["sentences"]):
        following = view["sentences"][index + 1]
        next_start = (proposal["moves"][0]["to_ms"] if proposal["moves"] else following["output_ms"])[0]
        if proposal["proposed_ms"][1] == next_start:
            proposal["listen"] = {"at_ms": next_start, "next": following["sentence_id"],
                                  "note": "延长后两句相接，请试听句尾与下一句开头", "blocking": False}
    proposal["display_text"] = hand["display_text"]
    token = digest(encode(proposal))
    if not accept:
        return dict(proposal, accept=token, writes=[])
    require(accept == token and digest(encode(read(project))) == proposal["timeline_digest"], "STALE_PROPOSAL")
    applied = repairs.apply(project, request, proposal=proposal)
    if "listen" in proposal:
        applied["listen"] = proposal["listen"]
    return applied


def dispatch(project, request, accept):
    require(isinstance(request, dict), "INVALID_REPAIR")
    if request.get("op") == "take":
        require(set(request) == {"op", "line_id"}, "INVALID_REQUEST")
        return _take(project, name(request["line_id"]), accept)
    require(accept is None, "UNEXPECTED_PROPOSAL")
    if request.get("op") == "prepare" and project.data.get("arrangement"):
        _, _, note = edit.active(project)
        if note.get("repair_base"):
            require("lines" not in request, "USE_APPROVED_LINES")
            request = {**request, "lines": _approved(project, note)}
    return repairs.apply(project, request)
