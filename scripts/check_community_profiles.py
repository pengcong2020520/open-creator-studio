#!/usr/bin/env python3
"""Exercise the same validation, privacy scan and pack round trip for every preset."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engines.growth_retro.src.receipts import RECEIPTS
from engines.profile_coach.src.pack_io import export_pack, import_pack
from engines.profile_coach.src.validator import validate_profile
from scripts.privacy_release_gate import run_gate


def check_preset(profile: Path) -> int:
    if profile.is_symlink() or any(path.is_symlink() for path in profile.rglob("*")):
        raise ValueError("linked preset or file")
    if (profile / "private").exists():
        raise ValueError("community presets must not contain private data")
    public = profile / "public"
    if not public.is_dir():
        raise ValueError("missing public/ directory")
    if (public / RECEIPTS).exists():
        raise ValueError("community presets must not contain local growth receipts")
    source = validate_profile(public)
    if not source["ok"]:
        raise ValueError(", ".join(source["errors"]))
    if not run_gate(profile, strict=True)["ok"]:
        raise ValueError("strict privacy gate failed")
    with tempfile.TemporaryDirectory(prefix="ocs-preset-") as tmp:
        archive, target = Path(tmp) / "shared.zip", Path(tmp) / "import"
        export_pack(profile, archive)
        imported = import_pack(archive, target)
        files = source["checked_files"]
        if not imported["validation"]["ok"] or set(imported["validation"]["checked_files"]) != set(files):
            raise ValueError("pack round trip changed the public inventory")
        for name in files:
            if (public / name).read_bytes() != (target / "public" / name).read_bytes():
                raise ValueError(f"pack round trip changed {name}")
    return len(files)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "community-profiles")
    root = parser.parse_args().root
    if root.is_symlink() or not root.is_dir():
        parser.error("expected a real community-profiles directory")
    profiles = sorted(p for p in root.iterdir() if p.is_dir() or p.is_symlink())
    if not profiles:
        parser.error("no community profiles found")
    failed = 0
    for profile in profiles:
        try:
            count = check_preset(profile)
        except (OSError, ValueError) as exc:
            failed += 1
            print(f"[failed] {profile.name}: {exc}", file=sys.stderr)
        else:
            print(f"[verified] {profile.name} ({count} public files)")
    print(f"Community profiles checked: {len(profiles)}, failed: {failed}")
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
