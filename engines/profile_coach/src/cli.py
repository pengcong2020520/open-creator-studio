"""Command-line interface for creator-profile-coach."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from .benchmark_adopt import adopt_benchmark
from .feedback_loop import VALID_CATEGORIES, apply_dna_patch, distill_preferences, record_feedback, rollback_dna
from .init_profile import init_profile, load_avatar_presets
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
    p_init.add_argument("--language", default=None, help="BCP-47 language tag (e.g. zh-CN, en-US, ja-JP) or bilingual/multilingual")
    p_init.add_argument("--avatar-mode", default=None, choices=sorted(load_avatar_presets().keys()))
    p_init.add_argument("--bg-color", default=None, help="Hex background color in 6-digit #RRGGBB format")
    p_init.add_argument("--accent-color", default=None, help="Hex accent color in 6-digit #RRGGBB format")

    p_val = sub.add_parser("validate", help="Validate all 6 public JSON files against creator-dna/v1 schemas")
    p_val.add_argument("--profile", required=True, help="Profile directory or public/ directory")

    p_ext = sub.add_parser("extract-style", help="Extract speaking style metrics & sanitized RAG chunks from local text")
    p_ext.add_argument("--input", nargs="+", required=True, help="Input .txt/.md files or directories")
    p_ext.add_argument("--profile", default=None, help="Optional profile dir to update public/style_dna.json")
    p_ext.add_argument("--out-style", default=None, help="Optional explicit output path for style_dna.json")
    p_ext.add_argument("--out-chunks", default=None, help="Optional output path for sanitized rag_chunks.jsonl")
    p_ext.add_argument("--chunk-chars", type=int, default=160, help="Target chars per RAG chunk")
    p_ext.add_argument("--language", default=None, help="Optional BCP-47 language tag (defaults to profile.json language)")

    p_bm = sub.add_parser("benchmark-adopt", help="Merge structured public methodology JSON into public/ profile")
    p_bm.add_argument("--profile", required=True, help="Target profile directory")
    p_bm.add_argument("--input", required=True, help="Path to structured methodology JSON")

    p_exp = sub.add_parser("export-pack", help="Privacy-gate and export public/ as a shareable .zip pack")
    p_exp.add_argument("--profile", required=True, help="Profile directory")
    p_exp.add_argument("--out", required=True, help="Output .zip file path")

    p_exp.add_argument("--extra-blocklist-file", action="append", type=Path, default=[],
                       help="Local terms prohibited in the shared pack (repeatable)")

    p_imp = sub.add_parser("import-pack", help="Import a public .zip pack while preserving local private/")
    p_imp.add_argument("--pack", required=True, help="Input .zip pack path")
    p_imp.add_argument("--target", required=True, help="Target profile directory")

    p_rfb = sub.add_parser("record-feedback", help="Log a conversational preference correction under private/feedback/")
    p_rfb.add_argument("--profile", required=True, help="Profile directory")
    p_rfb.add_argument("--stage", required=True, help="Pipeline stage (e.g. script, director, editing)")
    p_rfb.add_argument("--category", required=True, choices=sorted(VALID_CATEGORIES))
    p_rfb.add_argument("--note", required=True, help="Human-readable rationale")
    p_rfb.add_argument("--scope", default="recurring", choices=["recurring", "one_off"])
    p_rfb.add_argument("--before", default=None)
    p_rfb.add_argument("--after", default=None)
    p_rfb.add_argument("--target-file", default=None)
    p_rfb.add_argument("--target-path", default=None)
    p_rfb.add_argument("--operation", default=None, choices=["set", "append_unique", "remove"])
    p_rfb.add_argument("--proposed-value", default=None)

    p_dist = sub.add_parser("distill-preferences", help="Distill pending recurring feedback into a reviewable DNA patch")
    p_dist.add_argument("--profile", required=True, help="Profile directory")
    p_dist.add_argument("--out-patch", required=True, help="Output dna_preference_patch.json path")
    p_dist.add_argument("--min-occurrences", type=int, default=1)
    p_dist.add_argument("--draft", default=None, help="Optional AI draft file for rewrite diff")
    p_dist.add_argument("--final", default=None, help="Optional creator final file for rewrite diff")

    p_ap = sub.add_parser("apply-dna-patch", help="Validate & atomically apply a DNA preference patch with snapshot backup")
    p_ap.add_argument("--profile", required=True, help="Profile directory")
    p_ap.add_argument("--patch", required=True, help="dna_preference_patch.json path")
    p_ap.add_argument("--dry-run", action="store_true")
    p_ap.add_argument("--confirm", action="store_true")
    p_ap.add_argument("--append-rag", action="store_true", help="Append sanitized after sentences to private/corpus/rag_chunks.jsonl")

    p_rb = sub.add_parser("rollback-dna", help="Atomically restore public/ DNA from a private/dna_history/ snapshot")
    p_rb.add_argument("--profile", required=True, help="Profile directory")
    p_rb.add_argument("--snapshot", required=True, help="Snapshot ID or directory path")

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
                language=args.language,
            )
            _print_json({k: v for k, v in res.items() if k != "style_dna"})
            return 0

        if args.command == "benchmark-adopt":
            res = adopt_benchmark(Path(args.profile), Path(args.input))
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "export-pack":
            res = export_pack(Path(args.profile), Path(args.out), extra_blocklist_files=args.extra_blocklist_file)
            _print_json(res)
            return 0

        if args.command == "import-pack":
            res = import_pack(Path(args.pack), Path(args.target))
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "record-feedback":
            res = record_feedback(
                Path(args.profile),
                stage=args.stage,
                category=args.category,
                note=args.note,
                scope=args.scope,
                before=args.before,
                after=args.after,
                target_file=args.target_file,
                target_path=args.target_path,
                operation=args.operation,
                proposed_value=args.proposed_value,
            )
            _print_json(res)
            return 0

        if args.command == "distill-preferences":
            res = distill_preferences(
                Path(args.profile),
                Path(args.out_patch),
                min_occurrences=args.min_occurrences,
                draft_path=Path(args.draft) if args.draft else None,
                final_path=Path(args.final) if args.final else None,
            )
            _print_json(res)
            return 0

        if args.command == "apply-dna-patch":
            res = apply_dna_patch(
                Path(args.profile),
                Path(args.patch),
                dry_run=args.dry_run,
                confirm=args.confirm,
                append_rag=args.append_rag,
            )
            _print_json(res)
            return 0

        if args.command == "rollback-dna":
            res = rollback_dna(Path(args.profile), args.snapshot)
            _print_json(res)
            return 0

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
