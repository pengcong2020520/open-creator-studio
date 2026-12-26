"""Preflight the entire installation before publishing any skill."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shlex
import shutil
import sys
import tempfile
from pathlib import Path


def identical(src: Path, dst: Path, copy: bool) -> bool:
    if not copy:
        return dst.is_symlink() and dst.resolve() == src
    if dst.is_symlink() or not dst.is_dir():
        return False

    def content(root: Path) -> dict:
        return {p.relative_to(root): (p.read_bytes() if p.is_file() else None)
                for p in root.rglob("*")}

    return not any(p.is_symlink() for p in dst.rglob("*")) and content(src) == content(dst)


def install(source: Path, target: Path, copy: bool, dry: bool, replace: bool) -> None:
    source, target = source.resolve(), target.expanduser().resolve()
    if target.is_relative_to(source):
        raise ValueError("A skills source cannot be its own installation target")
    skills = sorted(p for p in source.glob("creator-*") if p.is_dir())
    if not skills or any(p.is_symlink() or not (p / "SKILL.md").is_file() for p in skills):
        raise ValueError("Missing or invalid skill sources")
    # Only a local data file records the relative checkout location. Both installation modes
    # run the same launcher and use the same conflict, backup and rollback path as the skills.
    launcher = (source.parent / "scripts" / "ocs").read_bytes()
    config = json.dumps({"repository": os.path.relpath(source.parent, target)}, ensure_ascii=False) + "\n"
    files = {"ocs": (launcher, 0o755), ".ocs-source.json": (config.encode("utf-8"), 0o600)}
    if not dry:
        target.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as stack:
        if not dry:
            fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY)
            stack.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
        changes, conflicts = [], []
        for src in skills:
            dst = target / src.name
            if identical(src, dst, copy):
                print(f"[unchanged] {dst.name}")
                continue
            if dst.is_symlink() or dst.exists():
                conflicts.append(dst)
            changes.append((src, dst))
        for name, (payload, mode) in files.items():
            dst = target / name
            if (not dst.is_symlink() and dst.is_file() and dst.read_bytes() == payload
                    and (not mode & 0o111 or os.access(dst, os.X_OK))):
                print(f"[unchanged] {name}")
                continue
            if dst.exists() or dst.is_symlink():
                conflicts.append(dst)
            changes.append((None, dst))
        if conflicts and not replace:
            raise ValueError("Existing entries preserved. Review before --replace: " +
                             ", ".join(p.name for p in conflicts))
        command = shlex.quote(str(target / "ocs"))
        print(f"[launcher] {command} --list")
        print(f"[verify] {command} profile_coach --help")
        print("Keep the source checkout. Relative engine arguments use your current project directory.")
        if dry or not changes:
            for _, dst in changes:
                print(f"[dry-run] {dst.name}")
            return

        stage = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=target)))
        for src, dst in changes:
            fresh = stage / dst.name
            if src is None:
                payload, mode = files[dst.name]
                fresh.write_bytes(payload)
                fresh.chmod(mode)
            elif copy:
                shutil.copytree(src, fresh)
            else:
                fresh.symlink_to(src, target_is_directory=True)
        saved, installed = [], []
        try:
            if conflicts:
                backup = Path(tempfile.mkdtemp(prefix=".ocs-backup-", dir=target))
                print(f"[backup] {backup}")
                for dst in conflicts:
                    dst.rename(backup / dst.name)
                    saved.append(dst)
            for _, dst in changes:
                if dst.exists() or dst.is_symlink():
                    raise FileExistsError(dst.name)
                (stage / dst.name).rename(dst)
                installed.append(dst)
                print(f"[installed] {dst.name}")
        except BaseException:
            for dst in reversed(installed):
                dst.rename(stage / dst.name)
            for dst in saved:
                (backup / dst.name).rename(dst)
            raise


if __name__ == "__main__":
    try:
        install(Path(sys.argv[1]), Path(sys.argv[2]), *(arg == "1" for arg in sys.argv[3:]))
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc))
