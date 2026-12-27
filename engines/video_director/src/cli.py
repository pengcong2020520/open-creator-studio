"""Command-line interface for creator-video-director."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from .director import build_plan, export_asset_copyboard, render_storyboard_html, validate_shotlist

ENGINE_ROOT = Path(__file__).resolve().parents[1]


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="director.sh",
        description="creator-video-director: profile-themed planning, 5 hard gates & offline HTML storyboard.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_plan = sub.add_parser("plan", help="Generate TREATMENT.md, shotlist.json & lint_report.json")
    p_plan.add_argument("--profile", required=True, help="Creator profile directory")
    p_plan.add_argument("--script", required=True, help="Clean/locked script text or markdown")
    p_plan.add_argument("--audio-manifest", default=None, help="Optional audio_manifest.json from voice_tts")
    p_plan.add_argument("--cues", default=None, help="Optional director_cues.json from script_style")
    p_plan.add_argument("--mode", default="review", choices=["review", "auto"])
    p_plan.add_argument(
        "--open-mode",
        default="profile",
        choices=["profile", "hybrid_restrained", "circle_only", "none", "talking_head", "full_host", "custom"],
        help="Override avatar opening mode",
    )
    p_plan.add_argument("--title", default=None, help="Optional video title to validate against channel_dna.title_grammar")
    p_plan.add_argument("--platform", default=None, help="Target platform slug (defaults to first platform in channel_dna)")
    p_plan.add_argument("--out-dir", required=True, help="Output directory")

    p_val = sub.add_parser("validate", help="Run all 5 executable hard gates on shotlist.json")
    p_val.add_argument("--workbench", action="store_true", help="Check evidence without style quotas")
    p_val.add_argument("--asset-manifest", help="Per-shot evidence and task confirmations")
    p_val.add_argument("--shotlist", required=True, help="Path to shotlist.json")
    p_val.add_argument("--profile", default=None, help="Optional profile directory to enforce live edit_grammar")

    p_sb = sub.add_parser("storyboard", help="Render zero-CDN single-file offline HTML storyboard")
    p_sb.add_argument("--shotlist", required=True, help="Path to shotlist.json")
    p_sb.add_argument("--out", required=True, help="Output storyboard.html path")

    p_cb = sub.add_parser("asset-copyboard", help="Export zero-CDN offline creator asset capture copyboard (HTML + optional MD)")
    p_cb.add_argument("--shotlist", required=True, help="Path to shotlist.json containing asset_gap_list")
    p_cb.add_argument("--out-html", required=True, help="Output asset_copyboard.html path")
    p_cb.add_argument("--out-md", default=None, help="Optional output Markdown checklist path")
    p_cb.add_argument("--profile", default=None, help="Optional creator profile directory for theme/i18n")

    sub.add_parser("test", help="Run video_director unit tests")

    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            res = build_plan(
                Path(args.profile),
                Path(args.script),
                audio_manifest_path=Path(args.audio_manifest) if args.audio_manifest else None,
                cues_path=Path(args.cues) if args.cues else None,
                mode=args.mode,
                open_mode=args.open_mode,
                out_dir=Path(args.out_dir),
                title=args.title,
                platform=args.platform,
            )
            _print_json({
                "ok": res["ok"],
                "out_dir": str(Path(args.out_dir).resolve()),
                "shot_count": res["shotlist"]["shot_count"],
                "avatar_ratio": res["report"]["avatar_ratio"],
                "errors": res["report"]["errors"],
            })
            return 0 if res["ok"] else 1

        if args.command == "validate":
            sl = json.loads(Path(args.shotlist).read_text(encoding="utf-8"))
            manifest = json.loads(Path(args.asset_manifest).read_text(encoding="utf-8")) if args.asset_manifest else None
            rep = validate_shotlist(sl, profile_dir=Path(args.profile) if args.profile else None, asset_manifest=manifest,
                                    workbench=args.workbench)
            _print_json(rep)
            return 0 if rep["ok"] else 1

        if args.command == "storyboard":
            sl = json.loads(Path(args.shotlist).read_text(encoding="utf-8"))
            out = render_storyboard_html(sl, Path(args.out))
            _print_json({"ok": True, "storyboard_html": str(out)})
            return 0

        if args.command == "asset-copyboard":
            sl = json.loads(Path(args.shotlist).read_text(encoding="utf-8"))
            res = export_asset_copyboard(
                sl,
                Path(args.out_html),
                out_md=Path(args.out_md) if args.out_md else None,
                profile_dir=Path(args.profile) if args.profile else None,
            )
            _print_json(res)
            return 0

        if args.command == "test":
            suite = unittest.TestLoader().discover(str(ENGINE_ROOT / "tests"), pattern="test_*.py")
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            return 0 if result.wasSuccessful() else 1

    except Exception as exc:
        _print_json({"ok": False, "error": str(exc)})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
