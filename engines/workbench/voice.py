"""Sentence audio and independently permitted on-camera excerpts, one request at a time."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from engines.profile_coach.src.transactions import directory_lock
from engines.voice_tts.src import sentence
from . import assets, edit, storage
from .storage import Project, digest, encode, local, name, save


def _hash(value):
    return digest(encode(value))


def _reference(value):
    if not re.fullmatch(r"[^@]+@[1-9][0-9]*", name(value)):
        raise ValueError("需要带版本的引用")
    return value


def confirmed_document(project: Project) -> dict:
    """Standalone adapter for the single JSON block in an approved P1 document body."""
    if project.data.get("arrangement"):
        raise ValueError("本期使用编排稿，请用工作台按句确认")
    if not project.data["plan"] or project.data["confirmed"] != edit.approval(project):
        raise ValueError("请先确认当前编排和发声文字")
    blocks = re.findall(r"^~~~json\n(.*?)^~~~$", project.body, re.M | re.S)
    if len(blocks) != 1:
        raise ValueError("本期没有唯一的编排稿")
    return json.loads(blocks[0])


def _select(project, view, sentence_id):
    if view["project"] != project.data["id"]:
        raise ValueError("编排不属于本期")
    _reference(view["ref"])
    lines = view["sentences"]
    ids = [name(row["sentence_id"]) for row in lines]
    if len(ids) != len(set(ids)) or sentence_id not in ids:
        raise ValueError("当前编排缺少该句或句号重复")
    index = ids.index(sentence_id)
    line = lines[index]
    name(line["segment_id"])
    assets.intervals([line["output_ms"]], line["output_ms"][-1])
    if not isinstance(line.get("consumers", []), list):
        raise ValueError("下游引用应为列表")
    for ref in line.get("consumers", []):
        _reference(ref)
    if not all(isinstance(line[k], str) and line[k].strip() for k in ("display_text", "spoken_text")):
        raise ValueError("请确认显示文字和发声文字")
    if line.get("lexicon"):
        _reference(line["lexicon"]["ref"])
    return line, lines[max(0, index - 1):index + 2]


def _asset(project, ref, category):
    """Metadata only. P1 resolve() fingerprints the actual file, so call it *after* both grants."""
    _, _, rows = assets.records(project, category)
    _reference(ref)
    candidates = [r for r in rows if r["ref"] == ref]
    if len(candidates) != 1 or candidates[0]["status"] != "online":
        raise ValueError("需本期在线素材及正式许可")
    row = candidates[0]
    grant = row.get("grant") or {}
    if (grant.get("project") != project.data["id"] or grant.get("category") != category
            or grant.get("ref") != ref or grant.get("sha256") != row["sha256"]
            or grant.get("use") != "final" or not grant.get("permit")):
        raise ValueError("本期该版本素材未获正式许可或已撤回")
    return {"ref": ref, "sha256": row["sha256"], "grant": _hash(grant)}


def _pin(item):
    return {"ref": _reference(item["ref"]), "sha256": item["sha256"]}


def scope(project, line, purpose, audio=None):
    """Expected binding for an external, owner-verified permit. This never grants access."""
    spec = line[purpose]
    backend = spec["backend"]
    expected = {"project": project.data["id"], "platform": project.data["platform"],
                "segment_id": line["segment_id"], "sentence_id": line["sentence_id"],
                "purpose": purpose, "environment": "local", "identity": name(spec["identity"]),
                "backend": backend}
    keys = {"backend", "identity", "permit"}
    if purpose == "voice":
        expected["speech_sha256"] = _hash([line["spoken_text"], line.get("lexicon"), line.get("tone")])
        if backend == "wav":
            keys.add("asset")
            expected["asset"] = _asset(project, spec["asset"], "audio")
        elif backend == "say":
            keys.add("rate")
            expected["rate"] = spec["rate"]
        else:
            raise ValueError("需要本地通用语音或已许可 WAV")
    elif purpose == "portrait" and backend == "clip" and audio:
        keys.update(("asset", "source_ms", "intent", "layout", "required"))
        if spec["layout"] not in ("full", "square") or not spec["intent"].strip():
            raise ValueError("请确认出镜意图与构图")
        expected.update(asset=_asset(project, spec["asset"], "video"), audio=_pin(audio),
                        source_ms=spec["source_ms"], layout=spec["layout"], intent=spec["intent"])
    else:
        raise ValueError("只允许独立授权的本地出镜片段适配")
    if set(spec) - keys:
        raise ValueError("存在未核准的用途、环境或后端选项")
    return expected


def _permission(project, line, purpose, audio=None):
    project.unchanged()
    ref = _reference(line[purpose]["permit"])
    expected = scope(project, line, purpose, audio)
    # Local permission records are outside the restorable episode and its derived caches.
    path = local(project.root, f"档案/许可/{ref}.json")
    if not path.is_file():
        raise ValueError("缺独立的本机使用许可")
    raw = path.read_bytes()
    record = json.loads(raw)
    if (type(record.get("format")) is not int or record["format"] != 1
            or record.get("ref") != ref or record.get("state") != "active"
            or type(record.get("valid_from")) is not int or type(record.get("expires")) is not int
            or not record["valid_from"] <= time.time() < record["expires"]
            or encode(record.get("scope")) != encode(expected)):
        raise ValueError("许可未生效、已撤回、过期或不符合本次范围和版本")
    return {"permit": {"ref": ref, "sha256": digest(raw)}, "scope": _hash(expected),
            **{k: expected[k] for k in ("backend", "asset", "audio", "speech_sha256", "rate") if k in expected}}


def _source(project, inputs, category):
    pin = inputs["asset"]
    source, row, *_ = assets.resolve(project, pin["ref"], category, use="final",
                                    grant_sha256=pin["grant"], identity_use=True)
    if row["sha256"] != pin["sha256"] or _hash(row["grant"]) != pin["grant"]:
        raise ValueError("素材或用途已变，保留原件")
    return source, row["probe"]


def _coordinates(line, item):
    start = line["output_ms"][0]
    return [start, start + item["duration_ms"]]


def _alignment(line, item):
    """Only imported evidence attached to these bytes may supply word times."""
    proof = line.get("alignment")
    if not proof or proof["audio_sha256"] != item["sha256"]:
        return {"level": "sentence", "words": [], "reason": "stale" if proof else "unavailable"}
    rows = proof["words"]
    assets.intervals([w["source_ms"] for w in rows], item["duration_ms"])
    threshold = proof["min_confidence"]
    words = []
    for row in rows:
        score = row["confidence"]
        if (not row["text"].strip() or any(type(v) not in (int, float) or not 0 <= v <= 1
                                            for v in (score, threshold))):
            raise ValueError("词戳需要对应词及有效置信度")
        span = row["source_ms"]
        words.append({"text": row["text"], "source_ms": span, "confidence": score,
                      "low_confidence": score < threshold,
                      "output_ms": [line["output_ms"][0] + pos for pos in span]})
    return {"level": "word", "origin": "supplied", "audio_sha256": item["sha256"],
            "ref": _reference(proof["ref"]), "sha256": _hash(proof),
            "min_confidence": threshold, "words": words}


def _location(purpose, item):
    folder, suffix = ("配音", "wav") if purpose == "voice" else ("出镜", "mov")
    sha = item["sha256"]
    if not re.fullmatch(r"[a-f0-9]{64}", sha):
        raise ValueError("产物指纹无效")
    # Bind duration, settings, stable IDs and measured results as well as the bytes.
    key = _hash({k: v for k, v in item.items() if k != "file"})
    return f"{folder}/{key}/{sha}.{suffix}"


def _checked(project, purpose, item, inputs):
    if not item or item["inputs"] != inputs or item["project"] != project.data["id"]:
        raise ValueError("产物依赖已变，请重新核对当前版本")
    relative = _location(purpose, item)
    if item["file"] != relative or storage.fingerprint(local(project.folder, relative)) != item["sha256"]:
        raise ValueError("已登记产物已改动，保留文件并停止")
    return local(project.folder, relative)


def _record(project, line, view, purpose, inputs, staged, metrics, previous):
    sha = storage.fingerprint(staged)
    key = _hash([project.data["id"], line["segment_id"], line["sentence_id"]])[:12]
    prefix = "Q" if purpose == "voice" else "V"
    item = {"format": 1, "project": project.data["id"], "based_on": project.base,
            "arrangement": {"ref": view["ref"], "sha256": _hash(view)}, "action": purpose,
            "ref": f"{prefix}{key}@{project.data['revision'] + 1}", "sha256": sha,
            "segment_id": line["segment_id"],
            "sentence_id": line["sentence_id"], "inputs": inputs, "review": "pending", **metrics}
    if previous:
        item["replaces"] = {**_pin(previous), "duration_ms": previous["duration_ms"]}
    item["file"] = _location(purpose, item)
    return item


def _publish(project, purpose, item, staged):
    dest = local(project.folder, item["file"])
    if not dest.exists():
        save(dest, staged.read_bytes())
    _checked(project, purpose, item, item["inputs"])
    records = {**project.data.get(purpose, {}), item["sentence_id"]: item}
    return project.commit(reason=purpose, **{purpose: records})["base"]


def _review(line, item, neighbours):
    start, end = _coordinates(line, item)
    span = min(300, item["duration_ms"])
    # Give the editor points on the confirmed timeline, never open a neighbour's audio here.
    adjacent = []
    for row in neighbours:
        if row is line:
            continue
        left, right = row["output_ms"]
        window = [max(left, right - span), right] if left < start else [left, min(right, left + span)]
        adjacent.append({"sentence_id": row["sentence_id"], "planned_ms": window})
    return {"state": "pending", "sentence_ids": [r["sentence_id"] for r in neighbours],
            "adjacent": adjacent, "output_ms": [start, end],
            "head_ms": [start, start + span], "tail_ms": [end - span, end],
            "check": (["previous_tail", "pronunciation", "full_tail", "next_head"]
                      if item["action"] == "voice" else ["lip_sync", "shape", "occlusion", "continuity"])}


def _handoff(line, item, portrait):
    before = item.get("replaces")
    duration = before["duration_ms"] if before else line["output_ms"][1] - line["output_ms"][0]
    delta = item["duration_ms"] - duration
    affected = ["sentence", "word_times", "captions", "actions", "joins"]
    if line.get("portrait"):
        affected.append("lip_sync")
    if portrait and portrait["inputs"]["audio"] != _pin(item):
        affected.append(portrait["ref"])
    if delta:
        affected.extend(["gap", "later_anchors", "music", "locks", "offsets"])
    return {"before": before, "after": _pin(item), "delta_ms": delta, "output_ms": line["output_ms"],
            "proposed_ms": _coordinates(line, item), "affected": affected,
            "consumers": line.get("consumers", []), "changed_downstream": []}


def _work(project, view, line, neighbours, action, audio_ref, result, read_confirmed):
    portrait = action in ("portrait", "check-portrait")
    check = action in ("check", "check-portrait")
    purpose = "portrait" if portrait else "voice"
    key = line["sentence_id"]
    audio = project.data.get("voice", {}).get(key)
    clip = project.data.get("portrait", {}).get(key)
    previous = clip if portrait else audio
    if line.get("original") is True or (portrait and not line.get("portrait")):
        return {**result, "status": "skipped", "next": "保留原声和可用画面"}
    if not line.get("voice"):
        raise ValueError("本句未选声线，请交本人补录")
    if (portrait or audio_ref is not None) and (not audio or audio_ref != audio["ref"]):
        raise ValueError("需要本句当前最终音轨版本")
    if check and not previous:
        raise ValueError("没有已登记的当前版本")

    def grants():
        voice = _permission(project, line, "voice")
        appearance = _permission(project, line, "portrait", audio) if portrait else None
        return voice, appearance

    # All relevant permissions precede resolving, hashing or opening even a cached media file.
    voice, appearance = grants()
    speech = sentence.pronunciation(line)
    voice_inputs = {**voice, "tool": sentence.version(voice["backend"]), "audit": _hash(sentence.audit_settings()),
                    "spoken_sha256": _hash(speech["spoken_text"])}
    if "confirmation" in line:
        voice_inputs["confirmation"] = line["confirmation"]
    if lexicon := line.get("lexicon"):
        voice_inputs["lexicon"] = {"ref": lexicon["ref"], "sha256": _hash(lexicon)}
    inputs = voice_inputs
    if portrait:
        selection = line["portrait"]
        start, end = selection["source_ms"]
        assets.intervals([selection["source_ms"]], end)
        if end - start != audio["duration_ms"] or audio["inputs"] != voice_inputs:
            raise ValueError("出镜选段和最终音轨版本或时长不符")
        if check and any(previous["inputs"].get(k) != v for k, v in appearance.items()):
            raise ValueError("出镜许可、音轨或来源已变化")
        from engines.digital_human.src import local_clip
        inputs = {**appearance, "tool": local_clip.version()}
    reuse = bool(previous and previous["inputs"] == inputs)
    if check and not reuse:
        raise ValueError("没有可复用的当前版本")
    if voice["backend"] == "wav":
        wav, _ = _source(project, voice, "audio")
    if portrait:
        verified = _checked(project, "voice", audio, voice_inputs)
        source, probe = _source(project, appearance, "video")
        assets.intervals([selection["source_ms"]], probe["duration_ms"])

    def recheck():
        if _hash(read_confirmed(project)) != result["arrangement"]["sha256"]:
            raise ValueError("编排或确认状态已变")
        if grants() != (voice, appearance):
            raise ValueError("执行期间许可已变")

    def finish(item):
        result.update(artifact=item, review=_review(line, item, neighbours))
        if not portrait:
            result.update(display_text=line["display_text"], **speech, alignment=_alignment(line, item),
                          repair=_handoff(line, item, clip))

    if reuse:
        _checked(project, purpose, previous, inputs)
        recheck()
        finish(previous)
        return {**result, "status": "checked" if check else "reused"}

    with tempfile.TemporaryDirectory(dir=project.folder, prefix=".voice-") as temp:
        work = Path(temp)
        if portrait:
            staged = work / "clip.mov"
            pinned = work / "audio.wav"
            save(pinned, verified.read_bytes())
            if storage.fingerprint(pinned) != audio["sha256"]:
                raise ValueError("音轨版本已变")
            recheck()
            metrics = local_clip.adapt(source, pinned, selection, probe["size"], staged)
            _checked(project, "voice", audio, voice_inputs)
        else:
            staged = work / "sentence.wav"
            if voice["backend"] == "wav":
                save(staged, wav.read_bytes())
                if storage.fingerprint(staged) != voice["asset"]["sha256"]:
                    raise ValueError("导入期间句音已变")
            else:
                recheck()
                sentence.synthesize(speech["spoken_text"], line["voice"]["identity"], voice["rate"], staged)
            metrics = sentence.measure(staged)
        item = _record(project, line, view, purpose, inputs, staged, metrics, previous)
        finish(item)
        recheck()
        if voice["backend"] == "wav":
            _source(project, voice, "audio")
        if portrait:
            _source(project, appearance, "video")
        recheck()
        base = _publish(project, purpose, item, staged)
        return {**result, "status": "created", "base": base}


ACTIONS = ("sentence", "check", "portrait", "check-portrait")


def run(project: Project, action: str, sentence_id: str, audio_ref=None, *, read_confirmed=confirmed_document):
    """Called inside the main project lock. read_confirmed is a trusted service, never request JSON."""
    if action not in ACTIONS:
        raise ValueError("未知句音操作")
    result = {"ok": True, "format": 1, "action": action, "project": project.data["id"],
              "base": project.base, "based_on": project.base, "sentence_id": sentence_id}
    project.unchanged()
    try:
        view = read_confirmed(project)
        line, neighbours = _select(project, view, sentence_id)
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, OSError):
        return {**result, "ok": False, "status": "needs_confirmation",
                "error": "请核对本期编排、确认指纹和稳定段句编号"}
    result.update(segment_id=line["segment_id"], arrangement={"ref": view["ref"], "sha256": _hash(view)})
    try:
        return _work(project, view, line, neighbours, action, audio_ref, result.copy(), read_confirmed)
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError, RuntimeError,
            subprocess.SubprocessError) as exc:
        portrait = action in ("portrait", "check-portrait")
        affected = ("portrait",) if portrait else ("voice", "portrait")
        refs = [item["ref"] for k in affected if (item := project.data.get(k, {}).get(sentence_id))]
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        if portrait:
            status = "blocked" if (line.get("portrait") or {}).get("required") else "skipped"
            next_step = "保留可用原声与素材，核对本段许可、最终句音和工具或另选画面"
        else:
            status = "missing_sentence"
            result["missing"] = [{"sentence_id": sentence_id, "spoken_text": line["spoken_text"],
                                  "output_ms": line["output_ms"]}]
            next_step = "核对本句许可和版本，或把缺句交给本人录制"
        return {**result, "ok": False, "status": status, "error": reason, "affected": refs, "next": next_step}


def main(argv=None):
    parser = argparse.ArgumentParser(description="本地句音与独立授权的出镜片段。只读当前已确认编排。")
    parser.add_argument("action", choices=ACTIONS, help="生成或导入一句、核对句音、适配或核对出镜片段")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--id", required=True, help="本期项目编号")
    parser.add_argument("--base", required=True, help="当前修订指纹")
    parser.add_argument("--line", required=True, help="编排中稳定的句编号")
    parser.add_argument("--audio", help="出镜必填，当前选定的最终句音引用（带版本）")
    args = parser.parse_args(argv)
    try:
        root = storage.root_for(args.root)
        with directory_lock(storage.locate(root, args.id)):
            project = Project(root, args.id, args.base)
            if project.data.get("arrangement"):
                from . import casting
                result = casting.run(project, args.action, args.line, args.audio)
            else:
                result = run(project, args.action, args.line, args.audio)
    except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
        result = {"ok": False, "error": str(exc) if isinstance(exc, ValueError) else type(exc).__name__}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
