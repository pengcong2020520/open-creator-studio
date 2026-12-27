"""Workbench DNA. Run standalone or register configure()/dispatch() in workbench."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys
import uuid

from engines.profile_coach.src import workbench_dna as dna
from engines.profile_coach.src.transactions import directory_lock
from . import storage

DNA = "档案/个人DNA.json"
LIMIT = 2 * 1024 * 1024


def _bounded(raw):
    dna.require(len(raw) <= LIMIT, "档案或依赖过大")
    return raw


def _read(root, relative):
    """Pin each component. Never follow a link substituted during inspection."""
    storage.local(root, relative)
    parts = Path(relative).parts
    flags = os.O_RDONLY | os.O_NOFOLLOW
    folder = os.open(root, flags | os.O_DIRECTORY)
    try:
        for part in parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=folder)
            os.close(folder)
            folder = child
        fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=folder)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            dna.require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "需要独立的普通文件")
            return _bounded(stream.read(LIMIT + 1))
    finally:
        os.close(folder)


def _current(root):
    if not storage.local(root, DNA).exists():
        return {"revision": 0, "active": [], "retired": [], "imports": {}}, None, None
    raw = _read(root, DNA)
    current = dna.validate_state(dna.decode(raw))
    return current, raw, storage.version(current, raw)


def _dependency_gaps(root, entries, dependencies):
    """The trusted caller selects exact local files. A pack cannot request reads."""
    selected = {dna.dependency(p) for p in dependencies}
    gaps = []
    for path, sha in sorted({(r["file"], r["sha256"]) for item in entries for r in item["refs"]}):
        if path not in selected:
            reason = "not_selected"
        else:
            try:
                raw = _read(root, f"档案/{path}")
            except FileNotFoundError:
                reason = "missing"
            else:
                if storage.digest(raw) == sha:
                    continue
                reason = "changed"
        gaps.append({"file": path, "reason": reason})
    return gaps


def read_for(root: Path, scene: str, *, topic=None, contexts=(), project=None, dependencies=()):
    """Read relevant advice for a verified Project. Never fall back to snapshots."""
    root = storage.root_for(root)
    episode = {}
    if project is not None:
        dna.require(project.root == root, "项目与工作台不符")
        project.unchanged()
        episode = {"project": project.data["id"], "project_revision": project.data["revision"], "base": project.base}
    current, _, base = _current(root)
    data = project.data if project else {}
    choices = dna.select(current["active"], scene, contexts=contexts, topic=topic,
                         platform=data.get("platform"), decisions=data.get("profile_decisions", []))
    gaps = _dependency_gaps(root, choices, dependencies)
    blocked = {gap["file"] for gap in gaps}
    usable = [row for row in choices if not blocked.intersection(r["file"] for r in row["refs"])]
    for row in usable:
        if row["source"] == "episode":
            row["sha256"] = dna.fingerprint(dna.portable(row))
    return {**episode, "profile_base": base, "revision": current["revision"], "scene": dna.label(scene),
            "ok": not gaps, "status": "missing_input" if gaps else "completed", "effective": usable,
            "dependencies": gaps, "writes": []}


def for_direction(project, args):
    """Load only the chosen scene and topic, using caller-supplied dependency access."""
    if args.scene is None:
        dna.require(not (args.topic or args.context or args.dependency), "请指定需要查询的场景和主题")
        return None
    dna.require(args.topic, "请指定本次编排需要的主题")
    advice = read_for(project.root, args.scene, project=project, topic=args.topic,
                      contexts=args.context, dependencies=args.dependency)
    if not advice["ok"]:
        return advice
    advice["topic"] = args.topic
    advice["effective"] = [{k: item[k] for k in ("source", "kind", "topic", "value", "sha256", "ref") if k in item}
                           for item in advice["effective"]]
    return advice


def decide(project, args):
    """Only the project writer lock is needed. Never update or initialize the personal DNA."""
    active = [dna.rule(item) for item in project.data.get("profile_decisions", [])]
    dna.by_scene(active)
    inputs = []
    if args.withdraw is not None:
        after = [item for item in active if dna.fingerprint(item) != args.withdraw]
        dna.require(len(after) < len(active), "该选择不属于本期或已变更")
    else:
        incoming = dna.rule(dna.decode(args.rule))
        inputs.append(incoming)
        dna.require(incoming.get("platform", project.data["platform"]) == project.data["platform"],
                    "本期选择不能指定其他平台")
        current = [dict(item, ref=dna.fingerprint(item)) for item in active]
        rows, _ = dna.merge(current, [incoming], resolution="incoming")
        after = [dna.portable(item) for item in rows]
    removed = [item for item in active if item not in after]
    added = [item for item in after if item not in active]
    change = {"action": "decide", "project": project.data["id"], "base": project.base,
              "diff": {"before": removed, "after": added}, "impact": dna.impact(removed, added)}
    if active == after:
        return {**change, "status": "reused", "writes": []}
    gaps = _dependency_gaps(project.root, inputs, args.dependency)
    if gaps:
        return _missing(change, gaps)
    preview = _preview(project.root, change, args.confirm)
    if preview:
        return preview
    result = project.commit(reason="decide", profile_decisions=after)
    return {**change, **result, "status": "completed", "writes": [f"历史/{project.base}.md", storage.DOC]}


def _preview(root, result, confirm):
    token = dna.fingerprint([str(root), result])
    if confirm is None:
        return {**result, "status": "needs_confirmation", "confirm": token, "writes": []}
    dna.require(confirm == token, "档案、提案或依赖已变化，请重新预览")
    return None


def _commit(root, old_raw, base, new):
    """Archive immutable bytes first. Only the single atomic head change activates a revision."""
    raw = _bounded(storage.encode(new))
    dna.validate_state(dna.decode(raw))
    if base is not None:
        history = f"档案/历史/{base}.json"
        path = storage.local(root, history)
        if path.exists():
            dna.require(_read(root, history) == old_raw, "档案快照不一致")
        else:
            storage.save(path, old_raw)
    storage.save(storage.local(root, DNA), raw, previous=old_raw)
    return storage.version(new, raw)


def _previous(root, current):
    snapshot = current["previous"]
    dna.require(snapshot, "没有上一笔可回退的修改")
    raw = _read(root, f"档案/历史/{snapshot}.json")
    older = dna.validate_state(dna.decode(raw))
    dna.require(storage.version(older, raw) == snapshot and older["source"] == current["source"],
                "上一笔快照已改变")
    return older["active"]


def _package_path(name):
    dna.require(isinstance(name, str) and re.fullmatch(r"[\w-]{1,64}\.json", name), "请使用迁移目录内的 JSON 文件名")
    dna.plain(name[:-5])
    return f"档案/迁移/{name}"


def _missing(result, gaps):
    return {**result, "ok": False, "status": "missing_input", "dependencies": gaps, "writes": []}


def _export(root, current, args, result):
    target = _package_path(args.pack)
    pack = dna.export_pack(current, args.ref)
    raw = _bounded(storage.encode(pack))
    result.update(file=target, sha256=storage.digest(raw), rules=pack["rules"])
    gaps = _dependency_gaps(root, pack["rules"], args.dependency)
    if gaps:
        return _missing(result, gaps)
    dna.require(not storage.local(root, target).exists(), "迁移文件已存在，请更换名称")
    preview = _preview(root, result, args.confirm)
    if preview:
        return preview
    storage.save(storage.local(root, target), raw)
    return {**result, "status": "completed", "writes": [target]}


def _candidate(root, args, result):
    proposal = {"format": 1, "status": "candidate", "profile_base": result["profile_base"],
                "rule": dna.rule(dna.decode(args.rule))}
    raw = _bounded(storage.encode(proposal))
    token = storage.digest(raw)
    target = f"档案/候选/{token}.json"
    result.update(candidate=token, rule=proposal["rule"])
    preview = _preview(root, result, args.confirm)
    if preview:
        return preview
    storage.save(storage.local(root, target), raw)
    return {**result, "status": "candidate", "writes": [target]}


def _proposal(root, base, token):
    dna.require(dna.HASH.fullmatch(token), "无效候选编号")
    raw = _read(root, f"档案/候选/{token}.json")
    dna.require(storage.digest(raw) == token, "候选内容已变化")
    proposal = dna.decode(raw)
    dna.record(proposal, {"format", "status", "profile_base", "rule"})
    dna.require(type(proposal["format"]) is int and proposal["format"] == 1 and proposal["status"] == "candidate"
                and proposal["profile_base"] == base, "过期候选，请重新评估")
    return dna.rule(proposal["rule"])


def _change(root, current, raw, base, args):
    op = args.operation
    result = {"action": op, "profile_base": base, "revision": current["revision"]}
    if op == "init":
        dna.require(base is None, "已建档，更新请用 set")
        current.update(format=1, source=uuid.uuid4().hex)
    else:
        dna.require(base is not None, "尚未建档，请先用 init 或跳过个人偏好")
    if op == "export":
        return _export(root, current, args, result)
    if op == "candidate":
        return _candidate(root, args, result)

    active, origin, imports = current["active"], "author", None
    if op == "withdraw":
        items = [item for item in active if item["ref"] != args.ref]
        dna.require(len(items) < len(active), "未找到现行修订")
    elif op == "rollback":
        items = _previous(root, current)
    else:
        if op == "import":
            transfer = _read(root, _package_path(args.pack))
            pack = dna.decode(transfer)
            incoming, imports = dna.inspect_pack(current, pack)
            result.update(file=_package_path(args.pack), sha256=storage.digest(transfer),
                          source_revision=pack["revision"])
            origin = "import"
        elif op == "init":
            incoming = [dna.rule(dna.decode(item)) for item in args.rule]
        elif args.candidate is not None:
            incoming = [_proposal(root, base, args.candidate)]
            origin = "accepted"
            result.update(candidate=args.candidate)
        else:
            incoming = [dna.rule(dna.decode(args.rule))]
        resolution = getattr(args, "resolve", None)
        items, conflicts = dna.merge(active, incoming, resolution, importing=op == "import")
        if conflicts:
            result.update(conflicts=conflicts, resolution=resolution)
    new = dna.revise(current, base, items, origin, imports=imports)
    before = {item["ref"] for item in active}
    after = {item["ref"] for item in new["active"]}
    removed = [item for item in active if item["ref"] not in after]
    added = [item for item in new["active"] if item["ref"] not in before]
    result.update(diff={"before": removed, "after": added}, impact=dna.impact(removed, added))
    gaps = _dependency_gaps(root, added, args.dependency)
    if result.get("conflicts") and not result["resolution"]:
        return {**result, "ok": False, "status": "conflict", "dependencies": gaps, "writes": []}
    if gaps:
        return _missing(result, gaps)
    if op not in ("init", "import") and not removed and not added:
        return {**result, "status": "reused", "writes": []}
    preview = _preview(root, result, args.confirm)
    if preview:
        return preview
    updated = _commit(root, raw, base, new)
    return {**result, "status": "completed", "profile_base": updated, "revision": new["revision"],
            "snapshot": base, "writes": ([f"档案/历史/{base}.json"] if base else []) + [DNA]}


def dispatch(args):
    root = storage.root_for(args.root)
    if args.operation == "read":
        dna.require(bool(args.id) == bool(args.base), "读取本期决定需要同时提供项目编号和修订指纹")
        project = storage.Project(root, args.id, args.base) if args.id else None
        result = read_for(root, args.scene, topic=args.topic, contexts=args.context,
                          project=project, dependencies=args.dependency)
        if args.reference:
            from .learning import read_reference
            result["reference"] = read_reference(root, args.reference)
        return result
    with directory_lock(root):
        return _change(root, *_current(root), args)


def configure(parser):
    actions = parser.add_subparsers(dest="operation", required=True)

    def command(name, description):
        sub = actions.add_parser(name, help=description, description=description, allow_abbrev=False)
        sub.add_argument("--root", type=Path, required=True, help="已初始化的工作台")
        if name != "read":
            sub.add_argument("--confirm", help="核对差异后传入本次预览指纹，省略只预览")
        sub.add_argument("--dependency", action="append", default=[], help="本次获准检查的相对引用，可重复")
        return sub

    init = command("init", "空白建档或仅录入作者选定的偏好")
    init.add_argument("--rule", action="append", default=[], help="偏好 JSON，可重复")
    read = command("read", "只查一个场景，可叠加本期决定")
    read.add_argument("--scene", required=True)
    read.add_argument("--topic")
    read.add_argument("--context", action="append", default=[], help="当前例外条件，可重复")
    read.add_argument("--reference", help="按引用另查个人参考，不写入档案")
    read.add_argument("--id", help="项目编号")
    read.add_argument("--base", help="本期修订指纹")
    update = command("set", "按主题和适用范围更新长期偏好")
    group = update.add_mutually_exclusive_group(required=True)
    group.add_argument("--rule", help="偏好 JSON")
    group.add_argument("--candidate", help="待确认候选指纹")
    candidate = command("candidate", "仅保存一条待验证建议，不改变生效偏好")
    candidate.add_argument("--rule", required=True)
    withdraw = command("withdraw", "撤回一条现行偏好，保留其他偏好")
    withdraw.add_argument("--ref", required=True)
    command("rollback", "将上一笔修改前的生效偏好作为新修订")
    export = command("export", "导出通用偏好，或只导出逐条选定的现行修订")
    export.add_argument("--ref", action="append", default=[], help="现行偏好引用，可重复")
    restore = command("import", "核对迁移文件后合入当前档案")
    for sub in (export, restore):
        sub.add_argument("--pack", required=True, help="档案/迁移/ 下的 JSON 文件名")
    for sub in (update, restore):
        sub.add_argument("--resolve", choices=("local", "incoming"), help="交叠处保留本地或采用新值")
    return parser


def main(argv=None):
    parser = configure(argparse.ArgumentParser(description="个人 DNA · 先预览，核对后再写入"))
    args = parser.parse_args(argv)
    try:
        result = {"ok": True, **dispatch(args)}
    except (ValueError, OSError, TypeError, KeyError, RuntimeError) as exc:
        result = {"ok": False, "status": "failed", "error": str(exc) if isinstance(exc, ValueError)
                  else "无法验证指定档案或文件，请检查格式和位置"}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
