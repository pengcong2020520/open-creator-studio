"""Unit tests for engines/digital_human (v2.3 restrained ratio, 87f pad, 6 gates, AST notebook)."""
from __future__ import annotations

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.digital_human.src.digital_human import (
    build_compose_overlay_command,
    pack_avatar_bundle,
    plan_avatar,
    prepare_padded_speech_for_it720,
    verify_avatar_outputs,
)


class TestDigitalHuman(unittest.TestCase):
    def test_warm_paper_allows_restrained_10pct_and_rejects_oversize(self) -> None:
        prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        plan = plan_avatar(prof, total_duration_sec=120.0)
        self.assertEqual(plan["avatar_mode"], "hybrid_restrained")
        self.assertLessEqual(plan["avatar_ratio"], 0.15)
        self.assertFalse(plan["silent_listen_enabled"])
        self.assertEqual(plan["segments"][0]["role"], "full_open")
        self.assertEqual(plan["segments"][0]["pad_to_frames"], 87)

        with self.assertRaisesRegex(ValueError, "E_FULL_OPEN_TOO_LONG"):
            plan_avatar(prof, total_duration_sec=120.0, requested_full_open_sec=5.0)

        with self.assertRaisesRegex(ValueError, "E_SILENT_LISTEN_DISABLED"):
            plan_avatar(prof, total_duration_sec=120.0, enable_silent_listen=True)

    def test_dark_minimal_none_mode_outputs_empty_and_blocks_manual(self) -> None:
        prof = REPO_ROOT / "community-profiles" / "geek-dark-minimal"
        plan = plan_avatar(prof, total_duration_sec=120.0)
        self.assertEqual(plan["avatar_mode"], "none")
        self.assertEqual(plan["segments"], [])
        self.assertEqual(plan["avatar_ratio"], 0.0)

        with self.assertRaisesRegex(ValueError, "E_AVATAR_DISABLED_IN_PROFILE"):
            plan_avatar(prof, total_duration_sec=120.0, request_manual_circle=True)

    def test_it720_87f_padding_math(self) -> None:
        short = prepare_padded_speech_for_it720(2.5, fps=25)
        self.assertTrue(short["needs_pad"])
        self.assertEqual(short["orig_frames"], 63)
        self.assertEqual(short["padded_frames"], 87)
        self.assertAlmostEqual(short["trim_back_sec"], 2.5)

        long_seg = prepare_padded_speech_for_it720(4.0, fps=25)
        self.assertFalse(long_seg["needs_pad"])
        self.assertEqual(long_seg["padded_frames"], 100)

    def test_pack_bundle_ast_and_zero_banned_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            plan_fp = td / "avatar_plan.json"
            plan_avatar(REPO_ROOT / "community-profiles" / "tech-warm-paper", 120.0, out_path=plan_fp)
            res = pack_avatar_bundle(plan_fp, td / "bundle")
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["remote_scripts"]), 4)
            nb = json.loads(Path(res["notebook_path"]).read_text(encoding="utf-8"))
            all_code = ""
            for c in nb["cells"]:
                src = "".join(c["source"])
                ast.parse(src)
                all_code += "\n" + src
            self.assertNotIn("files.download(", all_code)
            self.assertNotIn("cv2.addWeighted", all_code)
            self.assertIn("drive.flush_and_unmount()", all_code)
            self.assertIn("runtime.unassign()", all_code)
            self.assertIn("fixed_closed_ref", all_code)

    def test_verify_six_gates_and_circuit_breaker(self) -> None:
        good = verify_avatar_outputs({
            "audio_sha256": "abc123",
            "duration_delta_sec": 0.02,
            "iod_ratio": 0.18,
            "pause_mar_p95": 0.07,
            "silence_leaks": 0,
            "av_lag_frames": 0,
            "fps": 25,
            "height_px": 704,
        })
        self.assertTrue(good["ok"])

        bad = verify_avatar_outputs({
            "audio_sha256": "",
            "iod_ratio": 0.31,
            "pause_mar_p95": 0.25,
            "silence_leaks": 3,
            "av_lag_frames": 2,
            "fps": 30,
            "height_px": 480,
        }, round_num=3, max_rounds=3)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["defect_count"], 6)
        self.assertTrue(bad["repair_feedback"]["tripped_circuit_breaker"])

    def test_compose_overlay_non_1080p_clamping(self) -> None:
        ov = build_compose_overlay_command(Path("base.mp4"), Path("av.mp4"), Path("out.mp4"), canvas_w=720, canvas_h=1280)
        self.assertTrue(ov["ok"])
        self.assertLessEqual(ov["circle_diameter_px"], 360)
        self.assertIn("-c:a", ov["command"])
        self.assertIn("copy", ov["command"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
