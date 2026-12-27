"""Private, explicitly selected local copies and a minimal release/capture index."""
from __future__ import annotations

import re

from engines.profile_coach.src.transactions import directory_lock
from engines.profile_coach.src.workbench_dna import decode
from . import storage
from .observations import HASH, Denied, binding, code, fields, parse, require
from .profile import _read as read_local
from .storage import digest, encode, local, save

AREA = "数据与复盘"
INDEX = f"{AREA}/登记.json"
ARCHIVE = f"{AREA}/快照"


def inbox(filename):
    require(re.fullmatch(r"[\w-]{1,64}\.json", filename), "只接受待核目录中的 JSON 文件名")
    return f"{AREA}/待核/{filename}"


def snapshot(key):
    require(HASH.fullmatch(key), "需要完整的快照指纹")
    return f"{ARCHIVE}/{key}.json"


def index_bytes(data):
    raw = encode({**data, "checksum": digest(encode(data))})
    require(len(raw) <= 2 * 1024 * 1024, "登记表过大，请保留原件")
    return raw


def index(root):
    if not local(root, INDEX).exists():
        require(not local(root, ARCHIVE).exists(), "缺少登记表，请从完整备份恢复到副本")
        return {"format": 1, "revision": 0, "captures": {}, "releases": {}}, None
    raw = read_local(root, INDEX)
    data = decode(raw)
    fields(data, ("format", "revision", "captures", "releases", "checksum"))
    checksum = data.pop("checksum")
    require(type(data["format"]) is int and data["format"] == 1 and type(data["revision"]) is int
            and checksum == digest(encode(data)), "登记表版本未知或已改动")
    for table in (data["captures"], data["releases"]):
        require(isinstance(table, dict) and all(isinstance(v, str) and HASH.fullmatch(k) and HASH.fullmatch(v)
                                                for k, v in table.items()))
    require(data["revision"] == len(data["captures"]), "登记表修订不一致")
    return data, raw


def withdrawal(root, key):
    snapshot(key)
    return local(root, f"{AREA}/撤销/{key}.json")


def revoke(root, registry, key, permit):
    path = withdrawal(root, key)
    if path.exists():
        return {"status": "revoked", "writes": []}
    selected(root, registry, key, permit)
    save(path, encode({"format": 1, "snapshot": key, "status": "revoked"}))
    return {"status": "revoked", "writes": [str(path.relative_to(root))]}


def selected(root, registry, ref, permit):
    """Validate against persistent history only. An in-memory selection grants no access."""
    code(permit)
    archived = bool(HASH.fullmatch(ref))
    if archived and withdrawal(root, ref).exists():
        raise Denied("快照读取许可已撤回")
    raw = read_local(root, snapshot(ref) if archived else inbox(ref))
    key = digest(raw)
    if withdrawal(root, key).exists():
        raise Denied("快照读取许可已撤回")
    require(not archived or key == ref, "快照指纹不符，请保留文件并核对备份")
    row = parse(raw, permit)
    capture = digest(encode(row["capture"]))
    prior = registry["captures"].get(capture)
    require(not archived or prior == key, "快照尚未登记或版本不符")
    require(not prior or prior == key, "同一采集编号的副本有变动，请保留原件并使用新编号")
    link = binding(row)
    if link:
        post, version = link
        require(not prior or post in registry["releases"], "缺失发布映射")
        require(registry["releases"].get(post, version) == version,
                "同一平台发布编号已绑定其他版本、标题或作品，不能替换")
    return row, raw, key, bool(prior)


def archive(root, registry, previous, ref, permit, expected, project_id):
    inbox(ref)
    row, raw, key, reused = selected(root, registry, ref, permit)
    require(key == expected, "副本与所选指纹不同，请重新复盘")
    relative = snapshot(key)
    target = local(root, relative)
    result = {"snapshot": key, "capture": row["capture"], "revision": registry["revision"]}
    if project_id:
        result["project_record"] = project_context(root, row, project_id)
    elif row.get("delivery") and not reused:
        raise ValueError("留存工作台交付记录时须明确指定获准核对的项目编号")
    if reused or target.exists():
        require(read_local(root, relative) == raw, "留存副本损坏，保留文件并停止")
        if reused:
            return {**result, "status": "reused", "writes": []}
    # A failed head publication leaves at most an unregistered identical blob.
    # Retry verifies that blob. No inference or export can see it as archived.
    if previous is None:
        previous = index_bytes(registry)
        save(local(root, INDEX), previous)
    registry["captures"][digest(encode(row["capture"]))] = key
    if link := binding(row):
        registry["releases"][link[0]] = link[1]
    registry["revision"] += 1
    new = index_bytes(registry)
    writes = []
    if not target.exists():
        save(local(root, relative), raw)
        writes.append(relative)
    require(read_local(root, relative) == raw, "存档失败，请保留副本")
    save(local(root, INDEX), new, previous=previous)
    return {**result, "status": "completed", "revision": registry["revision"], "writes": [*writes, INDEX]}


def recover(root, registry, key, permit, filename):
    snapshot(key)
    relative = inbox(filename)
    _, raw, _, _ = selected(root, registry, key, permit)
    target = local(root, relative)
    require(not target.exists(), "恢复副本已存在，请换用新名称")
    save(target, raw)
    return {"status": "completed", "snapshot": key, "writes": [relative]}


def project_context(root, row, project_id):
    """Only caller-selected project IDs may be opened. No media or profile access."""
    require(row["work"] == project_id, "指定项目与副本不一致")
    with directory_lock(storage.locate(root, project_id)):
        current = storage.Project(root, project_id)
        link = row.get("delivery")
        if link:
            old = current.data if current.base == link["base"] else storage.snapshot(
                current.folder, project_id, link["base"])[0]
            output = old.get("delivery")
            require(output and output.get("mode") == "final" and output.get("sha256") == link["sha256"]
                    and (not row.get("platform") or row["platform"] == old["platform"]),
                    "所选修订与当时的交付记录不符")
        current.unchanged()
        delivery = (current.data.get("delivery") or {}).get("sha256")
        require(delivery is None or HASH.fullmatch(delivery), "当前交付指纹无效")
        return {"project": project_id, "current_base": current.base, "current_delivery": delivery,
                "historical_delivery": link, "basis": "project_record_only"}
