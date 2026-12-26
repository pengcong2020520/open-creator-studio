"""Unit tests for engines/digital_human (v2.3 restrained ratio, 87f pad, 6 gates, AST notebook)."""
from __future__ import annotations

import ast
import importlib.util
import json
import math
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.digital_human.src.digital_human import (
    build_compose_overlay_command,
    compute_face_centered_square_crop,
    pack_avatar_bundle,
    plan_avatar,
    prepare_padded_speech_for_it720,
    verify_avatar_outputs,
)

from tests.avatar_fixtures import make_inputs, measured_segment

SCHEMA_PATH = REPO_ROOT / "engines" / "digital_human" / "schema" / "avatar_plan.schema.json"
AVATAR_SH = REPO_ROOT / "engines" / "digital_human" / "avatar.sh"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_test_wav(path: Path, segments: list[tuple[float, float]], sr: int = 16000) -> None:
    """Write 16-bit mono WAV from list of (duration_sec, amplitude)."""
    frames = bytearray()
    for dur, amp in segments:
        n = int(round(dur * sr))
        for i in range(n):
            v = amp * math.sin(2.0 * math.pi * 220.0 * (i / sr)) if amp > 0 else 0.0
            iv = max(-32768, min(32767, int(v * 32767)))
            frames.extend(struct.pack("<h", iv))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(bytes(frames))


def _assert_matches_avatar_plan_schema(tc: unittest.TestCase, plan: dict) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    props = set(schema["properties"].keys())
    required = set(schema["required"])
    keys = set(plan.keys())
    tc.assertTrue(required.issubset(keys), f"Missing required keys: {required - keys}")
    tc.assertEqual(keys - props, set(), f"Unexpected extra keys (additionalProperties=false): {keys - props}")
    tc.assertIsInstance(plan.get("registry_loaded"), bool)


class TestDigitalHuman(unittest.TestCase):
    def test_warm_paper_allows_restrained_10pct_and_rejects_oversize(self) -> None:
        prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        plan = plan_avatar(prof, total_duration_sec=120.0)
        _assert_matches_avatar_plan_schema(self, plan)
        self.assertEqual(plan["avatar_mode"], "hybrid_restrained")
        self.assertLessEqual(plan["avatar_ratio"], 0.15)
        self.assertFalse(plan["silent_listen_enabled"])
        self.assertEqual(plan["segments"][0]["role"], "full_open")
        self.assertEqual(plan["segments"][0]["pad_to_frames"], 87)

        with self.assertRaisesRegex(ValueError, "E_FULL_OPEN_TOO_LONG"):
            plan_avatar(prof, total_duration_sec=120.0, requested_full_open_sec=5.0)

        with self.assertRaisesRegex(ValueError, "E_SILENT_LISTEN_DISABLED"):
            plan_avatar(prof, total_duration_sec=120.0, enable_silent_listen=True)

    def test_shotlist_silent_listen_disabled_and_manual_circle(self) -> None:
        prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            sl_bad = td / "sl_bad.json"
            sl_bad.write_text(json.dumps({
                "shots": [{"shot_id": "S01", "t_start": 0.0, "t_end": 3.0, "avatar_role": "silent_listen"}]
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "E_SILENT_LISTEN_DISABLED"):
                plan_avatar(prof, total_duration_sec=100.0, shotlist_path=sl_bad)

            sl_ok = td / "sl_ok.json"
            sl_ok.write_text(json.dumps({
                "shots": [{"shot_id": "S01", "t_start": 0.0, "t_end": 2.5, "avatar_role": "full_open", "avatar_sec": 2.5}]
            }), encoding="utf-8")
            plan = plan_avatar(prof, total_duration_sec=100.0, shotlist_path=sl_ok, request_manual_circle=True)
            roles = [s["role"] for s in plan["segments"]]
            self.assertIn("full_open", roles)
            self.assertIn("round_corner", roles)
            _assert_matches_avatar_plan_schema(self, plan)

    def test_dark_minimal_none_mode_outputs_empty_and_blocks_manual(self) -> None:
        prof = REPO_ROOT / "community-profiles" / "geek-dark-minimal"
        plan = plan_avatar(prof, total_duration_sec=120.0)
        _assert_matches_avatar_plan_schema(self, plan)
        self.assertEqual(plan["avatar_mode"], "none")
        self.assertEqual(plan["segments"], [])
        self.assertEqual(plan["avatar_ratio"], 0.0)

        with self.assertRaisesRegex(ValueError, "E_AVATAR_DISABLED_IN_PROFILE"):
            plan_avatar(prof, total_duration_sec=120.0, request_manual_circle=True)

        with self.assertRaisesRegex(ValueError, "E_AVATAR_DISABLED_IN_PROFILE"):
            plan_avatar(prof, total_duration_sec=120.0, open_mode="circle_only")

    def test_circle_only_l4_distributes_3_segments_and_skips_it720_in_pack(self) -> None:
        prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        plan = plan_avatar(prof, total_duration_sec=340.0, open_mode="circle_only")
        _assert_matches_avatar_plan_schema(self, plan)
        self.assertEqual(plan["avatar_mode"], "circle_only")
        self.assertEqual(len(plan["segments"]), 3)
        self.assertTrue(all(s["role"] == "round_corner" for s in plan["segments"]))
        self.assertLessEqual(plan["avatar_ratio"], 0.15)
        self.assertGreaterEqual(plan["avatar_ratio"], 0.08)

        with self.assertRaisesRegex(ValueError, "E_FULL_OPEN_DISABLED_IN_CIRCLE_ONLY"):
            plan_avatar(prof, total_duration_sec=340.0, open_mode="circle_only", requested_full_open_sec=2.5)

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            pf = td / "circle_plan.json"
            pf.write_text(json.dumps(plan), encoding="utf-8")
            res = pack_avatar_bundle(pf, td / "bundle_l4")
            nb = json.loads(Path(res["notebook_path"]).read_text(encoding="utf-8"))
            all_code = "\n".join("".join(c["source"]) for c in nb["cells"])
            self.assertIn("'need_it720': False", all_code)
            self.assertIn("'need_mt15': True", all_code)

    def test_pack_with_inputs_tar_drive_candidates_and_weight_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            pf = td / "circle_plan.json"
            plan_avatar(REPO_ROOT / "community-profiles" / "tech-warm-paper", 340.0, open_mode="circle_only", out_path=pf)
            in_dir = td / "inputs"
            in_dir.mkdir()
            make_inputs(pf, in_dir)
            (in_dir / "note.txt").write_text("synthetic input", encoding="utf-8")

            res = pack_avatar_bundle(
                pf,
                td / "bundle",
                inputs_dir=in_dir,
                drive_weight_candidates=["/content/drive/MyDrive/cand_a/unet.pth", "/content/drive/MyDrive/cand_b/unet.pth"],
                expected_unet_sha256="a" * 64,
                drive_out_subdir="my_avatar_out",
            )
            self.assertTrue(res["ok"])
            self.assertTrue(Path(res["inputs_tar_path"]).exists())
            self.assertTrue((td / "bundle" / "inputs.sha256").exists())
            nb_src = "\n".join("".join(c["source"]) for c in json.loads(Path(res["notebook_path"]).read_text(encoding="utf-8"))["cells"])
            self.assertIn(res["inputs_tar_sha256"], nb_src)
            self.assertIn("/content/drive/MyDrive/cand_a/unet.pth", nb_src)
            self.assertIn("my_avatar_out", nb_src)

            # Forbidden weight file in inputs_dir must raise E_FORBIDDEN_WEIGHT_IN_TAR
            bad_in = td / "bad_inputs"
            bad_in.mkdir()
            (bad_in / "weight.pth").write_bytes(b"fake")
            with self.assertRaisesRegex(ValueError, "E_FORBIDDEN_WEIGHT_IN_TAR"):
                pack_avatar_bundle(pf, td / "bad_bundle", inputs_dir=bad_in)

    def test_master_too_short_guard_and_silence_gate_preflight(self) -> None:
        prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # Plan with an 11.12s round_corner segment must fail pack when master_nb_frames=250 (10.0s)
            over_plan = td / "over_plan.json"
            over_plan.write_text(json.dumps({
                "schema_version": "1.0",
                "pipeline_version": "v2.3_silence_gated",
                "profile_id": "tech-warm-paper",
                "avatar_mode": "circle_only",
                "total_duration_sec": 120.0,
                "avatar_duration_sec": 11.12,
                "avatar_ratio": 0.0927,
                "max_ratio": 0.15,
                "silent_listen_enabled": False,
                "segments": [{"id": "AV_01", "role": "round_corner", "t_start": 30.0, "t_end": 41.12, "duration_sec": 11.12, "engine": "musetalk15_v23_circle_pip"}],
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "E_MASTER_TOO_SHORT"):
                pack_avatar_bundle(over_plan, td / "out_bad", master_nb_frames=250)

            # Safe 9.0s plan with quiet-pause WAV reports gated_frames > 0
            ok_plan = td / "ok_plan.json"
            ok_plan.write_text(json.dumps({
                "schema_version": "1.0",
                "pipeline_version": "v2.3_silence_gated",
                "profile_id": "tech-warm-paper",
                "avatar_mode": "circle_only",
                "total_duration_sec": 120.0,
                "avatar_duration_sec": 9.0,
                "avatar_ratio": 0.075,
                "max_ratio": 0.15,
                "silent_listen_enabled": False,
                "segments": [{"id": "AV_01", "role": "round_corner", "t_start": 30.0, "t_end": 39.0, "duration_sec": 9.0, "engine": "musetalk15_v23_circle_pip"}],
            }), encoding="utf-8")
            in_dir = td / "in_ok"
            in_dir.mkdir()
            make_inputs(ok_plan, in_dir)
            _write_test_wav(in_dir / "audio" / "AV_01.wav", [(4.0, 0.35), (1, 0.002), (4.0, 0.35)], sr=16000)
            res = pack_avatar_bundle(ok_plan, td / "out_ok", inputs_dir=in_dir, master_nb_frames=250)
            self.assertTrue(res["ok"])
            self.assertGreater(res["audio_silence_gate_preflight"][0]["gated_frames"], 0)
            self.assertIsNone(res["audio_silence_gate_preflight"][0]["warning"])

            # Loud room-tone WAV (> -35 dBFS) reports gated_frames == 0 with warning
            in_loud = td / "in_loud"
            in_loud.mkdir()
            make_inputs(ok_plan, in_loud)
            _write_test_wav(in_loud / "audio" / "AV_01.wav", [(4.0, 0.35), (1, 0.08), (4.0, 0.35)], sr=16000)
            res_loud = pack_avatar_bundle(ok_plan, td / "out_loud", inputs_dir=in_loud, master_nb_frames=250)
            self.assertEqual(res_loud["audio_silence_gate_preflight"][0]["gated_frames"], 0)
            self.assertIsNotNone(res_loud["audio_silence_gate_preflight"][0]["warning"])

    def test_it720_87f_padding_math(self) -> None:
        short = prepare_padded_speech_for_it720(2.5, fps=25)
        self.assertTrue(short["needs_pad"])
        self.assertEqual(short["orig_frames"], 63)
        self.assertEqual(short["padded_frames"], 87)
        self.assertAlmostEqual(short["trim_back_sec"], 2.5)

        long_seg = prepare_padded_speech_for_it720(4.0, fps=25)
        self.assertFalse(long_seg["needs_pad"])
        self.assertEqual(long_seg["padded_frames"], 100)

    def test_remote_scripts_real_logic(self) -> None:
        remote_dir = REPO_ROOT / "engines" / "digital_human" / "remote"
        it720 = _load_module("remote_run_it720_single_test", remote_dir / "remote_run_it720_single.py")
        mt15 = _load_module("remote_run_mt15_v23_test", remote_dir / "remote_run_mt15_v23.py")

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # Test real WAV tail padding to 87f @ 25fps
            in_wav = td / "open_25.wav"
            out_wav = td / "open_padded.wav"
            _write_test_wav(in_wav, [(2.5, 0.3)], sr=16000)
            pad_info = it720.prepare_padded_speech_for_it720(in_wav, out_wav, frame_num=81, fps=25)
            self.assertTrue(pad_info["padded_for_single_chunk"])
            self.assertGreaterEqual(pad_info["padded_video_frames"], 87)
            self.assertAlmostEqual(pad_info["orig_duration_sec"], 2.5, places=3)

            # Test real Whisper -35 dBFS silence feature gate & -1f shift & fixed_closed_ref
            gate_wav = td / "speech_pause_speech.wav"
            _write_test_wav(gate_wav, [(0.2, 0.35), (0.2, 0.0), (0.2, 0.35)], sr=16000)
            weights, runs = mt15.compute_silence_gate_weights(gate_wav, n_frames=15, fps=25.0)
            self.assertEqual(len(weights), 15)
            self.assertEqual(len(runs), 1)
            self.assertAlmostEqual(weights[0], 0.0)
            self.assertAlmostEqual(weights[runs[0]["start_frame"]], 0.65)
            self.assertAlmostEqual(weights[runs[0]["end_frame"]], 0.50)
            self.assertAlmostEqual(weights[runs[0]["start_frame"] + 1], 1.0)

            gated = mt15.apply_silence_feature_gate([[2.0, 2.0], [2.0, 2.0], [2.0, 2.0]], [0.0, 0.0], [0.0, 0.65, 1.0])
            self.assertAlmostEqual(gated[0][0], 2.0, places=4)
            self.assertAlmostEqual(gated[1][0], 0.7, places=4)
            self.assertAlmostEqual(gated[2][0], 0.0, places=4)

            self.assertEqual(mt15.select_fixed_closed_ref([0.28, 0.14, 0.04, 0.19]), 2)
            self.assertEqual(mt15.shift_whisper_chunks(["a", "b", "c", "d"], -1), ["b", "c", "d", "d"])

    def test_pack_bundle_ast_and_zero_banned_calls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            plan_fp = td / "avatar_plan.json"
            plan_avatar(REPO_ROOT / "community-profiles" / "tech-warm-paper", 120.0, out_path=plan_fp)
            res = pack_avatar_bundle(plan_fp, td / "bundle")
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["remote_scripts"]), 4)
            self.assertEqual(res["code_cells_ast_verified"], 1)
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
            self.assertIn("remote_setup_it720.py", all_code)
            self.assertIn("remote_run_it720_single.py", all_code)
            self.assertIn("remote_run_mt15_v23.py", all_code)
            self.assertIn("safe_extract_tar", all_code)
            self.assertIn("artifacts_sha256.json", all_code)

    def test_verify_six_gates_and_circuit_breaker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            plan = folder / "plan.json"
            plan_avatar(REPO_ROOT / "community-profiles" / "tech-warm-paper", 60, out_path=plan)
            audio, video, metrics = measured_segment(plan, folder)
            good = verify_avatar_outputs(metrics, plan_path=plan, audio_path=audio, video_path=video)
            self.assertTrue(good["ok"], good)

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

    def test_compose_overlay_circular_alpha_dynamic_fade_and_non_dry_run(self) -> None:
        ov = build_compose_overlay_command(
            Path("base.mp4"),
            clip_path=Path("av.mp4"),
            clip_duration_sec=6.0,
            out_mp4=Path("out.mp4"),
            canvas_w=720,
            canvas_h=1280,
            fade_sec=0.24,
            dry_run=True,
        )
        self.assertTrue(ov["ok"])
        self.assertLessEqual(ov["circle_diameter_px"], 360)
        self.assertIn("format=rgba", ov["filter_complex"])
        self.assertIn("geq=", ov["filter_complex"])
        self.assertIn("st=5.760", ov["filter_complex"])
        self.assertNotIn("st=2.0", ov["filter_complex"])
        self.assertAlmostEqual(ov["fade_out_start_sec"], 5.76)

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                build_compose_overlay_command(
                    td / "missing_base.mp4",
                    clip_path=td / "missing_av.mp4",
                    out_mp4=td / "out.mp4",
                    dry_run=False,
                )

    def test_cli_help_has_no_format_error(self) -> None:
        res_root = subprocess.run([str(AVATAR_SH), "--help"], capture_output=True, text=True, check=True)
        self.assertIn("~10%", res_root.stdout)
        self.assertIn("compose-overlay", res_root.stdout)
        res_plan = subprocess.run([str(AVATAR_SH), "plan", "--help"], capture_output=True, text=True, check=True)
        self.assertIn("--profile", res_plan.stdout)

    def test_v12_avatar_crop_policy_1to1_square_and_alphamerge_before_setpts(self) -> None:
        warm = REPO_ROOT / "community-profiles" / "tech-warm-paper"

        # 1. Face-centered 1:1 square crop produces exact 0.0 aspect_distortion on 1920x1080
        crop = compute_face_centered_square_crop(1920, 1080, face_cx=1100.0, face_cy=480.0, max_aspect_distortion=0.0)
        self.assertEqual(crop["crop_w"], 1080)
        self.assertEqual(crop["crop_h"], 1080)
        self.assertAlmostEqual(crop["aspect_distortion"], 0.0)
        self.assertEqual(crop["crop_x"], 560)
        self.assertEqual(crop["crop_y"], 0)

        # 2. plan_avatar propagates avatar_crop_policy into round_corner segments and remains schema-valid
        plan = plan_avatar(warm, total_duration_sec=180.0, open_mode="circle_only")
        _assert_matches_avatar_plan_schema(self, plan)
        self.assertTrue(plan["avatar_crop_policy"]["require_square_face_centered_crop"])
        self.assertTrue(plan["segments"][0]["crop_policy"]["alphamerge_at_t0_before_setpts"])

        # 3. build_compose_overlay_command enforces 1:1 crop + alphamerge at t=0 strictly before setpts
        ov = build_compose_overlay_command(
            Path("base.mp4"),
            clip_path=Path("av.mp4"),
            clip_duration_sec=6.0,
            out_mp4=Path("out.mp4"),
            profile_dir=warm,
            src_w=1920,
            src_h=1080,
            face_center=(960.0, 500.0),
            start_sec=45.0,
            loudnorm_applied_before_silence_gate=True,
            dry_run=True,
        )
        self.assertTrue(ov["ok"])
        self.assertTrue(ov["alphamerge_before_setpts"])
        self.assertAlmostEqual(ov["aspect_distortion"], 0.0)
        fc = ov["filter_complex"]
        self.assertIn("crop=1080:1080:420:0,scale=252:252", fc)
        self.assertLess(fc.index("alphamerge"), fc.index("setpts=PTS-STARTPTS+45.000/TB"))

        # 4. Distorted non-1:1 manifest circle_crop & wrong loudnorm order are blocked under warm-paper DNA
        with tempfile.TemporaryDirectory() as tmp:
            bad_mf = Path(tmp) / "bad_manifest.json"
            bad_mf.write_text(json.dumps({
                "clip_path": "av.mp4",
                "duration_sec": 5.0,
                "circle_crop": {"crop_x": 0, "crop_y": 0, "crop_w": 640, "crop_h": 360},
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "E_AVATAR_ASPECT_DISTORTION"):
                build_compose_overlay_command(
                    Path("base.mp4"),
                    manifest_path=bad_mf,
                    out_mp4=Path("out.mp4"),
                    profile_dir=warm,
                    dry_run=True,
                )

        with self.assertRaisesRegex(ValueError, "E_LOUDNORM_ORDER_VIOLATION"):
            build_compose_overlay_command(
                Path("base.mp4"),
                clip_path=Path("av.mp4"),
                out_mp4=Path("out.mp4"),
                profile_dir=warm,
                loudnorm_applied_before_silence_gate=False,
                dry_run=True,
            )

        # 5. verify_avatar_outputs checks optional aspect_distortion & loudnorm ordering
        ver_bad = verify_avatar_outputs({
            "audio_sha256": "abc123",
            "duration_delta_sec": 0.01,
            "iod_ratio": 0.18,
            "pause_mar_p95": 0.06,
            "silence_leaks": 0,
            "av_lag_frames": 0,
            "fps": 25,
            "height_px": 704,
            "aspect_distortion": 0.25,
            "max_aspect_distortion": 0.0,
            "loudnorm_before_silence_gate": False,
        })
        self.assertFalse(ver_bad["ok"])
        gates = {d["gate"] for d in ver_bad["repair_feedback"]["defects"]}
        self.assertIn("square_crop_aspect_distortion", gates)
        self.assertIn("loudnorm_before_silence_gate", gates)


if __name__ == "__main__":
    unittest.main(verbosity=2)
