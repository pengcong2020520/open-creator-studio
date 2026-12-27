"""Real preview edits on generated monitors, plus fail-closed authorization and rollback."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from array import array
from copy import deepcopy
from pathlib import Path
from unittest import mock

from engines.video_editing.src import repair_media as media
from engines.video_editing.tests import repair_sample
from engines.workbench import assets, edit, repairs, storage


class BoundaryTests(unittest.TestCase):
    def test_focus_needs_a_timed_reference_to_assess_framing(self):
        def framing(regions):
            return repairs._framing([40, 10, 60, 50], [200, 700], regions, 1000)

        reference = dict(label="指针", box=[40, 10, 60, 50], output_ms=[150, 300])
        self.assertEqual(framing([])["status"], "unassessed")
        self.assertEqual(framing([dict(reference, output_ms=[700, 850])])["status"], "unassessed")
        self.assertEqual(framing([reference])["status"], "declared_in_frame")
        partly_out = dict(reference, box=[39, 10, 60, 50])
        self.assertEqual(framing([partly_out])["missing"], [dict(partly_out, output_ms=[200, 300])])
        with self.assertRaisesRegex(ValueError, "INVALID_REFERENCE_REGION"):
            framing([dict(reference, box=[40, 0, 0, 50])])

    def test_no_cut_tail_speaking_face_anchor_or_clipping(self):
        stem = array("h", [0]) * 300
        sample = array("h", [0] * 15 + [1500] * 70 + [0] * 15)
        line = dict(output_ms=[30, 130], pause_ms=30, on_camera=False)
        for patch, changes, error in (
                (sample[20:], {}, "CHECK_AUDIO_BOUNDARY"),
                (sample[:-20], {}, "CHECK_AUDIO_BOUNDARY"),
                (sample, {"on_camera": True}, "LIP_SYNC_REQUIRED"),
                (sample, {"action_points_ms": [90]}, "CHECK_WORD_ANCHOR")):
            with self.subTest(error):
                self.assertEqual(media.voice_fit(stem, patch, dict(line, **changes), [200], 1)["conflict"], error)
        with self.assertRaisesRegex(ValueError, "MIX_CLIPPING"):
            media.mix([18000], [15000], 0, 1)
        stem[145] = 1024
        self.assertEqual(media.voice_fit(stem, sample, line, [200], 1)["available_ms"], 15)

    def test_evidence_ranges_use_source_time(self):
        note = {"shots": edit.timeline("test", [[500, 1000], [2000, 3000]]), "operations": [[2300, 2450]],
                "duration_ms": 1500}
        shot = note["shots"][1]["shot_id"]
        with self.assertRaisesRegex(ValueError, "PROTECTED_EVIDENCE"):
            repairs._change(note, {}, dict(op="focus", shot_id=shot, box=[0, 0, 16, 10], reason="复核"))
        result = repairs._impact(dict(output_ms=[400, 800], op="mix"), {"lines": []}, note, False)
        self.assertEqual([p["source_ms"] for p in result["parts"]], [[900, 1000], [2000, 2300]])


class SentenceHandoffTests(unittest.TestCase):
    """Contract tests for the two trusted callbacks, using a real newly generated WAV."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve() / "local"
        storage.initialize(root)
        key = storage.create(root, "步进测试", "sample", "测试", None)["id"]
        project = storage.Project(root, key)
        raw = project.folder / "test.wav"
        media.wav(raw, array("h", [0, 500, 0, -500]) * 19200, 1)
        sha = storage.fingerprint(raw)
        old = {"ref": "Q123abc@1", "sha256": storage.digest(b"first")}
        before = dict(old, duration_ms=1200)
        after = {"ref": "Q123abc@2", "sha256": sha}
        target = dict(segment_id="part", sentence_id="line")
        item = dict(**target, **after, action="voice", project=key, replaces=before, **media.measured_take(raw))
        item["file"] = f"配音/{storage.digest(storage.encode(item))}/{sha}.wav"
        self.audio = project.folder / item["file"]
        self.audio.parent.mkdir(parents=True)
        raw.rename(self.audio)
        project.commit(voice={"line": item})
        self.project = storage.Project(root, key)
        binding = dict(project=key, base=self.project.base)
        self.timeline = dict(**binding, duration_ms=5000, locks_ms=[], sentences=[
            dict(**target, output_ms=[1100, 2300], voice=old, on_camera=False),
            dict(segment_id="end", sentence_id="next", output_ms=[2450, 3450], movable=True, on_camera=False)])
        change = dict(before=before, after=after, output_ms=[1100, 2300], proposed_ms=[1100, 2700],
                      delta_ms=400, affected=["captions", "actions", "lip_sync"], consumers=["caption@1"])
        self.packet = dict(**binding, **target, artifact=item, repair=change, review={"state": "pending"},
                           display_text="核验", arrangement={"ref": "test@1", "sha256": storage.digest(b"test")},
                           alignment={"level": "sentence", "words": []})

    def propose(self, packet=None, check=None):
        checked = dict(self.packet, ok=True, status="checked", action="check")
        return repairs.plan_voice(self.project, packet or self.packet, read_timeline=lambda p: deepcopy(self.timeline),
                                  check_voice=check or (lambda p, sid, ref: checked))

    def test_gap_absolute_shift_locks_and_replay(self):
        result = self.propose()
        self.assertEqual(result["source_ms"], [0, 1600])
        self.assertEqual(result["proposed_ms"], [1100, 2700])
        self.assertEqual((result["consumed_ms"], result["overflow_ms"]), (150, 250))
        self.assertEqual(result["moves"][0]["to_ms"], [2700, 3700])
        self.assertEqual(result["alignment"]["words"], [])
        self.assertEqual(result, self.propose())
        for locks in ([2450], [3550]):
            self.timeline["locks_ms"] = locks
            blocked = self.propose()
            self.assertEqual((blocked["error"], blocked["moves"]), ("LOCKED_TIMING", []))
        self.timeline["locks_ms"] = []
        first, second = self.timeline["sentences"]
        first.update(voice=result["after"], output_ms=result["proposed_ms"])
        second.update(output_ms=result["moves"][0]["to_ms"])
        again = self.propose()
        self.assertEqual((again["status"], again["delta_ms"], again["moves"]), ("reused", 0, []))
        self.project.unchanged()

    def test_stale_bindings_and_false_permission_never_open_take(self):
        with mock.patch.object(repairs, "fingerprint", side_effect=AssertionError):
            for changes in (dict(base="stale"), dict(project="unknown"), dict(sentence_id="other"),
                            dict(segment_id="other"), dict(artifact=dict(self.packet["artifact"], duration_ms=1200))):
                with self.subTest(changes), self.assertRaisesRegex(ValueError, "STALE"):
                    self.propose(dict(self.packet, **changes))
            with self.assertRaisesRegex(ValueError, "VOICE_NOT_CLEARED"):
                self.propose(dict(self.packet, authorized=True), check=lambda *a: {"ok": False})
            self.timeline["sentences"][0]["voice"]["sha256"] = storage.digest(b"manual")
            with self.assertRaisesRegex(ValueError, "STALE_PREVIOUS_TAKE"):
                self.propose()

    def test_actual_take_and_current_timeline_are_rechecked(self):
        self.timeline["sentences"][0]["output_ms"] = [1100, 2250]
        with self.assertRaisesRegex(ValueError, "STALE_TIMELINE"):
            self.propose()
        self.timeline["sentences"][0]["output_ms"] = [1100, 2300]
        self.audio.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "TAKE_CHANGED"):
            self.propose()


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.sample = Path(scratch.name).resolve() / "case"
        repair_sample.demo(cls.sample, portable=False)
        cls.report = json.loads((cls.sample / "review.json").read_bytes())
        cls.key = cls.report["before"]["result"]["repairs"]["project"]

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve() / "studio"
        shutil.copytree(self.sample / "studio", self.root)
        self.folder = self.current().folder
        self.caption = self.report["caption"]["request"]
        self.voice = self.report["voice"]["request"]

    def current(self):
        return storage.Project(self.root, self.key)

    def do(self, request):
        return repairs.execute(self.root, self.key, self.current().base, request)

    def item(self, label):
        return self.report[label]["result"]["repairs"]

    def samples(self, label):
        return media.pcm(self.sample / (label + ".mp4"), 1)

    def test_locked_extension_only_produces_timed_handoff(self):
        result = self.report["conflict"]["result"]
        fit = result["change"]["fit"]
        self.assertEqual([fit[k] for k in ("extra_ms", "available_ms", "overflow_ms", "next_lock_ms")],
                         [400, 150, 250, 2050])
        self.assertEqual(result["error"], "LOCKED_TIMING")
        self.assertEqual(result["base"], self.report["before"]["result"]["base"])
        self.assertEqual(set(result["files"]), {"replacement", "patch"})
        handoff = json.loads((self.folder / result["files"]["patch"]["file"]).read_bytes())
        self.assertEqual(handoff["impact"]["changed_tracks"], [])
        self.assertTrue(handoff["handoff"]["blocked"])
        self.assertEqual(handoff["change"]["output_ms"], [900, 1900])
        self.assertEqual(len(media.pcm(self.sample / "conflict.wav", 1, formats="wav")), 1400 * 48)

    def test_voice_changes_only_one_window_with_an_intact_cue(self):
        before, after = self.samples("before"), self.samples("voice")
        self.assertEqual(before[:900*48], after[:900*48])
        self.assertEqual(before[1900*48:], after[1900*48:])
        self.assertNotEqual(before[1000*48:1700*48], after[1000*48:1700*48])
        for label, frequency in (("before", 460), ("voice", 760)):
            stem = self.folder / self.item(label)["files"]["stem"]["file"]
            raw = media.pcm(stem, 1, formats="wav")[1100*48:1700*48]
            rising = sum(x < 0 <= y for x, y in zip(raw, raw[1:]))
            self.assertAlmostEqual(rising / .6, frequency, delta=2)
        self.assertEqual(self.item("voice")["files"]["bed"], self.item("before")["files"]["bed"])
        self.assertEqual(self.item("voice")["impact"]["related_lines"], ["L01"])

    def test_verified_gap_moves_only_the_matched_subtitle_end(self):
        ref = next(r["ref"] for r in assets.records(self.current(), "audio")[2] if r["file"] == "breath.wav")
        response = self.do(dict(self.voice, asset=ref))["repairs"]
        first, second = response["timeline"]["lines"]
        self.assertEqual(first["output_ms"], [900, 2000])
        self.assertEqual(first["pause_ms"], 50)
        self.assertEqual(second, self.item("focus")["timeline"]["lines"][1])
        self.assertIn("subtitle", response["impact"]["changed_tracks"])
        self.assertTrue(response["checks"]["caption_readback"])

    def test_caption_is_one_track_and_preserves_copy(self):
        a, b = self.item("voice"), self.item("caption")
        self.assertTrue(b["checks"]["caption_readback"])
        self.assertEqual(b["metrics"]["encode_ms"], 0)
        self.assertEqual(b["checks"]["changed_frames"], 0)
        self.assertEqual(self.samples("voice"), self.samples("caption"))
        self.assertEqual(a["timeline"]["lines"][0], b["timeline"]["lines"][0])
        line = b["timeline"]["lines"][1]
        self.assertEqual(line["text"], a["timeline"]["lines"][1]["text"])
        self.assertNotEqual(line["caption"], line["text"])
        self.assertEqual(b["native"], "replacement_only")
        self.assertEqual(b["checks"]["independent_review"], "pending")

    def test_equal_length_then_original_and_focus_keep_cuts_and_sound(self):
        initial = media.frame_hashes(self.sample / "caption.mp4")
        times = media.inspect_media(self.sample / "caption.mp4")[1]
        for key in ("picture", "original", "focus"):
            result = media.frame_hashes(self.sample / (key + ".mp4"))
            changed = [t for t, x, y in zip(times, initial, result) if x != y]
            start, end = (6000000, 7250000) if key == "focus" else (3250000, 8750000)
            self.assertEqual(changed, [] if key == "original" else [t for t in times if start <= t < end])
            self.assertEqual(self.samples("caption"), self.samples(key))
            self.assertEqual(self.item(key)["change"]["action_points_ms"], [6500])
            self.assertTrue(self.item(key)["metrics"]["video_reencoded"])
        self.assertEqual(self.item("cover")["change"]["source_frame_us"], 6500000)
        self.assertEqual((self.sample / "cover.png").read_bytes()[:4], b"\x89PNG")
        self.assertEqual(self.item("cover")["files"]["preview"], self.item("picture")["files"]["preview"])
        for path, sha in self.report["originals"].items():
            self.assertEqual(storage.fingerprint(self.folder / path), sha)

    def test_silent_picture_never_replaces_authorized_sound(self):
        picture = self.item("picture")
        source, row, *_ = assets.resolve(self.current(), picture["change"]["asset"])
        self.assertFalse(row["probe"]["audio"])
        for path in (source, self.folder / picture["files"]["replacement"]["file"]):
            streams = media.probe(path, "stream=codec_type")["streams"]
            self.assertEqual([s["codec_type"] for s in streams], ["video"])
        for key in ("stem", "bed", "captions"):
            self.assertEqual(self.item("caption")["files"][key]["sha256"], picture["files"][key]["sha256"])
        self.assertFalse(picture["metrics"]["audio_reencoded"])
        self.current().restore(self.report["picture"]["result"]["snapshot"])
        previous = self.current()
        old = self.folder / self.item("caption")["files"]["preview"]["file"]
        sha = storage.fingerprint(old)
        with self.assertRaisesRegex(ValueError, "PICTURE_NOT_FRAME_ALIGNED"):
            self.do(dict(self.report["picture"]["request"], source_ms=[1, 5501]))
        self.assertEqual(storage.fingerprint(old), sha)
        previous.unchanged()

    def test_compare_requires_full_frame_but_lamp_alone_can_zoom(self):
        result = self.report["compare"]["result"]
        self.assertEqual(result["error"], "FOCUS_CROPS_REFERENCE")
        self.assertEqual(result["base"], self.report["original"]["result"]["base"])
        self.assertEqual(self.item("focus")["based_on"], result["base"])
        missing = result["change"]["framing"]["missing"]
        self.assertEqual([(r["label"], r["output_ms"]) for r in missing],
                         [("波形与游标", [6500, 6650]), ("时间和事件读数", [6000, 7250])])
        retained = self.sample / self.report["compare"]["retained"]
        self.assertEqual(storage.fingerprint(retained), self.item("original")["files"]["preview"]["sha256"])
        self.assertEqual(self.item("focus")["change"]["framing"]["checked"], ["指示灯"])

    def test_duck_and_foreground_control_keep_all_prior_repairs(self):
        full, ducked, dry = (self.samples(k) for k in ("focus", "duck", "dry"))
        control = self.report["dry"]
        self.assertEqual(control["role"], "test_only")
        self.assertEqual(control["base"], self.report["duck"]["result"]["base"])
        self.assertEqual(control["timeline_digest"], self.item("duck")["timeline_digest"])
        self.assertEqual(self.item("duck")["timeline"], dict(self.item("focus")["timeline"], duck_ms=[[6200, 6900]]))
        foreground = self.item("voice")["files"]["stem"]
        self.assertEqual(dry, media.pcm(self.folder / foreground["file"], 1, formats="wav"))
        focus = self.sample / "focus.mp4"
        captions = (self.folder / self.item("caption")["files"]["captions"]["file"]).read_bytes().strip()
        for key, samples in (("focus", full), ("duck", ducked)):
            files = self.item(key)["files"]
            self.assertEqual(files["stem"], foreground)
            bed = media.pcm(self.folder / files["bed"]["file"], 1, formats="wav")
            self.assertEqual(len(bed), len(dry))
            self.assertEqual(samples, array("h", (x+y for x, y in zip(dry, bed))))
        for key in ("focus", "duck", "dry"):
            path = self.sample / (key + ".mp4")
            if path != focus:
                self.assertEqual(media.inspect_media(path)[1], media.inspect_media(focus)[1])
                self.assertEqual(media.frame_hashes(path), media.frame_hashes(focus))
            embedded = media.run([*media.FF, *media.LOCAL, "-i", str(path), "-map", "0:s:0", "-f", "srt", "-"])
            self.assertEqual(embedded.replace(b"\r\n", b"\n").strip(), captions)
        self.assertEqual(full[:6200*48], ducked[:6200*48])
        self.assertEqual(full[6900*48:], ducked[6900*48:])
        section = slice(6210*48, 6890*48)
        self.assertNotEqual(full[section], dry[section])
        self.assertEqual(ducked[section], dry[section])
        self.assertGreater(max(dry[6500*48:6550*48]), 1000)

    def test_independent_start_without_a_bed(self):
        self.do({"op": "reset"})
        request = self.report["before"]["request"].copy()
        request.pop("bed")
        files = self.do(request)["repairs"]["files"]
        self.assertNotIn("bed", files)
        self.assertEqual(media.pcm(self.folder / files["preview"]["file"], 1),
                         media.pcm(self.folder / files["stem"]["file"], 1, formats="wav"))

    def test_idempotence_stale_base_and_reset(self):
        self.assertEqual(self.report["retry"]["status"], "reused")
        self.assertEqual(self.report["retry"]["base"], self.report["duck"]["result"]["base"])
        self.assertEqual(self.report["retry"]["encode_ms"], 0)
        self.assertEqual(self.current().data["repairs"], self.item("focus"))
        base = self.current().base
        reset = self.do({"op": "reset"})
        self.assertIsNone(self.current().data["repairs"])
        self.assertEqual(self.do({"op": "reset"})["base"], reset["base"])
        with self.assertRaisesRegex(ValueError, "修订"):
            repairs.execute(self.root, self.key, base, self.caption)
        self.assertEqual(self.current().restore(reset["snapshot"])["repairs"], self.item("focus"))

    def test_actual_revocation_precedes_all_sources_and_previews(self):
        project = self.current()
        ref = self.voice["asset"]
        assets.authorize(project, ref, storage.digest(assets.records(project, "audio")[1]),
                         "generated", "revoked", "offline", [], category="audio")
        with mock.patch.object(assets, "resolve", side_effect=AssertionError), \
                mock.patch.object(edit, "active", side_effect=AssertionError), \
                mock.patch.object(repairs, "fingerprint", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "MISSING_PERMISSION"):
                self.do(self.caption)
            with self.assertRaisesRegex(ValueError, "INVALID_REQUEST"):
                self.do(dict(self.voice, authorized=True))
        self.assertEqual(project.base, self.current().base)

    def test_revocation_during_encoding_prevents_publication(self):
        project = self.current()
        folders = set((self.folder / "预览/局改").iterdir())
        verify = media.verify

        def revoke(*args):
            result = verify(*args)
            assets.authorize(project, self.voice["asset"], storage.digest(assets.records(project, "audio")[1]),
                             "generated", "revoked", "changed", [], category="audio")
            return result

        with mock.patch.object(media, "verify", revoke), self.assertRaisesRegex(ValueError, "MISSING_PERMISSION"):
            self.do(self.caption)
        self.assertEqual(project.base, self.current().base)
        self.assertEqual(set((self.folder / "预览/局改").iterdir()), folders)

    def test_cover_requires_actual_formal_diagram_permission(self):
        project = self.current()
        request = self.report["picture"]["request"]
        first = self.item("before")["timeline"]["lines"][0]["shot_id"]
        cover = self.do(dict(op="cover", shot_id=first, at_ms=501))["repairs"]
        self.assertEqual(cover["change"]["asset"], project.data["plan"]["asset"])
        self.assertEqual(cover["change"]["source_frame_us"], 500000)
        project = self.current()
        assets.authorize(project, request["asset"], storage.digest(assets.records(project, "video")[1]),
                         "diagram", "preview", "temporary", [], category="video")
        result = self.do(request)
        with mock.patch.object(edit, "active", side_effect=AssertionError), \
                self.assertRaisesRegex(ValueError, "COVER_NOT_CLEARED"):
            self.do(self.report["cover"]["request"])
        self.assertEqual(self.current().base, result["base"])

    def test_no_overlays_no_false_grant_no_bad_trims(self):
        picture = self.report["picture"]["request"]
        focus = self.report["focus"]["request"].copy()
        focus.pop("output_ms")
        for change, error in ((dict(picture, source_ms=[0, 5499]), "DURATION_CONFLICT"),
                              (dict(picture, source_ms=[1, 5501]), "PICTURE_NOT_FRAME_ALIGNED"),
                              (dict(focus, box=[0, 0, 1920, 1080]), "INVALID_FOCUS_BOX"),
                              (dict(focus, output_ms=[1200, 4800]), "FOCUS_OUTSIDE_SHOT"),
                              (dict(focus, output_ms=[4700, 5500]), "RESTORE_SHOT_FIRST"),
                              (self.report["cover"]["request"], "COVER_NOT_CLEARED"),
                              (dict(self.caption, text="改词"), "INVALID_REQUEST")):
            with self.subTest(error), self.assertRaisesRegex(ValueError, error):
                self.do(change)
        self.do({"op": "reset"})
        draft = deepcopy(self.report["before"]["request"])
        with self.assertRaisesRegex(ValueError, "EMBEDDED_TEXT_OVERLAP"):
            self.do(dict(draft, burned_ms=[[930, 1120]]))
        draft["lines"][1]["output_ms"] = [1500, 2100]
        with self.assertRaisesRegex(ValueError, "不重叠"):
            self.do(draft)

    def test_preview_and_original_tamper(self):
        candidate = self.folder / self.item("focus")["files"]["preview"]["file"]
        candidate.write_bytes(b"manual edit")
        with self.assertRaisesRegex(ValueError, "PATCH_CHANGED"):
            self.do(self.caption)
        self.assertEqual(candidate.read_bytes(), b"manual edit")
        original = self.folder / "素材/视频/clock.mp4"
        original.write_bytes(b"different source")
        with self.assertRaisesRegex(ValueError, "内容变化"):
            self.do(self.caption)

    def test_changed_timeline_or_symlink_does_not_trigger_reuse(self):
        data = self.current().data["repairs"]
        file = self.folder / data["files"]["patch"]["file"]
        file.unlink()
        file.symlink_to(self.sample / "review.json")
        with self.assertRaisesRegex(ValueError, "拒绝链接"):
            self.do(self.report["focus"]["request"])
        data["timeline"]["lines"][0]["text"] = "changed"
        self.current().commit(repairs=data)
        with self.assertRaisesRegex(ValueError, "REPAIR_STATE_CHANGED"):
            self.do(self.caption)

    def test_no_tool_or_failed_readback_preserves_prior(self):
        project = self.current()
        with mock.patch.dict(os.environ, PATH=""):
            disabled = self.do(self.voice)
            self.assertEqual(disabled["status"], "plan_only")
            self.assertEqual(disabled["missing"], ["ffmpeg", "ffprobe"])
        with mock.patch.object(media, "verify", side_effect=ValueError("failed readback")), \
                self.assertRaisesRegex(ValueError, "failed readback"):
            self.do(self.caption)
        self.assertEqual(self.current().base, project.base)
        self.assertFalse(list(project.folder.glob(".repair-*")))


if __name__ == "__main__":
    unittest.main()
