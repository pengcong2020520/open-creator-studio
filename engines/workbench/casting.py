"""Project-lock adapter from approved story lines to single-line sound and appearance."""
from __future__ import annotations

from . import direction, story, voice


def confirmed_view(project, key, *, appearance=False):
    """Only the chosen line is executable. Its immediate neighbours supply timing, never identity."""
    pointer, draft = direction.current(project)
    rows = direction.select(draft, [key])
    row = rows[key]
    states = story.evaluate(project, draft, only=[key])
    receipt = direction.effective(project, pointer, states).get(key)
    if (not receipt or "voice" not in receipt["actions"] or row["audio"] != "voice"
            or row["origin"] == "cue" or (appearance and "edit" not in receipt["actions"])):
        raise ValueError("请先确认所选句和对应的使用范围")
    if appearance:
        direction.verify_shot(project, row, states[key], pointer["shots"].get(key))
    order = list(rows)
    index = order.index(key)
    selected = []
    for line_id in order[max(index - 1, 0):index + 2]:
        if key != line_id and "output_ms" not in rows[line_id]:
            continue
        item = {"sentence_id": line_id, "output_ms": rows[line_id]["output_ms"]}
        if line_id == key:
            item.update(segment_id=key.split("-")[0], confirmation=receipt["digest"],
                        spoken_text=row["text"], display_text=row["text"], tone=draft["tone"])
            item.update({k: row[k] for k in story.TAKE_FIELDS if k in row})
        selected.append(item)
    project.unchanged()
    project.script_bytes()
    return {"project": project.data["id"], "ref": "B@" + pointer["version"].removeprefix("B"),
            "story_sha256": pointer["digest"], "sentences": selected}


def run(project, action, key, audio_ref=None):
    def reader(current):
        return confirmed_view(current, key, appearance=action in ("portrait", "check-portrait"))

    result = voice.run(project, action, key, audio_ref, read_confirmed=reader)
    if action == "sentence":
        result["stop"] = "audition" if result["ok"] else "missing_sentence"
    return result


def check_voice(project, sentence_id, ref):
    """Fresh, complete response for a consumer holding this project's lock."""
    return run(project, "check", sentence_id, ref)


def check_records(project, key):
    """Never expose a stale file as usable. A revoked clip does not erase a valid audition."""
    audio = project.data.get("voice", {}).get(key)
    clip = project.data.get("portrait", {}).get(key)
    results = {}
    if audio:
        results["voice"] = check_voice(project, key, audio["ref"])
    if clip:
        results["portrait"] = run(project, "check-portrait", key, audio["ref"] if audio else None)
    return results


def observed(project, key=None):
    """Listing an episode never opts in to reading all identity material."""
    keys = {k for role in ("voice", "portrait") for k in project.data.get(role, {})}
    if key:
        keys = {key}
    result = {}
    for line_id in sorted(keys):
        items = {}
        checks = check_records(project, line_id) if key else {}
        for role in ("voice", "portrait"):
            if line_id not in project.data.get(role, {}):
                continue
            check = checks.get(role)
            if not check:
                items[role] = {"status": "not_checked"}
            elif check["ok"] and check.get("artifact") and check["status"] == "checked":
                item = check["artifact"]
                items[role] = {"status": "checked", "ref": item["ref"], "sha256": item["sha256"],
                               "duration_ms": item["duration_ms"], "review": item["review"]}
            else:
                items[role] = {"status": "unavailable", "reason": check.get("error", "已不适用")}
        result[line_id] = items
    return result


def attach(project, hand):
    """Only deliver the selected, rechecked takes to editing. Text requests never move media."""
    if hand["action"] == "edit":
        rows = story.lines(direction.current(project)[1])
        for target in hand["lines"]:
            key = target["id"]
            row = rows[key]
            if row["audio"] != "voice" or "voice" not in row:
                continue
            checks = check_records(project, key)
            for role in ("voice", "portrait"):
                if role not in row:
                    continue
                check = checks.get(role) or {}
                if not check.get("ok") or not check.get("artifact") or check["status"] != "checked":
                    if role == "portrait" and not row[role].get("required"):
                        target["portrait"] = {"status": "skipped", "reason": check.get("error", "未选定出镜片段")}
                        continue
                    raise ValueError(f"{key} 的 {role} 需重新核实许可、确认范围与当前产物")
                target[role] = check["artifact"]
                if role == "voice":
                    target.update(repair=check["repair"], alignment=check["alignment"], review=check["review"])
        project.unchanged()
        project.script_bytes()
    return hand
