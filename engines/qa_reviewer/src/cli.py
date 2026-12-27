"""Command-line interface for creator-qa-reviewer."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from .reviewer import audit_dna_alignment, build_rubric, evaluate_verdict

ENGINE_ROOT = Path(__file__).resolve().parents[1]


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _load_optional_json(path_str: Optional[str]) -> Optional[dict]:
    if not path_str:
        return None
    return json.loads(Path(path_str).read_text(encoding="utf-8"))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="review.sh",
        description="creator-qa-reviewer: DNA-driven cross-stage rubric, anti-drift audit & blind verdict gate.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_rub = sub.add_parser("rubric", help="Build DNA-tailored QA rubric for a stage or all stages")
    p_rub.add_argument("--profile", required=True, help="Creator profile directory")
    p_rub.add_argument("--stage", default="all", choices=["script", "voice", "director", "avatar", "editing", "all"])
    p_rub.add_argument("--out", default=None, help="Optional output rubric JSON path")

    p_aud = sub.add_parser("audit-dna", help="Audit stage artifacts against creator-dna/v1 to detect E_DNA_DRIFT")
    p_aud.add_argument("--workbench", action="store_true", help="Review scoped edits without FX quotas")
    p_aud.add_argument("--profile", required=True, help="Creator profile directory")
    p_aud.add_argument("--shotlist", default=None)
    p_aud.add_argument("--fx-plan", default=None)
    p_aud.add_argument("--avatar-plan", default=None)
    p_aud.add_argument("--subtitle-qa", default=None)
    p_aud.add_argument("--cover-spec", default=None)
    p_aud.add_argument("--fx-insert-report", default=None, help="Optional fx_insert_report.json")
    p_aud.add_argument("--source-gates-report", default=None, help="Optional Gate 3B/3C source visual audit report JSON")
    p_aud.add_argument("--vertical-subtitle-spec", default=None, help="Optional vertical subtitle spec JSON")
    p_aud.add_argument("--asset-manifest", help="Same shot assets and confirmations as the director")
    p_aud.add_argument("--delivery-manifest", help="Planned or delivered media outputs to check")
    p_aud.add_argument("--evidence-bundle", default=None, help="Optional 4D source evidence bundle JSON")
    p_aud.add_argument("--max-fx-drift", type=float, default=None, help="Override max FX density drift (defaults to DNA)")
    p_aud.add_argument("--out", default=None, help="Optional output audit report JSON path")

    p_ver = sub.add_parser("verdict", help="Aggregate blind review scores with configurable circuit breaker")
    p_ver.add_argument("--scores", required=True, help="Scores JSON path with {'reviews': [...]}")
    p_ver.add_argument("--profile", default=None, help="Optional creator profile directory for QA policy thresholds")
    p_ver.add_argument("--dna-audit", default=None, help="Optional dna_audit.json whose P0 blockers force REJECT")
    p_ver.add_argument("--round", type=int, default=1, help="Current review round")
    p_ver.add_argument("--min-score", type=float, default=None, help="Override minimum passing score (defaults to DNA)")
    p_ver.add_argument("--max-rounds", type=int, default=None, help="Override max repair rounds (defaults to DNA)")
    p_ver.add_argument("--out", default=None, help="Optional output verdict JSON path")

    sub.add_parser("test", help="Run creator-qa-reviewer unit tests")

    args = parser.parse_args(argv)
    try:
        if args.command == "rubric":
            res = build_rubric(
                Path(args.profile),
                stage=args.stage,
                out_path=Path(args.out) if args.out else None,
            )
            _print_json(res["rubric"])
            return 0

        if args.command == "audit-dna":
            res = audit_dna_alignment(
                Path(args.profile),
                shotlist=_load_optional_json(args.shotlist),
                fx_plan=_load_optional_json(args.fx_plan),
                avatar_plan=_load_optional_json(args.avatar_plan),
                subtitle_qa=_load_optional_json(args.subtitle_qa),
                cover_spec=_load_optional_json(args.cover_spec),
                fx_insert_report=_load_optional_json(args.fx_insert_report),
                source_gates_report=_load_optional_json(args.source_gates_report),
                vertical_subtitle_spec=_load_optional_json(args.vertical_subtitle_spec),
                evidence_bundle=_load_optional_json(args.evidence_bundle),
                asset_manifest=_load_optional_json(args.asset_manifest),
                delivery_manifest=_load_optional_json(args.delivery_manifest),
                max_fx_ratio_drift=args.max_fx_drift, workbench=args.workbench,
                out_path=Path(args.out) if args.out else None,
            )
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "verdict":
            scores = json.loads(Path(args.scores).read_text(encoding="utf-8"))
            res = evaluate_verdict(
                scores,
                round_num=args.round,
                min_score=args.min_score,
                max_rounds=args.max_rounds,
                out_path=Path(args.out) if args.out else None,
                profile_dir=Path(args.profile) if args.profile else None,
                dna_audit=_load_optional_json(args.dna_audit),
            )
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
