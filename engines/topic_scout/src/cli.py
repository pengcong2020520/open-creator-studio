"""Command-line interface for creator-topic-scout."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from .scoring import build_template, lock_topic_brief, score_candidates

ENGINE_ROOT = Path(__file__).resolve().parents[1]


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="scout.sh",
        description="creator-topic-scout: zero-crawler, profile-driven topic scoring & brief engine.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_tpl = sub.add_parser("template", help="Generate candidate topic template and host-Agent research prompt")
    p_tpl.add_argument("--profile", required=True, help="Creator profile directory")
    p_tpl.add_argument("--out", default=None, help="Optional JSON output path")

    p_sc = sub.add_parser("score", help="Score BYOD topic candidates against creator-dna/v1 profile")
    p_sc.add_argument("--profile", required=True, help="Creator profile directory")
    p_sc.add_argument("--candidates", required=True, help="Candidates JSON/CSV/TSV/Markdown path")
    p_sc.add_argument("--top", type=int, default=10, help="Number of top topics to keep")
    p_sc.add_argument("--out-dir", default=None, help="Directory to write topic_pool.json and markdown report")

    p_br = sub.add_parser("brief", help="Lock selected topic_id into downstream topic_brief.json")
    p_br.add_argument("--profile", help="Recheck title drafts against the current profile before locking")
    p_br.add_argument("--pool", required=True, help="Path to topic_pool.json")
    p_br.add_argument("--topic-id", required=True, help="Selected topic_id")
    p_br.add_argument("--out", required=True, help="Output topic_brief.json path")

    sub.add_parser("test", help="Run topic_scout unit tests")

    args = parser.parse_args(argv)
    try:
        if args.command == "template":
            tpl = build_template(Path(args.profile))
            if args.out:
                out_p = Path(args.out).resolve()
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(json.dumps(tpl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                _print_json({"ok": True, "out": str(out_p)})
            else:
                _print_json(tpl)
            return 0

        if args.command == "score":
            res = score_candidates(
                Path(args.profile),
                Path(args.candidates),
                top_n=args.top,
                out_dir=Path(args.out_dir) if args.out_dir else None,
            )
            _print_json({
                "ok": True,
                "out_dir": res["out_dir"],
                "candidate_count": res["pool"]["candidate_count"],
                "top_topic_ids": [t["topic_id"] for t in res["pool"]["topics"]],
            })
            return 0

        if args.command == "brief":
            res = lock_topic_brief(Path(args.pool), args.topic_id, Path(args.out),
                                   profile_dir=Path(args.profile) if args.profile else None)
            _print_json({"ok": True, "brief_path": res["brief_path"], "topic_id": res["topic_id"]})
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
