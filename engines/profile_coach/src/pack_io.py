"""Safe export/import for shareable creator-dna/v1 public packs (.zip).

Supports optional public/growth_roadmap.md, verifies manifest.json SHA-256
digests on import, and enforces a 10 MB total uncompressed size cap (zip bomb guard).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import stat
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List

from .init_profile import ensure_private_skeleton
from .transactions import directory_lock, locked_profile, publish_directory
from .validator import (
    OPTIONAL_PUBLIC_FILES,
    PUBLIC_FILES,
    REPO_ROOT,
    SCHEMA_VERSION,
    resolve_public_dir,
    validate_profile,
)

GATE_SCRIPT = REPO_ROOT / "scripts" / "privacy_release_gate.py"
MAX_UNCOMPRESSED_BYTES = 10 * 1024 * 1024  # 10 MB cap against zip bombs


def _load_gate_module():
    spec = importlib.util.spec_from_file_location("privacy_release_gate", str(GATE_SCRIPT))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load release gate from {GATE_SCRIPT}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_PUBLIC_NAMES = tuple(name for name, _ in PUBLIC_FILES) + OPTIONAL_PUBLIC_FILES
_ALLOWED_MEMBERS = {"manifest.json", "public/"} | {f"public/{name}" for name in _PUBLIC_NAMES}


def _check_size(size: int) -> None:
    if size > MAX_UNCOMPRESSED_BYTES:
        raise ValueError(f"Pack exceeds {MAX_UNCOMPRESSED_BYTES} uncompressed bytes (zip bomb guard)")


def _copy_bounded(source, target, total: int) -> int:
    while True:
        block = source.read(min(65536, MAX_UNCOMPRESSED_BYTES - total + 1))
        if not block:
            return total
        total += len(block)
        _check_size(total)
        target.write(block)


def _snapshot(public: Path, stage: Path) -> int:
    """Read each regular member once through a pinned directory descriptor."""
    total = 0
    directory = os.open(public, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        for name in os.listdir(directory):
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                raise ValueError(f"Symlink forbidden in public profile: {name}")
            if name not in _PUBLIC_NAMES:
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f"Expected a unique regular public file: {name}")
            _check_size(total + info.st_size)
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as src:
                if not os.path.samestat(info, os.fstat(fd)):
                    raise ValueError(f"Public file changed while exporting: {name}")
                with (stage / name).open("xb") as dst:
                    total = _copy_bounded(src, dst, total)
    finally:
        os.close(directory)
    return total


@locked_profile
def export_pack(profile_dir: Path, out_zip: Path, *, extra_blocklist_files=None) -> Dict[str, Any]:
    public = resolve_public_dir(profile_dir)
    if out_zip.is_symlink() or out_zip.resolve().is_relative_to(public):
        raise ValueError("Export must write outside public/ to a non-symlink path")
    out_zip = out_zip.resolve()
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_zip.parent, prefix=".ocs-pack-") as tmp:
        stage = Path(tmp) / "public"
        stage.mkdir()
        size = _snapshot(public, stage)
        validation = validate_profile(stage)
        if not validation["ok"]:
            raise ValueError(f"Profile validation failed before export: {validation['errors']}")
        gate = _load_gate_module().run_gate(stage, strict=True, extra_blocklist_files=extra_blocklist_files)
        if not gate["ok"]:
            raise ValueError(f"Privacy release gate blocked export: {gate['violations']}")
        prof = json.loads((stage / "profile.json").read_text(encoding="utf-8"))
        entries = []
        archive = Path(tmp) / "pack.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name in _PUBLIC_NAMES:
                if not (stage / name).is_file():
                    continue
                data = (stage / name).read_bytes()
                arcname = f"public/{name}"
                entries.append({"path": arcname, "bytes": len(data), "sha256": _sha256_bytes(data)})
                zf.writestr(arcname, data)
            manifest = {
                "schema_version": SCHEMA_VERSION, "profile_id": prof["profile_id"],
                "version": prof["version"], "share_scope": "public_only", "files": entries,
            }
            payload = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            _check_size(size + len(payload))
            zf.writestr("manifest.json", payload)
        os.replace(archive, out_zip)
        return {
            "ok": True, "zip_path": str(out_zip), "profile_id": prof["profile_id"],
            "file_count": len(entries), "uncompressed_bytes": size + len(payload),
            "included_optional_files": [n for n in OPTIONAL_PUBLIC_FILES if (stage / n).exists()],
            "gate_summary": gate["summary"],
        }


def _check_safe_member(member_name: str, forbidden_suffixes: set[str]) -> None:
    posix = PurePosixPath(member_name)
    if posix.is_absolute() or ".." in posix.parts:
        raise ValueError(f"Unsafe path in zip archive: {member_name}")
    if "private" in posix.parts:
        raise ValueError(f"Zip archive must not contain private/ entries: {member_name}")
    if member_name.endswith("/"):
        return
    if member_name != "manifest.json":
        if not (len(posix.parts) == 2 and posix.parts[0] == "public"):
            raise ValueError(f"Unexpected entry outside public/: {member_name}")
        if posix.suffix.lower() in forbidden_suffixes:
            raise ValueError(f"Forbidden file suffix in zip archive: {member_name}")


def import_pack(pack_zip: Path, target_profile_dir: Path) -> Dict[str, Any]:
    pack_zip = pack_zip.resolve()
    if not pack_zip.exists():
        raise FileNotFoundError(f"Pack archive not found: {pack_zip}")

    gate_mod = _load_gate_module()
    if target_profile_dir.is_symlink():
        raise ValueError("Symlink target profile forbidden")
    target_profile_dir = target_profile_dir.resolve()
    target_public = target_profile_dir / "public"
    private_dir = target_profile_dir / "private"
    existed_private_before = private_dir.exists()

    with tempfile.TemporaryDirectory(prefix="ocs_import_") as tmp:
        stage_root = Path(tmp)
        total_bytes = 0
        extracted_public_digests: Dict[str, str] = {}

        with zipfile.ZipFile(pack_zip, "r") as zf:
            infos = zf.infolist()
            if len(infos) > len(_ALLOWED_MEMBERS) or len({i.filename for i in infos}) != len(infos):
                raise ValueError("Duplicate or excess unlisted ZIP members")
            _check_size(sum(i.file_size for i in infos))
            for info in infos:
                _check_safe_member(info.filename, gate_mod.FORBIDDEN_SUFFIXES)
                if info.filename not in _ALLOWED_MEMBERS or stat.S_ISLNK(info.external_attr >> 16):
                    raise ValueError(f"Forbidden or unlisted ZIP entry: {info.filename}")
                if info.is_dir():
                    continue
                dest = stage_root / info.filename
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, dest.open("xb") as dst:
                    total_bytes = _copy_bounded(src, dst, total_bytes)
                if info.filename.startswith("public/"):
                    extracted_public_digests[info.filename] = _sha256_bytes(dest.read_bytes())

        # Mandatory manifest.json SHA-256 integrity verification
        manifest_path = stage_root / "manifest.json"
        if not manifest_path.exists():
            raise ValueError("Imported pack missing required manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_files = manifest.get("files")
        if not isinstance(manifest_files, list) or not manifest_files:
            raise ValueError("manifest.json missing valid non-empty 'files' list")

        manifest_paths: set[str] = set()
        for entry in manifest_files:
            epath = str(entry.get("path", ""))
            expected_sha = str(entry.get("sha256", ""))
            if not epath or not expected_sha:
                raise ValueError(f"Invalid manifest entry: {entry}")
            if epath in manifest_paths:
                raise ValueError("Duplicate manifest entry")
            if epath not in extracted_public_digests:
                raise ValueError(f"Manifest entry missing from archive: {epath}")
            actual_sha = extracted_public_digests[epath]
            if actual_sha != expected_sha:
                raise ValueError(
                    f"SHA-256 mismatch for {epath}: expected {expected_sha}, got {actual_sha}"
                )
            manifest_paths.add(epath)

        unlisted = sorted(set(extracted_public_digests.keys()) - manifest_paths)
        if unlisted:
            raise ValueError(f"Archive contains files unlisted in manifest.json: {unlisted}")

        staged_public = stage_root / "public"
        validation = validate_profile(staged_public)
        if not validation["ok"]:
            raise ValueError(f"Imported pack failed schema validation: {validation['errors']}")

        gate_report = gate_mod.run_gate(staged_public, strict=True)
        if not gate_report["ok"]:
            raise ValueError(f"Imported pack blocked by privacy gate: {gate_report['violations']}")

        prof = json.loads((staged_public / "profile.json").read_text(encoding="utf-8"))
        if (manifest.get("profile_id"), manifest.get("version"), manifest.get("schema_version")) != (
            prof["profile_id"], prof["version"], SCHEMA_VERSION
        ):
            raise ValueError("Manifest profile identity or version mismatch")
        target_profile_dir.mkdir(parents=True, exist_ok=True)
        with directory_lock(target_profile_dir), tempfile.TemporaryDirectory(dir=target_profile_dir) as tmp:
            candidate = Path(tmp) / "public"
            shutil.copytree(staged_public, candidate)
            if not private_dir.exists():
                ensure_private_skeleton(target_profile_dir)
            publish_directory(candidate, target_public)

    return {
        "ok": True,
        "target_dir": str(target_profile_dir),
        "profile_id": prof["profile_id"],
        "version": prof["version"],
        "private_preserved": existed_private_before,
        "manifest_verified_files": len(manifest_paths),
        "uncompressed_bytes": total_bytes,
        "validation": validate_profile(target_profile_dir),
    }
