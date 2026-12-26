"""Serialize writers against a stable parent, then publish a validated directory."""
from __future__ import annotations

import ctypes
import functools
import inspect
import json
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .validator import PUBLIC_FILES, candidate_errors, validate_profile


@contextmanager
def directory_lock(directory: Path) -> Iterator[None]:
    """Advisory writer lock on a stable directory inode, including across processes."""
    import fcntl

    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def locked_profile(function):
    """Keep the read, preconditions, validation and publish inside one writer lock."""
    signature = inspect.signature(function)

    @functools.wraps(function)
    def run(*args, **kwargs):
        root = signature.bind(*args, **kwargs).arguments.get("profile_dir")
        if root is None:
            return function(*args, **kwargs)
        root = Path(root)
        if root.is_symlink() or (root / "public").is_symlink():
            raise ValueError("Symlink profile/public directory forbidden")
        parent = root if (root / "public").is_dir() else root.parent
        with directory_lock(parent):
            return function(*args, **kwargs)
    return run


def profile_base(docs: dict[str, Any]) -> dict[str, str]:
    profile = docs["profile.json"]
    return {k: profile[k] for k in ("profile_id", "version")}


def check_base(patch: dict, docs: dict) -> None:
    if "profile_base" in patch and profile_base(docs) != patch["profile_base"]:
        raise ValueError("Profile identity or version changed. Regenerate and review the patch.")


def check_before(change: dict, current: Any) -> None:
    """A set can be replayed against its target, never against a third value."""
    def same(other: Any) -> bool:
        return type(current) is type(other) and current == other

    if same(change.get("after")) or ("before" in change and same(change["before"])):
        return
    raise ValueError(f"Patch conflict at {change.get('id')}: missing or stale before value. Review again.")


def check_documents(docs: dict) -> None:
    errors = candidate_errors(docs)
    if errors:
        raise ValueError(f"Invalid creator-dna/v1 schema (no files written): {errors}")


def read_documents(public: Path) -> dict:
    docs = {}
    for name, _ in PUBLIC_FILES:
        fp = public / name
        if fp.is_symlink() or not fp.is_file():
            raise ValueError(f"{name}: expected a regular public file")
        docs[name] = json.loads(fp.read_text(encoding="utf-8"))
    return docs


def _exchange(left: Path, right: Path) -> None:
    """Atomically swap two populated directories, or fail before moving either."""
    libc = ctypes.CDLL(None, use_errno=True)
    args = (os.fsencode(left), os.fsencode(right), 2)
    if sys.platform == "darwin":
        result = libc.renamex_np(*args)  # RENAME_SWAP
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, args[0], -100, args[1], args[2])  # AT_FDCWD, RENAME_EXCHANGE
    else:
        raise OSError("Atomic directory exchange is unavailable on this platform")
    if result:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def publish_directory(stage: Path, public: Path) -> None:
    """Stage and destination share a filesystem. Preserve the old tree until verified."""
    if public.is_symlink() or any(p.is_symlink() for p in stage.rglob("*")):
        raise ValueError("Symlinks are forbidden in public profiles")
    check = validate_profile(stage)
    if not check["ok"]:
        raise ValueError(f"Invalid candidate profile: {check['errors']}")
    existed = public.exists()
    if existed:
        _exchange(stage, public)
    else:
        os.replace(stage, public)
    try:
        if not validate_profile(public)["ok"]:
            raise ValueError("Published profile failed verification")
    except BaseException:
        if existed:
            _exchange(stage, public)
        else:
            os.replace(public, stage)
        raise


def commit_files(public: Path, changes: dict[str, str]) -> None:
    """Commit a group of public files in a single namespace operation under the lock."""
    if not changes:
        return
    if public.is_symlink() or not public.is_dir():
        raise ValueError("Expected a real public directory")
    with tempfile.TemporaryDirectory(dir=public.parent, prefix=".ocs-commit-") as td:
        stage = Path(td) / "public"
        shutil.copytree(public, stage, symlinks=True)
        for name, text in changes.items():
            dest = stage / name
            if Path(name).name != name or dest.is_symlink():
                raise ValueError(f"Invalid public target: {name}")
            dest.write_text(text, encoding="utf-8")
        publish_directory(stage, public)
