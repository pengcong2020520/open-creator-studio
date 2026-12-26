"""Preflight the entire installation before publishing any skill."""
from __future__ import annotations

import contextlib
import fcntl
import os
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
        if conflicts and not replace:
            raise ValueError("Existing entries preserved. Review before --replace: " +
                             ", ".join(p.name for p in conflicts))
        if dry or not changes:
            for _, dst in changes:
                print(f"[dry-run] {dst.name}")
            return

        stage = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=target)))
        for src, dst in changes:
            fresh = stage / dst.name
            if copy:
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
