"""Real media regression. Only disposable copies receive simulated reviewer input."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch

from engines.workbench import handoff, receipts, storage
from tests.workbench_fixture import WorkbenchCase, read
from tests.workbench_journey import OCS, journey


class RecordingJourney(WorkbenchCase):
    def test_long_real_preview_reconnect_and_retry(self):
        report = journey(self.root, 270)
        self.assertTrue(report["ok"], report)
        self.assertEqual((report["events"], report["expected_ms"]), (45, 269000))
        self.assertLessEqual(report["max_error_ms"], 2)
        self.assertFalse(report["ready_for_delivery"])
        self.assertEqual(report["status"], "pending_review")


class VersionedHandoff(WorkbenchCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.fixture = Path(scratch.name).resolve()
        cls.summary = journey(cls.fixture, 8)
        if not cls.summary["ok"]:
            raise RuntimeError(cls.summary)

    def setUp(self):
        super().setUp()
        shutil.copytree(self.fixture, self.root, dirs_exist_ok=True)
        self.project = self.root / self.summary["project"]
        self.source = self.project / self.summary["source"]
        self.home = self.project.parents[2]
        self.key = self.summary["id"]
        self.assertEqual(storage.locate(self.home, self.key), self.project)
        self.first = self.cli("status")

    def cli(self, action, *args, base=None, ok=True):
        cmd = [OCS, "workbench", action, "--root", self.home, "--id", self.key, *args]
        if base:
            cmd.extend(["--base", base])
        proc = subprocess.run(cmd, text=True, cwd=self.root, env=self.env, capture_output=True, timeout=60)
        self.assertEqual(proc.returncode, 0 if ok else 1, proc.stdout + proc.stderr)
        self.assertNotIn(str(self.root), proc.stdout)
        data = json.loads(proc.stdout)
        self.assertIs(data["ok"], ok)
        return data

    def test_same_cut_reopens_both_files_without_a_second_decode(self):
        from engines.workbench import edit

        for mode in ("preview", "final"):
            result = self.cli(mode, base=self.first["base"])
            self.assertEqual(result["validation"], "verified_files")
            self.assertEqual((result["status"], result["reused"], result["render_ms"]), ("reused", True, 0))
            for key in ("base", "preview", "delivery", "confirmed", "ready_for_delivery", "package"):
                self.assertEqual(result[key], self.first[key])
        project = storage.Project(self.home, self.first["id"], self.first["base"])
        with patch.object(edit, "encode_original", side_effect=AssertionError("unexpected decode")):
            self.assertEqual(edit.render(project, "final")["validation"], "verified_files")

    def test_same_cut_keeps_the_existing_review_and_refuses_links(self):
        state = self.cli("review", "--verdict", "needs_changes", "--note", "模拟反馈",
                         "--heard", "[[100,400]]", base=self.first["base"])
        result = self.cli("final", base=state["base"])
        self.assertEqual(result["validation"], "verified_files")
        self.assertEqual(result["delivery"]["review"], state["delivery"]["review"])
        self.assertFalse(result["ready_for_delivery"])
        clip = self.project / result["delivery"]["file"]
        target = clip.rename(self.root / "elsewhere.mp4")
        clip.symlink_to(target)
        self.cli("final", base=state["base"], ok=False)
        self.assertTrue(clip.is_symlink())
        self.assertEqual(storage.fingerprint(target), state["delivery"]["sha256"])

    def test_same_cut_checks_bytes_even_if_size_and_timestamp_match(self):
        import os

        for path in (self.source, self.project / self.first["preview"]["file"],
                     self.project / self.first["delivery"]["file"], self.project / self.first["delivery"]["report"]):
            with self.subTest(name=path.name):
                stamp = path.stat()
                raw = path.read_bytes()
                changed = bytes([raw[0] ^ 1]) + raw[1:]
                path.write_bytes(changed)
                os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                self.cli("final", base=self.first["base"], ok=False)
                self.assertEqual(path.read_bytes(), changed)
                path.write_bytes(raw)
        self.assertEqual(self.cli("final", base=self.first["base"])["validation"], "verified_files")

    def test_same_cut_requires_current_toolchain_and_embedded_marker(self):
        from engines.video_editing.src import workbench_media as media
        from engines.workbench import edit

        project = storage.Project(self.home, self.first["id"], self.first["base"])
        with patch.object(media, "run", return_value=b"changed toolchain"), patch.object(
                edit, "encode_original", return_value={"ok": False, "error": "full check"}) as full:
            self.assertEqual(edit.render(project, "final")["error"], "full check")
            full.assert_called_once()
        with patch.object(media, "probe", return_value={"format": {"tags": {"comment": "different"}}}):
            with self.assertRaisesRegex(ValueError, "标记"):
                edit.render(project, "final")
        self.assertEqual(self.cli("status")["base"], self.first["base"])

    def test_same_cut_rechecks_after_a_file_changes_during_the_probe(self):
        from engines.video_editing.src import workbench_media as media
        from engines.workbench import edit

        project = storage.Project(self.home, self.first["id"], self.first["base"])
        probe = media.probe
        clip = self.project / self.first["delivery"]["file"]

        def external_edit(*args, **kwargs):
            result = probe(*args, **kwargs)
            clip.write_bytes(b"external change")
            return result

        with patch.object(media, "probe", side_effect=external_edit), self.assertRaises(ValueError):
            edit.render(project, "final")
        self.assertEqual(clip.read_bytes(), b"external change")
        self.assertFalse(self.cli("status")["ready_for_delivery"])

    def test_short_preview_correct_source_and_retry_after_failed_reconnect(self):
        self.assertEqual((self.summary["events"], self.summary["expected_ms"]), (2, 7000))
        self.assertLessEqual(self.summary["max_error_ms"], 2)
        self.assertEqual(self.first["delivery"]["review"]["state"], "pending")
        previews = self.first["preview"]
        final = self.first["delivery"]
        self.assertEqual(previews["technical"]["size"], [960, 540])
        self.assertEqual(final["technical"]["size"], [1024, 576])
        self.assertTrue(previews["source_pinned"] and final["source_pinned"])
        proxy = self.project / previews["file"]
        from engines.video_director.src.evidence import recording
        self.assertFalse(recording({"visual_medium": "real_screencast"}, {"path": str(proxy)}))
        # Return to the confirmed preview and try a same-name substitute.
        restored = self.cli("restore", "--snapshot", final["based_on"], base=self.first["base"])
        self.assertIsNone(restored["delivery"])
        previous = self.source.rename(self.root / "original.mp4")
        for changed in (False, True):
            if changed:
                shutil.copyfile(proxy, self.source)
            failed = self.cli("final", base=restored["base"], ok=False)
            self.assertIn("素材", failed["error"])
            self.assertFalse(self.cli("status")["document_confirmed"])
            self.assertEqual(storage.fingerprint(self.project / final["file"]), final["sha256"])
        self.source.unlink()
        previous.rename(self.source)
        retry = self.cli("final", base=restored["base"])
        self.assertTrue(retry["reused"])
        self.assertEqual(retry["delivery"]["sha256"], final["sha256"])
        self.assertEqual(retry["delivery"]["source_sha256"], self.summary["source_sha256"])
        duplicate = self.source.with_name("renamed.mp4")
        shutil.copyfile(proxy, duplicate)
        index = self.cli("scan")
        row = next(row for row in index["items"] if row["file"] == duplicate.name)
        self.assertTrue(row["probe"]["proxy"])
        result = self.cli("grant", "--catalog", index["catalog"], "--asset", row["ref"], "--kind", "capture",
                          "--use", "final", "--permit", "test-only", ok=False)
        self.assertIn("代理", result["error"])

    def test_invalid_measured_receipts_are_not_accepted(self):
        note = read(self.project / self.first["plan"]["file"])
        file = self.project / self.first["delivery"]["file"]
        report = file.with_name("report.json")
        baseline = read(report)
        probe = read(self.project / "素材/登记/视频.json")["items"][0]["probe"]
        for keys, wrong in (
            (("source_sha256",), "0" * 64), (("output_sha256",), "1" * 64),
            (("mapping", 1, "source_ms"), [3001, 8000]), (("mapping", 1, "output_ms"), [2001, 7000]),
            (("removed", 0, "at_ms"), 2100), (("removed_ms",), 900), (("mode",), "preview"),
            (("checks", "ok"), False), (("checks", "anchors", 1, "source_ms"), 499),
            (("checks", "anchors", 1, "output_ms"), 501), (("checks", "independent_review"), "reviewed"),
            (("checks", "output", "width"), 960), (("source_pinned",), False),
            (("reused",), "true"), (("output",), "../clip.mp4"),
        ):
            with self.subTest(keys=keys):
                altered = copy.deepcopy(baseline)
                data = altered
                for key in keys[:-1]:
                    data = data[key]
                data[keys[-1]] = wrong
                report.write_bytes(storage.encode(altered))
                result = {"ok": True, "source_pinned": True, "render_ms": 0, "reused": True,
                          "output": str(file), **altered}
                with self.assertRaises(ValueError):
                    receipts.validate_output(result, file.parent.parent, "final", note, probe)

    def test_changed_points_trimmed_edges_new_output_and_rollback(self):
        old = self.first["delivery"]
        args = ("--asset", old["asset"], "--segments", "[[100,2000],[3000,7900]]")
        for bad in ("[2000]", "[7900]", "[true]", "[23.1]"):
            self.cli("plan", *args, "--action-points-ms", bad, base=self.first["base"], ok=False)
        plan = self.cli("plan", *args, "--action-points-ms", "[500,6500]", base=self.first["base"])
        self.assertIsNone(plan["confirmed"])
        self.assertIsNone(plan["delivery"])
        self.assertIsNone(plan["preview"])
        self.cli("final", base=plan["base"], ok=False)
        confirmed = self.cli("confirm", base=plan["base"])
        other = self.cli("final", base=confirmed["base"])
        self.assertNotEqual(other["delivery"]["file"], old["file"])
        receipt = read(self.project / other["delivery"]["report"])
        self.assertEqual(receipt["removed_ms"], 1200)
        self.assertEqual([e["at_ms"] for e in receipt["removed"]], [0, 1900, 6800])
        self.assertEqual([e["output_ms"] for e in receipt["checks"]["anchors"]], [0, 400, 5400, 6799])
        self.assertIn("1200", other["delivery"]["cut_notice"])
        restored = self.cli("restore", "--snapshot", plan["snapshot"], base=other["base"])
        self.assertEqual(restored["delivery"], old)
        self.assertTrue(restored["document_confirmed"])
        self.assertTrue((self.project / other["delivery"]["file"]).is_file())
        changed = self.cli("plan", "--asset", old["asset"], "--segments", "[[0,2000],[3000,8000]]",
                           "--action-points-ms", "[500]", base=restored["base"])
        self.assertNotEqual(changed["plan"]["digest"], old["plan"])
        self.assertIsNone(changed["confirmed"])

    def test_partial_review_cannot_authorize_a_package(self):
        cmd = ("review", "--note", "仅作模拟输入", "--verdict")
        for watched, heard in (("[[0,1]]", "[[0,1]]"), ("[]", "[[0,7000]]"), ("[[0,7000]]", "[]")):
            self.cli(*cmd, "reviewed", "--watched", watched, "--heard", heard, base=self.first["base"], ok=False)
        partial = self.cli(*cmd, "partial", "--watched", "[[0,1000]]", base=self.first["base"])
        record = partial["delivery"]["review"]
        self.assertEqual((record["state"], record["heard_ms"], record["watched_ms"]), ("partial", 0, 1000))
        self.assertEqual(record["heard_missed"], self.summary["review_ms"])
        self.assertFalse(partial["ready_for_delivery"])
        self.cli("package", base=partial["base"], ok=False)

    def test_still_frames_are_points_not_watch_time_even_with_full_audio(self):
        points = "[0,1960,2040,3200,4200,6900]"
        base = self.first["base"]
        cmd = ("review", "--note", "模拟静帧抽看", "--frames-ms", points, "--visual-mode", "frames")
        for extra in ([], ["--watched", "[[0,7000]]"]):
            self.cli(*cmd, "--verdict", "reviewed", "--heard", "[[0,7000]]", *extra, base=base, ok=False)
        for bad in ("[7000]", "[-1]", "[true]", "[0.5]", "null"):
            self.cli("review", "--frames-ms", bad, "--verdict", "partial", "--note", "模拟", base=base, ok=False)
        issue = {"at_ms": 4200, "channel": "video", "note": "字幕遮挡关键内容"}
        row = self.cli(*cmd, "--verdict", "needs_changes", "--issue", json.dumps(issue), base=base)
        rec = row["delivery"]["review"]
        self.assertEqual((rec["watched_ms"], rec["heard_ms"], rec["scope"]), (0, 0, "sample"))
        self.assertEqual(rec["frames_ms"], json.loads(points))
        self.assertEqual(rec["open_issues"], [issue])
        self.cli("package", base=row["base"], ok=False)
        row = self.cli(*cmd, "--verdict", "partial", "--heard", "[[0,7000]]", base=row["base"])
        self.assertEqual(self.cli("status")["delivery"]["review"]["watched_ms"], 0)
        self.assertFalse(row["ready_for_delivery"])
        self.cli("package", base=row["base"], ok=False)

    def test_open_issues_and_contradictory_observations_block_pass_and_package(self):
        previous = self.simulated_handoff()
        audio = {"channel": "audio", "at_ms": 3000, "note": "短断音约 300 毫秒"}
        visual = {"channel": "video", "at_ms": 5000, "note": "疑似错用片源"}
        args = ("review", "--note", "模拟复核", "--issue", json.dumps(audio))
        self.cli(*args, "--verdict", "reviewed", "--watched", "[[0,7000]]", "--heard", "[[0,7000]]",
                 base=previous["base"], ok=False)
        self.cli(*args, "--verdict", "needs_changes", "--frames-ms", "[3000]", base=previous["base"], ok=False)
        row = self.cli(*args, "--issue", json.dumps(visual), "--verdict", "needs_changes",
                       "--heard", "[[3000,3300]]", "--watched", "[[4000,4800]]", "--frames-ms", "[5000]",
                       base=previous["base"])
        rec = self.cli("status")["delivery"]["review"]
        self.assertEqual((rec["visual_mode"], rec["watched_ms"], rec["heard_ms"]), ("mixed", 800, 300))
        self.assertEqual(rec["open_issues"], [audio, visual])
        self.assertIsNone(row["package"])
        self.cli("package", base=row["base"], ok=False)

    def test_point_fragments_repetitions_and_gaps_at_a_seam_are_incomplete(self):
        points = self.first["delivery"]["review_ms"]
        fragments = [[p, p + 1] for p in points]
        for subset in (fragments, [[0, 3500], [0, 3500]], [[0, 1999], [2000, 7000]]):
            for side in ("--watched", "--heard"):
                args = {side: json.dumps(subset)}
                self.cli("review", "--verdict", "reviewed", "--note", "模拟抽检",
                         "--watched", args.get("--watched", "[[0,7000]]"),
                         "--heard", args.get("--heard", "[[0,7000]]"), base=self.first["base"], ok=False)
        self.assertEqual(self.cli("status")["delivery"]["review"]["state"], "pending")
        self.cli("package", base=self.first["base"], ok=False)

    def test_audio_only_defect_and_normalized_ranges(self):
        args = ("review", "--verdict", "needs_changes", "--note", "模拟测试音断续")
        for bad in ("[]", "[[-1,20]]", "[[0,7001]]", "[[400,400]]", "[[500,2]]", "[[0,true]]", "null"):
            self.cli(*args, "--heard", bad, base=self.first["base"], ok=False)
        audio = self.cli(*args, "--heard", "[[5300,5600],[5200,5400],[5200,5400],[5600,5700]]",
                         base=self.first["base"])
        record = audio["delivery"]["review"]
        self.assertEqual((record["state"], record["note"]), ("needs_changes", "模拟测试音断续"))
        self.assertEqual((record["watched"], record["heard"]), ([], [[5200, 5700]]))
        self.assertEqual((record["watched_ms"], record["heard_ms"]), (0, 500))
        self.assertEqual(record["watched_missed"], self.first["delivery"]["review_ms"])
        self.assertEqual(self.cli("status")["delivery"]["review"], record)
        self.cli("package", base=audio["base"], ok=False)

    def test_continuous_sampling_stays_distinct_from_a_full_review(self):
        windows = self.first["delivery"]["review_windows_ms"]
        self.assertTrue(any(a < 2000 < b for a, b in windows))
        self.assertEqual((windows[0][0], windows[-1][1]), (0, 7000))
        self.assertTrue(all(a < b and b - a > 1 for a, b in windows))
        sample = [[0, 900], [1500, 2500], [3000, 4000], [5000, 6000], [6500, 7000]]
        reviewed = self.cli("review", "--verdict", "reviewed", "--note", "隔离测试模拟抽检",
                            "--watched", json.dumps(sample), "--heard", json.dumps(windows),
                            base=self.first["base"])
        record = reviewed["delivery"]["review"]
        self.assertEqual(record["scope"], "sample")
        self.assertLess(record["heard_ms"], 7000)
        self.assertEqual(record["watched_ms"], 4400)
        self.assertEqual(record["watched_missed"] + record["heard_missed"], [])
        packaged = self.cli("package", base=reviewed["base"])
        self.assertEqual(read(self.project / packaged["package"]["file"])["review"]["scope"], "sample")
        self.assertTrue(self.cli("status")["ready_for_delivery"])
        full = self.cli("review", "--verdict", "reviewed", "--note", "隔离测试模拟全片覆盖",
                        "--watched", "[[0,5000],[2000,7000]]", "--heard", "[[0,6000],[6000,7000]]",
                        base=packaged["base"])
        actual = full["delivery"]["review"]
        self.assertEqual((actual["scope"], actual["watched_ms"], actual["heard_ms"]), ("full", 7000, 7000))
        self.assertEqual(actual["watched"], [[0, 7000]])
        self.assertFalse(full["ready_for_delivery"])

    def test_short_clip_windows_are_clipped_and_merged(self):
        report = {"duration_ms": 80, "checks": {"output": {"frames": 2},
                  "anchors": [{"audio_window_ms": 80, "source_ms": 0, "output_ms": 0}]}}
        plan = {"operations": [], "review_ms": [0, 40, 79]}
        required = list(handoff.review_windows(report, plan).values())
        self.assertEqual(handoff.union(required, 80), [[0, 80]])
        observed = handoff.coverage(report, [[0, 80]], [[0, 80]], plan)
        self.assertEqual(observed["scope"], "full")
        self.assertFalse(handoff.incomplete(observed))
        for frames, audio_ms in ((0, 80), (2, 0), (2, 81)):
            report["checks"]["output"]["frames"] = frames
            report["checks"]["anchors"][0]["audio_window_ms"] = audio_ms
            with self.assertRaises(ValueError):
                handoff.review_windows(report, plan)

    def test_legacy_point_only_review_does_not_reopen_as_approved(self):
        # Model a prior-format record in a disposable copy, without changing the source fixture.
        previous = self.simulated_handoff()
        project = storage.Project(self.home, self.key, previous["base"])
        delivery = project.data["delivery"]
        record = dict(delivery["review"])
        del record["file"], record["digest"]
        fragments = [[p, p + 1] for p in delivery["review_ms"]]
        record.update(scope="sample", watched=fragments, heard=fragments,
                      watched_ms=len(fragments), heard_ms=len(fragments))
        legacy = {**record, **handoff.documented(project, "复核", record, write=True)}
        data = read(self.project / previous["package"]["file"])
        pointer = handoff.documented(project, "交付/清单", {**data, "review": legacy}, write=True)
        stale = project.commit(delivery={**delivery, "review": legacy}, package=pointer)
        doc = self.project / storage.DOC
        initial = doc.read_bytes()
        state = self.cli("status")
        self.assertEqual(state["delivery"]["review"]["state"], "partial")
        self.assertIn("review_blocked", state)
        self.assertFalse(state["ready_for_delivery"])
        self.assertIsNone(state["package"])
        self.cli("package", base=stale["base"], ok=False)
        self.assertEqual(doc.read_bytes(), initial)
        new = self.cli("review", "--verdict", "needs_changes", "--note", "模拟单项返修",
                       "--heard", "[[3000,4000]]", base=state["base"])
        self.assertEqual(new["delivery"]["review"]["state"], "needs_changes")

    def simulated_handoff(self):
        # Synthetic user input in a disposable copy only. The retained journey never does this.
        note = "流程测试模拟输入，无真实审片结论"
        reviewed = self.cli("review", "--verdict", "reviewed", "--watched", "[[0,7000]]", "--heard", "[[0,7000]]",
                            "--note", note, base=self.first["base"])
        self.assertFalse(reviewed["ready_for_delivery"])
        state = self.cli("package", base=reviewed["base"])
        self.assertTrue(state["ready_for_delivery"])
        self.assertIsNone(state["published"])
        manifest = read(self.project / state["package"]["file"])
        self.assertEqual(manifest["review"]["note"], note)
        self.assertEqual(manifest["review"]["scope"], "full")
        self.assertEqual(manifest["platforms"], [self.first["platform"]])
        self.assertEqual(manifest["files"], [self.first["delivery"]["file"]])
        self.assertEqual(self.cli("package", base=state["base"])["base"], state["base"])
        return state

    def test_manual_edits_are_preserved_and_invalidate_historical_reviews(self):
        state = self.simulated_handoff()
        delivery = state["delivery"]
        for name in (storage.DOC, state["plan"]["file"], state["preview"]["file"], delivery["file"],
                     delivery["report"], delivery["review"]["file"], state["package"]["file"], self.summary["source"]):
            with self.subTest(file=name):
                path = self.project / name
                raw = path.read_bytes()
                path.write_bytes(raw + b" ")
                current = self.cli("status")
                self.assertFalse(current["document_confirmed"])
                self.assertIn("blocked", current)
                self.assertFalse(current["ready_for_delivery"])
                self.assertIsNone(current["delivery"])
                self.cli("final", base=current["base"], ok=False)
                self.cli("package", base=current["base"], ok=False)
                if name != storage.DOC:
                    self.cli("confirm", base=current["base"], ok=False)
                self.assertEqual(path.read_bytes(), raw + b" ")
                path.write_bytes(raw)
        title = self.cli("title", "--title", "另一标题", base=state["base"])
        current = self.cli("status")
        self.assertIsNone(current["delivery"])
        self.assertEqual(current["last_change"], "title")
        self.assertFalse(current["ready_for_delivery"])
        restored = self.cli("restore", "--snapshot", title["snapshot"], base=title["base"])
        self.assertTrue(restored["ready_for_delivery"])
        self.assertEqual(restored["delivery"]["review"], delivery["review"])
        (self.project / delivery["review"]["file"]).unlink()
        self.assertFalse(self.cli("status")["ready_for_delivery"])
        self.cli("package", base=restored["base"], ok=False)

    def test_renewed_permission_requires_a_new_plan(self):
        state = self.simulated_handoff()
        index = self.cli("scan")
        for use in ("revoked", "final"):
            index = self.cli("grant", "--asset", state["delivery"]["asset"], "--catalog", index["catalog"],
                             "--permit", self.summary["permit"], "--kind", "generated", "--use", use)
            current = self.cli("status")
            self.assertFalse(current["document_confirmed"])
            self.assertFalse(current["ready_for_delivery"])
            self.assertIsNone(current["delivery"])
            for op in ("confirm", "final", "package"):
                self.cli(op, base=state["base"], ok=False)
