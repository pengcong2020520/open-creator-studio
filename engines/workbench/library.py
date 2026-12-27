"""Seven projections over local source records. Links never transfer rights or copy media."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from engines.profile_coach.src.transactions import directory_lock
from . import assets, storage
from .storage import digest, encode, local, name, save


KINDS = {
    "video": "视频", "image": "图片", "music": "配乐", "sfx": "音效",
    "work": "历史作品", "reference": "审美参考", "technique": "技法",
}
CATEGORIES = {"video": "video", "image": "image", "music": "audio", "sfx": "audio", "work": "video"}


def require(valid, message):
    if not valid:
        raise ValueError(message)


def _detail(kind, cards, *, legacy=False):
    intro = ("仅供定位。使用时按编号核对当前版本、时段和用途。" if legacy else
             "选好条目后，告诉助手名称和所需时段。使用前还要核对来源与许可。")
    lines = ["# " + KINDS[kind], "", intro, ""]
    for card in cards:
        if card["active"]:
            # Plain text only. Neither the title nor the summary is a browser link.
            title, note = (html.escape(card[k]).replace("[", "［").replace("`", "′") for k in ("name", "summary"))
            segment = card["source_ms"]
            when = f" · {segment[0]}–{segment[1]} 毫秒" if segment else ""
            label = f"{card['ref']} · " if legacy else ""
            lines.append(f"- {label}{title}{when} · {note}")
    if len(lines) == 4:
        lines.append("尚无引用。")
    return ("\n".join(lines) + "\n").encode()


def pages(root):
    intro = ("# 总索引\n\n[开始创作](导航.md) · [本期与系列](项目/) · [个人偏好](档案/个人偏好.md)\n\n"
             "第一次准备素材，请先读[怎样放好副本](项目/素材说明.md)。"
             "从[共享分库](素材库/目录.md)找已有的材料，原件和许可留在所属项目。\n\n"
             "想试一种讲法，可以先看[实验说明](实验/说明.md)。"
             "旧项目可请助手另存本期概览，保留原来的记录。\n")
    menu = ["# 素材与参考", "", "选择要找的类别。这里只记出处，不复制原件。", ""]
    entries = {"总索引.md": intro.encode(),
               "实验/说明.md": ("# 先试一小段\n\n历史作品、公开参考和试剪分别授权，默认关闭。"
                              "想先讨论，可以说：“只聊两种讲法会有什么不同，先别打开材料。”\n\n"
                              "要试剪时，请先核对可用片段、时限和空闲条件。"
                              "试过也可以保留原版。只有另行确认，才会作为个人参考。\n").encode()}
    for kind, label in KINDS.items():
        menu.append(f"- [{label}]({label}/目录.md)")
        page = f"素材库/{label}/目录.md"
        if not local(root, page).exists():
            entries[page] = _detail(kind, records(root, kind)[2])
        elif not local(root, page).is_file():
            raise ValueError("分区目录冲突")
    menu.extend(["", "想看效果，可以请助手演示一种剪辑技法。想做复盘，请先选定一份获准的发布记录。"])
    entries["素材库/目录.md"] = ("\n".join(menu) + "\n").encode()
    return entries


def register_path(root, kind):
    return local(root, f"素材库/{KINDS[kind]}/引用.json")


def records(root, kind):
    path = register_path(root, kind)
    raw = path.read_bytes() if path.exists() else None
    data = json.loads(raw) if raw else {"format": 1, "kind": kind, "items": []}
    require(data["format"] == 1 and data["kind"] == kind and isinstance(data["items"], list),
            "引用目录不匹配")
    return path, raw, data["items"]


def cards(root, kind):
    """Read one partition. No scan, source access or media path in the discovery view."""
    _, raw, items = records(root, kind)
    return {"kind": kind, "catalog": digest(raw or b""),
            "items": [c for c in items if c["active"]], "verified": False}


def lookup(root, kind, ref):
    found = [c for c in cards(root, kind)["items"] if c["ref"] == ref]
    require(len(found) == 1 and found[0]["kind"] == kind, "引用已撤下、分区不符或版本已变化")
    return found[0]


def source(root, card, *, media=False, project=None):
    """Validate the live project grant first, including identity exclusions. Return a path only on demand."""
    binding = card["source"]
    if "url" in binding:
        require(card["kind"] == "reference" and not media, "外部出处仅供分析")
        public_url(binding["url"])
        return None, None
    project = project or storage.Project(root, binding["project"])
    require(project.root == root and project.data["id"] == binding["project"], "项目与分区来源不符")
    check = assets.resolve if media else assets.cleared
    path, row, *_ = check(project, binding["asset"], binding["category"], grant_sha256=binding["grant_sha256"])
    require(row["sha256"] == binding["sha256"], "素材版本已变化")
    if binding["category"] != "image":
        assets.intervals([card["source_ms"]], row["probe"]["duration_ms"])
    return path, row


def public_url(url):
    parsed = urlsplit(url)
    require(parsed.scheme == "https" and parsed.hostname and "." in parsed.hostname
            and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
            and not re.search(r"[\s\\\x00-\x1f]", url), "仅接受不含凭据、查询串和片段的公开 HTTPS 出处")
    return url


def _link(root, args):
    kind, window = args.kind, args.source_ms
    if args.url:
        require(kind == "reference" and not any([args.id, args.asset, args.base, args.category]),
                "外部参考只留出处与时间，不可附带项目文件")
        assets.intervals([window], window[1])
        source_ref = {"url": public_url(args.url)}
        key = [kind, source_ref, window]
    else:
        category = args.category or CATEGORIES.get(kind)
        require(args.id and args.base and args.asset and category == CATEGORIES.get(kind, category)
                and category in storage.MEDIA, "需要匹配的项目、分区、修订及素材引用")
        project = storage.Project(root, args.id, args.base)
        _, row, *_ = assets.resolve(project, args.asset, category)
        if category == "image":
            require(window is None, "图片不设时段")
        else:
            assets.intervals([window], row["probe"]["duration_ms"])
        source_ref = {"project": args.id, "asset": args.asset, "category": category,
                      "sha256": row["sha256"], "grant_sha256": digest(encode(row["grant"]))}
        key = [kind, args.id, category, args.asset.split("@")[0]]
        project.unchanged()
    return {"id": "L" + digest(encode(key))[:16], "kind": kind, "name": name(args.name),
            "summary": name(args.summary), "source": source_ref, "source_ms": window, "active": True}


def update(root, args):
    path, raw, items = records(root, args.kind)
    require(args.catalog == digest(raw or b""), "分区已改变，请重新查看")
    index = local(root, f"素材库/{KINDS[args.kind]}/目录.md")
    previous = index.read_bytes() if index.exists() else None
    require(previous in (None, _detail(args.kind, items), _detail(args.kind, items, legacy=True)),
            "目录存在手改或生成中断，请另存后重建")
    if args.operation == "drop":
        entry = lookup(root, args.kind, args.ref)
        entry["active"] = False
    else:
        entry = _link(root, args)
    old = next((row for row in items if row["id"] == entry["id"]), None)
    if old and all(old[k] == value for k, value in entry.items()):
        return {"status": "reused", "card": old, "catalog": args.catalog, "writes": []}
    revision = old["revision"] + 1 if old else 1
    entry.update(revision=revision, ref=f"{entry['id']}@{revision}")
    if old:
        items.remove(old)
    items.append(entry)
    changed = encode({"format": 1, "kind": args.kind, "items": items})
    save(path, changed, previous=raw)
    try:
        save(index, _detail(args.kind, items), previous=previous)
    except BaseException:
        if raw is None and path.read_bytes() == changed:
            path.unlink()
        elif raw is not None:
            save(path, raw, previous=changed)
        raise
    return {"status": "updated", "card": entry, "catalog": digest(changed),
            "writes": [str(p.relative_to(root)) for p in (path, index)]}


def configure(parser):
    actions = parser.add_subparsers(dest="operation", required=True)
    for action in ("list", "show", "link", "drop"):
        p = actions.add_parser(action, allow_abbrev=False)
        p.add_argument("--root", type=Path, required=True)
        p.add_argument("--kind", choices=KINDS, required=True)
        if action in ("show", "drop"):
            p.add_argument("--ref", required=True)
        if action in ("link", "drop"):
            p.add_argument("--catalog", required=True, help="当前分区 list 返回的 catalog")
        if action == "link":
            for field in ("id", "base", "asset", "url"):
                p.add_argument("--" + field)
            p.add_argument("--category", choices=storage.MEDIA)
            p.add_argument("--name", required=True)
            p.add_argument("--summary", required=True)
            p.add_argument("--source-ms", type=json.loads, help="可参考的源时间段，左闭右开")


def dispatch(args):
    root = storage.root_for(args.root)
    if args.operation == "list":
        return {**cards(root, args.kind), "writes": []}
    if args.operation == "show":
        card = lookup(root, args.kind, args.ref)
        external = "url" in card["source"]
        _, row = source(root, card, media=not external)
        return {"card": card, "status": "citation_only" if external else "verified",
                "project_use": row["grant"]["use"] if row else None, "writes": []}
    with directory_lock(root):
        if args.operation == "link" and args.id:
            with directory_lock(storage.locate(root, args.id)):
                return update(root, args)
        return update(root, args)
