"""Integration checks from a clean workspace, without an editor or a host login."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest import mock

from engines.workbench import edit, storage
from tests.workbench_fixture import ROOT, WorkbenchCase, read


class ProjectTests(WorkbenchCase):
    def setUp(self):
        super().setUp()
        self.home = self.root / "工作台"

    def cli(self, *args, ok=True, module=False):
        cmd = [sys.executable, "-B", "-m", "engines.workbench"] if module else [ROOT / "scripts/ocs", "workbench"]
        p = subprocess.run([*cmd, *args], text=True, capture_output=True, timeout=30,
                           env=self.env, cwd=ROOT if module else self.root)
        self.assertEqual(p.returncode, 0 if ok else 1, p.stdout + p.stderr)
        data = json.loads(p.stdout)
        self.assertIs(data["ok"], ok)
        self.assertNotIn(str(self.root), p.stdout)
        return data

    def start(self):
        self.cli("init", "--root", self.home)
        item = self.cli("create", "--root", self.home, "--series", "表格", "--title", "筛选",
                        "--platform", "sample")
        self.key = item["id"]
        self.folder = self.home / item["directory"]
        self.cmd = ("--root", self.home, "--id", self.key)
        self.video = self.folder / "素材/视频"
        return item

    def test_route_two_launchers_and_no_side_effects(self):
        before = set(self.root.iterdir())
        for args, steps in [
            (["discuss"], []), (["status"], ["status"]), (["text"], ["script_style lint"]),
            (["text", "--locked"], []), (["picture", "--located", "--locked"], ["plan"]),
            (["preview", "--located"], ["plan", "preview"]),
            (["final"], ["scan", "plan", "confirm", "final"]),
        ]:
            result = self.cli("route", *args)
            self.assertEqual(result, self.cli("route", *args, module=True))
            self.assertEqual(result["steps"], steps)
            self.assertEqual(result["writes"], [])
            if "plan" in steps:
                self.assertEqual(result["permission"]["check_before"], "plan")
                self.assertEqual(result["permission"]["register"], "grant")
                self.assertFalse(result["permission"]["auto_grant"])
                self.assertEqual(result["permission"]["on_missing"], "stop")
                self.assertNotIn("grant", steps)
        for intent, skip in (("pronunciation", "voice_synthesis"), ("retro", "create")):
            route = self.cli("route", intent)
            self.assertEqual(route, self.cli("route", intent, module=True))
            self.assertEqual((route["steps"], route["writes"], route["scope"]), ([], [], "consultation_only"))
            self.assertIn(skip, route["skipped"])
        self.assertEqual(set(self.root.iterdir()), before)

    def test_navigation_one_platform_and_crlf_round_trip(self):
        first = self.start()
        nav = (self.home / "导航.md").read_text()
        for phrase in ("无需建期", "ocs peek", "ocs render", "ocs workbench"):
            self.assertIn(phrase, nav)
        self.assertNotIn("先问我标题", nav)
        self.assertTrue((self.home / "项目/素材说明.md").is_file())
        for category in storage.MEDIA.values():
            self.assertTrue((self.folder / "素材" / category).is_dir())
            self.assertIn(category, (self.folder / "素材/目录.md").read_text())
        for multiple in ("one,two", "one，two", "one+two", "one two", "one|two", "one、two"):
            self.cli("create", "--root", self.home, "--title", "错误目标", "--platform", multiple, ok=False)
        doc = self.folder / storage.DOC
        doc.write_bytes(doc.read_bytes().replace(b"\n", b"\r\n"))
        current = self.cli("status", *self.cmd)
        self.assertEqual(current["id"], first["id"])
        changed = self.cli("title", *self.cmd, "--title", "剪辑", "--base", current["base"])
        self.assertIn(b"\r\n", doc.read_bytes())
        doc.write_bytes(doc.read_bytes() + b"changed\r\n")
        self.cli("title", *self.cmd, "--title", "失效", "--base", changed["base"], ok=False)

    def test_init_refuses_conflicts_and_links(self):
        self.cli("init", "--root", ROOT / "not-a-workbench", ok=False)
        self.assertFalse((ROOT / "not-a-workbench").exists())
        other = self.root / "already"
        other.mkdir()
        keep = other / "keep"
        keep.write_text("existing")
        self.cli("init", "--root", other, ok=False)
        self.assertEqual(list(other.iterdir()), [keep])
        link = self.root / "linked"
        link.symlink_to(other)
        self.cli("init", "--root", link / "new", ok=False)
        self.assertFalse((other / "new").exists())
        self.start()
        settings = self.home / "档案/起点.json"
        settings.write_text('{"format":1,"preset":"blank-neutral","preferences":{"subtitles":false}}')
        self.assertEqual(self.cli("init", "--root", self.home)["created"], [])
        self.assertFalse(read(settings)["preferences"]["subtitles"])
        settings.unlink()
        settings.symlink_to(keep)
        self.cli("init", "--root", self.home, ok=False)
        self.assertEqual(keep.read_text(), "existing")
        (self.video / "src.mp4").symlink_to(keep)
        self.cli("scan", *self.cmd, ok=False)
        (self.video / "src.mp4").unlink()
        os.link(keep, self.video / "hard.mp4")
        self.cli("scan", *self.cmd, ok=False)

    def test_sequels_restores_and_concurrent_writers(self):
        first = self.start()
        sequel = self.cli("create", "--root", self.home, "--series", "表格", "--title", "筛选",
                          "--previous", self.key, "--platform", "alternate")
        self.assertEqual(sequel["previous"], self.key)
        self.assertNotEqual(self.key, sequel["id"])
        self.assertIsNone(sequel["plan"])
        doc = self.folder / storage.DOC
        doc.write_text(doc.read_text() + "\n保留这一句。\n")
        self.cli("title", *self.cmd, "--base", first["base"], "--title", "过期", ok=False)
        current = self.cli("status", *self.cmd)
        def rename(title):
            return subprocess.run([ROOT / "scripts/ocs", "workbench", "title", *self.cmd, "--base",
                                   current["base"], "--title", title], cwd=self.root, env=self.env,
                                  text=True, capture_output=True, timeout=30)
        with ThreadPoolExecutor(2) as pool:
            writers = list(pool.map(rename, ["新标题", "另一个标题"]))
        self.assertEqual(sorted(w.returncode for w in writers), [0, 1])
        changed = self.cli("status", *self.cmd)
        self.assertEqual(changed["revision"], 2)
        restored = self.cli("restore", *self.cmd, "--base", changed["base"], "--snapshot", current["base"])
        self.assertEqual((restored["title"], restored["revision"]), ("筛选", 3))
        self.assertIn("保留这一句", doc.read_text())
        doc.write_text("interrupted")
        self.cli("status", *self.cmd, ok=False)
        copy = self.cli("recover", *self.cmd, "--snapshot", changed["base"])
        self.assertEqual(doc.read_text(), "interrupted")
        self.assertIn(changed["title"], (self.folder / copy["copy"]).read_text())

    def test_failed_commit_keeps_original(self):
        first = self.start()
        project = storage.Project(self.home, self.key, first["base"])
        with mock.patch.object(storage.os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                project.commit(title="未提交")
        self.assertEqual(self.cli("status", *self.cmd)["base"], first["base"])
        self.assertFalse(list(self.folder.glob(".pending-*")))

    def prepare(self, kind="capture", use="final"):
        item = self.start()
        folder = self.video
        self.source()
        self.clip = shutil.copyfile(self.video, folder / "screen.mov")
        self.video = folder
        index = self.cli("scan", *self.cmd)
        self.assertEqual(index["hashed"], 1)
        self.ref = index["items"][0]["ref"]
        args = ("grant", *self.cmd, "--asset", self.ref, "--catalog", index["catalog"],
                "--kind", kind, "--use", use, "--permit", "test-scope")
        if kind == "capture":
            args += ("--proof", "[[1500,5000]]")
        self.allowed = self.cli(*args)
        self.cli(*args, ok=False)
        return item

    def test_incremental_rename_missing_ambiguous_and_changed_content(self):
        self.prepare()
        self.assertEqual(self.cli("scan", *self.cmd)["hashed"], 0)
        (self.folder / "素材/索引/视频.md").unlink()
        self.cli("scan", *self.cmd)
        self.assertTrue((self.folder / "素材/索引/视频.md").is_file())
        clip = self.clip.rename(self.video / "renamed.mov")
        item = self.cli("scan", *self.cmd)["items"][0]
        self.assertEqual(item["ref"], self.ref)
        self.assertEqual(item["grant"]["permit"], "test-scope")
        clip.rename(self.root / "outside.mov")
        self.assertEqual(self.cli("scan", *self.cmd)["items"][0]["status"], "missing")
        for target in ("a.mov", "b.mov"):
            shutil.copyfile(self.root / "outside.mov", self.video / target)
        index = self.cli("scan", *self.cmd)
        self.assertEqual(len(index["ambiguous"]), 2)
        self.assertTrue(all(r["grant"] is None for r in index["items"] if r["status"] == "online"))
        changed = self.video / "a.mov"
        changed.write_bytes(b"not video")
        index = self.cli("scan", *self.cmd)
        new = next(r for r in index["items"] if r["file"] == "a.mov" and r["status"] == "online")
        self.assertTrue(new["ref"].endswith("@2"))
        self.assertIsNone(new["grant"])
        self.assertIsNone(new["probe"])

    def test_partitioned_permissions_never_cross_assets_or_projects(self):
        first = self.start()
        other = self.cli("create", "--root", self.home, "--title", "再试一次", "--platform", first["platform"])
        self.ffmpeg("-f", "lavfi", "-i", "sine=d=1", self.folder / "素材/声音/test.wav")
        self.ffmpeg("-f", "lavfi", "-i", "color=blue:s=32x32", "-frames:v", "1", self.folder / "素材/图片/test.png")
        for category in ("audio", "image"):
            with self.subTest(category=category):
                index = self.cli("scan", *self.cmd, "--category", category)
                item, = index["items"]
                args = ("--asset", item["ref"], "--kind", "generated", "--permit", "test-scope")
                opts = (*args, "--catalog", index["catalog"], "--use", "final")
                self.cli("grant", *self.cmd, *opts, ok=False)
                self.cli("grant", "--root", self.home, "--id", other["id"], "--category", category, *opts, ok=False)
                grant = ("grant", *self.cmd, "--category", category)
                self.cli(*grant, *opts, "--proof", "[[0,1]]", ok=False)
                allowed = self.cli(*grant, *opts)
                scope = allowed["items"][0]["grant"]
                self.assertEqual((scope["project"], scope["category"], scope["ref"], scope["revision"]),
                                 (self.key, category, item["ref"], 1))
                self.cli(*grant, *opts, ok=False)
                self.cli("plan", *self.cmd, "--asset", item["ref"], "--base", first["base"],
                         "--segments", "[[0,500]]", ok=False)
                path = self.folder / "素材" / storage.MEDIA[category] / item["file"]
                path.unlink()
                offline = self.cli("scan", *self.cmd, "--category", category)
                revoked = self.cli(*grant, *args, "--catalog", offline["catalog"], "--use", "revoked")
                record = revoked["items"][0]["grant"]
                self.assertEqual((record["use"], record["revision"]), ("revoked", 2))
                index_file = self.folder / "素材/索引" / (storage.MEDIA[category] + ".md")
                self.assertIn("已撤销", index_file.read_text())
                self.assertNotIn("revoked", index_file.read_text())
                self.assertEqual(record["use"], "revoked")
        disguised = self.folder / "素材/声音/clip.m4a"
        self.ffmpeg("-f", "lavfi", "-i", "color=gray:s=32x32:d=1", "-f", "lavfi", "-i", "sine=d=1",
                    "-c:v", "mpeg4", "-c:a", "aac", "-f", "mp4", disguised)
        index = self.cli("scan", *self.cmd, "--category", "audio")
        row = next(r for r in index["items"] if r["file"] == disguised.name)
        self.cli("grant", *self.cmd, "--category", "audio", "--asset", row["ref"], "--catalog", index["catalog"],
                 "--kind", "generated", "--use", "final", "--permit", "test-scope", ok=False)

    def test_no_media_tools_are_reported_without_faking_an_export(self):
        item = self.prepare()
        binaries = self.root / "bin"
        binaries.mkdir()
        (binaries / "python3").symlink_to(sys.executable)
        probe = binaries / "ffprobe"
        probe.symlink_to(shutil.which("ffprobe"))
        self.env["PATH"] = str(binaries)
        self.assertFalse(self.cli("doctor")["render"])
        plan = self.make_plan(item)
        self.assertFalse(plan["gaps"])
        for dependency in ("ffmpeg", "ffprobe"):
            if dependency == "ffprobe":
                probe.unlink()
            refused = self.cli("preview", *self.cmd, "--base", plan["base"], ok=False)
            self.assertEqual(refused["status"], "plan_only")
            self.assertFalse(refused["available"][dependency])
            self.assertFalse((self.folder / "预览").exists())
            self.assertIsNone(self.cli("status", *self.cmd)["delivery"])
        demo = subprocess.run([sys.executable, "-B", "-m", "tests.workbench_journey"], env=self.env,
                              cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(demo.returncode, 1)
        self.assertEqual(json.loads(demo.stdout)["status"], "dependencies_missing")
        self.assertEqual(self.cli("init", "--root", self.home)["created"], [])

    def test_original_cut_requires_one_audio_stream_but_picture_remains_available(self):
        first = self.start()
        self.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=96x64:r=25:d=2", "-f", "lavfi", "-i", "sine=d=2",
                    "-map", "0:v", "-c:v", "mpeg4", self.video / "silent.mov",
                    "-map", "0:v", "-map", "1:a", "-map", "1:a", "-c:v", "mpeg4",
                    "-c:a", "pcm_s16le", self.video / "two.mov")
        index = self.cli("scan", *self.cmd)
        for row in index["items"]:
            ref = row["ref"]
            expected = (0, "original_audio_missing") if row["file"] == "silent.mov" else (2, "audio_track_required")
            index = self.cli("grant", *self.cmd, "--asset", ref, "--catalog", index["catalog"], "--kind",
                             "generated", "--use", "final", "--permit", "test-scope")
            self.assertEqual(self.cli("brief", *self.cmd, "--assets", ref)["gaps"], [])
            first = self.cli("plan", *self.cmd, "--base", first["base"], "--asset", ref, "--segments", "[[0,2000]]")
            gap, = first["gaps"]
            self.assertEqual((gap["tracks"], gap["code"]), expected)
            for action in ("preview", "confirm", "final"):
                blocked = self.cli(action, *self.cmd, "--base", first["base"], ok=False)
                self.assertEqual(blocked["error"], gap["reason"])
            self.assertIsNone(self.cli("status", *self.cmd)["delivery"])

    def make_plan(self, item, segments="[[0,1000],[1500,6000]]", ok=True):
        return self.cli("plan", *self.cmd, "--asset", self.ref, "--segments", segments,
                        "--operations", "[[1500,5000]]", "--base", item["base"], ok=ok)

    def test_operations_require_uninterrupted_evidence_and_permission(self):
        item = self.prepare()
        for invalid in ("[]", "[[0,true]]", "[[0,6001]]", "[[0,10],[5,15]]", "[[2,2]]", "[[0.0,9]]"):
            self.make_plan(item, invalid, ok=False)
        continuous = self.make_plan(item, "[[0,2000],[2000,4000],[4000,6000]]")
        self.assertFalse(continuous["gaps"])
        plan = self.make_plan(continuous, "[[0,3000],[4000,6000]]")
        self.assertTrue(plan["gaps"])
        self.cli("confirm", *self.cmd, "--base", plan["base"], ok=False)
        self.assertIsNone(self.cli("status", *self.cmd)["delivery"])

    def test_replay_authorization_does_not_make_it_a_capture(self):
        plan = self.make_plan(self.prepare(kind="replay"))
        self.assertTrue(plan["gaps"])
        self.cli("confirm", *self.cmd, "--base", plan["base"], ok=False)

    def test_preview_permission_never_grants_final(self):
        plan = self.make_plan(self.prepare(use="preview"))
        self.cli("confirm", *self.cmd, "--base", plan["base"], ok=False)
        self.cli("final", *self.cmd, "--base", plan["base"], ok=False)

    def test_approval_is_bound_to_body_plan_and_authorization(self):
        planned = self.make_plan(self.prepare())
        same = self.make_plan(planned)
        self.assertEqual(same["base"], planned["base"])
        self.assertEqual(same["status"], "reused")
        accepted = self.cli("confirm", *self.cmd, "--base", planned["base"])
        doc = self.folder / storage.DOC
        before = doc.read_bytes()
        doc.write_text(doc.read_text() + "变更本期目标")
        updated = self.cli("status", *self.cmd)
        self.assertFalse(updated["document_confirmed"])
        self.assertIn("确认", self.cli("final", *self.cmd, "--base", updated["base"], ok=False)["error"])
        doc.write_bytes(before)
        self.cli("grant", *self.cmd, "--catalog", self.allowed["catalog"], "--asset", self.ref,
                 "--kind", "capture", "--use", "revoked", "--permit", "withdrawn")
        result = self.cli("final", *self.cmd, "--base", accepted["base"], ok=False)
        self.assertIn("许可", result["error"])

    def test_review_of_measured_fixture_is_separate_from_publication(self):
        # Supply an actual test file as a review fixture, independently of the renderer.
        planned = self.make_plan(self.prepare(), "[[0,6000]]")
        accepted = self.cli("confirm", *self.cmd, "--base", planned["base"])
        project = storage.Project(self.home, self.key, accepted["base"])
        file = self.folder / "review.mp4"
        self.ffmpeg("-i", self.clip, "-c:v", "copy", "-c:a", "aac", file)
        delivery = {"file": file.name, "sha256": storage.fingerprint(file), "plan": planned["plan"]["digest"],
                    "review": {"state": "pending"}}
        status = project.commit(delivery=delivery)
        args = ("review", *self.cmd, "--verdict", "needs_changes", "--watched", "[[1000,4000]]",
                "--note", "抽查第一个切点")
        # A playable file without a matching render receipt is insufficient.
        self.cli(*args, "--heard", "[[500,4000]]", "--base", status["base"], ok=False)
        restored = self.cli("restore", *self.cmd, "--base", status["base"], "--snapshot", accepted["base"])
        status = self.cli("final", *self.cmd, "--base", restored["base"])
        file = self.folder / status["delivery"]["file"]
        self.assertEqual(status["delivery"]["review"]["state"], "pending")
        # Watching just the edges and midpoint of an operation omits its progress.
        windows = status["delivery"]["review_windows_ms"]
        self.assertTrue(any(start < 1500 and end > 5000 for start, end in windows))
        self.cli("review", *self.cmd, "--verdict", "reviewed", "--base", status["base"],
                 "--watched", "[[0,1850],[2700,3300],[4550,6000]]", "--heard", "[[0,6000]]",
                 "--note", "模拟漏看连续操作", ok=False)
        visual = self.cli(*args, "--base", status["base"])
        record = visual["delivery"]["review"]
        self.assertEqual((record["state"], record["note"]), ("needs_changes", "抽查第一个切点"))
        self.assertEqual((record["watched_ms"], record["heard_ms"]), (3000, 0))
        self.assertEqual(record["heard_missed"], status["delivery"]["review_ms"])
        self.assertFalse(visual["ready_for_delivery"])
        self.cli(*args, "--heard", "[[0,7000]]", "--base", visual["base"], ok=False)
        checked = self.cli(*args, "--heard", "[[500,4000]]", "--base", visual["base"])
        self.assertEqual(checked["delivery"]["review"]["state"], "needs_changes")
        self.assertIsNone(checked["published"])
        self.cli("package", *self.cmd, "--base", checked["base"], ok=False)
        file.write_bytes(b"stale")
        self.cli(*args, "--heard", "[[0,5000]]", "--base", checked["base"], ok=False)

    def test_clean_to_plan_missing_backend_and_stale_inputs(self):
        plan = self.make_plan(self.prepare())
        self.assertEqual(plan["gaps"], [])
        self.assertEqual(plan["status"], "plan_only")
        note = self.folder / plan["plan"]["file"]
        self.assertEqual(read(note)["omitted_ms"], [[1000, 1500]])
        self.assertEqual(read(note)["duration_ms"], 5500)
        self.assertEqual(read(note)["shots"][1]["t_start"], 1)
        current = self.cli("confirm", *self.cmd, "--base", plan["base"])
        project = storage.Project(self.home, self.key, current["base"])
        with mock.patch.object(edit, "MEDIA_TOOL", self.root / "missing.py"):
            for mode in ("preview", "final"):
                result = edit.render(project, mode)
                self.assertFalse(result["ok"])
                self.assertEqual(result["status"], "plan_only")
        self.cli("review", *self.cmd, "--base", current["base"], "--verdict", "reviewed",
                 "--watched", "[[0,1000]]", "--note", "未导出", ok=False)
        self.assertIsNone(self.cli("status", *self.cmd)["delivery"])
        self.assertFalse((self.folder / "交付").exists())
        note.write_bytes(note.read_bytes() + b" ")
        self.cli("final", *self.cmd, "--base", current["base"], ok=False)
        note.write_bytes(note.read_bytes()[:-1])
        self.clip.write_bytes(b"changed")
        self.cli("final", *self.cmd, "--base", current["base"], ok=False)
        for file in self.home.rglob("*"):
            if file.is_file() and file.suffix in {".md", ".json"}:
                self.assertNotIn(str(self.root), file.read_text())
