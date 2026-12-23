"""Command-line interface for creator-profile-coach."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from .benchmark_adopt import adopt_benchmark
from .init_profile import init_profile
from .pack_io import export_pack, import_pack
from .style_extractor import extract_style
from .validator import REPO_ROOT, validate_profile


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="coach.sh",
        description="creator-profile-coach: manage creator-dna/v1 profiles, methodology adoption, and public packs.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a new creator-dna/v1 profile from a community preset")
    p_init.add_argument("--target", required=True, help="Target profile directory")
    p_init.add_argument("--preset", default="tech-warm-paper", help="Preset name under community-profiles/")
    p_init.add_argument("--profile-id", default=None, help="Override profile_id")
    p_init.add_argument("--display-name", default=None, help="Override display_name")
    p_init.add_argument("--niche", default=None, help="Override niche")
    p_init.add_argument("--tagline", default=None, help="Override tagline")
    p_init.add_argument("--language", default=None, choices=["zh-CN", "en-US", "bilingual"])
    p_init.add_argument("--avatar-mode", default=None, choices=["none", "circle_only", "hybrid_restrained"])
    p_init.add_argument("--bg-color", default=None, help="Hex background color e.g. #FAF7F2")
    p_init.add_argument("--accent-color", default=None, help="Hex accent color e.g. #B4531A")

    p_val = sub.add_parser("validate", help="Validate all 6 public JSON files against creator-dna/v1 schemas")
    p_val.add_argument("--profile", required=True, help="Profile directory or public/ directory")

    p_ext = sub.add_parser("extract-style", help="Extract speaking style metrics & sanitized RAG chunks from local text")
    p_ext.add_argument("--input", nargs="+", required=True, help="Input .txt/.md files or directories")
    p_ext.add_argument("--profile", default=None, help="Optional profile dir to update public/style_dna.json")
    p_ext.add_argument("--out-style", default=None, help="Optional explicit output path for style_dna.json")
    p_ext.add_argument("--out-chunks", default=None, help="Optional output path for sanitized rag_chunks.jsonl")
    p_ext.add_argument("--chunk-chars", type=int, default=160, help="Target chars per RAG chunk")

    p_bm = sub.add_parser("benchmark-adopt", help="Merge structured public methodology JSON into public/ profile")
    p_bm.add_argument("--profile", required=True, help="Target profile directory")
    p_bm.add_argument("--input", required=True, help="Path to structured methodology JSON")

    p_exp = sub.add_parser("export-pack", help="Privacy-gate and export public/ as a shareable .zip pack")
    p_exp.add_argument("--profile", required=True, help="Profile directory")
    p_exp.add_argument("--out", required=True, help="Output .zip file path")

    p_imp = sub.add_parser("import-pack", help="Import a public .zip pack while preserving local private/")
    p_imp.add_argument("--pack", required=True, help="Input .zip pack path")
    p_imp.add_argument("--target", required=True, help="Target profile directory")

    sub.add_parser("test", help="Run profile_coach tests via repository test suite")

    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            res = init_profile(
                Path(args.target),
                preset=args.preset,
                profile_id=args.profile_id,
                display_name=args.display_name,
                niche=args.niche,
                tagline=args.tagline,
                language=args.language,
                avatar_mode=args.avatar_mode,
                bg_color=args.bg_color,
                accent_color=args.accent_color,
            )
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "validate":
            res = validate_profile(Path(args.profile))
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "extract-style":
            res = extract_style(
                input_paths=[Path(x) for x in args.input],
                profile_dir=Path(args.profile) if args.profile else None,
                out_style_path=Path(args.out_style) if args.out_style else None,
                out_chunks_path=Path(args.out_chunks) if args.out_chunks else None,
                chunk_chars=args.chunk_chars,
            )
            _print_json({k: v for k, v in res.items() if k != "style_dna"})
            return 0

        if args.command == "benchmark-adopt":
            res = adopt_benchmark(Path(args.profile), Path(args.input))
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "export-pack":
            res = export_pack(Path(args.profile), Path(args.out))
            _print_json(res)
            return 0

        if args.command == "import-pack":
            res = import_pack(Path(args.pack), Path(args.target))
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "test":
            loader = unittest.TestLoader()
            suite = loader.discover(str(REPO_ROOT / "tests"), pattern="test_phase1_studio.py")
            # Run tests matching ProfileCoach
            filtered = unittest.TestSuite()
            for group in suite:
                for sub_group in group:
                    if "ProfileCoach" in str(sub_group) or "Schema" in str(sub_group):
                        filtered.addTest(sub_group)
            runner = unittest.TextTestRunner(verbosity=2)
            result = runner.run(filtered if filtered.countTestCases() else suite)
            return 0 if result.wasSuccessful() else 1

    except Exception as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
