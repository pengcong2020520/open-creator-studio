"""Command-line interface for creator-digital-human."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from engines.path_checks import protect_inputs
from .digital_human import (
    build_compose_overlay_command,
    pack_avatar_bundle,
    plan_avatar,
    verify_avatar_outputs,
)

ENGINE_ROOT = Path(__file__).resolve().parents[1]


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="avatar.sh",
        description="creator-digital-human: DNA-driven avatar planning, Colab packing, 6-gate QA & overlay.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_plan = sub.add_parser("plan", help="Plan restrained ~10%% avatar segments reading edit_grammar.json")
    p_plan.add_argument("--profile", required=True, help="Creator profile directory")
    p_plan.add_argument("--total-duration-sec", type=float, required=True, help="Total video duration in seconds")
    p_plan.add_argument("--shotlist", default=None, help="Optional shotlist.json path")
    p_plan.add_argument("--full-open-sec", type=float, default=None, help="Override fullscreen opening duration")
    p_plan.add_argument(
        "--open-mode",
        default="profile",
        choices=["profile", "hybrid_restrained", "circle_only", "none", "talking_head", "full_host", "custom"],
        help="Override opening mode",
    )
    p_plan.add_argument("--max-segment-sec", type=float, default=None, help="Optional single-pass master video length cap")
    p_plan.add_argument("--manual-circle", action="store_true", help="Explicitly request circle PIP segment")
    p_plan.add_argument("--enable-silent-listen", action="store_true", help="Explicitly enable silent listen segment")
    p_plan.add_argument("--out", required=True, help="Output avatar_plan.json path")

    p_pk = sub.add_parser("pack", help="Write 0-weight remote scripts, optional inputs.tar & AST-verified Colab Drive notebook")
    p_pk.add_argument("--plan", required=True, help="Input avatar_plan.json path")
    p_pk.add_argument("--out-dir", required=True, help="Output bundle directory")
    p_pk.add_argument("--inputs-dir", default=None, help="Optional directory of lightweight inputs (0 weights)")
    p_pk.add_argument("--drive-weight-candidates", default="", help="Optional comma-separated Drive candidate paths")
    p_pk.add_argument("--expected-unet-sha256", default="", help="Optional expected SHA-256 for Drive UNet weight")
    p_pk.add_argument("--drive-out-subdir", default="", help="Optional Google Drive MyDrive subdirectory for outputs")
    p_pk.add_argument("--drive-root", default=None, help="Optional Drive root directory")
    p_pk.add_argument("--fps", type=int, default=None, help="Override video FPS")
    p_pk.add_argument("--silence-gate-dbfs", type=float, default=None, help="Override silence gate dBFS threshold")
    p_pk.add_argument("--audio-shift-frames", type=int, default=None, help="Override audio shift frames")
    p_pk.add_argument("--it720-pad-frames", type=int, default=None, help="Override single-chunk tail pad frames")
    p_pk.add_argument("--max-segment-sec", type=float, default=None, help="Hard cap on round_corner segment duration")
    p_pk.add_argument("--master-nb-frames", type=int, default=None, help="Optional reference master frame count")

    p_ver = sub.add_parser("verify", help="Run 6 executable QA gates and emit repair_feedback.json")
    p_ver.add_argument("--plan", required=True, help="Avatar plan for this segment")
    p_ver.add_argument("--audio", required=True, help="Original segment WAV")
    p_ver.add_argument("--video", required=True, help="Rendered segment video")
    p_ver.add_argument("--metrics", required=True, help="Input QA metrics JSON")
    p_ver.add_argument("--profile", default=None, help="Optional creator profile directory")
    p_ver.add_argument("--thresholds-json", default=None, help="Optional JSON file overriding QA thresholds")
    p_ver.add_argument("--round", dest="round_num", type=int, default=1)
    p_ver.add_argument("--max-rounds", type=int, default=3)
    p_ver.add_argument("--out-feedback", default=None, help="Optional repair_feedback.json output path")

    p_ov = sub.add_parser("compose-overlay", help="Build deterministic ffmpeg overlay command for circle PIP")
    p_ov.add_argument("--base-video", required=True, help="Base main video path")
    p_ov.add_argument("--clip", default=None, help="Single avatar overlay video path")
    p_ov.add_argument("--manifest", default=None, help="Avatar manifest JSON path")
    p_ov.add_argument("--clip-duration-sec", type=float, default=None, help="Clip duration in seconds for dynamic fade-out")
    p_ov.add_argument("--out-mp4", required=True, help="Output composed MP4 path")
    p_ov.add_argument("--canvas-w", type=int, default=1920)
    p_ov.add_argument("--canvas-h", type=int, default=1080)
    p_ov.add_argument("--diameter-px", type=int, default=None, help="Override circle diameter (defaults to DNA avatar_policy)")
    p_ov.add_argument("--fade-sec", type=float, default=None, help="Override circle fade-out seconds (defaults to DNA)")
    p_ov.add_argument("--fps", type=int, default=None, help="Override overlay mask FPS")
    p_ov.add_argument("--profile", default=None, help="Optional creator profile directory")
    p_ov.add_argument("--src-w", type=int, default=None, help="Source avatar clip width for 1:1 square crop")
    p_ov.add_argument("--src-h", type=int, default=None, help="Source avatar clip height for 1:1 square crop")
    p_ov.add_argument("--start-sec", type=float, default=None, help="Timeline start offset in seconds")
    p_ov.add_argument("--dry-run", action="store_true", help="Emit command & filter graph without checking disk files")

    sub.add_parser("test", help="Run digital_human unit tests")

    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            plan = plan_avatar(
                Path(args.profile),
                total_duration_sec=args.total_duration_sec,
                shotlist_path=Path(args.shotlist) if args.shotlist else None,
                requested_full_open_sec=args.full_open_sec,
                request_manual_circle=args.manual_circle,
                enable_silent_listen=args.enable_silent_listen,
                open_mode=args.open_mode,
                max_segment_sec=args.max_segment_sec,
                out_path=Path(args.out),
            )
            _print_json({
                "ok": True,
                "out": str(Path(args.out).resolve()),
                "avatar_mode": plan["avatar_mode"],
                "avatar_ratio": plan["avatar_ratio"],
                "segment_count": len(plan["segments"]),
            })
            return 0

        if args.command == "pack":
            cands = [x.strip() for x in args.drive_weight_candidates.split(",") if x.strip()]
            res = pack_avatar_bundle(
                Path(args.plan),
                Path(args.out_dir),
                inputs_dir=Path(args.inputs_dir) if args.inputs_dir else None,
                drive_weight_candidates=cands or None,
                expected_unet_sha256=args.expected_unet_sha256,
                drive_out_subdir=args.drive_out_subdir,
                max_segment_sec=args.max_segment_sec,
                master_nb_frames=args.master_nb_frames,
                fps=args.fps,
                silence_gate_dbfs=args.silence_gate_dbfs,
                audio_shift_frames=args.audio_shift_frames,
                it720_pad_frames=args.it720_pad_frames,
                drive_root=args.drive_root,
            )
            _print_json(res)
            return 0

        if args.command == "verify":
            m = json.loads(Path(args.metrics).read_text(encoding="utf-8"))
            thr = json.loads(Path(args.thresholds_json).read_text(encoding="utf-8")) if args.thresholds_json else None
            res = verify_avatar_outputs(
                m,
                round_num=args.round_num,
                max_rounds=args.max_rounds,
                profile_dir=Path(args.profile) if args.profile else None,
                thresholds=thr,
                plan_path=Path(args.plan), audio_path=Path(args.audio), video_path=Path(args.video),
            )
            if args.out_feedback:
                fp = Path(args.out_feedback)
                protect_inputs([fp], [Path(p) for p in (args.plan, args.audio, args.video, args.metrics, args.thresholds_json) if p],
                               readonly_dirs=[Path(args.profile)] if args.profile else [])
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text(json.dumps(res["repair_feedback"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "compose-overlay":
            res = build_compose_overlay_command(
                Path(args.base_video),
                manifest_path=Path(args.manifest) if args.manifest else None,
                out_mp4=Path(args.out_mp4),
                clip_path=Path(args.clip) if args.clip else None,
                clip_duration_sec=args.clip_duration_sec,
                canvas_w=args.canvas_w,
                canvas_h=args.canvas_h,
                diameter_px=args.diameter_px,
                fade_sec=args.fade_sec,
                dry_run=bool(args.dry_run),
                profile_dir=Path(args.profile) if args.profile else None,
                src_w=args.src_w,
                src_h=args.src_h,
                start_sec=args.start_sec,
                fps=args.fps,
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
