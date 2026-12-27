"""Command-line interface for creator-script-style."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from .cues import strip_cues_file
from .linter import lint_script
from .retriever import retrieve_style_anchors
from .review_gate import build_review_rubric, evaluate_review_gate

ENGINE_ROOT = Path(__file__).resolve().parents[1]


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="script.sh",
        description="creator-script-style: host-Agent native retrieval, de-AI linter, cue stripper & review gate.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ret = sub.add_parser("retrieve", help="Retrieve style anchor snippets via BM25 from private RAG or public style_dna")
    p_ret.add_argument("--profile", required=True, help="Creator profile directory")
    p_ret.add_argument("--query", required=True, help="Outline or section query text")
    p_ret.add_argument("--top", "--top-k", dest="top", type=int, default=5, help="Max anchors to return")

    p_lint = sub.add_parser("lint", help="Run deterministic de-AI & compliance linter with repair ticket")
    p_lint.add_argument("--workbench", action="store_true", help="Report speech habits as advice")
    p_lint.add_argument("--script", required=True, help="Script markdown/text path")
    p_lint.add_argument("--profile", default=None, help="Optional creator profile directory")
    p_lint.add_argument("--platform", default=None, help="Target platform slug (defaults to first platform in channel_dna)")
    p_lint.add_argument("--ruleset", default=None, help="Optional standalone locale ruleset (e.g. zh-CN, en-US)")
    p_lint.add_argument("--title", default=None, help="Optional candidate title to validate against title_grammar")
    p_lint.add_argument("--round", dest="round_num", type=int, default=1)
    p_lint.add_argument("--max-rounds", type=int, default=None)
    p_lint.add_argument("--out-ticket", default=None, help="Optional path to save repair_ticket.json")

    p_sc = sub.add_parser("strip-cues", help="Strip 【...】 director cues into director_cues.json (assert 0 residue)")
    p_sc.add_argument("--script", required=True, help="Input script path")
    p_sc.add_argument("--out-text", required=True, help="Clean spoken text output path")
    p_sc.add_argument("--out-cues", required=True, help="Structured director_cues.json output path")

    p_rg = sub.add_parser("review-gate", help="Build blind-review rubric or evaluate multi-reviewer scores JSON")
    p_rg.add_argument("--profile", default=None, help="Optional creator profile directory (for rubric/policy)")
    p_rg.add_argument("--rubric", action="store_true", help="Output rubric JSON instead of evaluating scores")
    p_rg.add_argument("--scores", default=None, help="Reviewer scores JSON path")
    p_rg.add_argument("--threshold", type=float, default=None)
    p_rg.add_argument("--max-rounds", type=int, default=None)

    sub.add_parser("test", help="Run script_style unit tests")

    args = parser.parse_args(argv)
    try:
        if args.command == "retrieve":
            res = retrieve_style_anchors(Path(args.profile), args.query, top_k=args.top)
            _print_json(res)
            return 0

        if args.command == "lint":
            text = Path(args.script).read_text(encoding="utf-8")
            res = lint_script(
                text,
                profile_dir=Path(args.profile) if args.profile else None,
                platform=args.platform,
                round_num=args.round_num,
                max_rounds=args.max_rounds,
                title=args.title, workbench=args.workbench,
                ruleset=args.ruleset,
            )
            if args.out_ticket:
                tp = Path(args.out_ticket).resolve()
                tp.parent.mkdir(parents=True, exist_ok=True)
                tp.write_text(json.dumps(res["repair_ticket"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "strip-cues":
            res = strip_cues_file(Path(args.script), Path(args.out_text), Path(args.out_cues))
            _print_json(res)
            return 0

        if args.command == "review-gate":
            prof = Path(args.profile) if args.profile else None
            if args.rubric or not args.scores:
                _print_json(build_review_rubric(prof, threshold=args.threshold))
                return 0
            payload = json.loads(Path(args.scores).read_text(encoding="utf-8"))
            res = evaluate_review_gate(payload, threshold=args.threshold, max_rounds=args.max_rounds, profile_dir=prof)
            _print_json(res)
            return 0 if res["ok"] else 1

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
