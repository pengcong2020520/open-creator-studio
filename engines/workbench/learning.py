"""Explicit one-shot experiments. There is no background runner or automatic profile write."""
from __future__ import annotations

import contextlib
import fcntl
import os
import re
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from engines.profile_coach.src import workbench_dna as dna
from engines.profile_coach.src.transactions import directory_lock

from . import assets, insights, library, storage, techniques, trial
from .library import require
from .storage import digest, encode, local, save

MODES = ("history", "external", "experiment")
ROLES = ("director", "editor")
OUTCOMES = ("reference", "original", "variant", "withdraw")


def _binding(root):
    stat = root.stat()
    return digest(encode([stat.st_dev, stat.st_ino]))


def _state(root, mode):
    require(mode in MODES, "未知的实验分区")
    path = local(root, f"实验/开关/{mode}.json")
    raw = path.read_bytes() if path.exists() else None
    if raw is None:
        return path, None, {"format": 1, "workspace": _binding(root), "mode": mode,
                            "revision": 0, "status": "disabled", "entries": {}, "spent_ms": 0}
    data = dna.decode(raw)
    checksum = data.pop("checksum")
    require(checksum == digest(encode(data)) and data["workspace"] == _binding(root)
            and data["format"] == 1 and data["mode"] == mode, "实验记录损坏或不属于此工作台")
    return path, raw, data


def _write(path, raw, data):
    data["revision"] += 1
    save(path, encode({**data, "checksum": digest(encode(data))}), previous=raw)


def _until(grant):
    return datetime.strptime(grant["until"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def _status(data):
    if data["status"] == "enabled" and _until(data["grant"]) <= time.time():
        return "expired"
    return data["status"]


def _hypothesis(root, candidate, permit):
    # Never resolve a logical ID as a media path. The observations service checks the archived bytes.
    require(isinstance(candidate, dict) and candidate.keys() == {"ref", "release", "scope"}
            and candidate["scope"] == "hypothesis_only", "只可选择待验证的发布假设")
    match = re.fullmatch(r"insights/([a-f0-9]{64})", candidate["ref"])
    require(match and insights.registered(root, match[1], permit)["candidate_ref"] == candidate,
            "发布假设无效或与该版本不符")
    return {"kind": "work", "ref": candidate["ref"], "access": "hypothesis_only", "origin": candidate["release"]}


def _method(ref):
    # A rule for one timing experiment, never the card's example files or permission to use them.
    require(isinstance(ref, str) and ref, "请指定带版本的技法引用")
    cards = techniques.list_cards(query=ref)
    require(len(cards) == 1 and cards[0]["ref"] == ref and cards[0]["method"] == "reveal"
            and cards[0]["use"] == "preview" and cards[0]["evidence"] is False,
            "请指定可核验的提示时点技法版本")
    return digest(encode(cards[0]))


def _scope(root, mode, value):
    require(isinstance(value, dict) and value.keys() == {"permit", "roles", "sources", "until", "budget_ms"},
            "授权需列出许可号、角色、来源与时段、到期时刻和时间预算")
    roles, sources = value["roles"], value["sources"]
    require(isinstance(roles, list) and roles and set(roles) <= set(ROLES)
            and isinstance(sources, list) and sources, "许可缺少有效角色或指定来源")
    require(type(value["budget_ms"]) is int and value["budget_ms"] > 0 and _until(value) > time.time(),
            "时间预算或授权期限无效")
    approved, snapshots = [], {}
    for row in sources:
        if mode == "history" and isinstance(row, dict) and row.keys() == {"candidate", "permit"}:
            item = _hypothesis(root, row["candidate"], row["permit"])
            require(item["ref"] not in snapshots, "重复的假设")
            snapshots[item["ref"]] = row["permit"]
            approved.append(item)
            continue
        keys = {"kind", "ref", "source_ms", "access"}
        if mode == "experiment" and isinstance(row, dict) and "technique" in row:
            keys |= {"technique", "conditions"}
        require(isinstance(row, dict) and row.keys() == keys,
                "需要分区、引用版本、时段和可用通道")
        if "technique" in row:
            row = dict(row, technique_sha256=_method(row["technique"]), conditions=dna.plain(row["conditions"], 360))
        kind, access = row["kind"], row["access"]
        require(kind in library.KINDS and not any(r["ref"] == row["ref"] for r in approved), "来源重复或分区不符")
        card = library.lookup(root, kind, row["ref"])
        external = "url" in card["source"]
        require((mode == "external" and external and access == "notes")
                or (mode == "history" and kind == "work" and access in ("video", "audio", "both"))
                or (mode == "experiment" and not external and card["source"]["category"] == "video"
                    and access in ("video", "both")), "实验用途或声画通道超出范围")
        _, item = library.source(root, card)
        if access in ("audio", "both"):
            require(item["probe"]["audio_tracks"] == 1, "需明确的一条音轨")
        left, right = card["source_ms"]
        assets.intervals([row["source_ms"]], right)
        require(row["source_ms"][0] >= left, "超出分区许可时段")
        approved.append({**row, "card_sha256": digest(encode(card)),
                         "origin": card["source"].get("url") if external else card["source"]["sha256"]})
    return {**value, "snapshots": snapshots, "sources": approved, "permit": dna.plain(value["permit"]), "idle_only": True}


def _confirm(root, data, action, value, token):
    change = {"action": action, "mode": data["mode"], "previous": digest(encode(data)),
              "workspace": _binding(root), "proposed": value}
    fingerprint = digest(encode(change))
    if not token:
        return {"status": "needs_confirmation", "confirm": fingerprint, "change": change, "writes": []}
    require(token == fingerprint, "授权、候选或工作台已变化，请重新确认")
    return None


def control(root, args):
    path, raw, state = _state(root, args.mode)
    op = args.operation
    if op == "enable":
        grant = _scope(root, args.mode, args.request)
        if _status(state) == "enabled" and state["grant"] == grant:
            return {"status": "enabled", "revision": state["revision"], "writes": []}
        preview = _confirm(root, state, op, grant, args.confirm)
        if preview:
            return preview
        # An amendment within the same live permit keeps unrelated, already-processed sources.
        keep = {}
        old = state.get("grant", {})
        continuing = _status(state) == "enabled" and old["permit"] == grant["permit"]
        if continuing:
            for ref, entry in state["entries"].items():
                if entry["scope"] in grant["sources"] and entry["role"] in grant["roles"]:
                    keep[ref] = entry
        state.update(grant=grant, status="enabled", authorization=args.confirm, entries=keep,
                     spent_ms=state["spent_ms"] if continuing else 0)
    else:
        status = {"stop": "stopped", "disable": "disabled", "revoke": "revoked"}[op]
        if _status(state) in (status, "revoked") or raw is None:
            return {"status": _status(state), "writes": []}
        state.update(status=status)
    _write(path, raw, state)
    return {"status": state["status"], "revision": state["revision"], "writes": [str(path.relative_to(root))]}


def _current_source(root, allowed, grant, *, verify_stamp=False):
    if "technique" in allowed:
        require(_method(allowed["technique"]) == allowed["technique_sha256"], "技法条件已变化，请重新核对")
    if allowed["access"] == "hypothesis_only":
        ref = allowed["ref"]
        candidate = {"ref": ref, "release": allowed["origin"], "scope": "hypothesis_only"}
        _hypothesis(root, candidate, grant["snapshots"][ref])
        return None
    card = library.lookup(root, allowed["kind"], allowed["ref"])
    require(digest(encode(card)) == allowed["card_sha256"], "来源与审批不符")
    _, row = library.source(root, card)
    if row and verify_stamp:
        src = card["source"]
        folder = storage.locate(root, src["project"])
        path = local(folder, f"素材/{storage.MEDIA[src['category']]}/{storage.name(row['file'])}")
        require(assets.stamp(path) == row["stamp"], "文件发生变化，请刷新对应分区")
    return card


def _candidate(root, ref, *, verify=True):
    match = re.fullmatch(r"(history|external|experiment)-([a-f0-9]{64})", ref)
    require(match, "需要完整候选引用")
    path, raw, state = _state(root, match[1])
    require(_status(state) == "enabled" and ref in state["entries"], "候选许可已停用或不属于本工作台")
    entry = state["entries"][ref]
    require(entry.get("choice") != "withdraw", "候选已退出")
    folder = local(root, f"实验/候选/{ref}")
    content = local(folder, "记录.json").read_bytes()
    require(digest(content) == entry["sha256"], "候选记录变化")
    proposal = dna.decode(content)
    require(proposal["authorization"] == entry["authorization"] and proposal["source"] == entry["scope"]
            and proposal["source"] in state["grant"]["sources"]
            and proposal["role"] in state["grant"]["roles"], "候选没有本期许可")
    _current_source(root, proposal["source"], state["grant"], verify_stamp=verify)
    if state["mode"] == "experiment":
        parent = _candidate(root, proposal["parent"], verify=verify)[-1]
        require(parent["point"] == proposal["point"], "所借鉴的判断已撤回")
    if verify:
        for item in proposal["evidence"].get("clips", {}).values():
            require(item["file"] in ("original.mp4", "variant.mp4")
                    and storage.fingerprint(local(folder, item["file"])) == item["sha256"], "试片缺失或变化")
    return path, raw, state, entry, proposal


def read_reference(root, ref):
    """Only explicit, active decisions. Never include files, profiles, grants, scores or review history."""
    _, _, _, entry, item = _candidate(root, ref)
    require(entry.get("choice") in ("reference", "variant"), "尚未确认为可借鉴的个人参考")
    return {"ref": ref, "role": item["role"], "point": item["point"], "scope": entry["reason"],
            "counterexample": item["counterexample"], "sha256": digest(encode(entry))}


def decide(root, args):
    path, raw, state, entry, item = _candidate(root, args.ref, verify=args.choice != "withdraw")
    require(args.choice == "withdraw" or (args.choice == "reference" and state["mode"] != "experiment")
            or (args.choice in ("original", "variant") and state["mode"] == "experiment"), "决定不适用于此候选")
    value = {"ref": args.ref, "choice": args.choice, "reason": dna.plain(args.reason, 360)}
    preview = _confirm(root, state, "decide", value, args.confirm)
    if preview:
        return preview
    entry.update(choice=args.choice, reason=value["reason"])
    _write(path, raw, state)
    return {"status": args.choice, "writes": [str(path.relative_to(root))], "ref": args.ref}


@contextlib.contextmanager
def _idle(folder):
    """Observe real producer locks without blocking a render. No scheduler or machine-wide inspection."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def _charge_failure(root, path, raw, started):
    """An interrupted renderer cannot obtain an unlimited number of fresh time budgets."""
    try:
        yield
    except BlockingIOError:
        raise
    except Exception:
        with directory_lock(root):
            # A stop, expiration, revocation or amendment takes precedence over a late writer.
            _, current, state = _state(root, path.stem)
            if current == raw and _status(state) == "enabled":
                elapsed = max(1, int((time.monotonic() - started) * 1000))
                state["spent_ms"] = min(state["grant"]["budget_ms"], state["spent_ms"] + elapsed)
                _write(path, raw, state)
        raise


def _input(root, mode, grant, request):
    fields = {"kind", "ref", "role", "observation", "counterexample", "variable"}
    fields |= {"parent", "cue"} if mode == "experiment" else {"point"}
    require(isinstance(request, dict) and fields <= request.keys() <= fields | {"author_words"},
            "需要角色、来源、独立观察、一个借鉴点、反例和试验变量")
    require(request["role"] in grant["roles"], "角色未获许可")
    allowed = next((s for s in grant["sources"] if (s["kind"], s["ref"]) ==
                    (request["kind"], request["ref"])), None)
    require(allowed, "来源版本未获许可")
    note = {k: dna.plain(request[k], 360) for k in ("observation", "counterexample", "variable")}
    if "author_words" in request:
        require(mode != "external", "外部作品仅留分析和出处")
        note["author_words"] = dna.plain(request["author_words"], 360)
    if mode == "experiment":
        require(request["parent"].startswith(("history-", "external-")), "需指定独立来源的候选")
        parent = _candidate(root, request["parent"])[-1]
        require(parent["role"] == request["role"], "请使用本角色的独立候选")
        trained = _state(root, "history")[2]["entries"]
        require(parent["source"]["origin"] != allowed["origin"] and
                all(v["origin"] != allowed["origin"] for v in trained.values()), "试验需要留出另一份材料")
        note.update(parent=request["parent"], point=parent["point"])
    else:
        note["point"] = dna.plain(request["point"], 360)
    return allowed, note


def _run(root, args):
    started = time.monotonic()
    path, raw, state = _state(root, args.mode)
    if _status(state) != "enabled" or not args.idle:
        return {"status": _status(state) if _status(state) != "enabled" else "busy", "writes": []}
    grant = state["grant"]
    allowed, note = _input(root, args.mode, grant, args.request)
    role = args.request["role"]
    ref = args.mode + "-" + digest(encode([state["authorization"], allowed, role, note.get("parent")]))
    for previous, entry in state["entries"].items():
        if entry["scope"] != allowed or entry["role"] != role or entry.get("parent") != note.get("parent"):
            continue
        # Never silently overwrite an observation or regenerate a rejected trial.
        _candidate(root, previous)
        return {"status": "reused", "ref": previous, "writes": []}
    left, right = allowed.get("source_ms", (0, 1))
    budget = grant["budget_ms"] - state["spent_ms"]
    require(right - left <= budget, "剩余预算不足")
    deadline = started + budget/1000

    project = None

    def remaining():
        # The user can stop the experiment or withdraw the underlying material independently.
        # Poll the small registers between decoder runs and during long commands, never rescan.
        require(local(root, str(path.relative_to(root))).read_bytes() == raw, "授权已停止或修订变化")
        require(time.monotonic() < deadline and time.time() < _until(grant), "时间预算已用完或许可已过期")
        if project is not None:
            with _idle(project):
                _current_source(root, allowed, grant, verify_stamp=True)
        if "parent" in note:
            _candidate(root, note["parent"])
        seconds = min(deadline - time.monotonic(), _until(grant) - time.time())
        require(seconds > 0, "时间预算已用完或许可已过期")
        return seconds

    remaining()
    card = _current_source(root, allowed, grant)
    if card and "project" in card["source"]:
        project = storage.locate(root, card["source"]["project"])
        remaining()
        require(shutil.which("ffmpeg"), "缺少 FFmpeg，未读取媒体。可先查文字技法或仅整理外部出处。")
    parent = local(root, "实验/候选")
    parent.mkdir(exist_ok=True)
    with _charge_failure(root, path, raw, started), tempfile.TemporaryDirectory(dir=parent, prefix=".pending-") as scratch:
        stage = Path(scratch)
        evidence = {"access": allowed["access"]}
        if project is not None:
            remaining()
            src, row = library.source(root, card, media=True)
            remaining()
            if args.mode == "experiment":
                evidence.update(trial.compare(src, allowed, row["probe"]["size"], args.request["cue"],
                                              stage, remaining))
            else:
                evidence.update(trial.measure(src, allowed["source_ms"], allowed["access"], remaining))
        proposal = {"format": 1, "ref": ref, "authorization": state["authorization"],
                    "source": allowed, "role": role, **note, "evidence": evidence}
        content = encode(proposal)
        save(stage / "记录.json", content)
        with directory_lock(root):
            remaining()
            if project is None:
                _current_source(root, allowed, grant)
            charge = max(right - left, int((time.monotonic() - started)*1000))
            remaining()
            state["spent_ms"] += charge
            state["entries"][ref] = {"sha256": digest(content), "origin": allowed["origin"], "choice": None,
                                     "role": role, "scope": allowed, "parent": note.get("parent"),
                                     "authorization": state["authorization"]}
            dest = local(root, f"实验/候选/{ref}")
            require(not dest.exists(), "已有同名试验，请保留并核实")
            stage.rename(dest)
            try:
                _write(path, raw, state)
            except BaseException:
                dest.rename(stage)
                raise
        return {"status": "candidate", "ref": ref, "evidence": evidence, "charged_ms": charge,
                "writes": [str(path.relative_to(root)), str(dest.relative_to(root))]}


def dispatch(args):
    root = storage.root_for(args.root)
    if args.operation == "status":
        result = {}
        for mode in MODES:
            data = _state(root, mode)[2]
            result[mode] = {"status": _status(data), "revision": data["revision"], "spent_ms": data["spent_ms"],
                            "budget_ms": data.get("grant", {}).get("budget_ms", 0),
                            "entries": list(data["entries"]) if _status(data) == "enabled" else []}
        return {"modes": result, "writes": []}
    if args.operation == "show":
        _, _, _, current, candidate = _candidate(root, args.ref)
        return {"candidate": candidate, "choice": current["choice"], "reason": current.get("reason"), "writes": []}
    if args.operation == "run":
        try:
            with _idle(local(root, "实验")):
                return _run(root, args)
        except BlockingIOError:
            return {"status": "busy", "writes": []}
    with directory_lock(root):
        if args.operation == "decide":
            return decide(root, args)
        return control(root, args)


def configure(parser):
    actions = parser.add_subparsers(dest="operation", required=True)
    for action, help_text in (
        ("status", "查看三个独立开关与预算，不扫描素材"), ("enable", "预览并确认一组有限许可"),
        ("run", "手动处理一个指定版本，默认忙碌"), ("stop", "停止本次授权下的处理"),
        ("disable", "关闭这一类实验"), ("revoke", "撤销当前许可"),
        ("show", "打开一条有效候选"), ("decide", "独立确认个人参考、保留原版或撤下"),
    ):
        sub = actions.add_parser(action, help=help_text, description=help_text, allow_abbrev=False)
        sub.add_argument("--root", type=Path, required=True)
        if action not in ("status", "show", "decide"):
            sub.add_argument("--mode", choices=MODES, required=True)
        if action in ("enable", "run"):
            sub.add_argument("--request", type=dna.decode, required=True, help="授权范围或一条独立观察的 JSON")
        if action == "run":
            sub.add_argument("--idle", action="store_true", help="本次确认为空闲时段，忙碌时不传")
        if action in ("enable", "decide"):
            sub.add_argument("--confirm", help="经作者同意后传回本次预览指纹")
        if action in ("show", "decide"):
            sub.add_argument("--ref", required=True)
        if action == "decide":
            sub.add_argument("--choice", choices=OUTCOMES, required=True)
            sub.add_argument("--reason", required=True, help="适用范围或退出理由")
