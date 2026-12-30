"""Preflight the entire installation and undo only this checkout's unchanged entries."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import tempfile

ROOT = Path(__file__).resolve().parent.parent
PRESETS = {
    "claude": ".claude/skills",
    "codex": ".agents/skills",
    "antigravity": ".gemini/config/skills",
    "agents": ".agents/skills",
}
CONFIG = ".ocs-source.json"
RETIRED = {"creator-clone-mentor", "creator-script-style", "creator-topic-scout", "creator-growth-retro",
           "creator-materials", "creator-video-director", "creator-voice-tts", "creator-digital-human",
           "creator-insights", "creator-qa-reviewer", "creator-profile-coach"}


def display_path(path: Path) -> str:
    """Offer pasteable commands without spelling out a home directory."""
    home = os.environ.get("HOME", "")
    if os.path.isabs(home):
        base = Path(home).resolve()
        if path.is_relative_to(base):
            return '"$HOME"/' + shlex.quote(str(path.relative_to(base)))
    return shlex.quote(str(path))


def fingerprint(path: Path, previous: dict | None = None) -> dict | None:
    """Check identity before reading a file or walking a directory. Never follow a link."""
    info = path.lstat()
    identity = [info.st_dev, info.st_ino, info.st_mode, info.st_mtime_ns]
    if previous is not None and previous.get("identity") != identity:
        return None
    if stat.S_ISLNK(info.st_mode):
        content = hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()
    elif stat.S_ISDIR(info.st_mode):
        children = {p.name: p for p in path.iterdir()}
        known = previous["content"] if previous is not None else {}
        if previous is not None and children.keys() != known.keys():
            return None
        content = {name: fingerprint(child, known.get(name)) for name, child in children.items()}
    elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        with path.open("rb") as handle:
            content = hashlib.file_digest(handle, "sha256").hexdigest()
    else:
        return None
    return {"identity": identity, "content": content}


def receipt_fields(target: Path, config: Path, managed: dict) -> dict:
    # Keep the launcher's repository field relative. Bind the inventory to this directory
    # and reject accidental edits before using it for removal.
    info, record = target.stat(), config.lstat()
    return {"repository": os.path.relpath(ROOT, target), "format": "ocs-install-v1",
            "directory": [info.st_dev, info.st_ino], "record": [record.st_dev, record.st_ino],
            "managed": managed}


def encode_receipt(fields: dict) -> bytes:
    checksum = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    data = {**fields, "checksum": checksum}
    return (json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n").encode()


def receipt(target: Path, config: Path, managed: dict) -> bytes:
    return encode_receipt(receipt_fields(target, config, managed))


def remap_device(entry: dict, old: int, new: int) -> bool:
    """Translate only the device in a verified, single-volume v1 fingerprint tree."""
    if not isinstance(entry, dict) or entry.keys() != {"identity", "content"}:
        return False
    identity, content = entry["identity"], entry["content"]
    if (not isinstance(identity, list) or len(identity) != 4
            or not all(type(n) is int for n in identity) or identity[0] != old):
        return False
    identity[0] = new
    if stat.S_ISDIR(identity[2]):
        return isinstance(content, dict) and all(remap_device(child, old, new) for child in content.values())
    return (stat.S_ISLNK(identity[2]) or stat.S_ISREG(identity[2])) and isinstance(content, str)


def inventory(target: Path, names: set[str], *, record=None, migration: bool = False) -> dict | None:
    config = record or target / CONFIG
    if config.is_symlink() or not config.is_file() or config.stat().st_nlink != 1:
        return None
    raw = config.read_bytes()
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if isinstance(data, dict) and "format" in data and data["format"] != "ocs-install-v1":
        raise ValueError("Unknown installation format. Keep the original and use its matching installer.")
    managed = data.get("managed") if isinstance(data, dict) else None
    # Only known basenames in the bundle may ever be moved.
    if (not isinstance(managed, dict) or not managed.keys() <= names
            or not all(isinstance(value, dict) for value in managed.values())):
        return None
    expected = receipt_fields(target, config, managed)
    if raw == encode_receipt(expected):
        return managed

    # APFS may assign a different st_dev after a remount. Reconstruct the exact old
    # bytes (including checkout, both live inodes and checksum) before translating.
    directory = data.get("directory")
    if not migration or not isinstance(directory, list) or len(directory) != 2:
        return None
    old, new = directory[0], expected["directory"][0]
    if type(old) is not int or old < 0 or old == new or expected["record"][0] != new:
        return None
    expected["directory"][0] = expected["record"][0] = old
    if raw != encode_receipt(expected):
        return None
    # A moved receipt describes the entries beside it in the backup or staging
    # directory. Even edited retired entries must block a device transition.
    for name, entry in managed.items():
        path = config.parent / name
        if not remap_device(entry, old, new):
            return None
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        if fingerprint(path, entry) != entry:
            return None
    return managed


def uninstall(target: Path, managed: dict | None, dry: bool) -> None:
    if managed is None:
        if os.path.lexists(target / CONFIG):
            raise ValueError("Unrecognized or changed installation record. Nothing removed.")
        print("[unchanged] No installation record. Nothing removed.")
        return
    remove = []
    for name, expected in managed.items():
        path = target / name
        if not os.path.lexists(path):
            continue
        if fingerprint(path, expected) != expected:
            print(f"[preserved] {name} (modified or replaced)")
            continue
        remove.append(path)
    remove.append(target / CONFIG)
    if dry:
        for path in remove:
            print(f"[dry-run] remove {path.name}")
        return

    with tempfile.TemporaryDirectory(dir=target) as scratch:
        stage = Path(scratch)
        moved = []
        try:
            for path in remove:
                previous = stage / path.name
                path.rename(previous)
                moved.append(path)
                if path.name == CONFIG:
                    unchanged = (not previous.is_symlink()
                                 and previous.read_bytes() == receipt(target, previous, managed))
                else:
                    unchanged = fingerprint(previous, managed[path.name]) == managed[path.name]
                if not unchanged:
                    raise ValueError(f"{path.name} changed during uninstall")
        except BaseException:
            for path in reversed(moved):
                (stage / path.name).rename(path)
            raise
    for path in remove:
        print(f"[removed] {path.name}")


def may_contain_skill(path: Path) -> bool:
    """Do not follow a link or search a stranger's directory tree to classify a backup."""
    if path.is_symlink():
        return True
    return path.is_dir() and any(
        child.name.casefold() == "skill.md" or child.is_symlink() or child.is_dir() for child in path.iterdir()
    )


def install(target: Path, skills: list[Path], managed: dict | None,
            copy: bool, dry: bool, replace: bool) -> None:
    launcher = (ROOT / "scripts/ocs").read_bytes()
    entries = dict(managed or {})
    changes, conflicts = [], []
    for src in [*skills, ROOT / "scripts/ocs"]:
        dst = target / src.name
        if os.path.lexists(dst):
            if dst.name in entries and fingerprint(dst, entries[dst.name]) == entries[dst.name]:
                if dst.name == "ocs":
                    same = dst.read_bytes() == launcher
                elif copy:
                    same = not dst.is_symlink() and identical_copy(src, dst)
                else:
                    same = dst.is_symlink() and dst.readlink() == src
                if same:
                    print(f"[unchanged] {dst.name}")
                    continue
            conflicts.append(dst)
        changes.append((src, dst))
    config = target / CONFIG
    if managed is None and os.path.lexists(config):
        conflicts.append(config)
    if conflicts and not replace:
        raise ValueError("Existing entries preserved. Review before --replace: " +
                         ", ".join(p.name for p in conflicts))
    command = display_path(target / "ocs")
    print(f"[launcher] {command} --list")
    print(f"[verify] {command} peek --help")
    print("Keep the checkout for the engines. Check Skill discovery separately in your host.")
    if dry or not changes:
        if conflicts:
            print("[dry-run] back up " + ", ".join(p.name for p in conflicts))
        for _, dst in changes:
            action = "copy" if copy or dst.name == "ocs" else "link"
            print(f"[dry-run] {action} {dst.name}")
        if changes:
            print(f"[dry-run] write {CONFIG}")
        return

    with tempfile.TemporaryDirectory(dir=target) as scratch:
        stage = Path(scratch)
        for src, dst in changes:
            fresh = stage / dst.name
            if dst.name == "ocs":
                fresh.write_bytes(launcher)
                fresh.chmod(0o755)
            elif copy:
                shutil.copytree(src, fresh)
            else:
                fresh.symlink_to(src, target_is_directory=True)
            entries[dst.name] = fingerprint(fresh)
        fresh_config = stage / CONFIG
        fresh_config.touch(mode=0o600)
        fresh_config.write_bytes(receipt(target, fresh_config, entries))

        saved, installed = [], []
        try:
            if conflicts:
                # Preserve the old backup location for plain launcher or notes conflicts.
                # Directories carrying discoverable instructions must leave the host tree.
                outside = any(may_contain_skill(p) for p in conflicts)
                backup = Path(tempfile.mkdtemp(prefix=".ocs-backup-", dir=target.parent if outside else target))
                print(f"[backup] {display_path(backup)}")
                for dst in conflicts:
                    dst.rename(backup / dst.name)
                    saved.append((dst, backup / dst.name))
            if managed is not None:
                if config.is_symlink() or config.read_bytes() != receipt(target, config, managed):
                    raise ValueError("Installation record changed during install")
                config.rename(stage / "previous")
                saved.append((config, stage / "previous"))
            for dst in [dst for _, dst in changes] + [config]:
                if os.path.lexists(dst):
                    raise FileExistsError(dst.name)
                (stage / dst.name).rename(dst)
                installed.append(dst)
                print(f"[installed] {dst.name}")
        except BaseException:
            for dst in reversed(installed):
                dst.rename(stage / dst.name)
            for dst, previous in saved:
                previous.rename(dst)
            raise


def identical_copy(src: Path, dst: Path) -> bool:
    def content(root: Path) -> dict:
        return {p.relative_to(root): (p.read_bytes() if p.is_file() else None)
                for p in root.rglob("*")}

    return not any(p.is_symlink() for p in dst.rglob("*")) and content(src) == content(dst)


def upgrade(target, skills, managed, copy, dry):
    """Retire only unchanged entries from a recorded installation, including dangling links."""
    if managed is None or not RETIRED.intersection(managed):
        raise ValueError("A matching previous installation record is required")
    own = set(managed) | {CONFIG}
    for name in {p.name for p in skills} | RETIRED | {"ocs"}:
        if os.path.lexists(target / name) and name not in own:
            raise ValueError(f"Unmanaged entry preserved: {name}")
    move = []
    for name in sorted(own):
        entry = target / name
        if not os.path.lexists(entry):
            continue
        if name != CONFIG and fingerprint(entry, managed[name]) != managed[name]:
            if name not in RETIRED:
                raise ValueError(f"Modified entry preserved: {name}")
            print("[preserved]", name, "(modified or replaced)")
            continue
        print("[back up]", name)
        move.append(entry)
    if dry:
        for src in skills:
            print("[dry-run] install", src.name)
        return
    # Backups must live outside any directory traversed by Skill discovery.
    backup = Path(tempfile.mkdtemp(prefix=".ocs-rollback-", dir=target.parent))
    saved = []
    try:
        if inventory(target, own, migration=True) != managed:
            raise ValueError("Installation record changed")
        for entry in move:
            previous = backup / entry.name
            entry.rename(previous)
            saved.append(entry)
            if entry.name != CONFIG and fingerprint(previous, managed[entry.name]) != managed[entry.name]:
                raise ValueError(f"Entry changed during upgrade: {entry.name}")
        if inventory(target, own, record=backup / CONFIG, migration=True) != managed:
            raise ValueError("Installation record changed during upgrade")
        manifest = {p.name: [p.lstat().st_ino, p.lstat().st_mtime_ns] for p in backup.iterdir()}
        (backup / "inventory.json").write_text(json.dumps(manifest))
        install(target, skills, None, copy, False, False)
    except BaseException:
        for entry in reversed(saved):
            (backup / entry.name).rename(entry)
        (backup / "inventory.json").unlink(missing_ok=True)
        backup.rmdir()
        raise
    print("[restore] --restore", display_path(backup))


def restore(target, backup, managed, names, dry):
    """Restore only into the same target. A hand edit in the new install blocks the switch."""
    if (backup.is_symlink() or not backup.name.startswith(".ocs-rollback-")
            or backup.resolve().parent != target.parent or not backup.is_dir()
            or managed is None or set(managed) != names - RETIRED):
        raise ValueError("Need the matching backup and current installation")
    old = inventory(target, names, record=backup / CONFIG, migration=True)
    if old is None or not RETIRED.intersection(old):
        raise ValueError("Backup does not match this target and checkout")
    index = backup / "inventory.json"
    paths = sorted(p for p in backup.iterdir() if p != index)
    if (index.is_symlink() or not index.is_file() or index.stat().st_nlink != 1 or
            json.loads(index.read_bytes()) != {p.name: [p.lstat().st_ino, p.lstat().st_mtime_ns] for p in paths}):
        raise ValueError("Incomplete or changed backup")
    if not {p.name for p in paths} <= set(old) | {CONFIG}:
        raise ValueError("Unexpected backup contents")
    for path in paths:
        if path.name != CONFIG and fingerprint(path, old[path.name]) != old[path.name]:
            raise ValueError(f"Backup entry changed: {path.name}")
    for name in set(managed) | {p.name for p in paths if p.name != CONFIG}:
        entry = target / name
        if name in managed:
            if not os.path.lexists(entry) or fingerprint(entry, managed[name]) != managed[name]:
                raise ValueError(f"Modified or missing entry preserved: {name}")
        elif os.path.lexists(entry):
            raise ValueError(f"Conflicting entry preserved: {name}")
    if dry:
        for p in paths:
            print("[dry-run] restore", p.name)
        return
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage, moved, restored = Path(temp), [], []
        try:
            for name in [*managed, CONFIG]:
                path = target / name
                path.rename(stage / name)
                moved.append(path)
                if name == CONFIG:
                    valid = inventory(target, names, record=stage / name, migration=True) == managed
                else:
                    valid = fingerprint(stage / name, managed[name]) == managed[name]
                if not valid:
                    raise ValueError("Installation changed during restore")
            for previous in paths:
                if os.path.lexists(target / previous.name):
                    raise ValueError("Restore conflict")
                previous.rename(target / previous.name)
                restored.append(previous)
        except BaseException:
            for path in reversed(restored):
                (target / path.name).rename(path)
            for path in moved:
                (stage / path.name).rename(path)
            raise
    index.unlink()
    backup.rmdir()
    print("[restored] Previous entries and installation record. Check the original checkout for links.")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="scripts/install_skills.sh", allow_abbrev=False,
        description="Install the optional editing Skill and ocs launcher. Keep this checkout.",
        epilog="Targets: " + ", ".join(f"{name} → ~/{path}" for name, path in PRESETS.items()))
    parser.add_argument("--agent", choices=PRESETS, help="select a host directory")
    parser.add_argument("--target", help="explicit skills directory, overrides --agent")
    parser.add_argument("--copy", action="store_true", help="copy Skill directories instead of linking")
    parser.add_argument("--replace", action="store_true", help="back up conflicts before replacing them")
    parser.add_argument("--dry-run", action="store_true", help="preview without writing")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--list", action="store_true", help="list the local workbench and bundled Skills")
    action.add_argument("--uninstall", action="store_true", help="remove only unchanged entries from this checkout")
    action.add_argument("--upgrade", action="store_true", help="migrate a recorded installation to one Skill")
    action.add_argument("--restore", type=Path, help="undo --upgrade with the returned backup directory")
    args = parser.parse_args()
    source = ROOT / "skills"
    skills = [source / "creator-video-editing"]
    if any(p.is_symlink() or (p / "SKILL.md").is_symlink() or not (p / "SKILL.md").is_file() for p in skills):
        raise ValueError("Missing or invalid skill sources")
    if args.list:
        print("Direct edit (no project): ./scripts/ocs peek --help | ./scripts/ocs render --help")
        print("Existing projects: ./scripts/ocs workbench --help (docs/guides/workbench.md)")
        print("Host setup and manual directory: docs/guides/skill-installation.md")
        print("Bundled open-creator-studio skills:")
        for skill in skills:
            print(f"  - {skill.name}")
        return
    if args.replace and (args.upgrade or args.restore):
        parser.error("--replace cannot be used for migration")
    if args.uninstall and args.replace:
        parser.error("--replace cannot be used with --uninstall")
    if args.target is not None:
        if not args.target.strip():
            parser.error("--target requires a directory")
        target = Path(args.target).expanduser()
    elif args.agent:
        if not os.path.isabs(os.environ.get("HOME", "")):
            parser.error("set HOME or use --target")
        home = Path(os.environ["HOME"]).resolve()
        target = home / PRESETS[args.agent]
        if target.resolve() != target:
            parser.error("linked preset directory, use --target with the intended real path")
    else:
        parser.error("provide --target or --agent (or use --list)")
    target = target.absolute()
    if any(p.is_symlink() and str(p) not in ("/tmp", "/var") for p in (target, *target.parents)):
        parser.error("linked target directory, use --target with the real path")
    target = target.resolve()
    if target.is_relative_to(source) or target == ROOT / "scripts":
        raise ValueError("An installation target cannot be the source directory")
    print(f"[target] {display_path(target)}")
    with contextlib.ExitStack() as stack:
        if (args.restore or args.upgrade) and not target.is_dir():
            raise ValueError("Missing installation directory")
        if not args.dry_run and not (args.uninstall and not target.exists()):
            target.mkdir(parents=True, exist_ok=True)
            fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY)
            stack.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
        names = {p.name for p in skills} | RETIRED | {"ocs"}
        managed = inventory(target, names, migration=args.upgrade or args.restore is not None)
        legacy = RETIRED.intersection(managed or {}) or (
            managed is None and any(os.path.lexists(target / name) for name in RETIRED))
        if args.uninstall:
            uninstall(target, managed, args.dry_run)
        elif args.restore:
            restore(target, args.restore.expanduser(), managed, names, args.dry_run)
        elif legacy:
            if not args.upgrade:
                raise ValueError("Retired entries preserved. Inspect --upgrade --dry-run before migrating.")
            upgrade(target, skills, managed, args.copy, args.dry_run)
        else:
            if args.upgrade and managed is None:
                raise ValueError("No matching installation record")
            install(target, skills, managed, args.copy, args.dry_run, args.replace)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc))
