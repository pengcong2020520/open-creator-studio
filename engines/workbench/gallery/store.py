"""One writer, one explicit ownership list. Never walk a gallery or delete by glob."""
from __future__ import annotations

import json
import re
import secrets
from pathlib import Path

from .. import assets, storage
from .sources import KINDS, key

HOME = "00-工作台导航.html"
SHORTLIST = "画廊/备选清单.html"
PAGES = {k: f"画廊/{v[0]}.html" for k, v in KINDS.items()}
MANIFEST = ".工作台/画廊清单.json"
FAVORITES = ".工作台/画廊收藏.json"
FORMAT = "ocs-gallery-selection/v1"
BUNDLE = "ocs-gallery-selection/v2"
PREVIEW = re.compile(r"画廊/预览/([a-z]+)-[0-9a-f]{64}(?:-large\.jpg|\.(?:jpg|webm|wav))")


def read(path):
    return path.read_bytes() if path.exists() else None


def validate_items(items):
    if not isinstance(items, list):
        raise ValueError("收藏格式不符")
    refs = {}
    for row in items:
        if not isinstance(row, dict) or set(row) != {"id", "revision"}:
            raise ValueError("只接受编号和版次")
        ref = key(row)
        if ref in refs and refs[ref] != row:
            raise ValueError("版次类型不一致")
        refs[ref] = row
    return refs


def selection(file):
    path = Path(file).absolute()
    if (path.suffix != ".json" or ".." in path.parts or any(
            p.is_symlink() and str(p) not in ("/tmp", "/var") for p in (path, *path.parents))
            or not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > 1024 * 1024):
        raise ValueError("请指定浏览器导出的普通 JSON 文件")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get("items"), list) or not data["items"]:
        raise ValueError("请选择有效的备选清单")
    if (data.get("format") == FORMAT and set(data) == {"format", "kind", "items"}
            and data["kind"] in KINDS):
        refs = validate_items(data["items"])
        return {data["kind"]: refs}, len(data["items"]) - len(refs), []
    if data.get("format") != BUNDLE or set(data) != {"format", "items"}:
        raise ValueError("备选清单格式不符")
    groups = {}
    for row in data["items"]:
        if (not isinstance(row, dict) or set(row) != {"kind", "id", "revision", "token"}
                or row["kind"] not in KINDS or not isinstance(row["token"], str)):
            raise ValueError("备选条目不符")
        groups.setdefault(row["kind"], []).append({"id": row["id"], "revision": row["revision"]})
    selected = {k: validate_items(v) for k, v in groups.items()}
    return selected, len(data["items"]) - sum(map(len, selected.values())), data["items"]


class Store:
    def __init__(self, root, stage):
        self.root, self.stage = root, stage
        self.before = read(storage.local(root, MANIFEST))
        self.state = json.loads(self.before) if self.before is not None else {
            "format": "ocs-gallery/v1", "files": {}, "sections": {}}
        if (self.state.get("format") != "ocs-gallery/v1" or not isinstance(self.state["files"], dict)
                or not isinstance(self.state["sections"], dict)):
            raise ValueError("画廊清单冲突，已保留原文件")
        self.old = self.state["files"].copy()
        if "seed" not in self.state:
            self.state["seed"] = secrets.token_hex(32)
        self.workspace = storage.digest(storage.encode(self.state["seed"]))
        self.personal = read(storage.local(root, FAVORITES))
        self.saved = json.loads(self.personal) if self.personal is not None else {
            "format": "ocs-gallery-favorites/v1", "revision": 0, "items": {}}
        if (self.saved.get("format") != "ocs-gallery-favorites/v1" or type(self.saved["revision"]) is not int
                or not isinstance(self.saved["items"], dict) or set(self.saved["items"]) - KINDS.keys()):
            raise ValueError("收藏记录格式不符，已保留原文件")
        self.changes = {}
        self.used = set()
        self.generated = 0
        self.reused = 0
        self.inputs = {}
        self.preserved = 0

    def token(self, row):
        # An opaque tab-local handle, never a grant. Re-read the actual register on import.
        return storage.digest(storage.encode([self.state["seed"], row["kind"], row["id"], row["revision"]]))

    def watch(self, path):
        """Catch interleaved manual edits even when the advisory lock is held."""
        name = str(path.relative_to(self.root))
        if name not in self.inputs:
            path = storage.local(self.root, name)
            self.inputs[name] = assets.stamp(path) if path.exists() else None
        return self.inputs[name]

    def owned(self, name):
        path = storage.local(self.root, name)
        if not path.exists():
            return False
        if not path.is_file() or name not in self.old or storage.fingerprint(path) != self.old[name]:
            raise ValueError("画廊目标已有其他文件或手改，请先移开，原件已保留")
        return True

    def put(self, name, payload):
        sha = storage.fingerprint(payload) if isinstance(payload, Path) else storage.digest(payload)
        if not self.owned(name) or self.old[name] != sha:
            self.changes[name] = payload
        self.state["files"][name] = sha

    def preview(self, clip, kind, ref, role, generate):
        self.watch(clip.path)
        names = clip.names(kind, ref, role)
        outputs = {k: "画廊/" + v for k, v in names.items()}
        if all(self.owned(path) for path in outputs.values()):
            self.reused += 1
        elif generate:
            folder = self.stage / str(self.generated)
            self.generated += 1
            folder.mkdir()
            files = clip.encode(folder)
            checked = storage.local(self.root, str(clip.path.relative_to(self.root)))
            if storage.fingerprint(checked) != clip.sha256:
                raise ValueError("生成期间素材已变化，请刷新后重试")
            for attr, path in outputs.items():
                self.put(path, files[attr])
        else:
            return clip.details
        self.used.update(outputs.values())
        return {**clip.details, **names}

    def expire(self, kinds):
        for name in self.old:
            match = PREVIEW.fullmatch(name)
            if match and match[1] in kinds and name not in self.used:
                try:
                    if self.owned(name):
                        self.changes[name] = None
                except ValueError:
                    # A user replacement must survive withdrawal, but lose its gallery link.
                    self.preserved += 1
                del self.state["files"][name]

    def publish(self):
        """Check again immediately before each write. Restore exact bases on failure."""
        for name, stamp in self.inputs.items():
            path = storage.local(self.root, name)
            if (assets.stamp(path) if path.exists() else None) != stamp:
                raise ValueError("来源或许可已变化，请重新刷新")
        meta = storage.encode(self.state)
        if self.before != meta:
            self.changes[MANIFEST] = meta
        undo = []
        try:
            for name, payload in self.changes.items():
                path = storage.local(self.root, name)
                old = read(path)
                if name in (MANIFEST, FAVORITES):
                    if old != (self.before if name == MANIFEST else self.personal):
                        raise ValueError("画廊或收藏有并发修改")
                elif old is not None and self.old.get(name) != storage.digest(old):
                    raise ValueError("目标文件已变化，已保留手改")
                new = payload.read_bytes() if isinstance(payload, Path) else payload
                backup = self.stage / f"before-{len(undo)}"
                if old is not None:
                    backup.write_bytes(old)
                if new is None:
                    path.unlink(missing_ok=True)
                else:
                    storage.save(path, new, previous=old)
                undo.append((name, backup, storage.digest(new) if new is not None else None))
        except BaseException:
            for name, backup, sha in reversed(undo):
                path = storage.local(self.root, name)
                now = read(path)
                if (storage.digest(now) if now is not None else None) != sha:
                    continue
                if backup.exists():
                    storage.save(path, backup.read_bytes(), previous=now)
                else:
                    path.unlink(missing_ok=True)
            raise
