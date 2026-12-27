"""Independent topic and retrospective commands for the local workbench."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from engines.profile_coach.src.transactions import directory_lock
from engines.profile_coach.src.workbench_dna import decode
from . import insight_store as store
from . import observations as obs
from .storage import digest, encode, root_for


def topic(raw):
    """Creative decisions belong to the local author or Agent. No profile or metrics required."""
    obs.require(len(raw) <= obs.LIMIT, "选题文字过长")
    data = decode(raw)
    obs.fields(data, ("question",), ("audience", "experience", "evidence", "proposal"))
    for key in ("question", "audience", "experience"):
        if key in data:
            obs.text(data[key], 600)
    evidence = data.get("evidence", [])
    obs.require(isinstance(evidence, list), "请逐条列出能展示的证据及来源")
    for item in evidence:
        obs.fields(item, ("source", "detail"))
        obs.code(item["source"])
        obs.text(item["detail"], 600)
    gaps = [label for k, label in (("audience", "目标观众"), ("experience", "作者亲历"),
                                    ("evidence", "可展示的证据")) if not data.get(k)]
    result = {"brief": {k: v for k, v in data.items() if k != "proposal"}, "gaps": gaps,
              "writes": [], "stop": "author_decision"}
    if "proposal" not in data:
        return {**result, "status": "needs_agent",
                "next": "本地作者或 Agent 围绕观众的疑问写一个可反驳的观点，比较另一种解释。"
                        "用手头材料设计最便宜的验证，缺少的证据留空。标题、开场均为试想。"}
    proposal = data["proposal"]
    obs.fields(proposal, ("angle", "claim", "alternative", "title", "opening", "test", "refute"))
    for value in proposal.values():
        obs.text(value, 600)
    obs.require(proposal["alternative"] not in (proposal["claim"], proposal["angle"])
                and proposal["test"] != proposal["refute"], "请给出不同角度和能推翻观点的结果")
    return {**result, "status": "proposal", "proposal": proposal,
            "basis": "evidence_to_check" if evidence else "untested"}


def references(row, key):
    """A logical reference only. Never hand a consumer an input path, title, score or permit."""
    if obs.limits(row):
        return {"cards": [], "candidate_ref": None}
    work = row["work"]
    # A copy may call itself P... without authorization to join a local project.
    # Only an explicitly checked delivery can retain that relationship.
    local = row.get("delivery") and re.fullmatch(r"P[0-9a-f]{12}", work)
    release = obs.binding(row)[1]
    ref = f"insights/{key}"
    card = {"id": "I" + key[:20], "revision": 1, "kind": "work",
            "name": obs.KINDS[row["metric"]["kind"]] + " · 发布观察",
            "summary": "仅供本地核对所选样本，不能推断因果。",
            "source": "insights", "scope": "summary_only", "preview": None, "ref": ref,
            "work": work if local else digest(encode(work)),
            "release": release}
    return {"cards": [card], "candidate_ref": {"ref": ref, "release": release, "scope": "hypothesis_only"}}


def registered(root: Path, snapshot: str, permit: str):
    """A single read under the caller's lock or as part of a read-only validity check."""
    store.snapshot(snapshot)
    registry, _ = store.index(root)
    row, _, key, _ = store.selected(root, registry, snapshot, permit)
    return references(row, key)


def cards(root: Path, snapshot: str, permit: str):
    """Opt-in read of exactly one registered snapshot, independent of the gallery."""
    root = root_for(root)
    store.snapshot(snapshot)
    with directory_lock(root):
        return {"status": "completed", "writes": [], **registered(root, snapshot, permit)}


def dispatch(args):
    op = args.operation
    if op == "topic":
        obs.require(not sys.stdin.isatty(), "通过标准输入提供观众问题或本地提案 JSON")
        return topic(sys.stdin.buffer.read(obs.LIMIT + 1))
    if op == "cards":
        return cards(args.root, args.snapshot, args.permit)
    if op == "retro" and not args.input:
        obs.require(not (args.against or args.against_permit or args.project), "请指定第一份获准副本")
        return obs.review([])
    obs.require(args.root and args.permit, "请指定工作台和本次获准的许可编号")
    root = root_for(args.root)
    with directory_lock(root):
        registry, previous = store.index(root)
        if op == "import":
            return store.archive(root, registry, previous, args.input, args.permit, args.sha256, args.project)
        if op == "revoke":
            return store.revoke(root, registry, args.snapshot, args.permit)
        if op == "recover":
            return store.recover(root, registry, args.snapshot, args.permit, args.copy)
        obs.require(not args.against_permit or args.against, "请指定第二份副本")
        row, _, first, _ = store.selected(root, registry, args.input, args.permit)
        rows, keys = [row], [first]
        if args.against:
            other, _, key, _ = store.selected(root, registry, args.against, args.against_permit or args.permit)
            obs.require(row["capture"] != other["capture"] or first == key, "两份副本使用相同采集编号却内容不同")
            left, right = obs.binding(row), obs.binding(other)
            obs.require(not left or not right or left[0] != right[0] or left == right, "两份副本对同一发布版的记录冲突")
            rows.append(other)
            keys.append(key)
        result = obs.review(rows)
        result["inputs"] = [{"capture": item["capture"], "sha256": key} for key, item in zip(keys, rows)]
        if args.project:
            result["project_record"] = store.project_context(root, row, args.project)
        return result


def configure(parser):
    actions = parser.add_subparsers(dest="operation", required=True)

    def command(name, description):
        sub = actions.add_parser(name, help=description, description=description, allow_abbrev=False)
        if name != "topic":
            sub.add_argument("--root", type=Path, required=name != "retro", help="已初始化的工作台")
            sub.add_argument("--permit", required=name != "retro", help="本次获准使用的本地许可编号")
        if name in ("cards", "recover", "revoke"):
            sub.add_argument("--snapshot", required=True, help="已登记的完整快照指纹")
        return sub

    command("topic", "从标准输入读取观众问题和可选的本地提案 JSON，仅供作者取舍")
    retro = command("retro", "只读复盘。未提供副本时保留未知")
    retro.add_argument("--input", help="待核目录中的 JSON 文件名或已登记的快照指纹")
    retro.add_argument("--against", help="同样指定第二份副本，只比较这两条")
    retro.add_argument("--against-permit", help="第二份副本另有许可时指定")
    retro.add_argument("--project", help="额外获准核对第一条的工作台项目编号及其交付记录")
    archive = command("import", "留存已核对副本的原始字节和发布映射")
    archive.add_argument("--input", required=True, help="待核目录中的 JSON 文件名")
    archive.add_argument("--sha256", required=True, help="retro 返回的这份副本的完整指纹")
    archive.add_argument("--project", help="副本关联本地交付时，指定获准核对的工作台项目编号")
    command("cards", "按需取得脱敏的历史作品卡与待验证引用")
    command("revoke", "撤回一份快照及其下游的读取许可，保留历史")
    command("recover", "从快照恢复到待核目录的新文件").add_argument("--copy", required=True, help="新的 JSON 文件名")
    return parser


def main(argv=None):
    parser = configure(argparse.ArgumentParser(description="选题与复盘 · 只处理本次选定的材料"))
    args = parser.parse_args(argv)
    try:
        result = {"ok": True, **dispatch(args)}
    except (ValueError, OSError, TypeError, KeyError, RuntimeError, OverflowError) as exc:
        result = {"ok": False, "status": "failed", "error": str(exc) if type(exc) is ValueError
                  else "无法核对指定副本或修订，请保留原件并检查格式和位置"}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
