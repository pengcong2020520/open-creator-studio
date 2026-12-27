"""Real local media for the happy path. Spies fail closed on denied reads and calls."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import wave

from engines.digital_human.src import local_clip
from engines.voice_tts.src import sentence
from engines.workbench import assets, storage, voice
from tests.workbench_fixture import WorkbenchCase, read
from tests.workbench_voice import Example, exercise


@contextmanager
def no_media_access():
    with ExitStack() as guards:
        for target, function in [(assets, "resolve"), (storage, "fingerprint"), (sentence, "synthesize"),
                                 (sentence, "measure"), (local_clip, "adapt"), (subprocess, "run")]:
            guards.enter_context(mock.patch.object(target, function, side_effect=AssertionError(function)))
        original = Path.open

        def plain_files_only(path, *args, **kwargs):
            if path.suffix.lower() not in (".json", ".md"):
                raise AssertionError(f"Unexpected media read: {path.name}")
            return original(path, *args, **kwargs)

        guards.enter_context(mock.patch.object(Path, "open", plain_files_only))
        yield


class VoiceJourney(WorkbenchCase):
    def test_cli_incremental_replacement_and_anonymous_clip(self):
        report = exercise(self.root)
        folder = self.root / report["folder"]
        events = read(self.root / "events.json")
        before, after, longer = (events[key] for key in ("S2-L1", "changed", "longer"))
        self.assertEqual(events["no_permit"]["status"], "missing_sentence")
        self.assertEqual(events["cached"]["status"], "reused")
        self.assertEqual(events["S1-L1"]["spoken_text"], events["S1-L1"]["display_text"])
        self.assertEqual(after["display_text"], before["display_text"])
        self.assertNotEqual(after["spoken_text"], before["spoken_text"])
        self.assertEqual(after["artifact"]["inputs"]["lexicon"]["ref"], "reading@1")
        self.assertEqual(after["repair"]["delta_ms"], 0)
        self.assertEqual(longer["repair"]["delta_ms"], 400)
        self.assertEqual(longer["repair"]["proposed_ms"], [1100, 2700])
        self.assertEqual(longer["repair"]["consumers"], ["caption@1", "click@1"])
        self.assertIn("locks", longer["repair"]["affected"])
        self.assertEqual(longer["review"]["sentence_ids"], ["S1-L1", "S2-L1", "S3-L1"])
        self.assertEqual(longer["review"]["tail_ms"], [2400, 2700])
        self.assertEqual([r["planned_ms"] for r in longer["review"]["adjacent"]], [[700, 1000], [2450, 2750]])
        self.assertEqual(longer["review"]["state"], "pending")
        self.assertEqual(longer["repair"]["changed_downstream"], [])
        self.assertEqual(longer["alignment"]["words"], [])
        self.assertEqual(events["longer_hashes"]["check"]["checked_untouched_count"], 2)
        self.assertTrue(events["changed_hashes"]["check"]["ok"])
        for event in (before, after, longer):
            item = event["artifact"]
            path = folder / item["file"]
            self.assertEqual(storage.fingerprint(path), item["inputs"]["asset"]["sha256"])
            with wave.open(str(path)) as pcm:
                self.assertEqual(item["source_samples"], [0, pcm.getnframes()])
                self.assertEqual(item["duration_ms"], pcm.getnframes() * 1000 / pcm.getframerate())
        clip = events["clip"]["artifact"]
        self.assertEqual(clip["source_ms"], [400, 1600])
        self.assertEqual(clip["inputs"]["audio"]["sha256"], before["artifact"]["sha256"])
        self.assertEqual((clip["frames"], clip["size"]), (30, [96, 96]))
        self.assertTrue(clip["pcm_verified"])
        self.assertFalse(clip["face_generated"])
        # Re-decode the actual frame range; duration and a manifest alone cannot prove the cut.
        def pictures(path, *filters):
            return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", path, *filters,
                                            "-an", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"],
                                           env=self.env, timeout=30)

        expected = pictures(folder / "素材/视频/grid.mp4", "-vf", "trim=start_frame=10:end_frame=40,crop=96:96")
        actual = pictures(folder / clip["file"])
        self.assertEqual(len(actual), len(expected))
        self.assertLess(sum(abs(a - b) for a, b in zip(expected, actual)) / len(actual), 5)
        self.assertIn(clip["ref"], after["repair"]["affected"])
        self.assertEqual(list((folder / "出镜").rglob("*.mov")), [folder / clip["file"]])
        self.assertFalse((folder / "交付").exists() or (folder / "预览").exists())
        for key in ("voice_only", "other_segment", "revoked", "expired"):
            self.assertEqual(events[key]["status"], "skipped")
        for key in ("revoked", "expired"):
            self.assertEqual(events[key]["affected"], [clip["ref"]])


class VoiceControls(WorkbenchCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.fixture = Example(Path(temp.name))

    def setUp(self):
        super().setUp()
        f = self.sample = copy.deepcopy(self.fixture)
        root = self.root / f.root.name
        shutil.copytree(f.root, root)
        f.folder = root / f.folder.relative_to(f.root)
        f.root = root
        f.env = self.env
        self.line = f.middle
        self.key = f.middle["sentence_id"]

    def execute(self, action="sentence", audio=None):
        with voice.directory_lock(self.sample.folder):
            return voice.run(self.sample.project(), action, self.key, audio)

    def initial_audio(self):
        self.sample.permit(self.line)
        result = self.execute()
        self.assertTrue(result["ok"], result)
        return result["artifact"]

    def test_no_confirmation_spoofed_request_wrong_line_and_original_skip(self):
        f = self.sample
        self.line.update(authorized=True, confirmed=True)
        f.confirm()
        with no_media_access():
            self.assertEqual(self.execute()["missing"][0]["sentence_id"], self.key)
            self.assertFalse(voice.run(f.project(), "sentence", "absent")["ok"])
            f.project().commit(confirmed=True)
            self.assertEqual(self.execute()["status"], "needs_confirmation")
        self.line["original"] = True
        f.confirm()
        with no_media_access():
            self.assertEqual(self.execute()["status"], "skipped")
        self.line.pop("original")
        f.lines.append(copy.deepcopy(self.line))
        f.confirm()
        with no_media_access():
            self.assertEqual(self.execute()["status"], "needs_confirmation")
        self.assertFalse((f.folder / "配音").exists())

    def test_voice_and_portrait_gate_every_scope_before_any_reads(self):
        audio = self.initial_audio()
        f = self.sample
        with no_media_access():
            self.assertFalse(self.execute("portrait", audio["ref"])["ok"])
        f.permit(self.line, "portrait")
        clip = self.execute("portrait", audio["ref"])["artifact"]
        for purpose, op in (("voice", "sentence"), ("portrait", "portrait")):
            path = f.permit(self.line, purpose)
            record = read(path)
            for field, change in [("project", "other"), ("segment_id", "elsewhere"), ("sentence_id", "other"),
                                  ("platform", "other"), ("environment", "remote"), ("identity", "somebody"),
                                  ("purpose", "cover"), ("purpose", "training"), ("backend", "paid"),
                                  ("asset", {}), ("purpose", "voice" if purpose == "portrait" else "portrait")]:
                with self.subTest(field=field, change=change, purpose=purpose), no_media_access():
                    f.permit(self.line, purpose, scope={**record["scope"], field: change})
                    self.assertFalse(self.execute(op, audio["ref"])["ok"])
                    self.assertFalse(self.execute("check-portrait", audio["ref"])["ok"])
            for changes in ({"state": "revoked"}, {"valid_from": int(time.time()) + 60},
                            {"expires": int(time.time())}, {"expires": True}, {"ref": "other@2"}):
                with self.subTest(changes=changes), no_media_access():
                    f.permit(self.line, purpose, **changes)
                    blocked = self.execute(op, audio["ref"])
                    self.assertFalse(blocked["ok"])
                    self.assertIn(clip["ref"], blocked["affected"])
            storage.save(path, storage.encode(record), previous=path.read_bytes())
        with no_media_access():
            self.assertFalse(self.execute("portrait", "other@1")["ok"])
            self.assertFalse(self.execute("check", "other@1")["ok"])

    def test_stale_voice_revoked_asset_and_restored_history_never_reactivate_permission(self):
        f = self.sample
        previous = self.initial_audio()
        base = f.project().base
        f.project().commit(reason="test-revision")
        f.permit(self.line, state="revoked")
        f.project().restore(base)
        with no_media_access():
            self.assertEqual(self.execute("check")["affected"], [previous["ref"]])
        f.permit(self.line)
        for use in ("preview", "revoked", "final"):
            index = assets.scan(f.project(), "audio")
            assets.authorize(f.project(), f.refs["middle"], index["catalog"], "generated", use,
                             "updated", [], "audio")
            with no_media_access():
                self.assertFalse(self.execute()["ok"])
        self.assertEqual(storage.fingerprint(f.folder / previous["file"]), previous["sha256"])

    def test_new_voice_invalidates_only_linked_clip_even_at_equal_length(self):
        f = self.sample
        audio = self.initial_audio()
        f.permit(self.line, "portrait")
        ref = audio["ref"]
        clip = self.execute("portrait", ref)["artifact"]
        self.assertEqual(self.execute("check-portrait", ref)["status"], "checked")
        other = f.lines[0]
        f.permit(other)
        other_ref = f.cli("sentence", other)["artifact"]["ref"]
        f.permit(other, "portrait")
        preserved = f.cli("portrait", other, other_ref)["artifact"]
        self.line["voice"].update(permit="replacement@1", asset=f.refs["changed"])
        f.confirm()
        with no_media_access():
            self.assertFalse(self.execute("portrait", ref)["ok"])
        f.permit(self.line)
        result = self.execute()
        self.assertEqual(result["repair"]["delta_ms"], 0)
        self.assertIn(clip["ref"], result["repair"]["affected"])
        self.assertNotIn(preserved["ref"], result["repair"]["affected"])
        with no_media_access():
            self.assertFalse(self.execute("portrait", ref)["ok"])
            self.assertFalse(self.execute("portrait", result["artifact"]["ref"])["ok"])
        self.assertEqual(f.cli("portrait", other, other_ref)["artifact"], preserved)
        self.assertEqual(storage.fingerprint(f.folder / clip["file"]), clip["sha256"])

    def test_new_audio_reference_for_identical_bytes_requires_fresh_appearance_consent(self):
        f = self.sample
        initial = self.initial_audio()
        f.permit(self.line, "portrait")
        old = self.execute("portrait", initial["ref"])["artifact"]
        self.line["voice"]["permit"] = "renewed@2"
        f.confirm()
        f.permit(self.line)
        with no_media_access():
            self.assertFalse(self.execute("check")["ok"])
        current = self.execute()["artifact"]
        self.assertNotEqual(current["ref"], initial["ref"])
        self.assertEqual(current["sha256"], initial["sha256"])
        with no_media_access():
            self.assertFalse(self.execute("portrait", current["ref"])["ok"])
            f.permit(self.line, "portrait")
            self.assertFalse(self.execute("check-portrait", current["ref"])["ok"])
        self.assertNotEqual(self.execute("portrait", current["ref"])["artifact"]["ref"], old["ref"])

    def test_alignment_pinned_to_measured_wav_and_display_change_reuses_audio(self):
        f = self.sample
        item = self.initial_audio()
        self.line["display_text"] = "换显示层"
        self.line["alignment"] = {"ref": "example@1", "audio_sha256": item["sha256"], "min_confidence": 0.85,
                                  "words": [{"text": "行云", "source_ms": [300, 600], "confidence": 0.4}]}
        f.confirm()
        result = self.execute()
        self.assertEqual(result["status"], "reused")
        self.assertEqual(result["artifact"], item)
        word, = result["alignment"]["words"]
        self.assertEqual(word["output_ms"], [1400, 1700])
        self.assertTrue(word["low_confidence"])
        for bad in ({"source_ms": [0, 1201]}, {"confidence": True}, {"confidence": 1.1}):
            self.line["alignment"]["words"][0].update(source_ms=[0, 100], confidence=1)
            self.line["alignment"]["words"][0].update(bad)
            f.confirm()
            self.assertFalse(self.execute()["ok"])
        self.line["alignment"]["audio_sha256"] = "stale"
        f.confirm()
        self.assertEqual(self.execute()["alignment"], {"level": "sentence", "reason": "stale", "words": []})

    def test_stale_project_base_same_name_replacement_and_tampered_cache(self):
        f = self.sample
        base = f.project().base
        item = self.initial_audio()
        result = f.cli("sentence", self.line, base=base, ok=False)
        self.assertIn("修订", result["error"])
        src = f.folder / "素材/声音/middle.wav"
        content = src.read_bytes()
        src.write_bytes(b"replaced")
        self.assertFalse(self.execute()["ok"])
        src.write_bytes(content)
        dest = f.folder / item["file"]
        dest.write_bytes(b"changed by owner")
        self.assertFalse(self.execute()["ok"])
        self.assertEqual(dest.read_bytes(), b"changed by owner")
        dest.unlink()
        dest.symlink_to(src)
        self.assertFalse(self.execute()["ok"])
        self.assertEqual(src.read_bytes(), content)

    def test_synthesis_unavailable_or_not_permitted_returns_prompt_without_using_profile(self):
        f = self.sample
        self.line["voice"] = {"backend": "say", "identity": "Tingting", "rate": 180, "permit": "sample@1"}
        f.confirm()
        with no_media_access():
            self.assertFalse(self.execute()["ok"])
        f.permit(self.line)
        with mock.patch.object(sentence.shutil, "which", return_value=None):
            result = self.execute()
        self.assertFalse(result["ok"])
        self.assertEqual(result["missing"][0]["spoken_text"], self.line["spoken_text"])
        self.line["voice"]["rate"] += 1
        f.confirm()
        with no_media_access():
            self.assertFalse(self.execute()["ok"])

    def test_targeted_reader_without_p1_plan_and_external_change_before_commit(self):
        f = self.sample
        f.permit(self.line)
        f.project().commit(plan=None, confirmed=None)
        # A mainline reader supplies the projection from its own approval service.
        current = f.project()
        new_view = {**f.view, "ref": "B@2"}
        reader = mock.Mock(side_effect=[f.view, new_view])
        rejected = voice.run(current, "sentence", self.key, read_confirmed=reader)
        self.assertFalse(rejected["ok"])
        self.assertEqual(f.project().base, current.base)
        self.assertFalse((f.folder / "配音").exists())
        created = voice.run(current, "sentence", self.key, read_confirmed=lambda project: f.view)
        self.assertEqual(created["status"], "created")
        self.assertIsNone(f.project().data["plan"])
        self.assertIsNone(f.project().data["delivery"])

    def test_core_portrait_missing_tool_and_stale_audio_bytes_never_adapt(self):
        f = self.sample
        self.line["portrait"]["required"] = True
        f.confirm()
        audio = self.initial_audio()
        f.permit(self.line, "portrait")
        with no_media_access(), mock.patch.object(local_clip.shutil, "which", return_value=None):
            issue = self.execute("portrait", audio["ref"])
            self.assertEqual(issue["status"], "blocked")
            self.assertIn("ffprobe", issue["error"])
        (f.folder / audio["file"]).write_bytes(b"changed")
        with (mock.patch.object(local_clip, "adapt", side_effect=AssertionError("unapproved clip")),
              mock.patch.object(assets, "resolve", wraps=assets.resolve) as calls):
            self.assertEqual(self.execute("portrait", audio["ref"])["status"], "blocked")
            self.assertNotIn("video", [call.args[-1] for call in calls.call_args_list])
        self.assertFalse((f.folder / "出镜").exists())

    def test_corrupt_timing_record_and_linked_permit_fail_closed(self):
        f = self.sample
        audio = self.initial_audio()
        f.project().commit(voice={self.key: {**audio, "duration_ms": 99999}})
        self.assertFalse(self.execute("check")["ok"])
        permit = f.permit(self.line)
        moved = permit.rename(permit.parent / "other.json")
        permit.symlink_to(moved)
        with no_media_access():
            self.assertFalse(self.execute()["ok"])

    def test_failed_wav_and_unusable_reading_preserve_last_success(self):
        f = self.sample
        last = self.initial_audio()
        with mock.patch.object(sentence, "synthesize", side_effect=AssertionError("command injection")):
            self.line["spoken_text"] = "[[voice other]]"
            self.line["voice"] = {"backend": "say", "identity": "Tingting", "rate": 180, "permit": "new@1"}
            f.confirm()
            f.permit(self.line)
            self.assertFalse(self.execute()["ok"])
        bad = self.root / "short.wav"
        bad.write_bytes((f.folder / last["file"]).read_bytes()[:-100])
        with self.assertRaises(ValueError):
            sentence.measure(bad)
        self.assertEqual(f.project().data["voice"][self.key], last)
        self.assertEqual(storage.fingerprint(f.folder / last["file"]), last["sha256"])

    def test_no_stale_publish_if_approval_changes_during_measurement(self):
        f = self.sample
        f.permit(self.line)
        measure = sentence.measure

        def revoke(path):
            f.permit(self.line, state="revoked")
            return measure(path)

        before = f.project().base
        with mock.patch.object(sentence, "measure", side_effect=revoke):
            self.assertFalse(self.execute()["ok"])
        self.assertEqual(f.project().base, before)
        self.assertFalse((f.folder / "配音").exists())
        self.assertFalse(list(f.folder.glob(".voice-*")))

    def test_concurrent_cli_keeps_only_one_winner(self):
        f = self.sample
        f.permit(self.line)
        base = f.project().base

        def invoke(_):
            return subprocess.run([sys.executable, "-B", "-m", "engines.workbench.voice", "sentence",
                                   "--root", f.root, "--id", f.key, "--base", base, "--line", self.key],
                                  cwd=storage.REPO, env=f.env, capture_output=True, text=True, timeout=60)

        with ThreadPoolExecutor(2) as pool:
            calls = list(pool.map(invoke, range(2)))
        self.assertEqual(sorted(c.returncode for c in calls), [0, 1])
        winner, = [json.loads(c.stdout) for c in calls if not c.returncode]
        self.assertEqual(f.project().base, winner["base"])
        self.assertEqual(len(list((f.folder / "配音").rglob("*.wav"))), 1)
