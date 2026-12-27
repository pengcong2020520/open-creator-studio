"""Offline copy/edit/readback checks. No native tool is involved."""
from __future__ import annotations

import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from engines.video_editing.src.editor_guard import CHECKS, capabilities, replace_picture
from engines.video_editing.tests.editor_probe import (
    FIXTURE_CHECKS, FixtureEditor, native_inventory, run_fixture, sample,
)


class EditorGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rough, self.base, self.edit = sample()
        self.editor = FixtureEditor(self.root)
        self.editor.save("original", self.base)
        self.original = (self.root / "original").read_bytes()

    def tearDown(self):
        self.assertEqual((self.root / "original").read_bytes(), self.original)

    def attempt(self, *, base=None, edit=None, editor=None, checks=FIXTURE_CHECKS):
        return replace_picture(base or self.base, edit or self.edit, editor or self.editor,
                               tested=FixtureEditor.runtime, checks=checks)

    def assert_no_copy(self):
        self.assertEqual([p.name for p in self.root.iterdir()], ["original"])
        self.assertEqual(self.editor.writes, 0)

    def test_discovery_never_claims_verification(self):
        with patch("shutil.which", return_value="present"), patch.object(Path, "glob", return_value=["app"]):
            inventory = native_inventory()
        self.assertFalse(inventory["connected_by_probe"])
        for row in inventory["editors"].values():
            self.assertTrue(row["commands_on_path"])
            self.assertEqual(row["checks"], dict.fromkeys(CHECKS, "untested"))

    def test_draft_subtitles_zoom_export_and_version_are_independent(self):
        runtime = FixtureEditor.runtime
        checks = {"arrange": "verified", "save_reopen": "verified", "zoom": "verified"}
        self.assertEqual(capabilities(runtime, runtime, checks), {"draft", "zoom"})
        self.assertEqual(capabilities(runtime, runtime, {"export": "verified"}), {"export"})
        self.assertEqual(capabilities(runtime, runtime, FIXTURE_CHECKS), {"replace_picture"})
        self.assertFalse(capabilities(runtime, runtime[:-1] + ("other",), FIXTURE_CHECKS))
        self.assertFalse(capabilities((), (), FIXTURE_CHECKS))

    def test_missing_editor_or_write_only_returns_plan_without_access(self):
        offline = replace_picture(self.base, self.edit)
        self.assertEqual(offline["status"], "plan_only")
        self.assertEqual(offline["plan"]["base_revision"], "manual")
        with patch.object(self.editor, "read_original", side_effect=AssertionError):
            for name in FIXTURE_CHECKS:
                with self.subTest(name=name):
                    checks = {**FIXTURE_CHECKS, name: "untested"}
                    self.assertEqual(self.attempt(checks=checks), offline)
            self.editor.runtime = ("fixture", "2", "json-1", "offline")
            self.assertEqual(self.attempt(), offline)
        self.assert_no_copy()

    def test_stale_wrong_or_incomplete_readback_cannot_fork(self):
        self.assertEqual(self.attempt(base=self.rough)["reason"], "stale_or_unsaved")
        for field, value in (("saved", False), ("complete", False), ("project_id", "other"),
                             ("timeline_id", "other"), ("content", self.rough.content)):
            with self.subTest(field=field), patch.object(
                self.editor, "read_original", return_value=replace(self.base, **{field: value})
            ):
                self.assertEqual(self.attempt()["status"], "conflict")
        self.assert_no_copy()

    def test_block_shared_sources_and_ambiguous_or_hand_adjusted_targets(self):
        for changes, reason in [
            ({"independent": False}, "shared_source"),
            ({"source_id": "chart-1"}, "shared_source"),
            ({"replaceable": False}, "protected_or_missing_target"),
            ({"shot_id": "S1"}, "invalid_timeline"),
            ({"t_end": float("nan")}, "invalid_timeline"),
            ({"duration_sec": 2}, "invalid_timeline"),
            ({"track_id": "other"}, "invalid_timeline"),
        ]:
            base = deepcopy(self.base)
            base.content["shots"][2].update(changes)
            with self.subTest(changes=changes):
                self.assertEqual(self.attempt(base=base)["reason"], reason)
        self.assert_no_copy()

    def test_duration_change_bad_range_and_source_aliases_do_not_write(self):
        for changes, reason in [
            ({"source_out_ms": 6499}, "duration_conflict"),
            ({"source_out_ms": 6501}, "duration_conflict"),
            ({"source_in_ms": -1}, "invalid_range"),
            ({"source_in_ms": True}, "invalid_range"),
            ({"target_start_ms": 13501, "target_end_ms": 19001}, "target_moved"),
            ({"source_id": "chart-2"}, "reused_source"),
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(self.attempt(edit=replace(self.edit, **changes))["reason"], reason)
        self.assert_no_copy()

    def test_reopen_verifies_only_the_requested_picture_changed(self):
        answer = self.attempt()
        self.assertEqual(answer["status"], "verified_copy")
        after = self.editor.reopen_copy(answer["copy_id"])
        expected = deepcopy(self.base.content)
        expected["shots"][2].update(source_id="alternate", source_in_ms=1000, source_out_ms=6500)
        self.assertEqual(after.content, expected)
        self.assertEqual(self.editor.read_original(), self.base)
        self.assertEqual(answer["rollback"], self.base.revision)
        self.assertNotEqual(after.project_id, self.base.project_id)
        self.assertNotEqual(after.revision, self.base.revision)

    def test_copy_must_be_separate_and_match_before_edit(self):
        for unsafe in (self.base, replace(self.base, project_id="other", isolated=False),
                       replace(self.rough, project_id="other", isolated=True)):
            with self.subTest(copy=unsafe.project_id), patch.object(self.editor, "fork_once", return_value=True), \
                    patch.object(self.editor, "reopen_copy", return_value=unsafe):
                result = self.attempt()
                self.assertEqual(result["status"], "keep_original")
                self.assertEqual(self.editor.writes, 0)

    def test_rejects_drift_on_any_track_even_unknown_attributes(self):
        reopen = self.editor.reopen_copy

        def dirty(key):
            copy = reopen(key)
            if copy.revision == "candidate":
                mutate(copy.content)
            return copy

        for mutate in (
            lambda c: c["music"].update(gain_db=-16),
            lambda c: c.update(captions=""),
            lambda c: c["shots"][0].update(t_end=6),
            lambda c: c["shots"][1]["transform"].update(scale_pct=100),
            lambda c: c["shots"][2].update(source_id="wrong"),
            lambda c: c["shots"][2].update(extra_keyframe=1),
            lambda c: c["shots"].pop(),
            lambda c: c["original_audio"].update(muted=True),
        ):
            with self.subTest(change=mutate), patch.object(self.editor, "reopen_copy", side_effect=dirty):
                result = self.attempt()
                self.assertEqual(result["status"], "keep_original")
                self.assertEqual(result["reason"], "readback_mismatch")
                self.assertNotIn("copy_id", result)
        self.assertEqual(self.editor.writes, 1)

    def test_stale_candidate_revision_cannot_pass_on_replay(self):
        reopen = self.editor.reopen_copy

        def stale(key):
            return replace(reopen(key), revision=self.base.revision)

        with patch.object(self.editor, "reopen_copy", side_effect=stale):
            for _ in range(2):
                self.assertEqual(self.attempt()["reason"], "readback_mismatch")
        self.assertEqual(self.editor.writes, 1)

    def test_original_changes_after_fork_or_during_edit(self):
        with patch.object(self.editor, "read_original", side_effect=[self.base, self.base, self.rough, self.rough]):
            self.assertEqual(self.attempt()["status"], "review")
        self.assertEqual(self.editor.writes, 0)
        second = replace(self.edit, source_id="other")
        with patch.object(self.editor, "read_original", side_effect=[self.base, self.base, self.base, self.rough]):
            self.assertEqual(self.attempt(edit=second)["status"], "review")
        self.assertEqual(self.editor.writes, 1)

    def test_unreadable_copy_and_adapter_errors_do_not_expose_details(self):
        with patch.object(self.editor, "reopen_copy", side_effect=ValueError("internal detail")):
            rejected = self.attempt()
        self.assertEqual(rejected["status"], "keep_original")
        self.assertEqual(rejected["reason"], "adapter_error")
        self.assertNotIn("internal detail", str(rejected))
        self.assertEqual(self.editor.writes, 0)

    def test_lost_reply_reconciles_from_disk_without_resubmitting(self):
        apply = self.editor.replace_on_copy

        def lost_reply(*args):
            apply(*args)
            raise TimeoutError("late reply")

        with patch.object(self.editor, "replace_on_copy", side_effect=lost_reply):
            self.assertEqual(self.attempt()["status"], "keep_original")
        restarted = FixtureEditor(self.root)
        self.assertEqual(self.attempt(editor=restarted)["status"], "already_applied")
        self.assertEqual(self.attempt(editor=restarted)["status"], "already_applied")
        self.assertEqual((self.editor.writes, restarted.writes), (1, 0))

    def test_interrupted_before_save_cannot_repeat_an_unknown_write(self):
        with patch.object(self.editor, "replace_on_copy", side_effect=TimeoutError) as write:
            self.assertEqual(self.attempt()["status"], "keep_original")
            self.assertEqual(self.attempt()["status"], "keep_original")
            write.assert_called_once()
        self.assertEqual(self.editor.writes, 0)

    def test_rollback_must_be_readable_or_result_needs_review(self):
        with patch.object(self.editor, "read_original", side_effect=OSError):
            self.assertEqual(self.attempt()["status"], "review")
        self.assert_no_copy()

    def test_probe_records_one_write_and_preserved_manual_values(self):
        report = run_fixture()
        self.assertEqual(report["picture_writes"], 1)
        self.assertEqual(report["changed_shots"], ["S3"])
        self.assertTrue(report["rollback_reopened"])
        self.assertEqual(report["unchanged"], dict(captions=True, zoom=True, music=True, original_audio=True))
        self.assertEqual(report["cut_s"], [6, 6.25, 6.25])
        self.assertEqual(report["music_db"], [-16, -21, -21])
        self.assertEqual(report["replay"], "already_applied")
