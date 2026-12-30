"""Exercise direct cuts with local colors and test tones only."""
from __future__ import annotations

import json
import math
import os
import subprocess
from pathlib import Path
from unittest import mock

from engines.video_editing.src import direct, repair_media, workbench_media
from engines.video_editing.src.editing import subtitle_lint_and_emit
from tests.workbench_fixture import ROOT, WorkbenchCase


class DirectEditing(WorkbenchCase):
    def setUp(self):
        super().setUp()
        self.clip = self.root / "test signal.mp4"
        self.out = self.root / "cut.mp4"
        self.ffmpeg("-f", "lavfi", "-i", "color=red:s=160x90:r=20:d=13,"
                    "drawbox=c=blue:t=fill:enable='gte(t,7)'",
                    "-f", "lavfi", "-i", "aevalsrc='0.15*sin(2*PI*if(lt(t,7),400,800)*t)':s=48000:d=13",
                    "-c:v", "libx264", "-c:a", "aac", self.clip)
        self.addCleanup(self.assert_unchanged, self.clip, self.clip.read_bytes())

    def assert_unchanged(self, path, raw):
        self.assertEqual(path.read_bytes(), raw)

    def invoke(self, *args, fail=False):
        proc = subprocess.run([ROOT / "scripts/ocs", *args], env=self.env, cwd=self.root,
                              timeout=45, text=True, capture_output=True)
        self.assertEqual(proc.returncode, int(fail), proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertIs(report["ok"], not fail)
        self.assertFalse(list(self.root.rglob("本期.md")))
        self.assertFalse(list(self.root.rglob(".ocs-source.json")))
        return report

    def test_peek_keeps_sound_burns_running_source_clock_and_can_mute(self):
        args = ("peek", "--source", self.clip, "--start", "7", "--end", "12.5")
        report = self.invoke(*args, "--out", "preview", "--frames", "3")
        path = Path(report["output"])
        self.assertEqual((report["video_ms"], report["audio_ms"]), (5500, 5500))
        self.assertEqual(len(report["stills"]), 3)
        for image in report["stills"]:
            self.assertTrue(Path(image).read_bytes().startswith(b"\x89PNG"))
        self.assertGreater(tone(repair_media.pcm(path, 1), 800), 900)
        # Decode the seconds digit from actual pixels at 0 and 1 s, independent of the report.
        for t, rows in ((0, [7, 1, 1, 1, 1]), (1, [7, 5, 7, 5, 7])):
            raw = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(t), "-i", path,
                                           "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
            self.assertEqual([sum((raw[(78 + 2*y)*160 + 58 + 2*x] > 120) << (2-x) for x in range(3))
                              for y in range(5)], rows)
        silent = self.invoke(*args, "--out", "silent", "--mute")
        self.assertIsNone(silent["audio_ms"])
        self.assertEqual(silent["stills"], [])
        self.assertEqual(len(workbench_media.probe(silent["output"], "stream=codec_type")["streams"]), 1)
        self.invoke("render", "--source", path, "--out", self.out, fail=True)

    def test_result_first_replay_verified_by_color_and_audio_with_voice_bed_and_pause(self):
        for name, hz, duration in (("voice", 600, 2), ("bed", 200, 15)):
            self.ffmpeg("-f", "lavfi", "-i", f"sine=f={hz}:r=48000:d={duration}", name+".wav")
        srt = self.root / "pause.srt"
        srt.write_text("1\n00:00:00,500 --> 00:00:01,000\n停！\n\n"
                       "2\n00:00:05,500 --> 00:00:06,200\n原声\nFirst click.\n")
        report = self.invoke("render", "--source", self.clip, "--segment", "7", "12.5", "--segment", "0", "3",
                             "--segment", "7", "12.5", "--voice", "voice.wav", "--bed", "bed.wav",
                             "--srt", srt, "--out", self.out)
        self.assertEqual((report["video_ms"], report["audio_ms"], report["frames"]), (14000, 14000, 280))
        self.assertFalse(report["scan"]["clipping_risk"])
        samples = repair_media.pcm(self.out, 1)
        self.assertGreater(tone(samples, 600), 800)
        self.assertGreater(tone(samples, 200, 3), 150)
        self.assertLess(tone(samples, 200), tone(samples, 200, 3) / 2)
        frames = workbench_media.thumbnails(self.out, [60, 120, 180])
        for sec, color, hz in ((3, 2, 800), (6, 0, 400), (9, 2, 800)):
            self.assertGreater(frames[sec * 20][color], 200)
            self.assertGreater(tone(samples, hz, sec), 550)
            self.assertLess(tone(samples, 1200-hz, sec), 50)
        track = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", self.out,
                                         "-map", "0:s", "-f", "srt", "-"], text=True)
        self.assertEqual(track.strip(), srt.read_text().strip())

    def test_multiple_sources_and_existing_silent_cut(self):
        self.ffmpeg("-f", "lavfi", "-i", "color=green:s=128x72:r=25:d=2", "-c:v", "libx264", "silent.mp4")
        self.ffmpeg("-f", "lavfi", "-i", "sine=f=600:r=44100:d=1", "take.wav")
        full = self.invoke("render", "--source", "silent.mp4", "--voice", "take.wav", "--out", self.out)
        self.assertEqual((full["video_ms"], full["audio_ms"]), (2000, 2000))
        joined = self.invoke("render", "--clip", self.clip, "0", "1.25", "--clip", "silent.mp4", "0.5", "1.5",
                             "--out", "joined.mp4")
        self.assertEqual((joined["audio_ms"], joined["video_ms"]), (2250, 2250))
        self.assertEqual(joined["source_ms"], [[0, 1250], [500, 1500]])
        self.assertTrue(joined["scan"]["silence_ms"])

    def test_variable_frame_intervals_use_one_clock_for_the_preview_and_overlay(self):
        self.ffmpeg("-i", self.clip, "-t", "8", "-vf", "select='not(eq(mod(n,5),3))'",
                    "-fps_mode", "passthrough", "-c:v", "libx264", "-c:a", "aac", "variable.mp4")
        report = self.invoke("peek", "--source", "variable.mp4", "--start", "6", "--end", "7.5",
                             "--out", "preview")
        self.assertEqual(report["frames"], 24)
        self.assertLessEqual(abs(report["video_ms"] - report["audio_ms"]), 32)

    def test_paths_ranges_and_existing_outputs_are_protected(self):
        source = self.clip.rename(self.root / "peek.mp4")
        self.addCleanup(source.rename, self.clip)
        peek = ("peek", "--source", source, "--start", "0", "--end", "1")
        self.invoke(*peek, "--out", self.root, fail=True)
        self.invoke("render", "--source", source, "--out", source, fail=True)
        self.out.write_bytes(b"manual")
        self.invoke("render", "--source", source, "--out", self.out, fail=True)
        self.assertEqual(self.out.read_bytes(), b"manual")
        alias = self.root / "alias.mp4"
        alias.symlink_to(source)
        self.invoke("render", "--source", source, "--out", alias, fail=True)
        self.invoke("render", "--source", alias, "--out", "new.mp4", fail=True)
        alias.unlink()
        os.link(source, alias)
        self.invoke("render", "--source", source, "--out", alias, fail=True)
        alias.unlink()
        for start, end in (("1", "1"), ("5", "2"), ("0", "13.001"), ("nan", "1"), ("-1", "1")):
            self.invoke("render", "--source", source, "--segment", start, end, "--out", "new.mp4", fail=True)
        self.invoke(*peek, "--out", "../escape", fail=True)
        (self.root / "empty.mp4").touch()
        self.invoke("render", "--source", "empty.mp4", "--out", "new.mp4", fail=True)
        (self.root / ".工作台.json").touch()
        denied = self.invoke(*peek, "--out", "preview", fail=True)
        self.assertEqual(denied["error"], "USE_WORKBENCH")
        self.assertFalse((self.root / "new.mp4").exists())
        self.assertFalse((self.root / "preview").exists())

    def test_pause_allowed_but_invalid_timing_blocks_both_paths(self):
        pause = {"start_s": 0.0, "end_s": 1.0, "text": "停！"}
        for text in ("停", "停！"):
            result = subtitle_lint_and_emit([dict(pause, text=text)], min_chars=4)
            self.assertTrue(result["ok"])
            self.assertEqual(result["qa"]["warning_count"], 1)
            self.assertIn(text.encode(), repair_media.subtitles([dict(output_ms=[0, 1000], caption=text)]))
        for lo, hi in ((.5, 1.5), (2, 1.5), (2, 2)):
            self.assertFalse(subtitle_lint_and_emit([pause, dict(pause, start_s=lo, end_s=hi)])["ok"])
            with self.assertRaisesRegex(ValueError, "CAPTION_TIMING_OR_TEXT"):
                repair_media.subtitles([dict(output_ms=[0, 1000], caption="停！"),
                                        dict(output_ms=[int(lo*1000), int(hi*1000)], caption="好")])
        srt = self.root / "test.srt"
        for start, end in (("00,800", "01,500"), ("02,000", "01,000"), ("01,000", "13,001")):
            srt.write_text("1\n00:00:00,000 --> 00:00:01,000\n停！\n\n"
                           f"2\n00:00:{start} --> 00:00:{end}\n好\n")
            self.invoke("render", "--source", self.clip, "--srt", srt, "--out", self.out, fail=True)
            self.assertFalse(self.out.exists())

    def test_failed_hardware_attempt_cleans_staging_file_before_software_retry(self):
        dest = self.root / "staging.mp4"
        def attempt(command, *args):
            if "-encoders" in command:
                return b"h264_videotoolbox"
            if "h264_videotoolbox" in command:
                dest.write_bytes(b"incomplete")
                raise direct.MediaError("HARDWARE_ENCODE")
            self.assertFalse(dest.exists())
            return workbench_media.run(command, *args)
        with mock.patch.object(direct.sys, "platform", "darwin"), mock.patch.object(direct, "run", attempt):
            encoder = direct.encode([*repair_media.FF, "-i", str(self.clip), "-t", "1"], dest, (160, 90), 20)
        self.assertEqual(encoder, "libx264")
        self.assertEqual(workbench_media.probe(dest, "stream=codec_name")["streams"][0]["codec_name"], "h264")


def tone(samples, hz, sec=0):
    """Measure a single frequency over a 100 ms window, away from edit points."""
    start = sec * 48000 + 4800
    return abs(sum(x * math.sin(2 * math.pi * hz * n / 48000)
                   for n, x in enumerate(samples[start:start+4800]))) / 2400
