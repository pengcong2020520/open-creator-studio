"""Public, isolated entry points for episode-specific direction and reusable preferences."""
from __future__ import annotations

import json
import shutil
import subprocess
from unittest import mock

from engines.workbench import pages, profile, storage, story
from engines.workbench.__main__ import dispatch, parser
from tests.test_workbench_direction import A, Episode, OCS, board, evidence, line
from tests.test_workbench_profile import rule


class EpisodeChoices(Episode):
    def prefs(self, command, *args, root=None, ok=True):
        p = subprocess.run([OCS, "workbench", "profile", command, "--root", root or self.home, *args],
                           text=True, cwd=self.root, env=self.env, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 0 if ok else 1, p.stderr + p.stdout)
        self.assertNotIn(str(self.root), p.stdout)
        result = json.loads(p.stdout)
        self.assertIs(result["ok"], ok)
        return result

    def apply(self, *args, root=None):
        preview = self.prefs(*args, root=root)
        self.assertEqual(preview["writes"], [])
        self.assertEqual(preview["status"], "needs_confirmation")
        return self.prefs(*args, "--confirm", preview["confirm"], root=root)

    def choose(self, *args):
        before = self.record.read_bytes()
        proposed = self.cli("decide", *args)
        self.assertEqual(self.record.read_bytes(), before)
        self.assertEqual(proposed["writes"], [])
        actual = self.cli("decide", *args, "--confirm", proposed["confirm"])
        self.assertEqual(proposed["diff"], actual["diff"])
        self.assertNotEqual(proposed["base"], actual["base"])
        return actual

    def effective(self, scene, ep=None):
        key, base = (ep["id"], ep["base"]) if ep else (self.key, self.base)
        return self.prefs("read", "--id", key, "--base", base, "--scene", scene, "--topic", "呈现")["effective"]

    def test_two_episodes_local_change_rollback_and_explicit_withdrawal(self):
        self.apply("init", "--rule", rule("暖白", ["演示", "片尾"]))
        dna = self.home / profile.DNA
        before = dna.read_bytes()
        local = rule("全屏", ["演示"])
        first = self.choose("--rule", local)
        self.assertEqual(first["impact"], ["演示"])
        self.assertEqual(self.cli("decide", "--rule", local)["status"], "reused")
        other = self.ocs("workbench", "create", "--root", self.home, "--title", "第二期",
                         "--previous", self.key, "--platform", "youtube")
        self.assertEqual(self.effective("演示")[0]["value"], "全屏")
        self.assertEqual(self.effective("片尾")[0]["value"], "暖白")
        self.assertEqual(self.effective("演示", other)[0]["value"], "暖白")
        old = self.effective("演示")[0]["sha256"]
        adjusted = self.choose("--rule", rule("局部放大", ["演示"]))
        self.assertEqual(self.effective("演示")[0]["value"], "局部放大")
        self.cli("decide", "--withdraw", old, ok=False)
        self.cli("restore", "--snapshot", adjusted["snapshot"])
        self.assertEqual(self.effective("演示")[0]["value"], "全屏")
        self.choose("--withdraw", old)
        self.assertEqual(self.effective("演示")[0]["value"], "暖白")
        self.assertEqual(self.effective("演示", other)[0]["source"], "profile")
        self.assertEqual(dna.read_bytes(), before)
        self.assertEqual(self.cli("status")["profile_decisions"], [])

    def test_episode_confirmation_cannot_jump_to_other_project_or_replay(self):
        local = rule("全屏", ["演示"])
        preview = self.cli("decide", "--rule", local)
        self.cli("decide", "--rule", rule("边框", ["演示"]), "--confirm", preview["confirm"], ok=False)
        other = self.ocs("workbench", "create", "--root", self.home, "--title", "其他", "--platform", "youtube")
        self.prefs("read", "--scene", "演示", "--id", other["id"], "--base", self.base, ok=False)
        saved = self.cmd
        self.cmd = ["--id", other["id"]]
        self.cli("decide", "--rule", local, "--confirm", preview["confirm"], base=other["base"], ok=False)
        self.cmd = saved
        self.cli("decide", "--rule", rule("样式", kind="platform", platform="other"), ok=False)
        self.choose("--rule", local)
        self.cli("decide", "--rule", local, base=preview["base"], ok=False)
        self.assertFalse((self.home / profile.DNA).exists())

    def test_requested_scene_only_and_no_implicit_profile_read(self):
        self.apply("init", "--rule", rule("暖白", ["片尾", "演示"]),
                   "--rule", rule("无关偏好", ["片尾"], topic="标注"),
                   "--rule", rule("另一平台", ["片尾"], kind="platform", platform="other"))
        self.choose("--rule", rule("全屏", ["演示"]))
        draft = board(line(A))
        args = parser().parse_args(["compose", "--root", str(self.home), "--id", self.key, "--base", self.base,
                                    "--check"])
        args.payload = storage.encode(draft)
        with mock.patch.object(profile, "_read", side_effect=AssertionError("implicit access")):
            self.assertIsNone(dispatch(args)["advice"])
        self.compose(draft, "--scene", "片尾", ok=False)
        intro = self.compose(draft, "--check", "--scene", "片尾", "--topic", "呈现")
        hits = intro["advice"]["effective"]
        self.assertEqual([r["value"] for r in hits], ["暖白"])
        self.assertIn("ref", hits[0])
        self.assertNotIn("无关偏好", str(intro))
        actual = self.compose(draft, "--scene", "演示", "--topic", "呈现")
        self.assertEqual(actual["advice"]["effective"][0]["value"], "全屏")
        recorded = actual["arrangement"]["profile_input"]
        self.assertEqual(recorded["revision"], 1)
        self.assertEqual(recorded["matches"][0]["source"], "episode")
        self.assertNotIn("value", recorded["matches"][0])
        current = storage.Project(self.home, self.key)
        for excluded in ("暖白", "无关偏好", "另一平台"):
            self.assertNotIn(excluded, self.record.read_text())
            self.assertNotIn(excluded, current.state.read_text())
        self.assertEqual(current.state.read_text().count("全屏"), 1)
        self.assertNotIn("全屏", self.record.read_text())
        self.assertEqual(self.file.read_bytes(), pages.manuscript(draft))
        self.assertEqual(current.script_bytes(), story.document(draft))

    def test_unrelated_advice_preserves_current_media_and_review(self):
        one, _ = self.material()
        self.apply("init", "--rule", rule("暖白"))
        draft = board(line(A, audio="original", origin="cue", evidence=[evidence(one)]))
        self.compose(draft, "--scene", "片尾", "--topic", "呈现")
        self.approve(A)
        self.cli("plan", "--asset", one, "--lines", A, "--segments", "[[0,6000]]")
        self.cli("confirm")
        self.cli("final")
        self.cli("review", "--verdict", "reviewed", "--watched", "[[0,6000]]", "--heard", "[[0,6000]]",
                 "--note", "模拟复核仅供测试")
        old = self.cli("package")
        record = self.record.read_bytes()
        self.apply("set", "--rule", rule("字号加大", ["封面"], topic="标题"))
        self.assertEqual(self.record.read_bytes(), record)
        self.choose("--rule", rule("淡入", ["演示"], topic="转场"))
        now = self.cli("status")
        self.assertTrue(now["ready_for_delivery"])
        for field in ("confirmed", "plan", "delivery", "package", "arrangement"):
            self.assertEqual(old[field], now[field])
        self.assertEqual(self.cli("final")["status"], "reused")
        self.assertEqual(self.record.read_text().count("字号加大"), 0)

    def test_export_import_withdraw_replay_and_local_choices(self):
        other = self.root / "另一工作台"
        self.ocs("workbench", "init", "--root", other)
        self.apply("init", "--rule", rule("旧底色", ["演示", "片尾"]))
        self.apply("set", "--rule", rule("暖白", ["演示", "片尾"]))
        self.choose("--rule", rule("全屏", ["演示"]))
        self.apply("candidate", "--rule", rule("未采用"))
        meta = self.apply("export", "--pack", "迁移.json")
        pack = self.home / meta["file"]
        for forbidden in ("全屏", "旧底色", "未采用"):
            self.assertNotIn(forbidden, pack.read_text())
        self.apply("init", root=other)
        dest = other / meta["file"]
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(pack, dest)
        original = self.record.read_bytes()
        imported = self.apply("import", "--pack", dest.name, root=other)
        ref = imported["diff"]["after"][0]["ref"]
        self.assertEqual(self.prefs("read", "--scene", "演示", root=other)["effective"][0]["value"], "暖白")
        self.apply("withdraw", "--ref", ref, root=other)
        self.assertIn("重放", self.prefs("import", "--pack", dest.name, root=other, ok=False)["error"])
        self.assertFalse(self.prefs("read", "--scene", "演示", root=other)["effective"])
        self.assertEqual(self.effective("演示")[0]["value"], "全屏")
        self.assertEqual(self.record.read_bytes(), original)

    def test_missing_dependencies_and_ungranted_paths_never_become_input(self):
        dependency = "参考/说明@1.json"
        source = self.home / "档案" / dependency
        source.parent.mkdir()
        data = b'{"format":1}'
        rule_input = rule("暖白", refs=[{"file": dependency, "sha256": storage.digest(data)}])
        selected = ("--dependency", dependency)
        result = self.cli("decide", "--rule", rule_input, *selected, ok=False)
        self.assertEqual(result["dependencies"][0]["reason"], "missing")
        source.write_bytes(data)
        self.apply("init", "--rule", rule_input, *selected)
        draft = board(line(A))
        options = ("--scene", "片尾", "--topic", "呈现")
        args = parser().parse_args(["compose", "--root", str(self.home), "--id", self.key, "--base", self.base,
                                    *options])
        args.payload = storage.encode(draft)
        with mock.patch.object(profile, "_read", wraps=profile._read) as opened:
            denied = dispatch(args)
            opened.assert_called_once_with(self.home, profile.DNA)
        self.assertEqual(denied["dependencies"][0]["reason"], "not_selected")
        self.assertFalse(self.file.exists())
        self.assertEqual(self.compose(draft, *options, *selected, "--check")["advice"]["effective"][0]["value"], "暖白")
        source.unlink()
        self.assertEqual(self.compose(draft, *options, *selected, ok=False)["dependencies"][0]["reason"], "missing")
        sentinel = self.home / "档案/私有/模拟占位"
        sentinel.parent.mkdir()
        sentinel.write_bytes(data)
        source.symlink_to(sentinel)
        self.compose(draft, *options, *selected, ok=False)
        self.compose(draft, *options, "--dependency", "私有/模拟占位", ok=False)
        self.cli("decide", "--rule", rule_input, ok=False)
        self.assertEqual(sentinel.read_bytes(), data)
        self.assertFalse(self.file.exists())
        self.assertFalse((self.folder / "素材/登记").exists())
