"""One versioned episode, with prose for the author and separate program records."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path

from engines.profile_coach.src.transactions import directory_lock

from . import pages, welcome

REPO = Path(__file__).resolve().parents[2]
PROJECTS = "项目"
DOC = "本期.md"
SCRIPT = "编导/编排稿.md"
MARKER = ".工作台.json"
HEADER = "# 本期记录\n\n~~~json\n"
MEDIA = {"video": "视频", "audio": "声音", "image": "图片"}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def encode(data) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def name(value: str) -> str:
    if (not isinstance(value, str) or not value.strip() or len(value) > 80 or value.startswith(".")
            or re.search(r"[/\\:\x00-\x1f]", value)):
        raise ValueError("名称不合法")
    return value


def platform_key(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name(value)):
        raise ValueError("每期只能填一个平台标识，使用小写字母、数字、横线或下划线")
    return value


def local(folder: Path, relative: str) -> Path:
    """Only plain files and real directories under the managed folder."""
    p = Path(relative)
    if p.is_absolute() or not p.parts or ".." in p.parts or "\\" in relative:
        raise ValueError("路径超出当前目录")
    path = folder
    for component in p.parts:
        path /= component
        if path.is_symlink() or (path.exists() and not path.is_dir()
                                 and (not path.is_file() or path.stat().st_nlink != 1)):
            raise ValueError("拒绝链接或非常规文件")
    return path


def save(path: Path, data: bytes, *, previous: bytes | None = None) -> None:
    """Publish a complete file. Create-only unless an exact base was supplied."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            if previous is None:
                os.link(staged, path)
            else:
                if path.is_symlink() or path.stat().st_nlink != 1 or path.read_bytes() != previous:
                    raise ValueError("内容已变化，请重新读取")
                os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def root_for(raw: Path, *, init=False) -> Path:
    requested = raw.expanduser().absolute()
    for parent in (requested, *requested.parents):
        if parent.is_symlink() and str(parent) not in {"/tmp", "/var"}:
            raise ValueError("工作台路径不能经过链接")
    root = requested.resolve()
    if (REPO.is_relative_to(root) or root.is_relative_to(REPO)
            or any((p / ".git").exists() for p in (root, *root.parents))):
        raise ValueError("请在代码仓库之外建立工作台")
    marker = local(root, MARKER)
    if marker.exists():
        meta = json.loads(marker.read_bytes())
        if meta != {"format": 1, "tool": "ocs"}:
            raise ValueError("未知工作台格式")
    elif not init or (root.exists() and any(root.iterdir())):
        raise ValueError("需要空目录或现有工作台，未改动文件")
    return root


def initialize(path: Path) -> dict:
    from . import library
    from .gallery import store
    root = root_for(path, init=True)
    root.mkdir(parents=True, exist_ok=True)
    entries = {
        MARKER: encode({"format": 1, "tool": "ocs"}),
        "档案/起点.json": encode({"format": 1, "preset": "blank-neutral", "preferences": {}}),
        "导航.md": welcome.GUIDE.encode(),
        "项目/素材说明.md": ("# 放好第一条素材\n\n"
                        "打开这期的文件夹，在「素材」里按类型选择「视频」「图片」或「声音」。"
                        "只放本次允许使用的副本，原件留在原处。\n\n"
                        "告诉助手要查看哪个文件和哪一段。先核对用途，再判断能否用于成片。"
                        "涉及个人声像时，另行说明允许使用的句子和范围。\n").encode(),
        "档案/个人偏好.md": ("# 我的偏好\n\n"
                        "本期的尝试和长期习惯分开保存。这页不展示你在其他项目中的选择。\n\n"
                        "可以对助手说：“这期只看字幕的偏好。请先列出适用的选择，等我决定要不要改。”\n\n"
                        "只想试一次，请说“只在这期试用”。希望以后也沿用时，先查看改动和适用范围，再确认。\n").encode(),
    }
    with directory_lock(root):
        root_for(path, init=True)
        entries.update(library.pages(root))
        files = [local(root, key) for key in entries]
        files.extend(local(root, key) for key in (store.HOME, store.MANIFEST, store.FAVORITES))
        projects = local(root, PROJECTS)
        if any(p.exists() and not p.is_file() for p in files):
            raise ValueError("工作台入口被其他目录占用")
        projects.mkdir(exist_ok=True)
        added = []
        for key, payload in entries.items():
            dest = local(root, key)
            if not dest.exists():
                save(dest, payload)
                added.append(key)
        added.extend(welcome.install(root))
        result = {"created": added, "navigation": "导航.md", "index": "总索引.md"}
        if home := welcome.managed(root):
            result["home"] = home
        return result


def version(data: dict, raw: bytes) -> str:
    return f"{data['revision']}-{digest(raw)}"


def pack(data: dict, body: str) -> bytes:
    return HEADER.encode() + encode(data) + b"~~~\n" + body.encode()


def unpack(raw: bytes, project_id: str) -> tuple[dict, str]:
    text = raw.decode().replace("\r\n", "\n")
    prefix, sep, body = text.partition("\n~~~\n")
    if not sep or not prefix.startswith(HEADER) or HEADER in body:
        raise ValueError("项目记录格式损坏，请从历史版本恢复到副本")
    data = json.loads(prefix[len(HEADER):])
    if (data.get("format") != 1 or data.get("id") != project_id
            or type(data.get("revision")) is not int or data["revision"] < 1):
        raise ValueError("项目编号或版本不符")
    name(data["title"])
    platform_key(data["platform"])
    return data, body


def _check_key(key):
    if not re.fullmatch(r"P[0-9a-f]{12}", key):
        raise ValueError("无效项目编号")
    return key


def locate(root: Path, project_id: str) -> Path:
    """Locate a single receipt by name, without opening another episode's record or notes."""
    _check_key(project_id)
    projects = local(root, PROJECTS)
    found = []
    for group in projects.iterdir():
        if group.is_symlink() or not group.is_dir() or group.name.startswith("."):
            continue
        for child in group.iterdir():
            if child.is_symlink() or not child.is_dir() or child.name.startswith("."):
                continue
            if child.name.startswith(project_id + " ") or local(child, f".{project_id}.json").is_file():
                found.append(child)
    if len(found) != 1:
        raise ValueError("项目缺失或编号重复")
    return found[0]


def identify(root, directory):
    folder = local(root, directory)
    if not folder.is_dir() or folder.parent.parent != local(root, PROJECTS):
        raise ValueError("请指定工作台内的一期文件夹")
    keys = [p.stem[1:] for p in folder.glob(".P*.json") if re.fullmatch(r"\.P[0-9a-f]{12}\.json", p.name)]
    if not keys:
        keys = [folder.name.partition(" ")[0]]
    if len(keys) != 1 or locate(root, keys[0]) != folder:
        raise ValueError("项目记录不唯一")
    return {"id": keys[0], "directory": str(folder.relative_to(root))}


def _state(data):
    return encode({"format": 2, "episode": data, "checksum": digest(encode(data))})


def _load_state(raw, key):
    data = json.loads(raw)["episode"]
    if raw != _state(data):
        raise ValueError("内部记录已变化，请核对历史副本")
    return unpack(pack(data, ""), key)[0]


def _new_folder(parent, title):
    label = name(title).strip()
    if label.startswith(".") or re.match(r"P[0-9a-f]{12} ", label):
        raise ValueError("请使用不带旧项目编号的标题")
    i = 1
    while True:
        target = local(parent, label if i == 1 else f"{label}（{i}）")
        if not target.exists():
            return target
        i += 1


def create(root: Path, title: str, platform: str, series: str, previous: str | None) -> dict:
    from . import assets
    projects = local(root, PROJECTS)
    folder = local(projects, name(series))
    profile_file = local(root, "档案/起点.json")
    profile = json.loads(profile_file.read_bytes())
    if profile.get("format") != 1 or not isinstance(profile.get("preferences"), dict):
        raise ValueError("档案格式不支持")
    if previous:
        Project(root, previous)
    key = "P" + uuid.uuid4().hex[:12]
    data = {"format": 1, "id": key, "title": name(title), "platform": platform_key(platform),
            "profile": {"preset": name(profile["preset"]), "digest": digest(encode(profile))},
            "previous": previous, "revision": 1, "plan": None, "confirmed": None,
            "preview": None, "delivery": None, "package": None, "published": None}
    with directory_lock(projects):
        folder.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder, prefix=".new-") as scratch:
            stage = Path(scratch)
            save(stage / f".{key}.json", _state(data))
            save(stage / DOC, pages.episode(data, ""))
            for label in MEDIA.values():
                (stage / "素材" / label).mkdir(parents=True)
            save(stage / "素材/目录.md", assets.directory(set()))
            stage.rename(_new_folder(folder, title))
    return Project(root, key).status()


def archived_script(folder, pointer):
    key = pointer["digest"]
    if pointer["file"] != SCRIPT or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("无效编排稿版本")
    raw = local(folder, f"历史/编排/{key}.md").read_bytes()
    if digest(raw) != key:
        raise ValueError("编排快照已损坏")
    return raw


def script_page(raw):
    from . import story
    return pages.manuscript(story.parse(raw, document=True), crlf=b"\r\n" in raw)


def _maybe(path):
    return path.read_bytes() if path.exists() else None


def _stamp(raw):
    return digest(raw) if raw is not None else None


def _replace(path, old, new):
    if new is None:
        if _maybe(path) != old:
            raise ValueError("待移除的内容已变化")
        path.unlink()
    else:
        save(path, new, previous=old)


PENDING = ".本期保存中.json"


class Project:
    def __init__(self, root: Path, key: str, base: str | None = None):
        self.root, self.folder = root, locate(root, key)
        self.path = local(self.folder, DOC)
        self.state = local(self.folder, f".{key}.json")
        self.pending = local(self.folder, PENDING)
        if self.pending.exists():
            raise ValueError("上次保存未完成，请先让助手恢复中断的保存")
        self.state_raw = _maybe(self.state)
        self.raw = self.path.read_bytes()
        self.legacy = self.state_raw is None
        if self.legacy:
            self.data, self.body = unpack(self.raw, key)
            self.history = self.raw
        else:
            self.data = _load_state(self.state_raw, key)
            self.body = pages.notes(self.raw, self.data)
            self.history = pack(self.data, self.body)
            self.unchanged()
        self.base = version(self.data, self.history)
        if base is not None and base != self.base:
            raise ValueError("项目修订或正文已变化，请先查看当前版本")

    def unchanged(self):
        if (local(self.folder, PENDING).exists() or local(self.folder, DOC).read_bytes() != self.raw
                or _maybe(local(self.folder, self.state.name)) != self.state_raw):
            raise ValueError("项目已被其他写入者改动")

    def status(self):
        # Unchecked historical references belong only in the revision store.
        public = {k: v for k, v in self.data.items() if k not in ("voice", "portrait")}
        return {"directory": str(self.folder.relative_to(self.root)), "base": self.base, **public}

    def script_bytes(self, *, checked=True):
        """Unchecked reads are only for surfacing the current editable file and adopting hand edits."""
        raw = _maybe(local(self.folder, SCRIPT))
        current = self.data.get("arrangement")
        if checked and current:
            if not self.legacy:
                structured = archived_script(self.folder, current)
                if raw == script_page(structured):
                    return structured
            elif current["file"] == SCRIPT and _stamp(raw) == current["digest"]:
                return raw
            raise ValueError("编排稿缺失或有手改，请查看状态并核对原稿")
        return raw

    def _publish(self, data, page, script):
        """Publish prose first, state last. A surviving intent blocks readers until explicit repair."""
        updates = []
        if script is not None and script[0] != script[1]:
            updates.append((SCRIPT, *script))
        updates.append((DOC, self.raw, page))
        intent = None
        if not self.legacy:
            state = _state(data)
            record = {"base": self.base, "target": digest(state),
                      "files": {p: [_stamp(old), _stamp(new)] for p, old, new in updates}}
            intent = encode({"record": record, "checksum": digest(encode(record))})
            save(local(self.folder, PENDING), intent)
        done = []
        try:
            for name_, old, new in updates:
                _replace(local(self.folder, name_), old, new)
                done.append((name_, old, new))
            if script is not None and self.script_bytes(checked=False) != script[1]:
                raise ValueError("提交期间编排稿已变化，保留手改")
            if intent:
                if (local(self.folder, DOC).read_bytes() != page or
                        local(self.folder, PENDING).read_bytes() != intent):
                    raise ValueError("保存期间本期记录已变化")
                save(local(self.folder, self.state.name), state, previous=self.state_raw)
        except BaseException:
            # A write can be interrupted *after* the atomic replacement. If the
            # commit point moved, leave its journal for resume, never tear the
            # already-published state away from the matching human files.
            if intent and _maybe(local(self.folder, self.state.name)) != self.state_raw:
                raise
            for name_, old, new in reversed(done):
                path = local(self.folder, name_)
                if _maybe(path) == new:
                    _replace(path, new, old)
            if intent and _maybe(local(self.folder, PENDING)) == intent:
                if all(_maybe(local(self.folder, name_)) == old for name_, old, _ in updates):
                    _replace(local(self.folder, PENDING), intent, None)
            raise
        if intent:
            _replace(local(self.folder, PENDING), intent, None)

    def commit(self, *, reason=None, script_update=None, restoring=None, **changes):
        self.unchanged()
        archive = local(self.folder, f"历史/{self.base}.md")
        if not archive.exists():
            save(archive, self.history)
        elif archive.read_bytes() != self.history:
            raise ValueError("历史副本与修订不一致")
        data = {**(self.data if restoring is None else restoring), **changes, "revision": self.data["revision"] + 1,
                "last_change": reason or next(iter(changes))}
        raw = pack(data, self.body)
        unpack(raw, self.data["id"])
        crlf = b"\r\n" in self.raw and b"\n" not in self.raw.replace(b"\r\n", b"")
        if self.legacy:
            page = raw.replace(b"\n", b"\r\n") if crlf else raw
        else:
            page = pages.episode(data, self.body, crlf=crlf)
        script = None
        if script_update is not None:
            before, after = script_update
            if after is not None:
                pointer = data["arrangement"]
                if digest(after) != pointer["digest"]:
                    raise ValueError("编排稿与项目指纹不符")
                copy = local(self.folder, f"历史/编排/{digest(after)}.md")
                if not copy.exists():
                    save(copy, after)
                archived_script(self.folder, pointer)
                if not self.legacy:
                    after = script_page(after)
            elif before is not None:
                archived_script(self.folder, self.data["arrangement"])
            if self.script_bytes(checked=False) != before:
                raise ValueError("编排稿有并发修改")
            script = before, after
        elif self.data.get("arrangement"):
            self.script_bytes()
        self.unchanged()
        self._publish(data, page, script)
        return {**Project(self.root, data["id"]).status(), "snapshot": self.base}

    def restore(self, token: str):
        data, body = snapshot(self.folder, self.data["id"], token)
        update = None
        if self.data.get("arrangement") or data.get("arrangement"):
            self.script_bytes()
            current = self.script_bytes(checked=False)
            if current is not None and not self.data.get("arrangement"):
                raise ValueError("编排稿路径已有人使用")
            update = current, archived_script(self.folder, data["arrangement"]) if data.get("arrangement") else None
        if self.data.get("used_ids"):
            data["used_ids"] = sorted(set(self.data["used_ids"]) | set(data.get("used_ids", [])))
        self.body = body
        return self.commit(reason="restore", restoring=data, script_update=update)


def resume(root, key):
    """Under the project lock, only restore files still byte-for-byte from an interrupted operation."""
    folder = locate(root, key)
    marker = local(folder, PENDING)
    raw = marker.read_bytes()
    envelope = json.loads(raw)
    intent = envelope["record"]
    if envelope["checksum"] != digest(encode(intent)):
        raise ValueError("中断记录已变化，请保留文件并核对历史")
    state = local(folder, f".{key}.json").read_bytes()
    data = _load_state(state, key)
    previous, body = snapshot(folder, key, intent["base"])
    committed = digest(state) == intent["target"]
    files = intent["files"]
    if (set(files) not in ({DOC}, {DOC, SCRIPT}) or (not committed and data != previous)
            or (committed and data["revision"] != previous["revision"] + 1)):
        raise ValueError("无法核实中断的保存，请保留文件并核对历史")
    undo = []
    for field, (before, after) in files.items():
        path = local(folder, field)
        current = _maybe(path)
        if _stamp(current) not in ([after] if committed else [before, after]):
            raise ValueError("中断后有手改，已保留，请先核对副本")
        if committed or _stamp(current) == before:
            continue
        if field == DOC:
            old = pages.episode(previous, body)
            if digest(old) != before:
                old = pages.episode(previous, body, crlf=True)
        else:
            pointer = previous.get("arrangement")
            old = script_page(archived_script(folder, pointer)) if pointer else None
        if _stamp(old) != before:
            raise ValueError("无法核实中断前的原稿")
        undo.append((path, current, old))
    for path, current, old in undo:
        _replace(path, current, old)
    _replace(marker, raw, None)
    return {"committed": committed, "base": Project(root, key).base}


def snapshot(folder: Path, key: str, token: str):
    if not re.fullmatch(r"[1-9][0-9]*-[0-9a-f]{64}", token):
        raise ValueError("无效快照")
    raw = local(folder, f"历史/{token}.md").read_bytes()
    data, body = unpack(raw, key)
    if version(data, raw) != token:
        raise ValueError("快照已损坏")
    return data, body


def overview(project):
    """Legacy episodes keep their layout, body and receipts. Only export a view on explicit request."""
    if not project.legacy:
        return {"file": DOC, "writes": []}
    page = pages.heading(project.data).rpartition("## 备注\n")[0]
    content = (page + "这是旧项目的阅读副本。请和助手核对最新进度，原记录保持不变。\n").encode()
    filename = f"本期概览（第{project.data['revision']}版）.md"
    dest = local(project.folder, filename)
    project.unchanged()
    if _maybe(dest) == content:
        return {"file": filename, "writes": []}
    save(dest, content)
    return {"file": filename, "writes": [filename]}


def recover(root: Path, key: str, token: str):
    folder = locate(root, key)
    data, body = snapshot(folder, key, token)
    separate = local(folder, f".{key}.json").is_file()
    copy = local(folder, f"恢复/{token}.md")
    result = {"copy": str(copy.relative_to(folder)), "original_unchanged": True}
    if data.get("arrangement"):
        raw = archived_script(folder, data["arrangement"])
        if separate:
            raw = script_page(raw)
        draft = local(folder, f"恢复/{token}-编排稿.md")
        if not draft.exists():
            save(draft, raw)
        if draft.read_bytes() != raw:
            raise ValueError("恢复副本有手改，已保留")
        result["script_copy"] = str(draft.relative_to(folder))
    save(copy, pages.episode(data, body) if separate else pack(data, body))
    return result
