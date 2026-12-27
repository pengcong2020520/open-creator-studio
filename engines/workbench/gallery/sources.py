"""Read one register at a time. Only this projection crosses into the browser."""
from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

from .. import assets, storage, story

KINDS = {
    "technique": ("剪辑技法", "从一个剪辑问题出发，比较原画与效果"),
    "reference": ("审美参考", "记住一处值得借鉴的细节"),
    "video": ("视频素材", "按画幅与时段查找镜头"),
    "image": ("图片素材", "放大看构图，核对图片来源"),
    "music": ("配乐", "按情绪与节奏试听"),
    "sfx": ("音效", "寻找动作和环境里的声音"),
    "history": ("历史作品", "回看交付版本与当时的观察"),
}
ORIGINS = {"capture": "本期实录", "diagram": "图解", "edited": "剪辑片段",
           "generated": "自制生成", "replay": "回放"}
AUDIO = ("music", "sfx")
PUBLIC_FIELDS = ("name", "summary", "source", "category", "scope", "focus", "intent",
                 "counterexample", "mood", "tempo", "project", "version", "observation",
                 "when", "timing", "cost", "keep", "variation")
TOKEN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}")
# Never put a filesystem location, URL, control character or bidi override into copy text.
LOCATION = re.compile(r"\\|(?<!<)/|[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]|(?:file|data|mailto):", re.I)


def label(value, fallback=""):
    if (not isinstance(value, str) or not value.strip() or len(value) > 300
            or LOCATION.search(value)):
        return fallback
    return value.strip()


def key(item) -> str:
    identity, revision = item["id"], item["revision"]
    if (not isinstance(identity, str) or not TOKEN.fullmatch(identity)
            or not ((type(revision) is int and 0 < revision < 10**15)
                    or (isinstance(revision, str) and TOKEN.fullmatch(revision) and revision != "0"))):
        raise ValueError("需提供稳定编号与有效版次")
    return f"{identity}@{revision}"


def technique(item):
    """Normalize a trusted techniques.list_cards row without opening the exercises."""
    if item["kind"] != "technique" or "preview_status" not in item:
        return item
    ref = key(item)
    intents = [label(word) for word in item.get("intents", []) if label(word)]
    row = {**item, "intent": item.get("intent") or "、".join(intents), "counterexample": item.get("avoid"),
           "when": item.get("when") or item.get("intent"),
           "scope": "仅限练习预览，不能作为实操证据", "preview": None, "original": None}
    if (item.get("ref") != ref or item.get("use") != "preview" or item.get("evidence") is not False
            or item.get("allowed", True) is not True):
        return {**row, "preview": {"allowed": False}}
    if item["preview_status"] != "verified" or item.get("component_status") == "not_run":
        return row
    material, variant = item.get("material"), item.get("variant")
    if not all(isinstance(s, str) and re.fullmatch("[a-z]+", s) for s in (material, variant)):
        return {**row, "preview": {"allowed": False}}
    for name, slot in (("effect", "preview"), ("original", "original")):
        desc = item.get(name) or {}
        expected = f"技法/示例/{ref}/{material}-{variant}/{name}.mp4"
        if (desc.get("file") != expected or desc.get("allowed", True) is not True
                or "asset" in desc or type(desc.get("duration_ms")) is not int
                or desc.get("preview_ms") != [0, desc["duration_ms"]]):
            return {**row, "preview": {"allowed": False}}
        row[slot] = {**desc, "range_ms": desc["preview_ms"], "allowed": True}
    return row


def describe_exercise(card, item):
    """Describe only a verified pair. Never forward the plan or its free-text reasons."""
    if (item.get("preview_status") != "verified" or not card.get("preview", {}).get("video")
            or not card.get("original", {}).get("video")):
        return
    plan = item.get("plan") if isinstance(item.get("plan"), dict) else {}
    status, decision = item.get("component_status"), plan.get("decision")
    method = item.get("method") or plan.get("method")
    if status == "retained" or (status is None and decision == "keep_original"):
        if decision not in (None, "keep_original") or item["preview"]["sha256"] != item["original"]["sha256"]:
            return
        framing = plan.get("framing")
        if isinstance(framing, dict) and framing.get("status") == "cropped":
            card["retainedReason"] = "放大会裁掉另一路，无法同时对照。"
        elif method == "reveal":
            card["retainedReason"] = "对照条件尚未核实，先不揭晓结果。"
        else:
            card["retainedReason"] = "当前素材不适合应用这项处理。"
    elif (method == "duck" and status in (None, "tested_example") and decision in (None, "apply")
          and card["preview"].get("sound") and card["original"].get("sound")):
        card["listenHint"] = "点按试听，比较背景声。前景声和背景声需分轨。"


def summary(item, kind):
    if item["kind"] == "work" or item.get("source") == "insights" or item.get("scope") == "summary_only":
        return observation(item, kind)
    if item["kind"] != kind:
        raise ValueError("卡片不属于指定分区")
    ref = key(item)
    card = {k: label(item.get(k)) for k in PUBLIC_FIELDS if label(item.get(k))}
    source = item.get("source")
    if isinstance(source, str) and source.startswith("https://"):
        try:
            host = urlsplit(source).hostname
        except ValueError:
            host = None
        if host and re.fullmatch(r"[A-Za-z0-9.-]{1,180}", host):
            card["source"] = host
    card.update(id=item["id"], revision=item["revision"], ref=ref, kind=kind)
    card.setdefault("name", "未命名条目")
    card.setdefault("source", "出处待核对")
    if isinstance(item.get("tags"), list):
        card["tags"] = [label(s) for s in item["tags"][:12] if label(s)]
    words = []
    for attr in ("intent", "intents", "alias", "aliases", "synonyms", "keywords", "search_terms"):
        values = item.get(attr)
        for word in values if isinstance(values, list) else [values]:
            if label(word):
                words.append(label(word))
    if words:
        card["search"] = list(dict.fromkeys(words))
    if kind == "technique" and "preview_status" in item:
        card["mapped"] = item.get("sync") == "mapped"
    elif kind == "technique" and "intent" in card:
        card.setdefault("when", card["intent"])
    return card


def observation(item, kind):
    """A published observation is a citation, never a pointer into a project or filesystem."""
    snapshot = item.get("ref", "")
    work, release = item.get("work", ""), item.get("release", "")
    if (kind != "history" or item["kind"] != "work" or item.get("source") != "insights"
            or item.get("scope") != "summary_only" or item.get("preview") is not None
            or item.get("original") is not None or not re.fullmatch(r"insights/[0-9a-f]{64}", snapshot)
            or item["id"] != "I" + snapshot.split("/")[1][:20]
            or not re.fullmatch(r"P[0-9a-f]{12}|[0-9a-f]{64}", work)
            or not re.fullmatch(r"[0-9a-f]{64}", release)):
        raise ValueError("只读观察的来源或版次不符")
    return dict(id=item["id"], revision=item["revision"], ref=key(item), kind=kind,
                name=label(item.get("name"), "发布观察"), summary=label(item.get("summary")),
                category="只读观察", source="复盘快照", scope="仅核对本次观察",
                work=work, release=release, snapshot=snapshot, state="只读摘要 · 无预览", selectable=True)


def restrict(card, state):
    if card["kind"] == "reference":
        # Even a previous approved title or analysis must disappear on withdrawal.
        card = {k: card[k] for k in ("kind", "id", "revision", "ref", "source")}
        card.update(name="仅保留出处", category="出处")
    elif card.get("project"):
        card = {k: card[k] for k in ("kind", "id", "revision", "ref")}
        card.update(name="暂不可用", source="请核对当前登记")
    return {**card, "state": state}


def private_refs(project):
    if not project.data.get("arrangement"):
        return set()
    draft = story.parse(project.script_bytes(), document=True)
    return {line[k]["asset"] for line in draft["lines"] for k in ("voice", "portrait")
            if "asset" in line.get(k, {})}


def project_cards(project, kind):
    """No scan, approval, inferred identity consent or reading neighbouring projects."""
    if project is None or kind in ("technique", "reference"):
        return
    pid = project.data["id"]
    if kind == "history":
        final = project.data.get("delivery")
        if final and re.fullmatch("[0-9a-f]{64}", final["sha256"]):
            yield dict(id=pid, revision=final["sha256"], kind=kind, project=pid,
                       version=final["sha256"], name=project.data["title"],
                       source="本期交付记录", category="交付", summary="回看这次交付时的取舍。")
        return
    category = "audio" if kind in AUDIO else kind
    private = private_refs(project)
    for row in assets.records(project, category)[2]:
        ref = row["ref"]
        if ref in private:
            continue
        grant = row.get("grant") or {}
        if category == "audio" and (kind == "music") != (row.get("kind") == "music"):
            continue
        identity, revision = ref.split("@")
        origin = ORIGINS.get(grant.get("kind"), "来源待核对")
        probe = row.get("probe") or {}
        filename = label(row.get("file"))
        preview = {"asset": ref, "project": pid, "allowed": grant.get("use") in ("preview", "final")}
        if category != "image":
            preview["range_ms"] = grant.get("preview_range_ms", [0, probe.get("duration_ms")])
        yield dict(id=identity, revision=int(revision), kind=kind, project=pid,
                   name=label(row.get("name"), Path(filename).stem), summary=row.get("summary"),
                   source=origin, category=row.get("category_label") or origin,
                   tags=row.get("tags"), mood=row.get("mood"), tempo=row.get("tempo"),
                   scope="仅本期 · 使用前复核许可", status=row["status"], preview=preview)
