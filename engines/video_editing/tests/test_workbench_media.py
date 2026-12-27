"""Local, identity-free tests for recording cuts and original-media relinking."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engines.video_editing.src import workbench_media as media
from engines.video_editing.tests.workbench_media_sample import CLI, make_recording, measure_events


class EditListTests(unittest.TestCase):
    def test_half_open_ranges_keep_the_boundary_frame_without_duplicate_pictures(self):
        mapping, removed, duration = media.edit_list([[12, 19], [24, 80], [85, 94]], 100, [12, 79])
        self.assertEqual(duration, 72)
        self.assertEqual(mapping[1], {"source_ms": [24, 80], "output_ms": [7, 63]})
        self.assertEqual([row["at_ms"] for row in removed], [0, 7, 63, 72])
        pts, _ = media.video_plan([0, 40000, 80000], mapping)
        self.assertEqual(pts, [0, 23000, 63000])

    def test_bad_ranges_and_removed_actions(self):
        for bad in ([], None, [None], [[0, 0]], [[True, 4]], [[0, 1.0]], [[-1, 2]], [[0, 6]],
                    [[0, 4], [3, 5]], [[1, 2], [0, 1]], [[0, 1, 2]]):
            with self.subTest(bad=bad), self.assertRaises(media.MediaError):
                media.edit_list(bad, 5, [])
        for bad in ([3], [5], [True], [1.2]):
            with self.subTest(bad=bad), self.assertRaises(media.MediaError):
                media.edit_list([[0, 3], [4, 5]], 5, bad)

    def test_mismatched_picture_or_sound_block_the_result(self):
        args = (None, None, 0, [{"source_ms": [0, 1], "output_ms": [0, 1]}], [0], [0], [])
        for rgb, reason in ((255, "PICTURE_MISMATCH"), (0, "AUDIO_MISMATCH")):
            with mock.patch.object(media, "thumbnails", side_effect=[{0: [0]}, {0: [rgb]}]), \
                    mock.patch.object(media, "waveforms", side_effect=[[[100]], [[-100]]]), \
                    self.assertRaisesRegex(media.MediaError, reason):
                media.check_points(*args)


class RecordingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.master = Path(scratch.name) / "generated.mp4"
        make_recording(cls.master, 8)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = self.folder / "测试 signal.mp4"
        shutil.copyfile(self.master, self.source)
        self.request = self.folder / "request.json"
        self.out = self.folder / "renders"
        self.spec = dict(source=self.source.name, segments=[[0, 2207], [3191, 8000]],
                         action_points_ms=[500, 6500], mode="preview", preview_max_edge=384)

    def invoke(self, *, error=None, **change):
        self.request.write_text(json.dumps({**self.spec, **change}), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-B", str(CLI), "--request", self.request,
                               "--output-dir", self.out], cwd=self.folder.parent, capture_output=True, text=True)
        self.assertEqual(proc.returncode, int(bool(error)), proc.stderr or proc.stdout)
        result = json.loads(proc.stdout)
        self.assertIs(result["ok"], error is None)
        if error:
            self.assertEqual(result["error"], error)
            self.assertNotIn(str(self.folder), proc.stdout)
            self.assertNotIn("output", result)
        return result

    def test_vfr_preview_and_pinned_final_use_identical_clocks(self):
        preview = self.invoke()
        self.assertEqual(preview["checks"]["source"]["duration_ms"], 8000)
        self.assertTrue(preview["checks"]["source"]["variable_frame_intervals"])
        self.assertTrue(preview["downscaled"])
        self.assertEqual(preview["checks"]["output"]["width"], 384)
        self.assertEqual(preview["removed"], [{"source_ms": [2207, 3191], "at_ms": 2207}])
        self.assertEqual(preview["removed_ms"], 984)
        self.assertTrue(preview["time_compressed"])
        self.spec.pop("preview_max_edge")
        final = self.invoke(mode="final", source_sha256=preview["source_sha256"])
        self.assertEqual(preview["mapping"], final["mapping"])
        self.assertNotEqual(preview["output"], final["output"])
        self.assertEqual(final["checks"]["output"]["width"], 1024)
        self.assertTrue(final["source_pinned"])
        self.assertFalse(final["downscaled"])
        self.assertEqual(media.digest(self.master), media.digest(self.source))
        for result in (preview, final):
            self.assertEqual(result["duration_ms"], 7016)
            self.assertEqual(result["checks"]["output"]["audio_duration_ms"], 7016)
            self.assertLessEqual(result["checks"]["max_frame_drift_us"], 1)
            self.assertEqual([p["output_ms"] for p in result["checks"]["anchors"]], [0, 500, 5516, 7015])
            path = Path(result["output"])
            self.assertEqual(media.digest(path), result["output_sha256"])
            self.assertNotIn(str(self.folder), (path.parent / "report.json").read_text())
            self.assertLessEqual(measure_events(path, [500, 5516])["max_error_ms"], 2)

    def test_no_preview_substitution_missing_original_or_wrong_version(self):
        preview = self.invoke()
        self.spec.pop("preview_max_edge")
        renamed = self.folder / "renamed.mp4"
        shutil.copyfile(preview["output"], renamed)
        self.invoke(source=str(renamed), mode="final", error="PREVIEW_IS_NOT_SOURCE")
        self.invoke(mode="final", source_sha256="0" * 64, error="SOURCE_VERSION_MISMATCH")
        self.source.unlink()
        self.invoke(mode="final", error="SOURCE_OFFLINE")
        self.assertEqual(media.digest(Path(preview["output"])), preview["output_sha256"])

    def test_minimal_file_request_only_needs_source_segments_and_mode(self):
        self.spec = dict(source=str(self.source), segments=[[0, 5000], [6000, 7500]], mode="final")
        result = self.invoke()
        self.assertEqual(result["duration_ms"], 6500)
        self.assertEqual(result["checks"]["output"]["video_codec"], "h264")
        self.assertEqual(result["checks"]["output"]["audio_codec"], "aac")
        self.assertEqual(len(result["checks"]["anchors"]), 2)
        self.assertFalse(result["source_pinned"])
        self.invoke(action_points_ms=[5000], error="ACTION_REMOVED")
        self.invoke(segments=[[0, 8001]], error="INVALID_RANGE")
        self.assertEqual(len(list(self.out.iterdir())), 1)

    def test_duplicate_fields_unknown_options_and_missing_tools_fail_closed(self):
        self.request.write_text('{"mode":"preview","mode":"final"}')
        with self.assertRaisesRegex(media.MediaError, "DUPLICATE_FIELD"):
            media.render(self.request, self.out)
        self.invoke(unknown_field=True, error="INVALID_REQUEST")
        self.invoke(preview_max_edge=False, error="INVALID_PREVIEW_SIZE")
        self.request.write_text(json.dumps(self.spec))
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError), \
                self.assertRaisesRegex(media.MediaError, "TOOL_UNAVAILABLE"):
            media.render(self.request, self.out)
        self.assertFalse(self.out.exists())

    def test_identical_retry_rechecks_media_and_does_not_overwrite(self):
        first = self.invoke()
        path = Path(first["output"])
        stamp = path.stat().st_mtime_ns
        second = self.invoke()
        self.assertTrue(second["reused"])
        self.assertEqual(second["render_ms"], 0)
        self.assertEqual(first["output"], second["output"])
        self.assertEqual(path.stat().st_mtime_ns, stamp)
        (path.parent / "report.json").write_text("{}")
        self.invoke(error="RESULT_CHANGED")
        self.assertEqual(path.stat().st_mtime_ns, stamp)
        path.write_bytes(b"truncated")
        self.invoke(error="PROBE_FAILED")
        self.assertEqual(path.read_bytes(), b"truncated")

    def test_interrupted_render_or_source_change_preserves_prior_success(self):
        first = self.invoke()
        self.request.write_text(json.dumps({**self.spec, "segments": [[0, 8000]]}))
        with mock.patch.object(media, "encode", side_effect=media.MediaError("TOOL_TIMEOUT")), \
                self.assertRaisesRegex(media.MediaError, "TOOL_TIMEOUT"):
            media.render(self.request, self.out)
        with mock.patch.object(media, "verify", side_effect=lambda *args: self.source.write_bytes(b"changed")), \
                self.assertRaisesRegex(media.MediaError, "SOURCE_CHANGED"):
            media.render(self.request, self.out)
        self.assertEqual(list(self.out.resolve().iterdir()), [Path(first["output"]).parent])
        self.assertEqual(media.digest(Path(first["output"])), first["output_sha256"])

    def test_output_aliases_and_nonlocal_or_indirect_inputs_are_refused(self):
        self.invoke(source="https://example.invalid/input.mp4", error="INVALID_SOURCE")
        self.invoke(source="../recording.mp4", error="INVALID_SOURCE")
        alias = self.folder / "linked"
        alias.symlink_to(self.source)
        self.invoke(source=str(alias), error="INVALID_SOURCE")
        listing = self.folder / "list.ffconcat"
        listing.write_text("ffconcat version 1.0\nfile generated.mp4\n")
        self.invoke(source=str(listing), error="PROBE_FAILED")
        self.out.symlink_to(self.folder, target_is_directory=True)
        self.invoke(error="INVALID_OUTPUT")
        self.out = self.source
        self.invoke(error="INVALID_OUTPUT")
        self.assertEqual(media.digest(self.master), media.digest(self.source))

    def test_stream_validation(self):
        for stream, code in (("v", "EXPECTED_ONE_AUDIO"), ("a", "EXPECTED_ONE_VIDEO")):
            file = self.folder / f"{stream}.mp4"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", self.source,
                            "-map", f"0:{stream}:0", "-c", "copy", file], check=True)
            self.invoke(source=str(file), error=code)
        incomplete = self.folder / "short-audio.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", self.source, "-f", "lavfi", "-i",
                        "sine=d=2", "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                        incomplete], check=True)
        self.invoke(source=str(incomplete), error="INCOMPLETE_AUDIO")
        self.assertFalse(self.out.exists())

    def test_rotation_and_nonzero_input_clock(self):
        rotated = self.folder / "rotated.mp4"
        help_text = subprocess.check_output(["ffmpeg", "-hide_banner", "-h", "full"])
        rotate = (["-display_rotation", "90", "-i", self.source] if b"-display_rotation" in help_text else
                  ["-i", self.source, "-metadata:s:v:0", "rotate=90"])
        # The 1024-sample AAC lead-in is fractional in milliseconds. With a
        # 1 kHz movie clock older muxers start it 32 samples too early.
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *rotate,
                        "-output_ts_offset", "3", "-movie_timescale", "48000", "-c", "copy", rotated],
                       check=True)
        checks = self.invoke(source=str(rotated))["checks"]
        self.assertEqual(checks["source"]["rotation"], 90)
        self.assertEqual(checks["source"]["video_start_us"], 3000000)
        self.assertEqual(checks["output"]["rotation"], 0)
        self.assertEqual(checks["output"]["video_start_us"], 0)
        self.assertEqual((checks["output"]["width"], checks["output"]["height"]), (216, 384))
        self.assertEqual(checks["output"]["audio_duration_ms"], 7016)
        self.assertEqual(checks["anchors"][-1]["output_ms"], 7015)

    def test_nonzero_clock_rejects_audio_ending_32_samples_early(self):
        # Reproduce the actual short tail independently of the muxer's rounding.
        # The last millisecond still exists, but it has only 16 of 48 samples.
        short = self.folder / "short-tail.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", self.source,
                        "-itsoffset", "-0.000667", "-i", self.source, "-map", "0:v:0", "-map", "1:a:0",
                        "-output_ts_offset", "3", "-movie_timescale", "48000", "-c", "copy", short],
                       check=True)
        self.invoke(source=str(short), error="MISSING_AUDIO_SAMPLE")
        self.assertFalse(any(self.out.iterdir()))

    def test_black_and_silent_intervals_remain_review_cues(self):
        cues = self.folder / "cues.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                        "color=blue:s=160x90:r=25:d=4", "-f", "lavfi", "-i", "sine=r=44100:d=4",
                        "-vf", "drawbox=c=black:t=fill:enable='between(t,1,1.6)'",
                        "-af", "volume=0:enable='between(t,2,3)'", "-c:v", "libx264", "-c:a", "aac", cues],
                       check=True)
        result = self.invoke(source=str(cues), segments=[[0, 4000]], action_points_ms=[2500])
        self.assertFalse(result["time_compressed"])
        self.assertFalse(result["downscaled"])
        checks = result["checks"]
        self.assertEqual(checks["independent_review"], "pending")
        self.assertEqual(checks["scan"]["black_ms"][0][0], 1000)
        self.assertAlmostEqual(checks["scan"]["silence_ms"][0][0], 2000, delta=40)
        self.assertIsNone(checks["anchors"][1]["audio_correlation"])
