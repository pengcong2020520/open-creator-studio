"""Command-line interface for creator-voice-tts."""
from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path
from typing import List, Optional

from .audio_ops import audit_wav, overlap_stitch
from .normalizer import normalize_script_to_plan
from .pace import pace_plan_from_files
from .render_cmd import build_render_command

ENGINE_ROOT = Path(__file__).resolve().parents[1]


def _print_json(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="voice.sh",
        description="creator-voice-tts: v2.6 text normalization, anti-boost pacing, room-tone stitching & audit.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_norm = sub.add_parser("normalize", help="Normalize clean text with lexicon boundaries & v2.6 spoken_unit_len")
    p_norm.add_argument("--script", required=True, help="Clean spoken text file (0 【...】 residue)")
    p_norm.add_argument("--profile", default=None, help="Optional creator profile directory")
    p_norm.add_argument("--out", required=True, help="Output tts_plan.json path")

    p_pace = sub.add_parser("pace-plan", help="Build v2.6 pace plan with overspeed anti-boost lock (tempo <= 1.00)")
    p_pace.add_argument("--plan", required=True, help="Input tts_plan.json path")
    p_pace.add_argument("--observed", default=None, help="Optional observed per-beat rates JSON")
    p_pace.add_argument("--out", default=None, help="Optional output pace_plan.json path")

    p_st = sub.add_parser("stitch", help="Room-tone tail repair + equal-power crossfade WAV stitcher")
    p_st.add_argument("--wavs", nargs="+", required=True, help="Input beat WAV files in order")
    p_st.add_argument("--beat-ids", nargs="+", help="Ordered beat IDs when WAV stems differ from the plan")
    p_st.add_argument("--gaps-ms", default="", help="Optional comma-separated inter-beat gap ms")
    p_st.add_argument("--out-wav", required=True, help="Output stitched WAV path")
    p_st.add_argument("--out-manifest", default=None, help="Optional output audio_manifest.json path")
    p_st.add_argument("--plan", default=None, help="Optional tts_plan.json to populate display text & default gaps")
    p_st.add_argument("--xfade-ms", type=float, default=None)
    p_st.add_argument("--floor-dbfs", type=float, default=None)

    p_aud = sub.add_parser("audit", help="Pure-stdlib WAV audit (clipping, hot/dead tail, FFT tilt span, pace gates)")
    p_aud.add_argument("--wav", required=True, help="Input WAV path")
    p_aud.add_argument("--pace-plan", default=None, help="Optional pace_plan.json path")
    p_aud.add_argument("--manifest", help="Stitched audio manifest with measured sentence boundaries")
    p_aud.add_argument("--audit-config", default=None, help="Optional JSON overriding acoustic audit thresholds")

    p_rc = sub.add_parser("render-cmd", help="Emit reproducible local Qwen3-TTS render command (L0/L1/L2)")
    p_rc.add_argument("--plan", required=True, help="Input tts_plan.json path")
    p_rc.add_argument("--out-dir", required=True, help="Output directory for synthesis")
    p_rc.add_argument("--tier", default="L0", choices=["L0", "L1", "L2"])
    p_rc.add_argument("--profile", default=None, help="Optional creator profile directory")
    p_rc.add_argument("--dry-run-wav", default=None, help="Optional path to generate synthetic offline test WAV")

    sub.add_parser("test", help="Run voice_tts unit tests")

    args = parser.parse_args(argv)
    try:
        if args.command == "normalize":
            raw = Path(args.script).read_text(encoding="utf-8")
            plan = normalize_script_to_plan(
                raw,
                profile_dir=Path(args.profile) if args.profile else None,
                out_path=Path(args.out),
            )
            _print_json({
                "ok": True,
                "out": str(Path(args.out).resolve()),
                "beat_count": plan["beat_count"],
                "total_spoken_units": plan["total_spoken_units"],
                "lexicon_rules_applied_count": plan["lexicon_rules_applied_count"],
            })
            return 0

        if args.command == "pace-plan":
            res = pace_plan_from_files(
                Path(args.plan),
                observed_json=Path(args.observed) if args.observed else None,
                out_path=Path(args.out) if args.out else None,
            )
            _print_json(res)
            return 0 if res["gates_ok"] else 1

        if args.command == "stitch":
            gaps = [int(x.strip()) for x in args.gaps_ms.split(",") if x.strip()]
            res = overlap_stitch(
                [Path(w) for w in args.wavs],
                gaps_ms=gaps,
                beat_ids=args.beat_ids,
                out_wav=Path(args.out_wav),
                manifest_path=Path(args.out_manifest) if args.out_manifest else None,
                xfade_ms=args.xfade_ms,
                floor_dbfs=args.floor_dbfs,
                plan_path=Path(args.plan) if args.plan else None,
            )
            _print_json({"ok": res["ok"], "out_wav": res["out_wav"], "beat_count": len(res["manifest"]["beats"]),
                         "pause_checks": res["manifest"]["pause_checks"]})
            return 0 if res["ok"] else 1

        if args.command == "audit":
            acfg = json.loads(Path(args.audit_config).read_text(encoding="utf-8")) if args.audit_config else None
            res = audit_wav(Path(args.wav), pace_plan_path=Path(args.pace_plan) if args.pace_plan else None,
                            audit_config=acfg, manifest_path=Path(args.manifest) if args.manifest else None)
            _print_json(res)
            return 0 if res["ok"] else 1

        if args.command == "render-cmd":
            res = build_render_command(
                Path(args.plan),
                Path(args.out_dir),
                tier=args.tier,
                profile_dir=Path(args.profile) if args.profile else None,
                dry_run_wav=Path(args.dry_run_wav) if args.dry_run_wav else None,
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
