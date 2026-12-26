"""End-to-end tests for DNA-driven 3-step FX pipeline: fx-plan -> fx-generate -> fx-insert -> QA audit."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest

from tests.media_fixtures import attach_media
import wave
import struct
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
EDIT_SH = REPO_ROOT / "engines" / "video_editing" / "edit.sh"
REVIEW_SH = REPO_ROOT / "engines" / "qa_reviewer" / "review.sh"
WARM_PROFILE = REPO_ROOT / "community-profiles" / "tech-warm-paper"
DARK_PROFILE = REPO_ROOT / "community-profiles" / "geek-dark-minimal"


def _run_cli(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)


def _mean_rgb_at(
    video_path: Path,
    timestamp: float,
    w: int,
    h: int,
    box: tuple[int, int, int, int] | None = None,
) -> tuple[float, float, float]:
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-ss", f"{timestamp:.2f}", "-i", str(video_path),
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        check=True,
    )
    raw = proc.stdout
    expected = w * h * 3
    if len(raw) < expected:
        raise AssertionError(f"Expected >= {expected} raw RGB bytes, got {len(raw)}")
    x0, y0, x1, y1 = box if box is not None else (0, 0, w, h)
    r_sum = g_sum = b_sum = cnt = 0
    step = 1 if box is not None else 4
    for y in range(max(0, y0), min(h, y1), step):
        row_base = y * w * 3
        for x in range(max(0, x0), min(w, x1), step):
            idx = row_base + x * 3
            r_sum += raw[idx]
            g_sum += raw[idx + 1]
            b_sum += raw[idx + 2]
            cnt += 1
    return (r_sum / cnt, g_sum / cnt, b_sum / cnt)


def _mean_rgb_outside_box(
    video_path: Path,
    timestamp: float,
    w: int,
    h: int,
    box: tuple[int, int, int, int],
) -> tuple[float, float, float]:
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-ss", f"{timestamp:.2f}", "-i", str(video_path),
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        check=True,
    )
    raw = proc.stdout
    x0, y0, x1, y1 = box
    # Add small 12px margin around wave/nib overhang for yellow_highlighter
    mx0, my0, mx1, my1 = max(0, x0 - 12), max(0, y0 - 12), min(w, x1 + 12), min(h, y1 + 12)
    r_sum = g_sum = b_sum = cnt = 0
    for y in range(0, h, 4):
        rb = y * w * 3
        for x in range(0, w, 4):
            if mx0 <= x < mx1 and my0 <= y < my1:
                continue
            idx = rb + x * 3
            r_sum += raw[idx]
            g_sum += raw[idx + 1]
            b_sum += raw[idx + 2]
            cnt += 1
    return (r_sum / cnt, g_sum / cnt, b_sum / cnt)


def _probe_video(path: Path) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _wav_peak_linear(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    samples = struct.unpack(f"<{len(raw)//2}h", raw)
    return max((abs(s) for s in samples), default=0) / 32768.0


def _make_mock_shotcraft(root: Path) -> Path:
    lib_dir = root / "gallery" / "api"
    src_dir = root / "references" / "shots" / "effects"
    lib_dir.mkdir(parents=True, exist_ok=True)
    src_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "warm-paper-marker.md").write_text("# mock warm card\n", encoding="utf-8")
    (src_dir / "cyber-neon-pop.md").write_text("# mock dark card\n", encoding="utf-8")
    lib = {
        "cards": [
            {
                "name": "warm-paper-marker-highlight",
                "category": "editorial",
                "summary": "暖白纸感荧光划线柔和标记重点",
                "duration": "2.0s",
                "energy": "柔和",
                "styles": [{"key": "editorial_paper_glide"}],
                "source": "references/shots/effects/warm-paper-marker.md",
            },
            {
                "name": "cyber-neon-pop-glitch",
                "category": "kinetic",
                "summary": "深炭暗底高反差霓虹弹字快切冲击",
                "duration": "1.2s",
                "energy": "高能量",
                "styles": [{"key": "kinetic_cyber"}],
                "source": "references/shots/effects/cyber-neon-pop.md",
            },
        ]
    }
    lib_fp = lib_dir / "library.json"
    lib_fp.write_text(json.dumps(lib, ensure_ascii=False, indent=2), encoding="utf-8")
    return lib_fp


class TestPhase3FxPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.assertIsNotNone(shutil.which("ffmpeg"), "ffmpeg is required for FX pipeline tests")
        self.assertIsNotNone(shutil.which("ffprobe"), "ffprobe is required for FX pipeline tests")
        self.tmp = Path(tempfile.mkdtemp(prefix="ocs_fx_test_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dual_preset_fx_plan_with_mock_shotcraft_lib(self) -> None:
        mock_sc_root = self.tmp / "mock_shotcraft"
        lib_fp = _make_mock_shotcraft(mock_sc_root)

        shotlist = {
            "shots": [
                {
                    "shot_id": "S01",
                    "t_start": 0.2,
                    "t_end": 1.6,
                    "fx_tag": "highlight",
                    "fx_enabled": True,
                    "avatar_role": "round_corner",
                },
                {
                    "shot_id": "S02",
                    "t_start": 1.8,
                    "t_end": 2.9,
                    "fx_tag": "callout",
                    "fx_enabled": True,
                },
                {
                    "shot_id": "S03",
                    "t_start": 3.0,
                    "t_end": 4.0,
                    "fx_tag": "step",
                    "fx_enabled": False,
                },
            ]
        }
        sl_fp = self.tmp / "shotlist.json"
        attach_media(shotlist, self.tmp, fx_only=True)
        sl_fp.write_text(json.dumps(shotlist, ensure_ascii=False), encoding="utf-8")

        warm_out = self.tmp / "fx_plan_warm.json"
        dark_out = self.tmp / "fx_plan_dark.json"
        rw = _run_cli([str(EDIT_SH), "fx-plan", "--profile", str(WARM_PROFILE), "--shotlist", str(sl_fp), "--shotcraft-lib", str(lib_fp), "--out", str(warm_out)])
        rd = _run_cli([str(EDIT_SH), "fx-plan", "--profile", str(DARK_PROFILE), "--shotlist", str(sl_fp), "--shotcraft-lib", str(lib_fp), "--out", str(dark_out)])
        self.assertEqual(rw.returncode, 0, rw.stderr + rw.stdout)
        self.assertEqual(rd.returncode, 0, rd.stderr + rd.stdout)

        pw = json.loads(warm_out.read_text(encoding="utf-8"))
        pd = json.loads(dark_out.read_text(encoding="utf-8"))
        self.assertNotEqual(pw["fx_family"], pd["fx_family"])
        self.assertTrue(pw["shotcraft_library_loaded"])
        self.assertEqual(pw["shotcraft_card_count"], 2)

        w0 = pw["shots"][0]
        d0 = pd["shots"][0]
        self.assertNotEqual(w0["recipe_card_id"], d0["recipe_card_id"])
        self.assertEqual(w0["shotcraft_match"]["name"], "warm-paper-marker-highlight")
        self.assertEqual(d0["shotcraft_match"]["name"], "cyber-neon-pop-glitch")
        self.assertTrue(w0["safe_zone"]["avoids_bottom_caption"])
        self.assertTrue(w0["safe_zone"]["avoids_avatar_circle"])
        self.assertLessEqual(w0["safe_zone"]["y"] + w0["safe_zone"]["h"], 920)
        self.assertEqual(pw["shots"][2]["recipe_card_id"], "none")
        self.assertIsNone(pw["shots"][2]["safe_zone"])

    def test_native_fx_generate_insert_and_pixel_change_plus_qa_audit(self) -> None:
        w, h, fps = 640, 360, 25
        base_mp4 = self.tmp / "base_4s.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", f"color=c=0x1e293b:s={w}x{h}:d=4.0:r={fps}",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                str(base_mp4),
            ],
            check=True,
        )

        # Cover distinct FX visual families while respecting tech-warm-paper target fx_density_ratio (~0.38)
        shotlist = {
            "shots": [
                {"shot_id": "S01", "t_start": 0.3, "t_end": 1.4, "fx_tag": "highlight", "fx_enabled": True, "fx_recipe": "yellow_highlighter"},
                {"shot_id": "S02", "t_start": 1.5, "t_end": 2.2, "fx_tag": "callout", "fx_enabled": True, "fx_recipe": "editorial_callout"},
                {"shot_id": "S03", "t_start": 2.3, "t_end": 2.9, "fx_tag": "focus_zoom", "fx_enabled": True, "fx_recipe": "cursor_focus_zoom"},
                {"shot_id": "S04", "t_start": 3.0, "t_end": 3.25, "fx_tag": "step", "fx_enabled": False},
                {"shot_id": "S05", "t_start": 3.25, "t_end": 3.5, "fx_tag": "step", "fx_enabled": False},
                {"shot_id": "S06", "t_start": 3.5, "t_end": 3.75, "fx_tag": "step", "fx_enabled": False},
                {"shot_id": "S07", "t_start": 3.75, "t_end": 4.0, "fx_tag": "step", "fx_enabled": False},
            ]
        }
        sl_fp = self.tmp / "sl_real.json"
        attach_media(shotlist, self.tmp, fx_only=True)
        sl_fp.write_text(json.dumps(shotlist, ensure_ascii=False), encoding="utf-8")

        fx_plan_fp = self.tmp / "fx_plan.json"
        r_plan = _run_cli([
            str(EDIT_SH), "fx-plan", "--profile", str(WARM_PROFILE),
            "--shotlist", str(sl_fp), "--width", str(w), "--height", str(h), "--out", str(fx_plan_fp),
        ])
        self.assertEqual(r_plan.returncode, 0, r_plan.stdout + r_plan.stderr)

        fx_dir = self.tmp / "fx_assets"
        r_gen = _run_cli([
            str(EDIT_SH), "fx-generate", "--profile", str(WARM_PROFILE),
            "--fx-plan", str(fx_plan_fp), "--out-dir", str(fx_dir),
            "--backend", "native", "--width", str(w), "--height", str(h), "--fps", str(fps), "--render-sfx",
        ])
        self.assertEqual(r_gen.returncode, 0, r_gen.stdout + r_gen.stderr)
        manifest = json.loads((fx_dir / "fx_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["backend"], "native")
        self.assertEqual(manifest["rendered_count"], 3)
        for clip in manifest["clips"]:
            cp = Path(clip["path"])
            self.assertTrue(cp.is_file() and cp.stat().st_size > 0)
            self.assertRegex(cp.name, r"^\d{3}_")
            pinfo = _probe_video(cp)
            v_stream = next(s for s in pinfo["streams"] if s["codec_type"] == "video")
            self.assertIn(v_stream["pix_fmt"], {"argb", "rgba", "bgra", "yuva420p", "gbrap"})
        self.assertGreaterEqual(len(manifest["sfx_files"]), 3)
        for wav_fp in manifest["sfx_files"].values():
            self.assertLessEqual(_wav_peak_linear(Path(wav_fp)), 0.20)

        out_mp4 = self.tmp / "with_fx.mp4"
        out_rep = self.tmp / "fx_insert_report.json"
        r_ins = _run_cli([
            str(EDIT_SH), "fx-insert",
            "--base-video", str(base_mp4),
            "--fx-manifest", str(fx_dir / "fx_manifest.json"),
            "--out-video", str(out_mp4),
            "--out-report", str(out_rep),
            "--mix-sfx",
            "--profile", str(WARM_PROFILE),
        ])
        self.assertEqual(r_ins.returncode, 0, r_ins.stdout + r_ins.stderr)
        rep = json.loads(out_rep.read_text(encoding="utf-8"))
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["inserted_count"], 3)
        self.assertEqual(rep["sfx_mixed_count"], 3)
        self.assertTrue(rep["safe_zone_ok"])
        self.assertTrue(rep["video_stream_ok"])
        self.assertEqual(len(rep["resolutions_verified"]), 3)
        self.assertLessEqual(rep["duration_diff_sec"], 0.2)
        self.assertTrue(out_mp4.is_file() and out_mp4.stat().st_size > 0)

        # Real pixel diff check: full-frame, active FX underline ROI, AND background outside ROI (proves true alpha & zero washout!)
        sz0 = manifest["clips"][0]["safe_zone"]
        stroke_h = min(sz0["h"], max(10, min(14, int(round(sz0["h"] * 0.42)))))
        roi_box = (sz0["x"], sz0["y"] + sz0["h"] - stroke_h, sz0["x"] + sz0["w"], sz0["y"] + sz0["h"])
        base_rgb = _mean_rgb_at(base_mp4, 0.9, w, h)
        in_fx_rgb = _mean_rgb_at(out_mp4, 0.9, w, h)
        out_fx_rgb = _mean_rgb_at(out_mp4, 3.5, w, h)
        base_roi = _mean_rgb_at(base_mp4, 0.9, w, h, box=roi_box)
        in_fx_roi = _mean_rgb_at(out_mp4, 0.9, w, h, box=roi_box)
        base_bg = _mean_rgb_outside_box(base_mp4, 0.9, w, h, roi_box)
        in_fx_bg = _mean_rgb_outside_box(out_mp4, 0.9, w, h, roi_box)
        delta_in = sum(abs(a - b) for a, b in zip(base_rgb, in_fx_rgb))
        delta_roi = sum(abs(a - b) for a, b in zip(base_roi, in_fx_roi))
        delta_bg = sum(abs(a - b) for a, b in zip(base_bg, in_fx_bg))
        delta_out = sum(abs(a - b) for a, b in zip(base_rgb, out_fx_rgb))
        self.assertGreater(delta_in, 4.0, f"Full frame delta too small: {delta_in:.2f}")
        self.assertGreater(delta_roi, 120.0, f"FX underline ROI did not visibly change: base={base_roi}, fx={in_fx_roi}")
        self.assertLess(delta_bg, 2.0, f"Background outside FX ROI changed (alpha leak/black box?): base={base_bg}, fx={in_fx_bg}")
        self.assertLess(delta_out, 5.0, f"Non-FX frame drifted unexpectedly: base={base_rgb}, clean={out_fx_rgb}")

        # Verify QA reviewer passes with real fx_insert_report AND matching fx_plan
        r_qa = _run_cli([
            str(REVIEW_SH), "audit-dna", "--profile", str(WARM_PROFILE),
            "--fx-plan", str(fx_plan_fp),
            "--fx-insert-report", str(out_rep),
        ])
        self.assertEqual(r_qa.returncode, 0, r_qa.stdout + r_qa.stderr)
        qa_rep = json.loads(r_qa.stdout)
        self.assertTrue(qa_rep["ok"])
        self.assertIn("fx_insert_report", qa_rep["checks_run"])

        # Negative test: out_video == base_video rejected
        r_same = _run_cli([
            str(EDIT_SH), "fx-insert",
            "--base-video", str(base_mp4),
            "--fx-manifest", str(fx_dir / "fx_manifest.json"),
            "--out-video", str(base_mp4),
            "--out-report", str(self.tmp / "same_rep.json"),
        ])
        self.assertNotEqual(r_same.returncode, 0)

        # Negative test: out-of-range FX clip interval rejected
        bad_mf = dict(manifest)
        bad_mf["clips"] = [{**manifest["clips"][0], "start_sec": 1.0, "end_sec": 9.0}]
        bad_mf_fp = self.tmp / "bad_interval_manifest.json"
        bad_mf_fp.write_text(json.dumps(bad_mf), encoding="utf-8")
        r_bad_int = _run_cli([
            str(EDIT_SH), "fx-insert",
            "--base-video", str(base_mp4),
            "--fx-manifest", str(bad_mf_fp),
            "--out-video", str(self.tmp / "bad_out.mp4"),
            "--out-report", str(self.tmp / "bad_rep.json"),
        ])
        self.assertNotEqual(r_bad_int.returncode, 0)

        # Negative test: NaN timestamp rejected
        nan_mf = dict(manifest)
        nan_mf["clips"] = [{**manifest["clips"][0], "start_sec": float("nan"), "end_sec": 1.0}]
        nan_mf_fp = self.tmp / "nan_manifest.json"
        nan_mf_fp.write_text(json.dumps(nan_mf), encoding="utf-8")
        r_nan = _run_cli([
            str(EDIT_SH), "fx-insert",
            "--base-video", str(base_mp4),
            "--fx-manifest", str(nan_mf_fp),
            "--out-video", str(self.tmp / "nan_out.mp4"),
            "--out-report", str(self.tmp / "nan_rep.json"),
        ])
        self.assertNotEqual(r_nan.returncode, 0)

        # Negative test: safe-zone violation fail-fast without emitting output video
        sz_bad_mf = dict(manifest)
        sz_bad_mf["planned_count"] = 1
        sz_bad_mf["clips"] = [{**manifest["clips"][0], "safe_zone": {"x": 10, "y": 330, "w": 200, "h": 25}}]
        sz_bad_fp = self.tmp / "sz_bad_mf.json"
        sz_bad_fp.write_text(json.dumps(sz_bad_mf), encoding="utf-8")
        sz_bad_out = self.tmp / "sz_bad_out.mp4"
        sz_bad_rep = self.tmp / "sz_bad_rep.json"
        r_sz_bad = _run_cli([
            str(EDIT_SH), "fx-insert",
            "--base-video", str(base_mp4),
            "--fx-manifest", str(sz_bad_fp),
            "--out-video", str(sz_bad_out),
            "--out-report", str(sz_bad_rep),
        ])
        self.assertNotEqual(r_sz_bad.returncode, 0)
        self.assertFalse(sz_bad_out.exists(), "ffmpeg must not run when safe_zone violates bounds")
        self.assertIn("E_FX_SAFE_ZONE_VIOLATION", sz_bad_rep.read_text(encoding="utf-8"))

        # Negative test: unrendered remotion_plan_ready manifest passed to fx-insert returns ok=False
        empty_mf = dict(manifest)
        empty_mf["planned_count"] = 1
        empty_mf["clips"] = [{**manifest["clips"][0], "status": "remotion_plan_ready", "path": None}]
        empty_fp = self.tmp / "empty_mf.json"
        empty_fp.write_text(json.dumps(empty_mf), encoding="utf-8")
        empty_rep = self.tmp / "empty_rep.json"
        r_empty_ins = _run_cli([
            str(EDIT_SH), "fx-insert",
            "--base-video", str(base_mp4),
            "--fx-manifest", str(empty_fp),
            "--out-video", str(self.tmp / "empty_out.mp4"),
            "--out-report", str(empty_rep),
        ])
        self.assertNotEqual(r_empty_ins.returncode, 0)
        self.assertIn("E_FX_NOT_INSERTED", empty_rep.read_text(encoding="utf-8"))

    def test_negative_guards_and_shotcraft_adapter(self) -> None:
        base_ok = {
            "ok": True,
            "plan_only": False,
            "planned_count": 2,
            "inserted_count": 2,
            "safe_zone_ok": True,
            "video_stream_ok": True,
            "output_sha256": "abc123",
            "duration_diff_sec": 0.02,
            "profile_id": "tech-warm-paper",
        }

        def assert_qa_error(payload: dict, expected_code: str, extra_args: list[str] | None = None) -> None:
            fp_tmp = self.tmp / f"qa_{expected_code}.json"
            fp_tmp.write_text(json.dumps(payload), encoding="utf-8")
            cmd = [str(REVIEW_SH), "audit-dna", "--profile", str(WARM_PROFILE), "--fx-insert-report", str(fp_tmp)]
            if extra_args:
                cmd.extend(extra_args)
            res = _run_cli(cmd)
            self.assertNotEqual(res.returncode, 0, f"Expected failure {expected_code}: {res.stdout}")
            self.assertIn(expected_code, res.stdout)

        # 1. Empty report {} -> E_FX_REPORT_INVALID
        assert_qa_error({}, "E_FX_REPORT_INVALID")
        # 2. plan_only: true -> E_FX_PLAN_ONLY_NOT_EXECUTED
        assert_qa_error({**base_ok, "plan_only": True}, "E_FX_PLAN_ONLY_NOT_EXECUTED")
        # 3. Cross profile_id -> E_FX_PROFILE_MISMATCH
        assert_qa_error({**base_ok, "profile_id": "geek-dark-minimal"}, "E_FX_PROFILE_MISMATCH")
        # 4. Negative inserted_count -> E_FX_NOT_INSERTED
        assert_qa_error({**base_ok, "inserted_count": -1}, "E_FX_NOT_INSERTED")
        # 5. inserted_count == 0 with planned > 0 -> E_FX_NOT_INSERTED
        assert_qa_error({**base_ok, "inserted_count": 0}, "E_FX_NOT_INSERTED")
        # 6. safe_zone_ok == False -> E_FX_SAFE_ZONE_VIOLATION
        assert_qa_error({**base_ok, "safe_zone_ok": False}, "E_FX_SAFE_ZONE_VIOLATION")
        # 7. Missing sha256 -> E_FX_OUTPUT_INVALID
        assert_qa_error({**base_ok, "output_sha256": ""}, "E_FX_OUTPUT_INVALID")
        # 8. ok=False -> E_FX_INSERT_FAILED
        assert_qa_error({**base_ok, "ok": False}, "E_FX_INSERT_FAILED")
        # 9. Cross-check fx_plan mismatch -> E_FX_PLAN_MISMATCH
        plan_mismatch_fp = self.tmp / "plan_3fx.json"
        plan_mismatch_fp.write_text(json.dumps({
            "fx_family": "editorial_paper_glide",
            "highlight_style": "warm_accent_pill",
            "transition_style": "soft_cross_dissolve",
            "subtitle_motion": "steady_fade",
            "bgm_energy": "warm_lo_fi",
            "actual_fx_ratio": 0.4,
            "fx_enabled_count": 3,
        }), encoding="utf-8")
        assert_qa_error(base_ok, "E_FX_PLAN_MISMATCH", ["--fx-plan", str(plan_mismatch_fp)])

        # 10. Canvas OOM & non-positive dimension guards
        fx_plan = {"shots": [{"shot_id": "S1", "t_start": 0.0, "t_end": 1.0, "fx_tag": "highlight", "fx_enabled": True}]}
        fp = self.tmp / "fx_plan_min.json"
        fp.write_text(json.dumps(fx_plan), encoding="utf-8")
        for bad_w, bad_h in ((0, 360), (-640, 360), (99999, 99999)):
            rb = _run_cli([
                str(EDIT_SH), "fx-generate", "--profile", str(DARK_PROFILE),
                "--fx-plan", str(fp), "--out-dir", str(self.tmp / "bad_dim"),
                "--width", str(bad_w), "--height", str(bad_h),
            ])
            self.assertNotEqual(rb.returncode, 0, f"Expected OOM/dim rejection for {bad_w}x{bad_h}")

        # 11. remotion-shotcraft pointing to missing directory fails cleanly
        r3 = _run_cli([
            str(EDIT_SH), "fx-generate", "--profile", str(DARK_PROFILE),
            "--fx-plan", str(fp), "--out-dir", str(self.tmp / "sc_fail"),
            "--backend", "remotion-shotcraft", "--shotcraft-dir", str(self.tmp / "does_not_exist"),
        ])
        self.assertNotEqual(r3.returncode, 0)

        # 12. remotion-shotcraft --out-dir inside --shotcraft-dir rejected BEFORE mkdir
        mock_sc_root = self.tmp / "mock_sc"
        _make_mock_shotcraft(mock_sc_root)
        inside_out = mock_sc_root / "should_not_exist"
        r_inside = _run_cli([
            str(EDIT_SH), "fx-generate", "--profile", str(DARK_PROFILE),
            "--fx-plan", str(fp), "--out-dir", str(inside_out),
            "--backend", "remotion-shotcraft", "--shotcraft-dir", str(mock_sc_root),
        ])
        self.assertNotEqual(r_inside.returncode, 0)
        self.assertFalse(inside_out.exists(), "Must refuse to mkdir inside read-only shotcraft dir")

        # 13. Absolute / traversal source in library.json blocked (P1-1)
        trav_sc = self.tmp / "trav_sc"
        (trav_sc / "gallery" / "api").mkdir(parents=True, exist_ok=True)
        abs_target = "/" + "etc" + "/hosts"
        (trav_sc / "gallery" / "api" / "library.json").write_text(json.dumps({
            "cards": [{"name": "evil-card", "summary": "暗", "source": abs_target}]
        }), encoding="utf-8")
        r_trav = _run_cli([
            str(EDIT_SH), "fx-generate", "--profile", str(DARK_PROFILE),
            "--fx-plan", str(fp), "--out-dir", str(self.tmp / "trav_out"),
            "--backend", "remotion-shotcraft", "--shotcraft-dir", str(trav_sc),
        ])
        self.assertEqual(r_trav.returncode, 0, r_trav.stdout + r_trav.stderr)
        trav_mf = json.loads((self.tmp / "trav_out" / "fx_manifest.json").read_text(encoding="utf-8"))
        self.assertFalse(trav_mf["clips"][0]["source_exists"], "Absolute path source must be rejected")

        # 14. remotion-shotcraft with valid mock directory emits plan_ready (and does not fake rendered)
        sc_out = self.tmp / "sc_ok"
        r4 = _run_cli([
            str(EDIT_SH), "fx-generate", "--profile", str(DARK_PROFILE),
            "--fx-plan", str(fp), "--out-dir", str(sc_out),
            "--backend", "remotion-shotcraft", "--shotcraft-dir", str(mock_sc_root),
        ])
        self.assertEqual(r4.returncode, 0, r4.stdout + r4.stderr)
        sc_mf = json.loads((sc_out / "fx_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(sc_mf["rendered_count"], 0)
        self.assertEqual(sc_mf["clips"][0]["status"], "remotion_plan_ready")
        self.assertTrue(sc_mf["clips"][0]["source_exists"])
        self.assertTrue((sc_out / "remotion_fx_props.json").is_file())

        # 15. Missing --shotcraft-lib in fx-plan fails cleanly
        sl_fp = self.tmp / "sl_min.json"
        sl_fp.write_text(json.dumps({"shots": [{"shot_id": "S1", "fx_tag": "highlight", "fx_enabled": True}]}), encoding="utf-8")
        r5 = _run_cli([str(EDIT_SH), "fx-plan", "--profile", str(WARM_PROFILE), "--shotlist", str(sl_fp), "--shotcraft-lib", str(self.tmp / "nope.json")])
        self.assertNotEqual(r5.returncode, 0)


if __name__ == "__main__":
    unittest.main()
