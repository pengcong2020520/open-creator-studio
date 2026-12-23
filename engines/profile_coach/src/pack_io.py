"""Safe export/import for shareable creator-dna/v1 public packs (.zip).

Supports optional public/growth_roadmap.md, verifies manifest.json SHA-256
digests on import, and enforces a 10 MB total uncompressed size cap (zip bomb guard).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List

from .init_profile import ensure_private_skeleton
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


def export_pack(profile_dir: Path, out_zip: Path) -> Dict[str, Any]:
    public_dir = resolve_public_dir(profile_dir)
    validation = validate_profile(public_dir)
    if not validation["ok"]:
        raise ValueError(f"Profile validation failed before export: {validation['errors']}")

    gate_mod = _load_gate_module()
    gate_report = gate_mod.run_gate(public_dir, strict=True)
    if not gate_report["ok"]:
        raise ValueError(f"Privacy release gate blocked export: {gate_report['violations']}")

    out_zip = out_zip.resolve()
    out_zip.parent.mkdir(parents=True, exist_ok=True)

    prof = json.loads((public_dir / "profile.json").read_text(encoding="utf-8"))
    files_meta: List[Dict[str, Any]] = []

    export_names = [fname for fname, _ in PUBLIC_FILES]
    for opt in OPTIONAL_PUBLIC_FILES:
        if (public_dir / opt).is_file():
            export_names.append(opt)

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in export_names:
            fp = public_dir / fname
            raw = fp.read_bytes()
            arcname = f"public/{fname}"
            zf.writestr(arcname, raw)
            files_meta.append({
                "path": arcname,
                "bytes": len(raw),
                "sha256": _sha256_bytes(raw),
            })

        manifest = {
            "schema_version": SCHEMA_VERSION,
            "profile_id": prof["profile_id"],
            "version": prof["version"],
            "share_scope": "public_only",
            "files": files_meta,
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    return {
        "ok": True,
        "zip_path": str(out_zip),
        "profile_id": prof["profile_id"],
        "file_count": len(files_meta),
        "included_optional_files": [f for f in export_names if f in OPTIONAL_PUBLIC_FILES],
        "gate_summary": gate_report["summary"],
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
            for info in infos:
                _check_safe_member(info.filename, gate_mod.FORBIDDEN_SUFFIXES)
            for info in infos:
                if info.is_dir():
                    continue
                raw = zf.read(info.filename)
                total_bytes += len(raw)
                if total_bytes > MAX_UNCOMPRESSED_BYTES:
                    raise ValueError(
                        f"Zip uncompressed payload exceeds {MAX_UNCOMPRESSED_BYTES} bytes limit (zip bomb guard)"
                    )
                dest = (stage_root / info.filename).resolve()
                if stage_root.resolve() not in dest.parents:
                    raise ValueError(f"Zip slip blocked: {info.filename}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(raw)
                if info.filename.startswith("public/"):
                    extracted_public_digests[info.filename] = _sha256_bytes(raw)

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

        # Replace public/ only; NEVER touch existing private/
        target_profile_dir.mkdir(parents=True, exist_ok=True)
        if target_public.exists():
            shutil.rmtree(target_public)
        shutil.copytree(staged_public, target_public)

    ensure_private_skeleton(target_profile_dir)
    prof = json.loads((target_public / "profile.json").read_text(encoding="utf-8"))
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
