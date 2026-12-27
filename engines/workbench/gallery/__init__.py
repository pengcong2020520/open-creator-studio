"""Generate personal offline views of the workbench indexes, without scanning folders."""
from __future__ import annotations

import argparse
import subprocess
import tempfile
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

from engines.profile_coach.src.transactions import directory_lock

from .. import storage
from . import media, presentation, sources, view
from .sources import KINDS
from .store import FAVORITES, HOME, PAGES, SHORTLIST, Store, selection, validate_items


def project_card(store, project, item, kind, generate, verify):
    item = sources.technique(item)
    card = sources.summary(item, kind)
    if "snapshot" in card:
        return card
    if item.get("status", "online") != "online":
        return sources.restrict(card, "已离线")
    if not item.get("preview") and kind in ("history", "technique"):
        status = "样片不可用" if item.get("preview_status") == "unavailable" else "暂无样片"
        return {**card, "state": status, "selectable": True}
    if not generate and not verify and kind != "reference":
        # Reading a summary or requesting a single new clip must not open its neighbours.
        desc = item.get("preview") or {}
        if desc.get("allowed", "asset" in desc) is not True:
            return sources.restrict(card, "未获预览许可")
        return {**card, "state": "待生成预览", "selectable": True}
    for slot in ("preview", "original") if kind == "technique" else ("preview",):
        if slot == "original" and not item.get(slot):
            continue
        try:
            clip = media.resolve(store.root, project, item, slot, store.watch)
            card[slot] = store.preview(clip, kind, card["ref"], slot, generate)
        except media.Unavailable as exc:
            if slot == "preview":
                return sources.restrict(card, str(exc))
            card["originalState"] = str(exc)
        except (FileNotFoundError, subprocess.SubprocessError, PermissionError):
            if slot == "preview":
                return sources.restrict(card, "预览不可用")
            card["originalState"] = "原画不可用"
    if kind == "technique":
        sources.describe_exercise(card, item)
    ready = "thumb" in card["preview"] or "audio" in card["preview"]
    return {**card, "state": "可预览" if ready else "待生成预览", "selectable": True}


def merge_selection(store, kind, cards, selected):
    saved = validate_items(store.saved["items"].get(kind, []))
    incoming = set()
    if selected:
        current = {c["ref"]: {"id": c["id"], "revision": c["revision"]} for c in cards if c.get("selectable")}
        incoming = {k for k, v in selected.items() if current.get(k) == v}
        additions = incoming - saved.keys()
        if additions:
            saved.update({k: selected[k] for k in sorted(additions)})
            store.saved["items"][kind] = list(saved.values())
            if FAVORITES not in store.changes:
                store.saved["revision"] += 1
            store.changes[FAVORITES] = storage.encode(store.saved)
    for card in cards:
        card["saved"] = bool(card.get("selectable") and card["ref"] in saved)
    if selected:
        return {"added": len(additions), "duplicates": len(incoming) - len(additions),
                "rejected": sorted(selected.keys() - incoming)}
    return {}


def build(root, project_id=None, kinds=None, previews=False, reader=None, *, refs=(), import_file=None):
    """reader(root, kind) is a trusted in-process adapter, returning cards or None.

    The adapter is called only for the requested kind, before taking gallery locks.
    Returning None delegates to the current project's ordinary asset register.
    """
    root = storage.root_for(Path(root))
    selected, repeated, tickets = {}, 0, []
    if import_file is not None:
        if reader is None and not project_id:
            raise ValueError("导入前请指定来源分区或项目")
        selected, repeated, tickets = selection(import_file)
        kinds = list(selected)
    kinds = list(dict.fromkeys(kinds or KINDS))
    if set(kinds) - KINDS.keys() or (refs and not previews):
        raise ValueError("指定有效分区，按编号生成时需启用预览")
    # Providers such as the observation register acquire their own root lock.
    provided = {}
    if reader is not None:
        for kind in kinds:
            rows = reader(root, kind)
            if rows is not None:
                provided[kind] = list(rows)
    with ExitStack() as stack:
        stack.enter_context(directory_lock(root))
        project = None
        needs_project = any(k not in provided and k not in ("technique", "reference") for k in kinds)
        needs_project |= any("asset" in (row.get(role) or {}) for rows in provided.values()
                             for row in rows if row["kind"] != "work" and row.get("scope") != "summary_only"
                             for role in ("preview", "original"))
        if project_id and needs_project:
            stack.enter_context(directory_lock(storage.locate(root, project_id)))
            project = storage.Project(root, project_id)
        stage = stack.enter_context(tempfile.TemporaryDirectory(dir=root, prefix=".gallery-"))
        store = Store(root, Path(stage))
        if any(store.token(row) != row["token"] for row in tickets):
            raise ValueError("请使用本工作台导出的原始清单")
        projects = reader.bind(store) if hasattr(reader, "bind") else {}
        if project and project.data.get("arrangement"):
            store.watch(project.folder / storage.SCRIPT)
        sections = {}
        refreshed = set()
        missing = set(refs)
        previous_previews = set()
        result = {"navigation": HOME, "pages": PAGES, "shortlist": SHORTLIST, "sections": sections}
        if selected:
            result.update(added=0, duplicates=repeated, rejected=[])
        for kind, page in PAGES.items():
            storage.local(root, page)
            if kind not in kinds and page in store.old:
                continue
            info = store.state["sections"].get(kind, {})
            verify = set(info.get("previews", [])) | set(selected.get(kind, {}))
            rows = []
            if kind in kinds:
                previous_previews.update(info.get("previews", []))
                rows = provided.get(kind)
                if rows is None:
                    if page in store.old and (not project or kind in ("technique", "reference")):
                        if selected:
                            raise ValueError("请指定该分区的来源")
                        continue
                    rows = sources.project_cards(project, kind)
                refreshed.add(kind)
            cards, seen = [], set()
            for item in rows:
                ref = sources.key(item)
                if ref in seen:
                    raise ValueError("分区中编号与版次重复，请核对索引")
                seen.add(ref)
                missing.discard(ref)
                owner = projects.get(item.get("project"), project)
                cards.append(project_card(store, owner, item, kind, previews and (not refs or ref in refs),
                                          ref in verify))
            changes = merge_selection(store, kind, cards, selected.get(kind))
            if changes:
                result["added"] += changes["added"]
                result["duplicates"] += changes["duplicates"]
                result["rejected"].extend(changes["rejected"])
            choices = presentation.present(cards, store.token)
            fingerprint = storage.digest(storage.encode(cards))
            if info.get("digest") != fingerprint:
                info = {"digest": fingerprint, "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                        "previews": [c["ref"] for c in cards if c["state"] == "可预览"]}
                store.state["sections"][kind] = info
            info.update(count=len(cards), choices=choices)
            store.put(page, view.page(kind, cards, info["updated"], store.workspace))
            if kind in kinds:
                sections[kind] = {"count": len(cards), "ready": sum(c["state"] == "可预览" for c in cards),
                                  "updated": info["updated"]}
        if missing - previous_previews:
            raise ValueError("指定版本不在本次分区，请核对编号")
        if missing:
            # A formerly visible selection must not keep its old proxies alive after withdrawal.
            result.update(ok=False, error="所选预览已失效，已刷新对应分区", missing=sorted(missing))
        # Refresh the two common entry points without opening other registers or parsing HTML.
        index = store.state["sections"]
        store.put(HOME, view.home(index))
        store.put(SHORTLIST, view.shortlist(index, store.workspace))
        store.expire(refreshed)
        if project:
            project.unchanged()
        store.publish()
        return {**result, "generated": store.generated, "reused": store.reused, "preserved": store.preserved,
                "changed": len(store.changes)}


def configure(subparser: argparse.ArgumentParser, *, indexed=False):
    commands = subparser.add_subparsers(dest="gallery_action", required=True)
    for action, title in (("build", "从分区登记刷新画廊"), ("import", "复核并合并离线选择")):
        p = commands.add_parser(action, help=title)
        p.add_argument("--root", type=Path, required=True, help="仓库外的工作台目录")
        p.add_argument("--id", help="读取指定项目的素材登记")
        if indexed:
            p.add_argument("--snapshot", help="只选择一条已登记的复盘快照")
            p.add_argument("--permit", help="所选快照当前的许可编号")
        if action == "build":
            p.add_argument("--kind", choices=KINDS, action="append", help="仅刷新这个分区，可重复")
            p.add_argument("--previews", action="store_true", help="生成获准的本地预览")
            p.add_argument("--ref", action="append", default=[], help="仅为指定的编号@版次生成预览，可重复")
        else:
            p.add_argument("--file", type=Path, required=True, help="浏览器导出的选择 JSON")


def dispatch(args, reader=None):
    try:
        if args.gallery_action == "import":
            result = build(args.root, args.id, reader=reader, import_file=args.file)
            return {"ok": not result["rejected"], **result}
        return build(args.root, args.id, args.kind, args.previews, reader, refs=args.ref)
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError,
            OverflowError, RuntimeError, subprocess.SubprocessError) as exc:
        # Keep paths, private fields and subprocess diagnostics out of shared CLI output.
        raise ValueError("画廊更新未完成，请检查工作台、登记版次、文件冲突与预览范围。可继续使用文字索引。") from exc
