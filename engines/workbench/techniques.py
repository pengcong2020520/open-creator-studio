"""Look up one editing technique, or build a local teaching pair on demand."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from engines.profile_coach.src.transactions import directory_lock
from . import storage


CATALOG = storage.REPO / "engines/video_editing/recipes/techniques.json"
MATERIALS = ("race", "meter")
ORIGIN = "工作台自制图形与工程信号"
RECORD_FIELDS = {"original", "effect", "mapping", "removed", "sync", "events", "plan", "tools",
                 "independent_review", "material", "variant", "ref", "card_sha256"}


def _catalog(requested=None):
    cards = json.loads(CATALOG.read_bytes())
    # Historical cards also pin the exact text used to approve a learning experiment.
    if requested and re.fullmatch(r"T[0-9]+@[0-9]+", requested):
        key, revision = requested.split("@")
        if not any(r["id"] == key and str(r["revision"]) == revision for r in cards):
            cards = json.loads(CATALOG.with_name("techniques_previous.json").read_bytes())
            for row in cards:
                previous = row.pop("previous", None)
                if previous and requested == f'{row["id"]}@{previous["revision"]}':
                    row.update(previous)
    if (len({row["id"] for row in cards}) != len(cards)
            or not all(re.fullmatch("T[0-9]{2,}", row["id"]) and type(row["revision"]) is int
                       and row["revision"] >= 1 and row["variants"]
                       and all(re.fullmatch("[a-z]+", v) for v in row["variants"]) for row in cards)):
        raise ValueError("技法编号、修订或演示类型无效")
    return cards


def _text(row):
    ref = f'{row["id"]}@{row["revision"]}'
    return dict(row, ref=ref, kind="technique", source=row.get("source", ORIGIN), use="preview", evidence=False,
                copy=f'参考技法 {ref}「{row["name"]}」，仅借鉴方法，保留原画供比较。',
                preview_status="text_only", component_status="not_run", native="untested")


def _find(key):
    for row in _catalog(key):
        if key in (row["id"], _text(row)["ref"]):
            return row
    raise ValueError("没有该技法或引用的修订已变化")


def _match(query, words):
    """Prefer an exact intent, then the longest phrase in the question, then partial matches."""
    if not query:
        return (0, 0)

    def normalize(s):
        return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", s).casefold())

    needle = normalize(query)
    terms = [normalize(s) for s in words]
    if needle and needle in terms:
        return (3, 0)
    length = max((len(t) for t in terms if t in needle), default=0)
    if length:
        return (2, length)
    if needle and any(needle in t for t in terms):
        return (1, 0)
    return None


def _location(row, material, variant):
    variant = variant or row["variants"][0]
    if material not in MATERIALS or variant not in row["variants"]:
        raise ValueError("请使用本卡列出的演示类型和示例材料")
    return f'技法/示例/{_text(row)["ref"]}/{material}-{variant}', variant


def _read(root, row, material, variant):
    relative, variant = _location(row, material, variant)
    folder = storage.local(root, relative)
    card = _text(row)
    if not folder.exists():
        return card
    payload = json.loads(storage.local(folder, "check.json").read_bytes())
    if not isinstance(payload, dict) or set(payload) != RECORD_FIELDS | {"digest"}:
        raise ValueError("演示记录字段不符")
    checksum = payload.pop("digest")
    if (checksum != storage.digest(storage.encode(payload)) or payload["ref"] != card["ref"]
            or payload["card_sha256"] != storage.digest(storage.encode(row))
            or payload["independent_review"] != "pending" or payload["plan"]["method"] != row["method"]
            or (payload["material"], payload["variant"]) != (material, variant)):
        raise ValueError("演示记录与当前技法或示例材料不符")
    for role in ("original", "effect"):
        media = payload[role]
        file = f"{relative}/{role}.mp4"
        if (set(media) != {"file", "duration_ms", "preview_ms", "sha256"} or media["file"] != file
                or type(media["duration_ms"]) is not int or media["duration_ms"] <= 0
                or media["preview_ms"] != [0, media["duration_ms"]]
                or storage.fingerprint(storage.local(root, file)) != media["sha256"]):
            raise ValueError("示例文件已变化，保留现有目录")
    retained = payload["plan"]["decision"] == "keep_original"
    if retained != (payload["original"]["sha256"] == payload["effect"]["sha256"]):
        raise ValueError("演示文件与选择不符")
    return dict(card, **payload, preview_status="verified",
                component_status="retained" if retained else "tested_example")


def list_cards(root=None, *, category=None, query=None, intent=None):
    """Return gallery records without depending on a project, renderer or gallery."""
    root = storage.root_for(Path(root)) if root is not None else None
    matches = []
    for row in _catalog(query.upper() if query else None):
        if (query and ("@" in query or re.fullmatch(r"[Tt]\d+", query))
                and query.upper() not in (row["id"], _text(row)["ref"])):
            continue
        terms = row["intents"] + row.get("search_terms", [])
        rank = (_match(category, [row["category"]]), _match(intent, terms),
                _match(query, [row["id"], row["name"], row["category"], *terms]))
        if None not in rank:
            matches.append((rank, row))
    best = max((rank for rank, _ in matches), default=None)
    result = []
    for rank, row in matches:
        if rank != best:
            continue
        try:
            material = row.get("preferred_material", MATERIALS[0])
            card = _read(root, row, material, None) if root else _text(row)
            if root and card["preview_status"] == "text_only" and "preferred_material" in row:
                alternative = next(m for m in MATERIALS if m != material)
                card = _read(root, row, alternative, None)
        except (KeyError, TypeError, ValueError, OSError):
            card = dict(_text(row), preview_status="unavailable")
        result.append(card)
    return result


def demo(root, key, *, material="race", variant=None):
    """Never load a user recording to build a public example."""
    root = storage.root_for(Path(root))
    row = _find(key)
    relative, variant = _location(row, material, variant)
    if "@" in key and row["revision"] != _find(row["id"])["revision"]:
        cached = _read(root, row, material, variant)
        if cached["preview_status"] != "verified":
            raise ValueError("旧修订仅可读取已有练习，请用未带版本的编号生成当前示例")
        return dict(cached, reused=True)
    dest = storage.local(root, relative)
    with directory_lock(root):
        storage.local(root, relative).parent.mkdir(parents=True, exist_ok=True)
    with directory_lock(dest.parent):
        current = _read(root, row, material, variant)
        if current["preview_status"] == "verified":
            return dict(current, reused=True)
        if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
            return dict(current, preview_status="missing_tools")
        from engines.video_editing.src import technique_examples
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".demo-") as tmp:
            staging = Path(tmp) / "pair"
            staging.mkdir()
            record = technique_examples.build(staging, row["method"], variant, material, opening=row["opening"])
            for role in ("original", "effect"):
                record[role].update(file=f"{relative}/{role}.mp4",
                                    sha256=storage.fingerprint(staging / (role + ".mp4")))
            record.update(material=material, variant=variant, ref=current["ref"],
                          card_sha256=storage.digest(storage.encode(row)))
            record["digest"] = storage.digest(storage.encode(record))
            storage.save(staging / "check.json", storage.encode(record))
            if storage.local(root, relative).exists():
                raise ValueError("目标目录已变化，未覆盖")
            staging.rename(dest)
        return dict(_read(root, row, material, variant), reused=False)


def compare(project, refs, *, teaching=False):
    """Read only registered comparison metadata and the individually permitted sources."""
    from . import story
    report = story.brief(project, "video", refs, blind=not teaching)
    project.unchanged()
    challenge = report["challenge"] or ("本期样本不可用" if report["gaps"] or not report["items"] else None)
    decision = "keep_original" if challenge else "explain_first" if teaching else "delay_reveal"
    return dict(ref=_text(_find("T04"))["ref"], project=project.data["id"], base=project.base,
                decision=decision, challenge=challenge, writes=[], independent_review="pending",
                sources=[{k: item[k] for k in ("ref", "sha256", "grant_revision", "grant_sha256", "use")}
                         for item in report["items"]])


def configure(parser):
    commands = parser.add_subparsers(dest="operation", required=True)
    search = commands.add_parser("list", help="按名称、分类或意图查找")
    for name in ("query", "category", "intent"):
        search.add_argument("--" + name)
    show = commands.add_parser("show", help="按稳定编号或带版本的引用查看")
    show.add_argument("id")
    build = commands.add_parser("demo", help="只制作自制样例，保留原画和效果")
    which = build.add_mutually_exclusive_group(required=True)
    which.add_argument("--id")
    which.add_argument("--all", action="store_true")
    for sub in (show, build):
        sub.add_argument("--material", choices=MATERIALS, default=MATERIALS[0])
        sub.add_argument("--variant")
    check = commands.add_parser("compare", help="检查本期对照条件，只给出 T04 建议")
    for arg in ("project", "base"):
        check.add_argument("--" + arg, required=True)
    check.add_argument("--asset", action="append", required=True)
    check.add_argument("--teaching", action="store_true")
    for sub in (search, show, build, check):
        sub.add_argument("--root", type=Path, required=sub in (build, check))
    return parser


def dispatch(args):
    if args.operation == "list":
        items = list_cards(args.root, category=args.category, query=args.query, intent=args.intent)
        return dict(items=items, count=len(items), fallback="keep_original")
    if args.operation == "show":
        row = _find(args.id)
        _location(row, args.material, args.variant)
        return dict(card=_read(storage.root_for(args.root), row, args.material, args.variant)
                    if args.root else _text(row))
    if args.operation == "demo":
        if args.all and args.variant:
            raise ValueError("指定演示类型时请只选一张卡")
        ids = [row["id"] for row in _catalog()] if args.all else [args.id]
        items = [demo(args.root, key, material=args.material, variant=args.variant) for key in ids]
        if any(item["preview_status"] == "missing_tools" for item in items):
            return dict(ok=False, status="text_only", items=items, error="请核对 ffmpeg 与 ffprobe")
        return dict(items=items, status="verified")
    root = storage.root_for(args.root)
    with directory_lock(storage.locate(root, args.project)):
        return compare(storage.Project(root, args.project, args.base), args.asset, teaching=args.teaching)


def main(argv=None):
    args = configure(argparse.ArgumentParser(description=__doc__)).parse_args(argv)
    try:
        result = {"ok": True, **dispatch(args)}
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        result = {"ok": False, "error": str(exc) if isinstance(exc, ValueError) else "无法核对演示或工作台"}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
