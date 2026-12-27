"""Scoped decisions and editorial handoffs on the episode's existing revision service."""
from __future__ import annotations

import json

from . import pages, story
from .assets import intervals
from .storage import SCRIPT, Project, archived_script, digest, encode, local

RESET = dict(plan=None, confirmed=None, preview=None, delivery=None, package=None, repairs=None)


def current(project):
    pointer = project.data.get("arrangement")
    if not pointer:
        raise ValueError("本期没有编排稿")
    return pointer, story.parse(project.script_bytes(), document=True)


def invalidate(project, *, shot_line=None):
    """A camera choice outside a partial preview does not affect that preview."""
    plan = project.data.get("plan")
    if not plan:
        return RESET
    raw = local(project.folder, plan["file"]).read_bytes()
    if digest(raw) != plan["digest"]:
        raise ValueError("当前剪辑单已手改，保留文件并停止")
    note = json.loads(raw)
    if note.get("repair_base"):
        # Keep the last actual cut and its timing available for comparison, never its sign-off.
        return dict(confirmed=None, delivery=None, package=None)
    linked = note.get("arrangement")
    if (shot_line and linked and not linked["full"] and not project.data["delivery"]
            and all(row["id"] != shot_line for row in linked["lines"])):
        return {}
    return RESET


def select(draft, keys):
    lines = story.lines(draft)
    if not keys or len(set(keys)) != len(keys) or not set(keys) <= lines.keys():
        raise ValueError("请明确选择本稿中不重复的句子编号")
    if [k for k in lines if k in keys] != keys:
        raise ValueError("请按当前编排顺序选择句子")
    return lines


def effective(project, pointer, states):
    from .handoff import documented

    approved = {}
    for key, state in states.items():
        record = pointer["approvals"].get(key)
        if not record or state["gaps"] or record["fingerprint"] != state["fingerprint"]:
            continue
        token = {k: record[k] for k in ("file", "digest")}
        receipt = {k: v for k, v in record.items() if k not in token}
        try:
            if (receipt["project"] != project.data["id"] or receipt["line"] != key
                    or documented(project, "编导/确认", receipt) != token):
                raise ValueError("确认记录不符")
            approved[key] = record
        except (ValueError, OSError):
            state["gaps"].append({"reason": "确认记录缺失或已手改，请核对历史文件"})
    return approved


def impact(draft, keys, kind):
    order = list(story.lines(draft))
    if kind == "compose":
        changed = set(keys)
        keys = keys + [k for k, deps in story.dependencies(draft).items()
                       if k not in changed and changed.intersection(deps)]
    neighbours = []
    for i, key in enumerate(order):
        if key in keys:
            neighbours.extend(order[max(i - 1, 0):i] + order[i + 1:i + 2])
    return {"action": kind, "lines": keys, "check_joins": sorted(set(neighbours) - set(keys)),
            "recheck": (["picture", "joins", "review"] if kind == "shot" else
                        ["speech", "captions", "picture", "joins", "review"]), "rebuilt": []}


def related_readings(before, after):
    """Suggest listening comparisons. A shared spelling never edits another line."""
    def terms(row):
        table = row.get("lexicon", {})
        return {word: rule for group, field in (("polyphones", "phrase"), ("english_terms", "term"),
                                                 ("domain_acronyms", "acronym"))
                for rule in table.get(group, []) if isinstance(word := rule.get(field), str) and word}

    recommendations = []
    for key, row in after.items():
        old, new = terms(before.get(key, {})), terms(row)
        for word in sorted(old.keys() | new.keys()):
            if old.get(word) == new.get(word) or word not in row["text"]:
                continue
            others = [k for k, item in after.items() if k != key and word in item["text"]]
            if others:
                recommendations.append({"line": key, "term": word, "compare": others})
    return recommendations


def decision(project, old, draft, pointer, raw, states, advice):
    before = story.lines(old) if old else {}
    after = story.lines(draft)
    changed = [k for k in dict.fromkeys([*before, *after]) if before.get(k) != after.get(k)]
    risks = []
    if old:
        risks = [k for k in story.DIRECTION + ("reveal", "blind") if old.get(k) != draft.get(k)]
        if risks:
            changed = list(dict.fromkeys([*before, *after]))
        locked = set(pointer["approvals"])
        if locked & set(changed):
            risks.append("locked_content")
        if locked and list(before) != list(after):
            risks.append("sequence")
            changed = list(dict.fromkeys([*changed, *(k for k in after if k in locked)]))
        if any(before[k]["origin"] == "author" and before[k] != after.get(k) for k in before):
            risks.append("author")
    terms = [k for k in ("cost", "rights") if (old or {}).get(k) != draft.get(k)]
    if terms:
        risks.extend(terms)
        changed = list(dict.fromkeys([*before, *after]))
    change = impact(draft, changed, "compose")
    if suggested := related_readings(before, after):
        change["optional_listen"] = suggested
    if not risks:
        return change, None
    return change, {"reasons": risks, "recommendation": draft["recommendation"], "tradeoff": draft["tradeoff"],
                    "accept": digest(encode([project.base, digest(raw), risks, states, advice]))}


def compose(project: Project, payload, *, adopt=None, accept=None, check=False, advice=None):
    pointer = project.data.get("arrangement")
    before = project.script_bytes(checked=False)
    old = story.parse(archived_script(project.folder, pointer), document=True) if pointer else None
    if adopt:
        if not pointer or before is None or digest(before) != adopt:
            raise ValueError("待采用的手改指纹不符")
        if project.legacy:
            raw = before
        else:
            raw = story.document(pages.amended(old, before))
            if b"\r\n" in before:
                raw = raw.replace(b"\n", b"\r\n")
        draft = story.parse(raw, document=True)
    else:
        if pointer:
            project.script_bytes()
        if not pointer and before is not None:
            raise ValueError("已有未登记编排稿，请先保留并核对")
        draft = story.parse(payload)
        raw = story.document(draft)
    story.validate_ids(project, old, draft)
    states = story.evaluate(project, draft)
    # A preference is context for an author decision, never an instruction to rewrite a locked line.
    matches = [dict((k, v) for k, v in item.items() if k != "value")
               for item in (advice or {}).get("effective", [])]
    delta, choice = decision(project, old, draft, pointer, raw, states, matches)
    comparison = {}
    if choice and old:
        left, right = story.lines(old), story.lines(draft)
        comparison = {k: [left.get(k), right.get(k)] for k in delta["lines"] if left.get(k) != right.get(k)}
        summary_changes = {k: [old.get(k), draft.get(k)] for k in (*story.DIRECTION, "reveal", "blind", "cost", "rights")
                           if old.get(k) != draft.get(k)}
        if list(left) != list(right):
            summary_changes["order"] = [list(left), list(right)]
        comparison.update(summary_changes)
    summary = {"base": project.base, "project": project.data["id"], "candidate": digest(raw),
               "impact": delta, "gaps": {k: s["gaps"] for k, s in states.items() if s["gaps"]},
               "decision": choice, "advice": advice}
    if accept is not None and (not choice or accept != choice["accept"]):
        raise ValueError("作者选择与候选稿或当前修订不符")
    if check or (choice and not accept):
        return {**summary, "status": "needs_decision" if choice else "proposal", "writes": [],
                "before_after": comparison}
    if pointer and (digest(raw) == pointer["digest"] or (not adopt and old == draft)):
        return {**project.status(), "status": "reused", "advice": advice}
    changes = invalidate(project)
    approved = effective(project, pointer, states) if pointer else {}
    shots = {k: v for k, v in (pointer or {}).get("shots", {}).items() if k in approved}
    item = {"file": SCRIPT, "digest": digest(raw), "version": f"B{project.data['revision'] + 1}",
            "approvals": approved, "shots": shots, "impact": delta, "decision": choice}
    if not project.legacy:
        item["page_digest"] = digest(pages.manuscript(draft, crlf=b"\r\n" in raw))
    if matches:
        item["profile_input"] = {k: advice[k] for k in ("scene", "topic", "profile_base", "revision")}
        item["profile_input"]["matches"] = matches
    known = sorted(set(project.data.get("used_ids", [])) | story.ids(draft))
    return {**project.commit(reason="compose", script_update=(before, raw),
                             arrangement=item, used_ids=known, **changes), "status": "drafted", "advice": advice}


def approve(project, keys, scope):
    from .handoff import documented

    pointer, draft = current(project)
    lines = select(draft, keys)
    actions = ["edit", "voice"] if scope == "both" else [scope]
    states = story.evaluate(project, draft, only=keys)
    for key in keys:
        if states[key]["gaps"]:
            raise ValueError(f"{key} 缺证或可比条件不足，请核对 status")
        if "voice" in actions and (lines[key]["origin"] == "cue" or lines[key]["audio"] != "voice"):
            raise ValueError(f"{key} 是提词或原声，不用于生成配音")
    approved = dict(pointer["approvals"])
    valid = effective(project, pointer, states)
    for key in keys:
        if states[key]["gaps"]:
            raise ValueError(f"{key} 确认记录失效")
        previous = valid.get(key, {}).get("actions", [])
        if set(actions) <= set(previous):
            continue
        record = {"format": 1, "project": project.data["id"], "base": project.base,
                  "version": pointer["version"], "story_sha256": pointer["digest"],
                  "line": key, "actions": sorted(set(actions + previous)),
                  "fingerprint": states[key]["fingerprint"]}
        approved[key] = {**record, **documented(project, "编导/确认", record, write=True)}
    if approved == pointer["approvals"]:
        return {**project.status(), "status": "reused"}
    return project.commit(reason="approve", arrangement={**pointer, "approvals": approved})


def picture(line, sources, ref, span, material):
    from .edit import contains

    intervals([span], material["duration_ms"])
    for claim, source in zip(line["evidence"], sources, strict=True):
        if claim["type"] != "illustration" and (source["ref"] != ref or source["category"] != "video"
                                                or not contains([span], source["source_ms"])):
            raise ValueError("镜头不得替换或截断关键证据")


def verify_shot(project, line, state, shot):
    if not shot:
        return
    material = story.source(project, "video", shot["ref"], grant_sha256=shot["grant_sha256"])
    if material["sha256"] != shot["sha256"] or shot["fingerprint"] != state["fingerprint"]:
        raise ValueError("镜头来源或编排已变")
    picture(line, state["sources"], shot["ref"], shot["source_ms"], material)


def status(project):
    pointer, draft = current(project)
    states = story.evaluate(project, draft)
    approved = effective(project, pointer, states)
    lines = story.lines(draft)
    for key, shot in pointer["shots"].items():
        try:
            if states[key]["gaps"]:
                continue
            verify_shot(project, lines[key], states[key], shot)
        except (OSError, ValueError):
            states[key]["gaps"].append({"reason": "镜头或其许可已变，请换镜或重新核对"})
    return {**pointer, "approvals": approved, "lines": list(lines),
            "depends_on": {k: s["depends_on"] for k, s in states.items() if s["depends_on"]},
            "gaps": {k: s["gaps"] for k, s in states.items() if s["gaps"]},
            "unconfirmed": [k for k in lines if k not in approved]}


def handoff(project: Project, keys, use):
    """Re-open all selected versions. Never treat an exported payload as permission."""
    pointer, draft = current(project)
    lines = select(draft, keys)
    states = story.evaluate(project, draft, only=keys)
    approved = effective(project, pointer, states)
    targets = []
    for key in keys:
        state = states[key]
        if state["gaps"] or use not in approved.get(key, {}).get("actions", []):
            raise ValueError(f"{key} 缺证或未确认该用途")
        line = lines[key]
        target = {"id": key, "section": key.split("-")[0], "text": line["text"], "origin": line["origin"],
                  "text_sha256": digest(line["text"].encode()), "fingerprint": state["fingerprint"],
                  "depends_on": state["depends_on"], "from": line.get("from", []),
                  "sound": line["sound"], "audio": line["audio"], "approval": approved[key]["digest"]}
        if use == "edit":
            shot = pointer["shots"].get(key)
            verify_shot(project, line, state, shot)
            target.update(visual=line["visual"], sources=state["sources"], evidence=line["evidence"], shot=shot)
        elif line["origin"] == "cue" or line["audio"] != "voice":
            raise ValueError("提词或原声不能当作待配音原句")
        targets.append(target)
    project.unchanged()
    project.script_bytes()
    return {"format": 1, "project": project.data["id"], "base": project.base,
            **({"voice_permission": "not_checked", "synthesized": False} if use == "voice" else {}),
            "revision": project.data["revision"], "version": pointer["version"], "story_sha256": pointer["digest"],
            "status": "handoff_only", "action": use, "lines": targets, "full": list(lines) == keys,
            "stop": "audition" if use == "voice" else "edit_list", "writes": []}


def shot(project, key, ref, span, reason):
    pointer, draft = current(project)
    line = select(draft, [key])[key]
    states = story.evaluate(project, draft, only=[key])
    state = states[key]
    if state["gaps"] or "edit" not in effective(project, pointer, states).get(key, {}).get("actions", []):
        raise ValueError("请先确认该句的表达和画面意图")
    if key in draft.get("blind", []):
        raise ValueError("改变对照样本会影响判断，请先提交编排取舍")
    material = story.source(project, "video", ref)
    picture(line, state["sources"], ref, span, material)
    change = {"ref": ref, "sha256": material["sha256"], "grant_sha256": material["grant_sha256"],
              "source_ms": span, "reason": story.text(reason), "fingerprint": state["fingerprint"]}
    if change == pointer["shots"].get(key):
        return {**project.status(), "status": "reused"}
    changes = invalidate(project, shot_line=key)
    item = {**pointer, "shots": {**pointer["shots"], key: change}, "impact": impact(draft, [key], "shot")}
    return {**project.commit(reason="shot", arrangement=item, **changes), "status": "edit_list",
            "script_unchanged": True}


def original_cut(project, keys, asset, segments):
    """Bind the existing original-sound cutter only to shots it can actually reproduce."""
    if not project.data.get("arrangement"):
        if local(project.folder, SCRIPT).exists():
            raise ValueError("编排稿缺少项目指针，请核对版本")
        if keys is not None:
            raise ValueError("没有编排时请省略句子编号")
        return None
    hand = handoff(project, keys, "edit")
    if len(segments) != len(keys):
        raise ValueError("每个已确认的原声句应对应一个选段")
    rows, operations, cursor = [], [], 0
    for line, span in zip(hand["lines"], segments, strict=True):
        sources = line["sources"]
        if (line["audio"] != "original" or len(sources) != 1 or sources[0]["category"] != "video"
                or sources[0]["ref"] != asset or sources[0]["source_ms"] != span
                or (line["shot"] and (line["shot"]["ref"] != asset or line["shot"]["source_ms"] != span))):
            raise ValueError("选段与原声编排不符。配音、独立换画面或多源剪辑请用 handoff 交接")
        if line["evidence"][0]["type"] == "operation":
            operations.append(span)
        end = cursor + span[1] - span[0]
        rows.append({"id": line["id"], "fingerprint": line["fingerprint"], "source_ms": span,
                     "output_ms": [cursor, end], "shot": line["shot"]})
        cursor = end
    return {"version": hand["version"], "digest": hand["story_sha256"], "full": hand["full"],
            "lines": rows, "operations": operations}
