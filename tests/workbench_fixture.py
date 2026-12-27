"""Temporary, identity-free inputs for the installed-style OCS launcher."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WARM = "tech-warm-paper"
BLANK = "blank-neutral"
TEXT = (ROOT / "tests/fixtures/sort_dates.txt").read_text(encoding="utf-8")
TITLE = "用开源表格工具把错乱的日期排好序"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class WorkbenchCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.env = {"HOME": str(self.root), "TMPDIR": str(self.root), "PATH": os.environ["PATH"],
                    "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}

    def profile(self, preset=WARM, *, single=False):
        profile = self.root / preset
        public = profile / "public"
        shutil.copytree(ROOT / "community-profiles" / preset / "public", public)
        if single:
            path = public / "channel_dna.json"
            channel = read(path)
            channel["platforms"] = channel["platforms"][:1]
            write(path, channel)
        self.assertTrue(self.ocs("profile_coach", "validate", "--profile", profile)["ok"])
        return profile

    def ocs(self, engine, action, *args):
        proc = subprocess.run([ROOT / "scripts/ocs", engine, action, *args], cwd=self.root,
                              env=self.env, text=True, capture_output=True, timeout=30)
        self.assertIn(proc.returncode, (0, 1), proc.stderr)
        report = json.loads(proc.stdout)
        self.assertIs(report["ok"], proc.returncode == 0, (engine, action, report))
        if "error" in report:
            # A CLI exception cannot serve as evidence of a policy decision.
            self.assertEqual(action, "master-plan", report)
            self.assertIn("Render blocked by media gate:", report["error"])
        return report

    def lint(self, profile, text):
        path = self.root / "speech.txt"
        path.write_text(text, encoding="utf-8")
        result = self.ocs("script_style", "lint", "--workbench", "--profile", profile, "--script", path)
        self.assertEqual(path.read_text(encoding="utf-8"), text)
        self.assertEqual((result["particles_per_1k"], result["quirks_per_1k"]), (0, 0))
        return result

    def ffmpeg(self, *args):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args], cwd=self.root, env=self.env,
                       check=True, timeout=30)

    def source(self):
        # Six seconds. The filter button changes state, then the result row appears.
        self.video, self.audio = self.root / "grid.mov", self.root / "original.wav"
        grid = ("color=white:s=160x90:r=12:d=6,drawbox=x=8:y=6:w=50:h=15:c=gray:t=fill,"
                "drawbox=x=8:y=6:w=50:h=15:c=blue:t=fill:enable='gte(t,2)',"
                "drawbox=x=8:y=32:w=140:h=12:c=teal:t=fill:enable='gte(t,4)'")
        self.ffmpeg("-f", "lavfi", "-i", grid, "-f", "lavfi", "-i", "sine=f=700:r=48000:d=6",
                    "-c:v", "mpeg4", "-c:a", "pcm_s16le", self.video)
        self.ffmpeg("-i", self.video, "-map", "0:a", "-c:a", "copy", self.audio)
        for path in (self.video, self.audio):
            self.addCleanup(self.check_source, path, path.read_bytes())

    def check_clip(self, path):
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                                "-show_entries", "stream=duration,nb_read_frames", "-of", "json", path],
                               env=self.env, check=True, text=True, capture_output=True, timeout=30)
        stream, = json.loads(probe.stdout)["streams"]
        self.assertAlmostEqual(float(stream["duration"]), 6)
        self.assertEqual(int(stream["nb_read_frames"]), 72)

    def screen_states(self, path):
        # Sample the button and result row halfway through each two-second interval.
        pixels = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-an",
                                          "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"],
                                         env=self.env, timeout=30)
        self.assertEqual(len(pixels), 160 * 90 * 72)
        return [(pixels[start + 12 * 160 + 24] < 80, pixels[start + 36 * 160 + 24] < 170)
                for start in (frame * 160 * 90 for frame in (12, 36, 60))]

    def check_source(self, path, original):
        self.assertTrue(path.read_bytes() == original, f"Input changed: {path.name}")

    def shots(self, profile, *, segments=1, medium="real_screencast", asset=None):
        # v1 accepts a shot list from another editor. No overlay is requested.
        public = profile / "public"
        grammar = read(public / "edit_grammar.json")
        labels = {1: ["Show filter and result"], 3: ["Select the filter", "Apply it", "Check the row"]}[segments]
        shots = []
        for i, label in enumerate(labels):
            shots.append({
                "shot_id": f"S{i + 1}", "t_start": 6 * i / segments, "t_end": 6 * (i + 1) / segments,
                "visual_kind": "screencast" if medium in {"real_screencast", "result_replay"} else "motion_card",
                "layout_mode": "full_frame", "visual_medium": medium, "viewer_gain": label,
                "bespoke_motion_brief": label, "asset_path": str(asset or self.video),
            })
        return write(self.root / "shots.json", {
            "theme": read(public / "brand_visual.json"),
            "narrative_logic": read(public / "style_dna.json").get("narrative_logic"),
            "motion_fx_profile": grammar.get("motion_fx_profile"), "fx_ratio": 0,
            "shots": shots,
            "asset_gap_list": [{"gap_id": "operation", "shot_id": "S1", "priority": "P0",
                                "gap_type": "real_browser_recording", "requires_media": True}],
        })

    def checks(self, profile, shots, *extra):
        args = ("--workbench", "--profile", profile, "--shotlist", shots, *extra)
        director = self.ocs("video_director", "validate", *args)
        media = self.ocs("video_editing", "real-media-gate", *args)
        qa = self.ocs("qa_reviewer", "audit-dna", *args)
        self.assertEqual(director["media_authenticity_metrics"]["real_media_ratio"], media["real_media_ratio"])
        return director, media, qa

    def master(self, profile, shots, *extra, base=None):
        channel = read(profile / "public/channel_dna.json")
        # A previous mix or contact sheet must never satisfy this run.
        output = Path(tempfile.mkdtemp(dir=self.root))
        target = channel["platforms"][0]["platform"]
        result = self.ocs("video_editing", "master-plan", "--workbench", "--profile", profile, "--shotlist", shots,
                          "--platform", target, "--base-video", base or self.video,
                          "--voice-wav", self.audio, "--out-dir", output, *extra)
        if result["ok"]:
            self.assertEqual(Path(result["plan_path"]), output / "master_plan.json")
            self.assertEqual(read(result["plan_path"])["platform"], target)
        else:
            self.assertFalse((output / "master_plan.json").exists())
        return result

    def assert_gap_blocked(self, profile, *, other_media=False):
        shots = self.shots(profile)
        data = read(shots)
        if other_media:
            # A playable edit is present, but the required recording is offline.
            data["asset_gap_list"][0]["resolved_path"] = str(self.root / "absent.mov")
        else:
            del data["shots"][0]["asset_path"]
        write(shots, data)
        manifest = write(self.root / "confirmed.json", {"fulfilled_gap_ids": ["operation"]})
        args = (profile, shots, "--asset-manifest", manifest)
        director, media, qa = self.checks(*args)
        plan = self.master(*args)
        if not other_media:
            self.assertEqual(media["real_media_ratio"], 0)
        self.assertEqual([g["gap_id"] for g in media["unfulfilled_p0_asset_gaps"]], ["operation"])
        self.assertEqual([director["ok"], media["ok"], qa["ok"], plan["ok"]], [False] * 4, media["code"])
        code = "E_UNFULFILLED_P0_ASSET_GAP"
        self.assertIn(code, {e["code"] for e in director["errors"]})
        self.assertIn(code, {v["code"] for v in media["violations"]})
        self.assertTrue(media["render_blocked"])
        self.assertIn(code, qa["p0_codes"])
        self.assertIn(code, plan["error"])

    def encode(self, plan_path):
        # Only consume commands from the plan just built in the empty test directory.
        for command in read(plan_path)["commands"].values():
            if command:
                self.assertEqual(command[0], "ffmpeg")
                self.ffmpeg(*command[1:])
        return self.ocs("video_editing", "verify-master", "--plan", plan_path)

    def package(self, profile):
        self.source()
        # The second test signal isolates platform selection from the legacy mix requirement.
        signal = self.root / "second.wav"
        self.ffmpeg("-f", "lavfi", "-i", "sine=f=1013:r=48000:d=6", signal)
        plan = self.master(profile, self.shots(profile), "--bgm-wav", signal)
        self.assertTrue(plan["ok"], plan)
        measured = self.encode(plan["plan_path"])
        self.assertTrue(measured["ok"], measured["errors"])
        target = read(plan["plan_path"])["platform"]
        delivery = self.ocs("video_editing", "package-delivery", "--profile", profile, "--master-plan",
                            plan["plan_path"], "--title", TITLE, "--summary", "日期排序", "--out-dir", self.root / "copy")
        self.assertTrue(delivery["ok"], delivery)
        manifest = read(delivery["manifest_path"])
        self.assertTrue(manifest["master_verification"]["ok"])
        lines = Path(delivery["publish_copy_path"]).read_text(encoding="utf-8").splitlines()
        self.assertEqual([line[3:] for line in lines if line.startswith("## ")], manifest["platforms"])
        self.assertEqual(manifest["platform_copies"][target]["title"], TITLE)
        return target, manifest
