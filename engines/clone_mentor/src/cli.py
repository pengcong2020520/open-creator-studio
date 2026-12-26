"""Command-line interface for creator-clone-mentor."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from .cue_card import generate_cue_card, render_cue_card_markdown
from .eval_report import eval_report_from_file, render_eval_markdown
from .guide import build_guide, render_guide_markdown
from .media_audit import audit_file
from .train_packer import write_training_notebook

REPO_ROOT = Path(__file__).resolve().parents[3]


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mentor.sh",
        description="creator-clone-mentor: preflight guide, one-take cue card, media audit, Colab packer & eval report.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_guide = sub.add_parser("guide", help="Generate preflight shooting/recording checklist for L0/L1/L2 tier")
    p_guide.add_argument("--tier", default="L1", choices=["L0", "L1", "L2"])
    p_guide.add_argument("--format", default="json", choices=["json", "md"])
    p_guide.add_argument("--language", default=None, help="Optional language tag (e.g. zh-CN, en-US)")
    p_guide.add_argument("--no-reuse-guide", action="store_true")
    p_guide.add_argument("--out", default=None, help="Optional file path to save output")

    p_cue = sub.add_parser("cue-card", help="Generate customized 15-minute 'one take, two uses' teleprompter cue card")
    p_cue.add_argument("--domain-terms", default="", help="Comma-separated industry terms to weave into sentences")
    p_cue.add_argument("--profile", default=None, help="Optional creator profile directory to read public/voice_lexicon.json & DNA")
    p_cue.add_argument("--lexicon", default=None, help="Optional explicit path to voice_lexicon.json")
    p_cue.add_argument("--creator-label", default=None, help="Label printed on cue card header (defaults to profile display_name)")
    p_cue.add_argument("--language", default=None, help="Optional language tag (defaults to profile.json language)")
    p_cue.add_argument("--no-listening", action="store_true", help="Omit optional 2-minute closed-mouth listening section")
    p_cue.add_argument("--format", default="md", choices=["json", "md"])
    p_cue.add_argument("--out", default=None, help="Optional file path to save output")

    p_aud = sub.add_parser("audit", help="Audit metrics JSON, WAV, or video file and emit actionable rework advice")
    p_aud.add_argument("--input", required=True, help="Path to metrics .json, .wav, or video file")
    p_aud.add_argument("--mode", default="auto", choices=["auto", "wav", "video"])
    p_aud.add_argument("--listening", action="store_true", help="Apply closed-mouth listening clip thresholds")
    p_aud.add_argument("--thresholds-json", default=None, help="Optional JSON file overriding default audit thresholds")

    p_pk = sub.add_parser("pack-train", help="Generate Drive-persistent Colab training Notebook (.ipynb)")
    p_pk.add_argument("--out", required=True, help="Output .ipynb path")
    p_pk.add_argument("--mode", default="both", choices=["tts", "avatar", "both", "tts_qwen3", "dh_musetalk15"])
    p_pk.add_argument("--gpu", default="L4", help="GPU profile key defined in train_recipes.json (e.g. L4, A100-40G, A100-80G)")
    p_pk.add_argument("--recipe", default=None, help="Recipe name or path to custom train_recipes.json")
    p_pk.add_argument("--drive-mount-root", default=None, help="Optional cloud drive mount root")
    p_pk.add_argument("--archive-name", default="creator_dataset.tar")
    p_pk.add_argument("--expected-sha256", default="REPLACE_WITH_DATASET_SHA256")
    p_pk.add_argument("--drive-subdir", default="open_creator_studio_runs")
    p_pk.add_argument("--silent-ratio", type=float, default=0.125)
    p_pk.add_argument("--no-auto-unassign", action="store_true", help="Keep Colab runtime alive after final flush")

    p_ev = sub.add_parser("eval-report", help="Render evaluation acceptance report from metrics JSON")
    p_ev.add_argument("--mode", choices=["tts", "avatar", "both"], help="Require these metric groups")
    p_ev.add_argument("--input", required=True, help="Evaluation metrics JSON path")
    p_ev.add_argument("--thresholds-json", default=None, help="Optional JSON file overriding default evaluation thresholds")
    p_ev.add_argument("--format", default="json", choices=["json", "md"])

    sub.add_parser("test", help="Run clone_mentor tests via repository test suite")

    args = parser.parse_args(argv)

    try:
        if args.command == "guide":
            g = build_guide(
                tier=args.tier,
                include_reuse_guide=not args.no_reuse_guide,
                language=args.language,
            )
            rendered = render_guide_markdown(g) if args.format == "md" else json.dumps(g, ensure_ascii=False, indent=2) + "\n"
            if args.out:
                out_p = Path(args.out).resolve()
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(rendered, encoding="utf-8")
                _print_json({"ok": True, "out_path": str(out_p), "tier": args.tier})
            else:
                print(rendered, end="")
            return 0

        if args.command == "cue-card":
            terms = [x.strip() for x in args.domain_terms.split(",") if x.strip()]
            card = generate_cue_card(
                domain_terms=terms,
                include_listening=not args.no_listening,
                creator_label=args.creator_label,
                profile_dir=Path(args.profile) if args.profile else None,
                lexicon_path=Path(args.lexicon) if args.lexicon else None,
                language=args.language,
            )
            output = render_cue_card_markdown(card) if args.format == "md" else json.dumps(card, ensure_ascii=False, indent=2) + "\n"
            if args.out:
                out_p = Path(args.out).resolve()
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(output, encoding="utf-8")
                _print_json({"ok": True, "out_path": str(out_p), "domain_terms_injected": card["domain_terms_injected"]})
            else:
                print(output, end="")
            return 0

        if args.command == "audit":
            res = audit_file(
                Path(args.input),
                mode=args.mode,
                is_listening_clip=args.listening,
                thresholds_json=Path(args.thresholds_json) if args.thresholds_json else None,
            )
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "pack-train":
            res = write_training_notebook(
                Path(args.out),
                mode=args.mode,
                gpu_profile=args.gpu,
                archive_name=args.archive_name,
                expected_sha256=args.expected_sha256,
                drive_subdir=args.drive_subdir,
                silent_ratio=args.silent_ratio,
                auto_unassign_after_done=not args.no_auto_unassign,
                recipe=args.recipe,
                drive_mount_root=args.drive_mount_root,
            )
            _print_json(res)
            return 0

        if args.command == "eval-report":
            rep = eval_report_from_file(
                Path(args.input), mode=args.mode,
                thresholds_json=Path(args.thresholds_json) if args.thresholds_json else None,
            )
            if args.format == "md":
                print(render_eval_markdown(rep), end="")
            else:
                _print_json(rep)
            return 0 if rep["ok"] else 1

        if args.command == "test":
            loader = unittest.TestLoader()
            suite = loader.discover(str(REPO_ROOT / "tests"), pattern="test_phase1_studio.py")
            filtered = unittest.TestSuite()
            for group in suite:
                for sub_group in group:
                    if "CloneMentor" in str(sub_group):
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
