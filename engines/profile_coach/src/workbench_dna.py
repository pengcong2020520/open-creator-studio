"""Scoped workbench preferences. No project, media, host or corpus access."""
from __future__ import annotations

import json
import re
import unicodedata
from functools import cache

from engines.workbench.storage import digest, encode
from .pack_io import _load_gate_module

_privacy = cache(_load_gate_module)

# Portable entries are closed records of short, plain strings. No arbitrary
# metadata, execution instructions, embedded documents or paths in prose.
FIELDS = {"kind", "topic", "scope", "value", "exceptions", "refs", "platform"}
KINDS = ("preference", "pronunciation", "platform")
SENSITIVE = re.compile(
    r'[/\\@{}[\]<>=$%]|\.{2}|(?:api[ _-]?key|token|secret|password|cookie|authorization|'
    r'private[ _-]?key|bearer|原对话|原始对话|聊天记录|密钥|口令|密码|声纹|人脸模型|'
    r'声音模型|授权记录)|(?:user|assistant|system|用户|助手|系统)\s*:|[a-zA-Z0-9_-]{32,}', re.I
)
DEPENDENCY = re.compile(r"参考/[\w-]{1,48}@[1-9][0-9]{0,8}\.json")
HASH = re.compile(r"[a-f0-9]{64}")


def decode(raw: bytes | str):
    def unique(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("重复字段")
        return result

    try:
        return json.loads(raw, object_pairs_hook=unique)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError("需要无重复字段的有效 JSON") from None


def require(condition, reason="档案字段或格式不支持"):
    if not condition:
        raise ValueError(reason)


def record(obj, fields):
    require(isinstance(obj, dict) and obj.keys() == set(fields))


def versioned(obj, fields):
    record(obj, fields | {"format", "revision"})
    require(type(obj["format"]) is int and obj["format"] == 1, "未知格式版本，请保留原件")
    require(type(obj["revision"]) is int and obj["revision"] >= 1)


def plain(value, limit=64):
    require(isinstance(value, str) and 0 < len(value) <= limit)
    require(value == value.strip() and all(ch.isprintable() for ch in value))
    text = unicodedata.normalize("NFKC", value)
    privacy = _privacy()
    require(not SENSITIVE.search(text)
            and not any(pattern.search(text) for _, pattern in privacy._SECRET_PATTERNS)
            and not any(s in text.lower() for s in privacy.FORBIDDEN_SUFFIXES | privacy.IMAGE_SUFFIXES),
            "仅接受脱敏的偏好摘要，不能携带路径、凭据、文件或对话")
    return value


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


def label(value):
    return normalized(plain(value))


def labels(values):
    require(isinstance(values, list))
    result = sorted({label(v) for v in values})
    require(len(result) == len(values), "重复场景")
    return result


def dependency(value):
    require(isinstance(value, str) and DEPENDENCY.fullmatch(value), "仅接受 参考/名称@版本.json")
    plain(value.split("/")[1].split("@")[0])
    return value


def rule(obj):
    """Validate both author input and every level of an untrusted portable rule."""
    require(isinstance(obj, dict) and {"topic", "scope", "value"} <= obj.keys() <= FIELDS)
    kind = obj.get("kind", "preference")
    require(kind in KINDS and ("platform" in obj) == (kind == "platform"))
    # A pronunciation can depend on spelling and case, unlike a scene label.
    topic = plain(obj["topic"]) if kind == "pronunciation" else label(obj["topic"])
    result = dict(kind=kind, topic=topic, scope=labels(obj["scope"]),
                  value=plain(obj["value"], 240), exceptions=labels(obj.get("exceptions", [])))
    require(result["scope"], "请指定适用场景")
    if kind == "platform":
        platform = plain(obj["platform"])
        require(re.fullmatch(r"[a-z0-9][a-z0-9_-]*", platform))
        result["platform"] = platform
    refs = obj.get("refs", [])
    require(isinstance(refs, list))
    files = set()
    for ref in refs:
        record(ref, {"file", "sha256"})
        path = dependency(ref["file"])
        require(path not in files and isinstance(ref["sha256"], str) and HASH.fullmatch(ref["sha256"]))
        files.add(path)
    result["refs"] = sorted(refs, key=lambda ref: ref["file"])
    return result


def key(item):
    return item["kind"], item.get("platform"), item["topic"]


def by_scene(items):
    index = {}
    for item in items:
        for scene in item["scope"]:
            slot = (*key(item), scene)
            require(slot not in index, "同主题适用场景重复，请先处理冲突")
            index[slot] = item
    return index


def portable(item):
    return rule({k: item[k] for k in FIELDS if k in item})


def content(item):
    return {k: item[k] for k in ("value", "exceptions", "refs")}


def impact(removed, added):
    old, new = by_scene(removed), by_scene(added)
    return sorted({slot[-1] for slot in old.keys() | new.keys()
                   if slot not in old or slot not in new or content(old[slot]) != content(new[slot])})


def merge(active, incoming, resolution=None, *, importing=False):
    """Plan a whole batch. Keep unaffected scenes intact even on partial overlap."""
    wanted = by_scene(incoming)
    conflicts = {}
    keep = []
    for old in active:
        remaining = []
        for scene in old["scope"]:
            slot = (*key(old), scene)
            new = wanted.get(slot)
            if new is None:
                remaining.append(scene)
                continue
            same = content(old) == content(new)
            conflict = not same and (importing or old["scope"] != new["scope"])
            if conflict:
                pair = (old["ref"], id(new))
                if pair not in conflicts:
                    conflicts[pair] = {"scenes": [], "local": old["ref"], "topic": old["topic"],
                                       "before": content(old), "after": content(new)}
                conflicts[pair]["scenes"].append(scene)
            if same or (conflict and resolution != "incoming"):
                remaining.append(scene)
                del wanted[slot]
        if remaining:
            keep.append(old if remaining == old["scope"] else dict(old, scope=remaining))
    for new in incoming:
        added = [s for s in new["scope"] if (*key(new), s) in wanted]
        if added:
            keep.append(dict(new, scope=added))
    return keep, list(conflicts.values())


def select(active, scene, *, contexts=(), topic=None, platform=None, decisions=()):
    """Return just this scene. Explicit episode choices win over platform and general style."""
    scene = label(scene)
    filters = {scene, *map(label, contexts)}
    subject = label(topic) if topic is not None else None
    choices = [rule(item) for item in decisions]
    by_scene(choices)
    effective = {}
    for source, items in (("profile", active), ("episode", choices)):
        for item in sorted(items, key=lambda x: x["kind"] == "platform"):
            requested = topic if item["kind"] == "pronunciation" else subject
            if (scene not in item["scope"] or filters.intersection(item["exceptions"])
                    or (requested is not None and requested != item["topic"])
                    or (item["kind"] == "platform" and item["platform"] != platform)):
                continue
            slot = (item["kind"] == "pronunciation", item["topic"])
            effective[slot] = dict(item, source=source)
    return list(effective.values())


def fingerprint(data):
    return digest(encode(data))


def entry(item, revision, origin):
    identity = fingerprint([key(item), item["scope"]])[:16]
    return dict(item, ref=f"R{identity}@{revision}", sha256=fingerprint(item), origin=origin)


def validate_state(data):
    versioned(data, {"active", "source", "previous", "retired", "imports"})
    require(re.fullmatch(r"[0-9a-f]{32}", data["source"]))
    require((data["revision"] == 1 and data["previous"] is None)
            or (data["revision"] > 1 and re.fullmatch(rf"{data['revision'] - 1}-[0-9a-f]{{64}}", data["previous"])))
    require(isinstance(data["retired"], list) and all(HASH.fullmatch(h) for h in data["retired"]))
    require(isinstance(data["imports"], dict))
    for source, info in data["imports"].items():
        require(re.fullmatch(r"[0-9a-f]{32}", source))
        record(info, {"revision", "packs"})
        require(type(info["revision"]) is int and info["revision"] > 0
                and isinstance(info["packs"], list) and all(HASH.fullmatch(x) for x in info["packs"]))
    require(isinstance(data["active"], list))
    for item in data["active"]:
        require(isinstance(item, dict) and item.get("origin") in ("author", "import", "accepted"))
        ref = item.get("ref")
        require(isinstance(ref, str) and re.fullmatch(r"R[0-9a-f]{16}@[1-9][0-9]*", ref))
        n = int(ref.split("@")[1])
        require(n <= data["revision"] and item == entry(portable(item), n, item["origin"]),
                "偏好内容或修订不一致")
    by_scene(data["active"])
    return data


def retired_key(slot, item):
    # Compare per scene, independently of how a later package groups its scopes.
    return fingerprint([slot, normalized(item["value"])])


def revise(current, base, items, origin, *, imports=None):
    revision = current["revision"] + 1
    existing = {item["ref"]: item for item in current["active"]}
    active = []
    for item in items:
        if existing.get(item.get("ref")) != item:
            item = entry(portable(item), revision, item.get("origin", origin))
        active.append(item)
    old, new = by_scene(current["active"]), by_scene(active)
    retired = set(current["retired"])
    for slot, previous in old.items():
        if slot not in new or previous["value"] != new[slot]["value"]:
            retired.add(retired_key(slot, previous))
    # Explicit author changes can reinstate a value. Imports never can.
    for slot, item in new.items():
        retired.discard(retired_key(slot, item))
    return dict(current, revision=revision, previous=base, active=active, retired=sorted(retired),
                imports=current["imports"] if imports is None else imports)


def export_pack(current, refs):
    selected = [item for item in current["active"]
                if (item["ref"] in refs if refs else item["kind"] == "preference")]
    require(not refs or {r["ref"] for r in selected} == set(refs), "只能选择现行偏好修订")
    payload = {"format": 1, "source": current["source"], "revision": current["revision"],
               "rules": [portable(item) for item in selected]}
    return dict(payload, sha256=fingerprint(payload))


def inspect_pack(current, pack):
    versioned(pack, {"source", "rules", "sha256"})
    source, revision = pack["source"], pack["revision"]
    require(re.fullmatch(r"[0-9a-f]{32}", source) and source != current["source"], "不能导回来源档案")
    require(isinstance(pack["rules"], list))
    incoming = [rule(r) for r in pack["rules"]]
    require(incoming == pack["rules"] and pack["sha256"] == fingerprint(
        {k: v for k, v in pack.items() if k != "sha256"}), "迁移内容或指纹不符")
    old = current["imports"].get(source, {"revision": 0, "packs": []})
    require(revision >= old["revision"], "来源已有较新修订，拒绝迁回旧包")
    seen = old["packs"] if revision == old["revision"] else []
    require(pack["sha256"] not in seen, "迁移包已处理，拒绝重放")
    retired = set(current["retired"])
    require(not any(retired_key(slot, r) in retired for slot, r in by_scene(incoming).items()),
            "包含已替换或撤回的旧值，请排除后再迁移")
    imports = {**current["imports"], source: {"revision": revision, "packs": [*seen, pack["sha256"]]}}
    return incoming, imports
