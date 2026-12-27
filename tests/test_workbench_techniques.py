"""Exercise the card contract, real emitted files and the project's existing permission gate."""
from __future__ import annotations

import argparse
from array import array
import json
import math
import os
from pathlib import Path
import shutil
from statistics import fmean
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from engines.video_editing.src import repair_media, technique_art as art
from engines.video_editing.src import technique_effects as fx, technique_examples as examples
from engines.video_editing.src import workbench_media as cut
from engines.workbench import assets, storage, techniques
from tests.workbench_fixture import ROOT, WorkbenchCase
from tests.workbench_story import make_pair


def cli(home, *args, ok=True):
    env = dict(HOME=str(home), TMPDIR=str(home), PATH=os.environ["PATH"], PYTHONUTF8="1",
               PYTHONNOUSERSITE="1")
    proc = subprocess.run([sys.executable, "-B", "-m", "engines.workbench.techniques", *args],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=240 if "--all" in args else 120)
    if proc.returncode != (0 if ok else 1) or str(home) in proc.stdout:
        raise AssertionError((proc.returncode, proc.stdout, proc.stderr))
    result = json.loads(proc.stdout)
    if result["ok"] is not ok:
        raise AssertionError(result)
    return result


class Catalog(WorkbenchCase):
    def test_shared_entry_uses_the_same_read_only_cards_without_a_workbench(self):
        def call(*args):
            proc = subprocess.run([ROOT / "scripts/ocs", "workbench", *args], cwd=self.root, env=self.env,
                                  text=True, capture_output=True, check=True, timeout=30)
            return json.loads(proc.stdout)
        route = call("route", "technique")
        self.assertEqual((route["skill"], route["steps"]), ("creator-video-editing", ["techniques list"]))
        rows = call("techniques", "list", "--intent", "盲测")["items"]
        self.assertEqual(rows, cli(self.root, "list", "--query", "延迟揭晓")["items"])
        self.assertEqual(rows, [call("techniques", "show", "T04@2")["card"]])
        self.assertFalse(list(self.root.iterdir()))

    def test_pinned_previous_cards_never_publish_new_content_under_the_old_name(self):
        desk = self.root / "desk"
        storage.initialize(desk)
        for row in techniques.list_cards():
            key = row["id"]
            current = 3 if key in ("T01", "T05", "T06", "T07") else 2
            self.assertEqual(row["revision"], current)
            for version in range(1, current):
                old = f"{key}@{version}"
                old_card, = techniques.list_cards(query=old)
                self.assertEqual(old_card["ref"], old)
                self.assertEqual(old_card["name"], row["name"])
                self.assertNotIn("search_terms", old_card)
                with self.assertRaisesRegex(ValueError, "旧修订"):
                    techniques.demo(desk, old)
        self.assertFalse((desk / "技法").exists())

    def test_ordinary_questions_and_original_terms_choose_the_same_card(self):
        for row in techniques.list_cards():
            for word in [row["name"], *row["intents"], *row["search_terms"]]:
                with self.subTest(query=word):
                    self.assertEqual(techniques.list_cards(query=word), [row])
            for field in ("name", "summary", "category", "source", "when", "avoid", "cost", "timing",
                          "variation", "keep"):
                self.assertNotRegex(row[field], r"[a-zA-Z0-9@/]")
        questions = {
            "T01": ("按钮太小", "看不清", "能不能把字放大一点？"),
            "T02": ("对比", "两边一起看一下", "把两个地方放一起比较"),
            "T03": ("删掉等待", "去掉停顿", "可以把中间的停顿剪掉吗？"),
            "T04": ("先别告诉我答案", "先别揭晓", "先让我猜猜看！"),
            "T07": ("背景声太大", "听不清", "声音对比", "这里的背景音太响了"),
        }
        for key, phrases in questions.items():
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    card, = techniques.list_cards(intent=phrase)
                    self.assertEqual(card["id"], key)
                    self.assertEqual(techniques.list_cards(query=phrase), [card])

    def test_explicit_mute_stays_compatible_and_soft_duck_uses_the_stems(self):
        for duration in (12, 250):
            bed = array("h", [5000, -3200]) * ((duration + 2) * 48)
            expected = bed[:]
            n, ramp = duration * 48, min(8 * 48, duration * 24)
            for i in range(n):
                gain = max(0, 1 - min(i, n - 1 - i) / ramp)
                for ch in (0, 1):
                    pos = 96 + i * 2 + ch
                    expected[pos] = round(expected[pos] * gain)
            repair_media.duck(bed, [1, duration + 1], 96)
            self.assertEqual(bed, expected)
        cue = array("h", [5000]) * (48 * 800)
        events = [("A", 150), ("B", 500)]
        def envelope(level):
            return examples.listening_envelope(cue, array("h", [level]) * len(cue), events, [50, 800])
        self.assertLess(envelope(3000)["floor_gain"], envelope(1500)["floor_gain"])
        self.assertEqual(envelope(1500)["attack_ms"], 100)
        self.assertEqual(envelope(1500)["release_ms"], 200)

    def test_drawn_prompts_are_short_chinese_and_clear_of_player_controls(self):
        titles = set()
        draw = art.Canvas.title

        def observe(canvas, text, cx, cy, color, size=42):
            self.assertRegex(text, r"^[\u4e00-\u9fff？]{1,4}$")
            self.assertLessEqual(cy + size / 2, art.TITLE_H)
            titles.add(text)
            draw(canvas, text, cx, cy, color, size)

        art.backdrop.cache_clear()
        self.addCleanup(art.backdrop.cache_clear)
        with mock.patch.object(art.Canvas, "title", observe):
            for material in techniques.MATERIALS:
                for row in techniques.list_cards():
                    for replay in (False, True):
                        art.backdrop(material, row["method"], replay, row["opening"])
                for method in ("reveal", "focus"):
                    art.panel(self.root / "cue.ppm", material, method, 0)
        self.assertEqual(len({row["opening"] for row in techniques.list_cards()}), 8)
        self.assertTrue({"谁先到？", "再看一次", "先到", "再看", "听一听", "再听一次"} <= titles)

    def test_import_and_intent_require_neither_tools_nor_a_project(self):
        parser = argparse.ArgumentParser()
        techniques.configure(parser.add_subparsers(dest="action").add_parser("techniques"))
        with mock.patch.object(storage, "root_for", side_effect=AssertionError), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError):
            rows = techniques.list_cards()
            direct = techniques.dispatch(parser.parse_args(["techniques", "list", "--query", "延迟揭晓"]))
            intent = techniques.list_cards(intent="让观众先猜一次")
            self.assertEqual(direct["items"], intent)
            self.assertEqual(intent, techniques.list_cards(category="叙事"))
            self.assertEqual(intent[0]["ref"], "T04@2")
            self.assertEqual(techniques.list_cards(intent="看清按钮")[0]["id"], "T01")
            self.assertEqual(techniques.list_cards(intent="听辨")[0]["id"], "T07")
            self.assertEqual(techniques.list_cards(query="T04@91"), [])
            self.assertEqual(techniques.list_cards(query="T040"), [])
            self.assertEqual(techniques.list_cards(query="T04@2"), intent)
            self.assertEqual({r["category"] for r in rows},
                             {"叙事", "镜头", "实操呈现", "动效", "节奏", "转场", "声音", "色彩"})
            for row in rows:
                self.assertEqual(row["kind"], "technique")
                self.assertIn(row["ref"], row["copy"])
                self.assertFalse(row["evidence"])
                self.assertNotIn("effect", row)
                for field in ("when", "cost", "avoid", "timing", "variation", "keep", "component"):
                    self.assertTrue(row[field])
        self.assertEqual(cli(self.root, "show", "T04@2")["card"], intent[0])
        self.assertIn("error", cli(self.root, "show", "T04@91", ok=False))
        self.assertEqual(cli(self.root, "list", "--query", "无此方法")["fallback"], "keep_original")

    def test_missing_tools_invalid_input_and_interruption_do_not_publish(self):
        desk = self.root / "desk"
        storage.initialize(desk)
        with mock.patch.object(shutil, "which", return_value=None):
            item = techniques.demo(desk, "T04")
            self.assertEqual(item["preview_status"], "missing_tools")
            self.assertNotIn("original", item)
        with mock.patch.object(shutil, "which", return_value="ffmpeg"), \
                mock.patch("engines.video_editing.src.technique_examples.build", side_effect=OSError):
            with self.assertRaises(OSError):
                techniques.demo(desk, "T04")
        self.assertEqual(list(desk.rglob("*.mp4")), [])
        self.assertEqual(list(desk.rglob(".demo-*")), [])
        for args in ({"variant": "../blind"}, {"material": "../meter"}):
            with self.assertRaises(ValueError):
                techniques.demo(desk, "T04", **args)
        linked = desk / "技法/示例/T04@2/race-blind"
        linked.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            techniques.demo(desk, "T04")
        self.assertEqual(techniques.list_cards(desk, query="T04")[0]["preview_status"], "unavailable")

    def test_read_only_comparison_rechecks_rights_controls_and_revision(self):
        desk = self.root / "desk"
        storage.initialize(desk)
        current = storage.create(desk, "测试色块", "local", "练习", None)
        project = storage.Project(desk, current["id"])
        files = make_pair(project.folder / "素材" / storage.MEDIA["video"])
        register = assets.scan(project, "video")
        refs = [row["ref"] for row in register["items"]]
        controls = dict(input="色块", setup="同一时基", sound="相同脉冲", mask="隐藏标志")

        def grant(ref, use="preview", **changes):
            nonlocal register
            register = assets.authorize(project, ref, register["catalog"], "generated", use,
                                        "自制测试", [], conditions=None if use == "revoked"
                                        else {**controls, **changes})

        with mock.patch.object(assets, "fingerprint", side_effect=AssertionError):
            self.assertEqual(techniques.compare(project, refs)["decision"], "keep_original")
        grant(refs[0])
        grant(refs[1], sound="静音")
        self.assertIn("sound", techniques.compare(project, refs)["challenge"])
        grant(refs[1])
        cmd = ["compare", "--root", desk, "--project", current["id"], "--base", current["base"],
               "--asset", refs[0], "--asset", refs[1]]
        result = cli(self.root, *cmd)
        self.assertEqual(result["decision"], "delay_reveal")
        self.assertEqual(result["writes"], [])
        self.assertEqual(result["sources"][1]["grant_revision"], 2)
        self.assertEqual(result["sources"][1]["use"], "preview")
        self.assertEqual(result["sources"][1]["grant_sha256"],
                         storage.digest(storage.encode(register["items"][1]["grant"])))
        self.assertEqual(cli(self.root, *cmd, "--teaching")["decision"], "explain_first")
        self.assertEqual(techniques.compare(project, refs[:1], teaching=True)["decision"], "explain_first")
        self.assertEqual(techniques.compare(project, [])["decision"], "keep_original")
        self.assertEqual(techniques.compare(project, refs[:1] * 2)["decision"], "keep_original")
        grant(refs[0], "revoked")
        with mock.patch.object(assets, "fingerprint", side_effect=AssertionError):
            self.assertEqual(techniques.compare(project, refs[:1], teaching=True)["decision"], "keep_original")
        grant(refs[0])
        files[0].write_bytes(b"new revision")
        self.assertEqual(cli(self.root, *cmd)["decision"], "keep_original")
        project.unchanged()
        project.commit(reason="校验旧修订")
        self.assertIn("error", cli(self.root, *cmd, ok=False))


def frame(path, ms, crop=""):
    return cut.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(ms / 1000), "-i", str(path),
                    "-map", "0:v:0", "-frames:v", "1", "-vf", crop or "scale=192:108",
                    "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])


def distance(pair, ms, crop=""):
    a, b = (frame(path, ms, crop) for path in pair)
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)


def rms(samples, start, end):
    span = samples[start * 48:end * 48]
    return math.sqrt(sum(value * value for value in span) / len(span))


def gray_frames(path, region="scale=96:54:flags=area"):
    raw = cut.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0",
                   "-vf", region, "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"])
    size = len(raw) // (examples.FPS * examples.LENGTH // 1000)
    return [raw[i:i + size] for i in range(0, len(raw), size)]


def assert_shape(test, path, ms, x, y, expected):
    # Read the two-colour shape cue in the decoded strip, independently of the metadata.
    rgb = frame(path, ms, f"crop=12:12:{x-6}:{y-6}")
    red, green = fmean(rgb[0::3]), fmean(rgb[1::3])
    test.assertGreater(green - red if expected == "圆球" else red - green, 35)


class Previews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.home = Path(cls.scratch.name).resolve()
        cls.desk = cls.home / "desk"
        storage.initialize(cls.desk)
        result = cli(cls.home, "demo", "--root", cls.desk, "--all")
        cls.rows = {row["id"]: row for row in result["items"]}

    def pair(self, row):
        return tuple(self.desk / row[role]["file"] for role in ("original", "effect"))

    def test_preview_is_not_action_evidence_or_a_write_to_a_project(self):
        for row in techniques.list_cards(self.desk):
            self.assertEqual(row["preview_status"], "verified")
            self.assertEqual(row["component_status"], "tested_example")
            self.assertEqual(row["independent_review"], "pending")
            self.assertEqual(row["native"], "untested")
            self.assertEqual(row["use"], "preview")
            self.assertFalse(row["evidence"])
            for role in ("original", "effect"):
                path = storage.local(self.desk, row[role]["file"])
                self.assertTrue(assets.inspect_media(path, "video")["proxy"])
                self.assertEqual(storage.fingerprint(path), row[role]["sha256"])
        self.assertFalse(list(self.desk.rglob(storage.DOC)))
        self.assertEqual(self.rows["T05"]["alternatives"][0]["status"], "candidate")

    def test_context_and_color(self):
        for key, ms, minimum, crop in (("T02", 1550, 12, "crop=90:90:616:126"), ("T08", 4850, 6, "")):
            pair = self.pair(self.rows[key])
            with self.subTest(card=key):
                self.assertGreater(distance(pair, ms, crop), minimum)
                self.assertLess(distance(pair, 500), 1)
                self.assertLess(distance(pair, 5750), 1)
                self.assertEqual(*(repair_media.pcm(p, 1) for p in pair))
        wide = techniques.demo(self.desk, "T01", variant="compare")
        self.assertEqual(wide["plan"]["framing"]["missing"][0]["label"], "菱形")
        self.assertEqual(wide["original"]["sha256"], wide["effect"]["sha256"])
        self.assertEqual(wide["component_status"], "retained")
        self.assertEqual(self.rows["T01"]["plan"]["framing"]["checked"], ["圆球"])

    def test_no_early_hint_then_the_correct_lane_with_context(self):
        for material, winner, ms in (("race", "圆球", 4850), ("meter", "菱形", 4700)):
            i = examples.SHAPES.index(winner)
            x, y = art.marker(material, i)
            for key in ("T01", "T05"):
                row = techniques.demo(self.desk, key, material=material)
                pair = self.pair(row)
                self.assertEqual(row["plan"]["target"], winner)
                self.assertEqual(*(repair_media.pcm(p, 1) for p in pair))
                region = f"crop=90:90:{x-45}:{y-45}" if key == "T05" else "scale=96:54:flags=area"
                before, after = (gray_frames(p, region) for p in pair)
                diff = [fmean(abs(x-y) for x, y in zip(a, b)) for a, b in zip(before, after, strict=True)]
                self.assertLess(max(diff[:3400 // 50]), 1)
                self.assertGreater(diff[ms // 50], 5)
                self.assertLess(diff[-1], 1)
                if key == "T05":
                    xx, yy = art.marker(material, 1-i)
                    self.assertLess(distance(pair, ms, f"crop=90:90:{xx-45}:{yy-45}"), 1)
                    self.assertLess(distance(pair, ms, f"crop=26:26:{x-13}:{y-13}"), 2)
                else:
                    assert_shape(self, pair[1], ms, 430, 45, winner)
                    # Both the finishing line and the lit lamp survive the magnification.
                    left, top, w, h = row["plan"]["box"]
                    px, py = round((x-left)*art.W/w), round((y-top)*art.H/h)
                    self.assertGreater(fmean(frame(pair[1], ms, f"crop=8:8:{px-4}:{py-4}")), 225)
                    if material == "race":
                        self.assertTrue(left < art.FINISH_X < left+w)
                    else:
                        self.assertTrue(top < art.FINISH_Y < top+h)
        shown = {c["id"]: c["material"] for c in techniques.list_cards(self.desk)}
        self.assertEqual((shown["T01"], shown["T05"]), ("race", "meter"))

    def test_fade_meets_the_actual_cut_and_never_brings_back_the_old_pass(self):
        for material, cut_ms in (("race", 3400), ("meter", 3400), ("race", 3000), ("meter", 3000)):
            if cut_ms == 3400:
                row = techniques.demo(self.desk, "T06", material=material)
                pair = self.pair(row)
            else:
                stage = self.home / "moved" / material / "files"
                stage.mkdir(parents=True)
                row = examples.build(stage, "dip", "break", material, replay_ms=cut_ms)
                pair = stage / "original.mp4", stage / "effect.mp4"
            event = next(e for e in row["events"] if e["label"] == "回看")
            self.assertEqual((event["source_ms"], event["effect_ms"]), (cut_ms, cut_ms))
            self.assertEqual(*(repair_media.pcm(p, 1) for p in pair))
            start, end = (t // 50 for t in row["plan"]["window_ms"])
            cut_index = cut_ms // 50
            levels = [fmean(frame) for frame in gray_frames(pair[1])]
            self.assertEqual(levels.index(min(levels)), cut_index)
            self.assertLess(levels[cut_index], 1)
            self.assertTrue(all(levels[i] > levels[i+1] for i in range(start, cut_index)))
            self.assertTrue(all(levels[i] < levels[i+1] for i in range(cut_index, end)))
            self.assertLessEqual(end * 50, cut_ms + 250)
            self.assertLess(distance(pair, end * 50), 1)
            # Match each dimmed heading to the first question or the replay prompt.
            original, effect = (gray_frames(p, "crop=224:68:272:20") for p in pair)
            def error(index, target):
                reference = original[target]
                gain = fmean(effect[index]) / fmean(reference)
                return fmean(abs(x - gain*y) for x, y in zip(effect[index], reference))
            for i in range(start, end + 1):
                if i != cut_index:
                    old, new = error(i, cut_index-1), error(i, cut_index)
                    correct, wrong = (old, new) if i < cut_index else (new, old)
                    self.assertLess(correct * 2, wrong, (material, cut_ms, i))

    def test_delayed_vs_instructional_cues_and_a_different_winner(self):
        first = self.rows["T04"]
        self.assertEqual((first["plan"]["first"], first["plan"]["difference_ms"]), ("圆球", 350))
        second = techniques.demo(self.desk, first["ref"], material="meter")
        self.assertEqual((second["plan"]["first"], second["plan"]["difference_ms"]), ("菱形", 450))
        self.assertNotEqual(first["original"]["sha256"], second["original"]["sha256"])
        strip = "crop=224:68:272:20"
        for row in (first, second):
            self.assertLess(distance(self.pair(row), 3350), 1)
            self.assertGreater(distance(self.pair(row), 3400, strip), 25)
            assert_shape(self, self.pair(row)[1], 3400, 319, 54, row["plan"]["first"])
            self.assertLess(row["plan"]["observed_until_ms"], row["plan"]["window_ms"][0])
        lesson = techniques.demo(self.desk, "T04", variant="teaching")
        self.assertEqual(first["original"]["sha256"], lesson["original"]["sha256"])
        self.assertGreater(distance(self.pair(lesson), 0, strip), 25)
        assert_shape(self, self.pair(lesson)[1], 0, 319, 54, "圆球")
        no_answer = techniques.demo(self.desk, "T04", variant="unmatched")
        self.assertEqual(no_answer["original"]["sha256"], no_answer["effect"]["sha256"])
        self.assertNotIn("first", no_answer["plan"])

    def test_elapsed_time_and_event_locations_in_both_streams(self):
        row = self.rows["T03"]
        self.assertEqual(row["sync"], "mapped")
        self.assertEqual(row["effect"]["duration_ms"], 5000)
        self.assertEqual(row["removed"], [{"source_ms": [2400, 3400], "at_ms": 2400}])
        for film, key, expected in zip(self.pair(row), ("source_ms", "effect_ms"),
                                       ([1450, 1800, 4850, 5200], [1450, 1800, 3850, 4200])):
            self.assertEqual([event[key] for event in row["events"]], expected)
            pcm = repair_media.pcm(film, 1)
            for event in row["events"]:
                ms = event[key]
                x, y = art.marker("race", examples.SHAPES.index(event["label"]))
                region = f"crop=6:6:{x-3}:{y-3}"
                self.assertLess(fmean(frame(film, ms - 50, region)), 185)
                self.assertGreater(fmean(frame(film, ms, region)), 225)
                self.assertLess(rms(pcm, ms - 50, ms - 5), 120)
                self.assertGreater(rms(pcm, ms + 10, ms + 75), 4000)

    def test_listening_windows_change_only_the_background(self):
        for material in ("race", "meter"):
            row = techniques.demo(self.desk, "T07", material=material)
            pair = self.pair(row)
            self.assertEqual(row["plan"]["mix_source"], "separate_stems")
            self.assertEqual(*(repair_media.frame_hashes(p) for p in pair))
            noisy, quiet = (repair_media.pcm(p, 1) for p in pair)
            self.assertLess(max(map(abs, quiet)), 32767)
            self.assertGreater(min(rms(quiet, t, t+10) for t in range(0, 6000, 10)), 200)

            def ratio(t):
                return rms(quiet, t, t+20) / rms(noisy, t, t+20)

            for start, end in row["plan"]["windows_ms"]:
                first, last = [e["effect_ms"] for e in row["events"] if start <= e["effect_ms"] < end]
                self.assertAlmostEqual(ratio(start-80), 1, delta=.06)
                self.assertAlmostEqual(ratio(end+60), 1, delta=.06)
                for a, b in ((start, first), (end, last+100)):
                    ramp = [ratio(a + (b-a)*i//4 - 10) for i in (1, 2, 3)]
                    self.assertTrue(.95 > ramp[0] > ramp[1] > ramp[2] > .1, ramp)
                self.assertAlmostEqual(ratio(first+150), row["plan"]["envelope"]["floor_gain"], delta=.04)
                for ms in (first, last):
                    # Projection on the generated 960 Hz tone separates it from the broadband bed.
                    def tone(samples):
                        return 2 * fmean(value * math.sin(2 * math.pi * i / 50)
                                         for i, value in enumerate(samples[ms*48:ms*48+4000]))
                    self.assertAlmostEqual(tone(quiet), tone(noisy), delta=300)
                    self.assertGreater(tone(quiet), 6500)
        target = self.home / "no-stems.mp4"
        with self.assertRaisesRegex(ValueError, "NEED_SEPARATE_TRACKS"):
            fx.render(pair[0], target, row["plan"], [])
        self.assertFalse(target.exists())

    def test_reuse_on_a_different_edit_and_fail_closed(self):
        original, _ = self.pair(self.rows["T03"])
        target = self.home / "short.mp4"
        with self.assertRaisesRegex(ValueError, "ACTION_REMOVED"):
            fx.render(original, target, dict(method="elide", window_ms=[1000, 2000]), [("gate", 1450)])
        self.assertFalse(target.exists())
        result = fx.render(original, target, dict(method="elide", window_ms=[2500, 3000]), [("again", 4850)])
        self.assertEqual(result["events"][0]["effect_ms"], 4350)
        self.assertEqual(result["effect"]["duration_ms"], 5500)
        before = storage.fingerprint(target)
        with self.assertRaisesRegex(ValueError, "EXPECTED_NEW_PREVIEW"):
            fx.render(original, target, self.rows["T03"]["plan"], [])
        self.assertEqual(before, storage.fingerprint(target))

    def test_reuse_tamper_and_forged_record_are_isolated(self):
        desk = self.home / "second"
        storage.initialize(desk)
        techniques.demo(desk, "T01", material="meter")
        self.assertEqual(techniques.list_cards(desk, query="T01")[0]["material"], "meter")
        row = techniques.demo(desk, "T01")
        self.assertEqual(techniques.list_cards(desk, query="T01")[0]["material"], "race")
        self.assertTrue(techniques.demo(desk, "T01@3")["reused"])
        path = desk / row["effect"]["file"]
        record = path.with_name("check.json")
        original = record.read_bytes()
        data = json.loads(original)
        data.pop("digest")
        data["evidence"] = True
        data["digest"] = storage.digest(storage.encode(data))
        record.write_bytes(storage.encode(data))
        self.assertEqual(techniques.list_cards(desk, query="T01")[0]["preview_status"], "unavailable")
        record.write_bytes(original)
        path.write_bytes(b"manual work")
        with self.assertRaises(ValueError):
            techniques.demo(desk, "T01")
        self.assertEqual(path.read_bytes(), b"manual work")
        self.assertNotIn("effect", techniques.list_cards(desk, query="T01")[0])
