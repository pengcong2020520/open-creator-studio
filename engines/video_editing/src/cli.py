"""Command-line interface for creator-video-editing."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from .editing import (
    audit_cover,
    audit_real_media_and_variety_gate,
    audit_source_visual_gates,
    build_fx_plan,
    build_master_plan,
    verify_master,
    build_theme_tokens,
    package_delivery,
    subtitle_lint_and_emit,
)
from .fx_engine import generate_fx_assets, insert_fx_into_video

ENGINE_ROOT = Path(__file__).resolve().parents[1]


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="edit.sh",
        description="creator-video-editing: concise subtitle QA, theme tokens, cover audit, master plan & delivery.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sub = sub.add_parser("subtitle-lint", help="Run concise subtitle hard gate & emit clean .srt + subtitle_qa.json")
    p_sub.add_argument("--input", required=True, help="JSON list or {'beats': [...]} object of subtitle entries")
    p_sub.add_argument("--profile", default=None, help="Optional creator profile directory")
    p_sub.add_argument("--min-chars", type=int, default=None, help="Override minimum chars per line")
    p_sub.add_argument("--max-chars", type=int, default=None, help="Override maximum chars per line")
    p_sub.add_argument("--language", default=None, help="Optional locale override (e.g. zh-CN, en-US)")
    p_sub.add_argument("--double-bottom", action="store_true", help="Flag presence of a second bottom subtitle layer")
    p_sub.add_argument("--auto-clean", action="store_true", help="Automatically strip filler words instead of failing")
    p_sub.add_argument("--out-srt", default=None, help="Output .srt path")
    p_sub.add_argument("--out-qa", default=None, help="Output subtitle_qa.json path")

    p_tok = sub.add_parser("theme-tokens", help="Export dual-theme CSS/JSON tokens & underline pixel rules")
    p_tok.add_argument("--profile", required=True, help="Creator profile directory")
    p_tok.add_argument("--out-json", default=None)
    p_tok.add_argument("--out-css", default=None)

    p_fx = sub.add_parser("fx-plan", help="Emit DNA-driven per-shot motion/FX recipes & density budget check")
    p_fx.add_argument("--profile", required=True, help="Creator profile directory")
    p_fx.add_argument("--shotlist", required=True, help="Input shotlist.json path")
    p_fx.add_argument("--shotcraft-lib", default=None, help="Optional video-shotcraft gallery/api/library.json path")
    p_fx.add_argument("--max-ratio-drift", type=float, default=None, help="Override FX density drift threshold")
    p_fx.add_argument("--width", type=int, default=1920)
    p_fx.add_argument("--height", type=int, default=1080)
    p_fx.add_argument("--fps", type=int, default=25)
    p_fx.add_argument("--asset-manifest", default=None, help="Optional asset_manifest.json resolving P0 gaps")
    p_fx.add_argument("--out", default=None, help="Output fx_plan.json path")

    p_fxg = sub.add_parser("fx-generate", help="Generate transparent RGBA FX overlay clips (native or remotion-shotcraft adapter)")
    p_fxg.add_argument("--profile", required=True, help="Creator profile directory")
    p_fxg.add_argument("--fx-plan", required=True, help="Input fx_plan.json path")
    p_fxg.add_argument("--out-dir", required=True, help="Output directory for FX clips, SFX & fx_manifest.json")
    p_fxg.add_argument("--backend", default="native", choices=["native", "remotion-shotcraft"])
    p_fxg.add_argument("--shotcraft-dir", default=None, help="Read-only video-shotcraft directory for remotion-shotcraft backend")
    p_fxg.add_argument("--fallback-native", action="store_true", help="Fallback to native renderer if Shotcraft node_modules missing")
    p_fxg.add_argument("--width", type=int, default=1920)
    p_fxg.add_argument("--height", type=int, default=1080)
    p_fxg.add_argument("--fps", type=int, default=25)
    p_fxg.add_argument("--batch-index", type=int, help="Render only this 1-based budget batch")
    p_fxg.add_argument("--resume", action="store_true", help="Render the first unfinished batch after validating cached clips")
    p_fxg.add_argument("--render-sfx", action="store_true", help="Synthesize gentle local SFX WAV assets")

    p_fxi = sub.add_parser("fx-insert", help="Composite rendered FX overlays & optional SFX onto base video timeline")
    p_fxi.add_argument("--base-video", required=True, help="Input base video MP4")
    p_fxi.add_argument("--fx-manifest", required=True, help="Input fx_manifest.json path")
    p_fxi.add_argument("--out-video", required=True, help="Output composited MP4 path")
    p_fxi.add_argument("--out-report", required=True, help="Output fx_insert_report.json path")
    p_fxi.add_argument("--mix-sfx", action="store_true", help="Mix synthesized SFX WAVs at FX timestamps")
    p_fxi.add_argument("--sfx-volume", type=float, default=None, help="Override SFX mix volume gain")
    p_fxi.add_argument("--plan-only", action="store_true", help="Validate & emit ffmpeg command without executing")
    p_fxi.add_argument("--profile", default=None, help="Optional creator profile directory")

    p_cov = sub.add_parser("cover-audit", help="Validate cover spec against contrast/face/keyword/compliance gates")
    p_cov.add_argument("--spec", required=True, help="Cover spec JSON path")
    p_cov.add_argument("--profile", required=True, help="Creator profile directory")
    p_cov.add_argument("--platform", default=None, help="Optional target platform slug")

    p_sg = sub.add_parser("audit-source-gates", help="Run DNA-driven Gate 3B (left stripe) & Gate 3C (max zoom/contain) on TSX/CSS sources")
    p_sg.add_argument("--source-dir", required=True, help="Source directory to scan")
    p_sg.add_argument("--profile", required=True, help="Creator profile directory")
    p_sg.add_argument("--shotlist", default=None, help="Optional shotlist.json to also evaluate real_media_and_variety_gate")
    p_sg.add_argument("--asset-manifest", default=None, help="Optional asset_manifest.json resolving P0 gaps")
    p_sg.add_argument("--out", default=None, help="Optional JSON report path")

    p_rm = sub.add_parser("real-media-gate", help="Run Opt-In real-media authenticity, medium variety & P0 gap block gate")
    p_rm.add_argument("--workbench", action="store_true", help="Check recording claims without style quotas")
    p_rm.add_argument("--profile", required=True, help="Creator profile directory")
    p_rm.add_argument("--shotlist", required=True, help="Input shotlist.json path")
    p_rm.add_argument("--asset-manifest", default=None, help="Optional asset_manifest.json resolving P0 gaps")
    p_rm.add_argument("--out", default=None, help="Optional JSON report path")

    p_mp = sub.add_parser("master-plan", help="Plan profile-selected ffmpeg masters and a paginated QA pack")
    p_mp.add_argument("--workbench", action="store_true", help="Plan one mix for one platform")
    p_mp.add_argument("--profile", required=True, help="Creator profile directory")
    p_mp.add_argument("--base-video", required=True)
    p_mp.add_argument("--voice-wav", required=True)
    p_mp.add_argument("--bgm-wav", default=None)
    p_mp.add_argument("--platform", default=None, help="Target platform slug (defaults to first platform in channel_dna)")
    p_mp.add_argument("--lufs", type=float, default=None, help="Override target LUFS (defaults to DNA)")
    p_mp.add_argument("--true-peak", type=float, default=None, help="Override true peak dBTP (defaults to DNA)")
    p_mp.add_argument("--shotlist", default=None, help="Required for profiles that block rendering with P0 asset gaps")
    p_mp.add_argument("--asset-manifest", default=None, help="Optional asset_manifest.json resolving P0 gaps")
    p_mp.add_argument("--out-dir", required=True)

    p_verify = sub.add_parser("verify-master", help="Measure encoded streams, loudness and review sheets")
    p_verify.add_argument("--plan", required=True)
    p_del = sub.add_parser("package-delivery", help="Generate delivery_manifest.json and clean publish_copy.md")
    p_del.add_argument("--profile", required=True, help="Creator profile directory")
    p_del.add_argument("--title", required=True)
    p_del.add_argument("--summary", required=True)
    p_del.add_argument("--chapters-json", default=None, help="Optional JSON file of [{time, label}]")
    p_del.add_argument("--out-dir", required=True)
    p_del.add_argument("--master-plan", help="Verify encoded masters before including them in the delivery")
    p_del.add_argument("--dedicated-assets", help="JSON map of platform to sanitized asset paths")

    sub.add_parser("test", help="Run video_editing unit tests")

    args = parser.parse_args(argv)
    try:
        if args.command == "subtitle-lint":
            entries = json.loads(Path(args.input).read_text(encoding="utf-8"))
            res = subtitle_lint_and_emit(
                entries,
                profile_dir=Path(args.profile) if args.profile else None,
                double_bottom_caption=args.double_bottom,
                auto_clean=args.auto_clean,
                out_srt=Path(args.out_srt) if args.out_srt else None,
                out_qa=Path(args.out_qa) if args.out_qa else None,
                min_chars=args.min_chars,
                max_chars=args.max_chars,
                language=args.language,
            )
            _print_json(res["qa"])
            return 0 if res["ok"] else 1

        if args.command == "theme-tokens":
            res = build_theme_tokens(
                Path(args.profile),
                out_json=Path(args.out_json) if args.out_json else None,
                out_css=Path(args.out_css) if args.out_css else None,
            )
            _print_json(res["tokens"])
            return 0

        if args.command == "fx-plan":
            sl = json.loads(Path(args.shotlist).read_text(encoding="utf-8"))
            am = json.loads(Path(args.asset_manifest).read_text(encoding="utf-8")) if args.asset_manifest else None
            res = build_fx_plan(
                Path(args.profile),
                sl,
                out_path=Path(args.out) if args.out else None,
                max_ratio_drift=args.max_ratio_drift,
                shotcraft_lib=Path(args.shotcraft_lib) if args.shotcraft_lib else None,
                canvas_width=args.width,
                canvas_height=args.height,
                fps=args.fps,
                asset_manifest=am,
            )
            _print_json(res["plan"])
            return 0

        if args.command == "fx-generate":
            fp = json.loads(Path(args.fx_plan).read_text(encoding="utf-8"))
            res = generate_fx_assets(
                Path(args.profile),
                fp,
                Path(args.out_dir),
                backend=args.backend,
                shotcraft_dir=Path(args.shotcraft_dir) if args.shotcraft_dir else None,
                width=args.width,
                height=args.height,
                fps=args.fps,
                render_sfx=args.render_sfx,
                fallback_native=args.fallback_native,
                batch_index=args.batch_index,
                resume=args.resume,
            )
            _print_json(res["manifest"])
            return 0

        if args.command == "fx-insert":
            from engines.path_checks import protect_inputs
            protect_inputs([Path(args.out_video), Path(args.out_report)], [Path(args.fx_manifest)])
            mf = json.loads(Path(args.fx_manifest).read_text(encoding="utf-8"))
            res = insert_fx_into_video(
                Path(args.base_video),
                mf,
                Path(args.out_video),
                Path(args.out_report),
                mix_sfx=args.mix_sfx,
                plan_only=args.plan_only,
                profile_dir=Path(args.profile) if args.profile else None,
                sfx_volume=args.sfx_volume,
            )
            _print_json(res["report"])
            return 0 if res["ok"] else 1

        if args.command == "cover-audit":
            spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
            res = audit_cover(spec, Path(args.profile), platform=args.platform)
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "audit-source-gates":
            sl = json.loads(Path(args.shotlist).read_text(encoding="utf-8")) if args.shotlist else None
            am = json.loads(Path(args.asset_manifest).read_text(encoding="utf-8")) if args.asset_manifest else None
            res = audit_source_visual_gates(
                Path(args.source_dir),
                profile_dir=Path(args.profile),
                shotlist=sl,
                asset_manifest=am,
            )
            if args.out:
                out_fp = Path(args.out).resolve()
                out_fp.parent.mkdir(parents=True, exist_ok=True)
                out_fp.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "real-media-gate":
            sl = json.loads(Path(args.shotlist).read_text(encoding="utf-8"))
            am = json.loads(Path(args.asset_manifest).read_text(encoding="utf-8")) if args.asset_manifest else None
            res = audit_real_media_and_variety_gate(
                sl, workbench=args.workbench,
                profile_dir=Path(args.profile),
                asset_manifest=am,
            )
            if args.out:
                out_fp = Path(args.out).resolve()
                out_fp.parent.mkdir(parents=True, exist_ok=True)
                out_fp.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "master-plan":
            sl = json.loads(Path(args.shotlist).read_text(encoding="utf-8")) if args.shotlist else None
            am = json.loads(Path(args.asset_manifest).read_text(encoding="utf-8")) if args.asset_manifest else None
            res = build_master_plan(
                Path(args.profile),
                Path(args.base_video),
                Path(args.voice_wav),
                Path(args.bgm_wav) if args.bgm_wav else None,
                Path(args.out_dir),
                platform=args.platform,
                target_lufs=args.lufs,
                true_peak_dbtp=args.true_peak, workbench=args.workbench,
                shotlist=sl,
                asset_manifest=am,
            )
            _print_json({"ok": True, "plan_path": res["plan_path"]})
            return 0

        if args.command == "verify-master":
            result = verify_master(json.loads(Path(args.plan).read_text(encoding="utf-8")))
            _print_json(result)
            return 0 if result["ok"] else 1

        if args.command == "package-delivery":
            chapters = (
                json.loads(Path(args.chapters_json).read_text(encoding="utf-8"))
                if args.chapters_json
                else []
            )
            res = package_delivery(
                Path(args.profile),
                title=args.title,
                chapters=chapters,
                master_plan=json.loads(Path(args.master_plan).read_text(encoding="utf-8")) if args.master_plan else None,
                dedicated_assets=json.loads(Path(args.dedicated_assets).read_text(encoding="utf-8")) if args.dedicated_assets else None,
                summary=args.summary,
                out_dir=Path(args.out_dir),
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
