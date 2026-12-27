"""Isolated workbench profile tests. No installed host, media or learning job."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest import mock

from engines.profile_coach.src import workbench_dna as dna
from engines.workbench import assets, profile, storage
from tests.workbench_fixture import ROOT, WorkbenchCase, read, write


def rule(value, scope=("片尾",), topic="呈现", **extra):
    return json.dumps(dict(topic=topic, scope=scope, value=value, **extra), ensure_ascii=False)


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


class ProfileTests(WorkbenchCase):
    def setUp(self):
        super().setUp()
        self.home = self.root / "甲"
        self.other = self.root / "乙"
        for root in (self.home, self.other):
            self.ocs("workbench", "init", "--root", root)
        self.dna = self.home / profile.DNA

    def invoke(self, command, *args, root=None):
        return subprocess.run([sys.executable, "-B", "-m", "engines.workbench.profile", command,
                               "--root", root or self.home, *args], text=True, capture_output=True,
                              cwd=ROOT, env=self.env, timeout=30)

    def cli(self, *args, root=None, ok=True):
        result = self.invoke(*args, root=root)
        self.assertEqual(result.returncode, 0 if ok else 1, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn(str(self.root), result.stdout)
        payload = json.loads(result.stdout)
        self.assertIs(payload["ok"], ok)
        return payload

    def apply(self, *args, root=None):
        original = snapshot(root or self.home)
        preview = self.cli(*args, root=root)
        self.assertEqual(preview["status"], "needs_confirmation")
        self.assertEqual(preview["writes"], [])
        self.assertEqual(snapshot(root or self.home), original)
        result = self.cli(*args, "--confirm", preview["confirm"], root=root)
        self.assertEqual(result.get("diff"), preview.get("diff"))
        return result

    def transfer(self, name="迁移.json", *args):
        output = self.apply("export", "--pack", name, *args)
        source, dest = self.home / output["file"], self.other / output["file"]
        self.assertEqual(storage.fingerprint(source), output["sha256"])
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(source, dest)
        return dest

    def effective(self, scene="片尾", *args, root=None):
        result = self.cli("read", "--scene", scene, *args, root=root)
        self.assertEqual(result["writes"], [])
        return [r["value"] for r in result["effective"]]

    def test_blank_init_scope_and_confirmation_cannot_cross_workspaces_or_revisions(self):
        before = snapshot(self.home)
        self.assertEqual(self.effective(), [])
        self.assertEqual(before, snapshot(self.home))
        proposed = self.cli("init")["confirm"]
        self.cli("init", "--confirm", proposed, root=self.other, ok=False)
        self.assertFalse((self.other / profile.DNA).exists())
        self.cli("init", "--rule", rule("任意"), "--confirm", proposed, ok=False)
        self.assertFalse(self.dna.exists())
        initial = self.apply("init")
        self.assertEqual((initial["revision"], self.effective()), (1, []))
        self.cli("init", ok=False)
        self.apply("set", "--rule", rule("短句", ("口播",), topic="句式"))
        self.assertEqual(self.effective(), [])
        self.assertEqual(self.effective("口播", "--topic", "句式"), ["短句"])
        self.assertEqual(self.effective("口播", "--topic", "其他"), [])
        self.assertEqual(self.cli("set", "--rule", rule("短句", ("口播",), topic="句式"))["status"], "reused")
        self.assertEqual((self.home / "档案/起点.json").read_bytes(), before[Path("档案/起点.json")])

    def test_episode_and_exception_take_precedence_without_altering_profile_or_project(self):
        self.apply("init", "--rule", rule("暖白落版", ("片尾", "演示"), exceptions=["原图"]))
        item = self.ocs("workbench", "create", "--root", self.home, "--title", "窗口", "--platform", "sample")
        choice = ("workbench", "decide", "--root", self.home, "--id", item["id"], "--base", item["base"],
                  "--rule", rule("全屏", ("演示",)))
        proposal = self.ocs(*choice)
        self.assertEqual(proposal["writes"], [])
        episode = self.ocs(*choice, "--confirm", proposal["confirm"])
        before = snapshot(self.home)
        args = ("--id", item["id"], "--base", episode["base"])
        self.assertEqual(self.effective("演示", *args), ["全屏"])
        self.assertEqual(self.effective("片尾", *args), ["暖白落版"])
        self.assertEqual(self.effective("片尾", "--context", "原图", *args), [])
        self.assertEqual(self.effective("演示"), ["暖白落版"])
        self.cli("read", "--scene", "演示", "--id", item["id"], "--base", item["base"], ok=False)
        self.cli("read", "--scene", "演示", "--id", item["id"], ok=False)
        self.assertEqual(before, snapshot(self.home))
        self.assertEqual(self.cli("read", "--scene", "演示", *args)["effective"][0]["source"], "episode")

    def test_replace_transfer_conflict_withdraw_reopen_and_replay(self):
        self.apply("init", "--rule", rule("过时值"))
        self.transfer("旧版.json")
        updated = self.apply("set", "--rule", rule("暖白"))
        self.assertEqual([r["value"] for r in updated["diff"]["before"]], ["过时值"])
        self.assertEqual(self.effective(), ["暖白"])
        self.apply("candidate", "--rule", rule("候选值"))
        dest = self.transfer()
        packed = dest.read_text()
        for text in ("过时值", "候选值", "history", "private", "grant", "permit", "voice", "avatar"):
            self.assertNotIn(text, packed)
        self.apply("init", "--rule", rule("本地旧值"), root=self.other)
        args = ("import", "--pack", dest.name)
        conflict = self.cli(*args, root=self.other, ok=False)
        self.assertEqual(conflict["status"], "conflict")
        self.assertNotIn("confirm", conflict)
        self.assertEqual(self.effective(root=self.other), ["本地旧值"])
        imported = self.apply(*args, "--resolve", "incoming", root=self.other)
        self.assertEqual(self.effective(root=self.other), ["暖白"])
        self.apply("withdraw", "--ref", imported["diff"]["after"][0]["ref"], root=self.other)
        before = snapshot(self.other)
        self.assertIn("重放", self.cli(*args, root=self.other, ok=False)["error"])
        self.assertIn("较新", self.cli("import", "--pack", "旧版.json", root=self.other, ok=False)["error"])
        for _ in range(2):
            self.assertEqual(self.effective(root=self.other), [])
        self.assertEqual(before, snapshot(self.other))
        self.apply("set", "--rule", rule("慢", ("字幕",)))
        self.transfer("新打包.json")
        self.assertIn("撤回", self.cli("import", "--pack", "新打包.json", root=self.other, ok=False)["error"])
        self.assertEqual(self.effective("字幕", root=self.other), [])

    def test_partial_overlap_local_incoming_disjoint_and_exact_reordered_scopes(self):
        self.apply("init", "--rule", rule("原值", ["结尾", "片尾"]))
        self.apply("set", "--rule", rule("保留", ["片尾", "结尾"]))
        args = ("set", "--rule", rule("替换", ["结尾", "封面"]))
        self.assertEqual(self.cli(*args, ok=False)["conflicts"][0]["scenes"], ["结尾"])
        self.assertEqual(self.effective("结尾"), ["保留"])
        self.assertEqual(self.cli(*args, "--resolve", "local")["impact"], ["封面"])
        result = self.apply(*args, "--resolve", "incoming")
        self.assertEqual(set(result["impact"]), {"封面", "结尾"})
        self.assertEqual(self.effective(), ["保留"])
        self.assertEqual(self.effective("结尾"), ["替换"])
        self.apply("set", "--rule", rule("另选", ["开头"]))
        self.assertEqual(self.effective("开头"), ["另选"])
        self.assertEqual(self.effective("封面"), ["替换"])

    def test_candidate_inert_stale_and_explicit_acceptance(self):
        self.apply("init")
        initial = self.dna.read_bytes()
        old = self.apply("candidate", "--rule", rule("过时建议"))
        self.assertEqual(self.dna.read_bytes(), initial)
        self.assertEqual(self.effective(), [])
        result = self.apply("candidate", "--rule", rule("已核建议"))
        self.assertEqual(self.cli("export", "--pack", "空.json")["rules"], [])
        accepted = self.apply("set", "--candidate", result["candidate"])
        self.assertEqual(accepted["diff"]["after"][0]["origin"], "accepted")
        self.cli("set", "--candidate", old["candidate"], ok=False)
        self.assertEqual(self.effective(), ["已核建议"])
        self.apply("withdraw", "--ref", accepted["diff"]["after"][0]["ref"])
        self.cli("set", "--candidate", result["candidate"], ok=False)
        self.assertEqual(self.effective(), [])

    def test_style_and_migration_never_create_permissions_or_touch_private_files(self):
        self.apply("init", "--rule", rule("希望使用本人的声音与肖像"))
        private = self.home / "档案/私有"
        private.mkdir()
        (private / "占位.txt").write_text("不随包带走")
        (self.home / "档案/其他资料").symlink_to(private)
        pack = self.transfer()
        self.assertNotIn("不随包带走", pack.read_text())
        self.apply("init", root=self.other)
        meta = self.ocs("workbench", "create", "--root", self.other, "--title", "样例", "--platform", "sample")
        project = storage.Project(self.other, meta["id"], meta["base"])
        before = snapshot(project.folder)
        self.apply("import", "--pack", pack.name, root=self.other)
        advice = profile.read_for(self.other, "片尾", project=project)
        self.assertEqual(advice["effective"][0]["value"], "希望使用本人的声音与肖像")
        self.assertEqual(advice["project_revision"], meta["revision"])
        for category in storage.MEDIA:
            self.assertEqual(assets.records(project, category)[2], [])
        self.assertEqual(snapshot(project.folder), before)

    def test_rollback_one_whole_import_is_explicit_and_preserves_replay_protection(self):
        self.apply("init", "--rule", rule("输入甲"), "--rule", rule("输入乙", ("片头",)))
        self.transfer()
        self.apply("init", "--rule", rule("原有"), root=self.other)
        args = ("import", "--pack", "迁移.json", "--resolve", "incoming")
        self.apply(*args, root=self.other)
        self.assertEqual(self.effective(root=self.other), ["输入甲"])
        rolled = self.apply("rollback", root=self.other)
        self.assertEqual(rolled["revision"], 3)
        self.assertEqual(self.effective(root=self.other), ["原有"])
        self.assertEqual(self.effective("片头", root=self.other), [])
        self.cli(*args, root=self.other, ok=False)
        previous = self.other / f"档案/历史/{rolled['snapshot']}.json"
        previous.write_bytes(previous.read_bytes() + b" ")
        self.cli("rollback", root=self.other, ok=False)
        self.assertEqual(self.effective(root=self.other), ["原有"])

    def test_no_history_read_and_no_reactivation_from_legacy_fields(self):
        self.apply("init", "--rule", rule("旧值"))
        new = self.apply("set", "--rule", rule("新值"))
        self.apply("withdraw", "--ref", new["diff"]["after"][0]["ref"])
        start = self.home / "档案/起点.json"
        write(start, dict(read(start), preferences={"old": "旧值"}))
        with mock.patch.object(profile, "_read", wraps=profile._read) as opened:
            self.assertEqual(profile.read_for(self.home, "片尾")["effective"], [])
        opened.assert_called_once_with(self.home, profile.DNA)

    def test_public_selection_and_platform_match_only_current_project(self):
        p = rule("精简", kind="platform", platform="sample")
        lex = rule("逐字母读", ("配音",), topic="US", kind="pronunciation")
        created = self.apply("init", "--rule", rule("通用"), "--rule", p, "--rule", lex)
        _, platform, term = created["diff"]["after"]
        everything = self.transfer("默认.json")
        self.assertEqual([r["value"] for r in read(everything)["rules"]], ["通用"])
        chosen = self.transfer("选择.json", "--ref", term["ref"], "--ref", platform["ref"])
        self.assertEqual([r["kind"] for r in read(chosen)["rules"]], ["platform", "pronunciation"])
        self.apply("init", root=self.other)
        for pack in (everything, chosen):
            self.apply("import", "--pack", pack.name, root=self.other)
        self.assertEqual(self.effective("配音", "--topic", "US", root=self.other), ["逐字母读"])
        self.assertEqual(self.effective("配音", "--topic", "us", root=self.other), [])
        for channel, expected in (("sample", "精简"), ("another", "通用")):
            ep = self.ocs("workbench", "create", "--root", self.other, "--title", "练习", "--platform", channel)
            self.assertEqual(self.effective("片尾", "--id", ep["id"], "--base", ep["base"], root=self.other),
                             [expected])


    def test_dependencies_are_explicit_scoped_relative_and_rechecked_on_confirmation(self):
        relative = "参考/标题@2.json"
        dep = self.home / "档案" / relative
        dep.parent.mkdir()
        write(dep, {"format": 1, "text": "内容留在本地"})
        selection = ("--dependency", relative)
        refs = [{"file": relative, "sha256": storage.fingerprint(dep)}]
        self.apply("init", "--rule", rule("大字", refs=refs), *selection)
        with mock.patch.object(profile, "_read", wraps=profile._read) as opened:
            gap = profile.read_for(self.home, "片尾")
            self.assertEqual(gap["effective"], [])
            self.assertEqual(gap["dependencies"][0]["reason"], "not_selected")
        opened.assert_called_once_with(self.home, profile.DNA)
        self.assertEqual(self.effective("片尾", *selection), ["大字"])
        self.assertEqual(self.effective("片头"), [])
        dest = self.transfer("含引用.json", *selection)
        self.assertNotIn("内容留在本地", dest.read_text())
        self.apply("init", root=self.other)
        args = ("import", "--pack", dest.name)
        initial = (self.other / profile.DNA).read_bytes()
        for opts, reason in (((), "not_selected"), (selection, "missing")):
            gap = self.cli(*args, *opts, root=self.other, ok=False)
            self.assertEqual(gap["dependencies"][0]["reason"], reason)
            self.assertNotIn("confirm", gap)
        target = self.other / "档案" / relative
        target.parent.mkdir()
        shutil.copyfile(dep, target)
        token = self.cli(*args, *selection, root=self.other)["confirm"]
        target.write_bytes(b"{}")
        gap = self.cli(*args, *selection, "--confirm", token, root=self.other, ok=False)
        self.assertEqual(gap["dependencies"][0]["reason"], "changed")
        target.unlink()
        target.symlink_to(dep)
        self.cli(*args, *selection, root=self.other, ok=False)
        self.assertEqual(initial, (self.other / profile.DNA).read_bytes())
        target.unlink()
        shutil.copyfile(dep, target)
        self.apply(*args, *selection, root=self.other)
        self.assertEqual(self.effective("片尾", *selection, root=self.other), ["大字"])
        target.unlink()
        self.assertEqual(self.cli("read", "--scene", "片尾", *selection, root=self.other, ok=False)["effective"], [])

    def test_untrusted_nested_fields_never_reach_preview_or_storage_even_with_valid_digest(self):
        self.apply("init", "--rule", rule("仅偏好"))
        dest = self.transfer()
        self.apply("init", "--rule", rule("保留"), root=self.other)
        original = read(dest)
        baseline = (self.other / profile.DNA).read_bytes()
        base_rule = original["rules"][0]
        bad_ref = {"file": "参考/名称@1.json", "sha256": "a" * 64}
        sentinel = "局部禁传内容"
        attacks = [
            {"voice_model": sentinel}, {"identity": {"grant": True}},
            {"value": {"conversation": sentinel}}, {"exceptions": [{"api_key": sentinel}]},
            {"scope": [{"token": sentinel}]}, {"refs": [dict(bad_ref, permit=sentinel)]},
            {"platform": {"avatar": sentinel}, "kind": "platform"},
            {"value": sentinel + ".safetensors"}, {"value": "用户：" + sentinel},
            {"topic": "sk-" + "a" * 24}, {"value": "sample" + "@" + "example.invalid"},
            {"value": "D:" + "\\" + sentinel}, {"value": "file:" + "///" + sentinel},
            {"value": "不导出 " + "/" + "home" + "/demo/" + sentinel},
            {"status": "candidate"}, {"authorized": True},
            {"kind": "platform", "platform": "x", "settings": {"login": sentinel}},
        ]
        attacks.extend({"refs": [dict(bad_ref, file=path)]} for path in (
            "../逃逸.json", "/根目录.json", "参考/../私有@2.json", r"参考\其他@2.json",
            "参考/名称.wav", "参考/%2e%2e%2f越界@3.json", "参考//旧名@2.json", "参考/名称.json",
        ))
        for changes in attacks:
            with self.subTest(fields=changes):
                forged = dict(original, rules=[dict(base_rule, **changes)])
                forged.pop("sha256")
                write(dest, dict(forged, sha256=dna.fingerprint(forged)))
                bad = self.cli("import", "--pack", dest.name, root=self.other, ok=False)
                self.assertNotIn(sentinel, json.dumps(bad, ensure_ascii=False))
                self.assertNotIn("confirm", bad)
        self.assertEqual(baseline, (self.other / profile.DNA).read_bytes())
        self.assertEqual(self.effective(root=self.other), ["保留"])

    def test_unknown_formats_and_changed_pack_block_both_read_and_write(self):
        self.apply("init", "--rule", rule("现有"))
        dest = self.transfer()
        self.apply("init", root=self.other)
        baseline = (self.other / profile.DNA).read_bytes()
        args = ("import", "--pack", dest.name)
        token = self.cli(*args, root=self.other)["confirm"]
        source = read(dest)
        for bad in (dict(source, format=2), dict(source, format=True), dict(source, sha256="0" * 64),
                    dict(source, permissions={"use": "final"}), dict(source, source=None)):
            write(dest, bad)
            self.cli(*args, "--confirm", token, root=self.other, ok=False)
        dest.write_text('{"format":1,"format":1}')
        self.cli(*args, root=self.other, ok=False)
        dest.write_bytes(storage.encode(source) + b" ")
        self.cli(*args, "--confirm", token, root=self.other, ok=False)
        self.assertEqual((self.other / profile.DNA).read_bytes(), baseline)
        original = read(self.dna)
        for changed in (dict(original, format=2), dict(original, active=[dict(original["active"][0], key="x")])):
            write(self.dna, changed)
            before = snapshot(self.home)
            for command in (("read", "--scene", "片尾"), ("export", "--pack", "另存.json"),
                            ("init",), ("set", "--rule", rule("测试"))):
                self.cli(*command, ok=False)
            self.assertEqual(before, snapshot(self.home))

    def test_links_paths_and_duplicate_json_fields_fail_closed(self):
        self.apply("init", "--rule", rule("原值"))
        before = snapshot(self.home)
        for name in ("../逃逸.json", "嵌套/逃逸.json", r"嵌套\逃逸.json", str(self.root / "逃逸.json")):
            self.cli("export", "--pack", name, ok=False)
            self.cli("import", "--pack", name, ok=False)
        bad = self.cli("set", "--rule", '{"value":"不能回显","value":"第二项"}', ok=False)
        self.assertNotIn("不能回显", str(bad))
        transit = self.home / "档案/迁移"
        transit.symlink_to(self.other)
        self.cli("export", "--pack", "转移.json", ok=False)
        self.assertFalse((self.other / "转移.json").exists())
        transit.unlink()
        transit.mkdir()
        for link in (os.link, os.symlink):
            file = transit / "包.json"
            link(self.other / "档案/起点.json", file)
            self.cli("import", "--pack", file.name, ok=False)
            self.cli("export", "--pack", file.name, ok=False)
            file.unlink()
        self.assertEqual(before, snapshot(self.home))
        real = self.home / "原件.json"
        self.dna.rename(real)
        self.dna.symlink_to(real)
        self.cli("read", "--scene", "片尾", ok=False)
        self.cli("init", ok=False)
        self.assertEqual(real.read_bytes(), before[Path(profile.DNA)])

    def test_two_process_writers_and_failed_publish(self):
        self.apply("init")
        args = [("set", "--rule", rule(value)) for value in ("短", "长")]
        jobs = [(*cmd, "--confirm", self.cli(*cmd)["confirm"]) for cmd in args]
        with ThreadPoolExecutor(2) as pool:
            writers = list(pool.map(lambda cmd: self.invoke(*cmd), jobs))
        self.assertEqual(sorted(p.returncode for p in writers), [0, 1])
        self.assertEqual(read(self.dna)["revision"], 2)
        original = self.dna.read_bytes()
        parser = argparse.ArgumentParser()
        commands = parser.add_subparsers(dest="action")
        profile.configure(commands.add_parser("profile"))
        args = ["profile", "set", "--root", str(self.home), "--rule", rule("中")]
        preview = profile.dispatch(parser.parse_args(args))
        command = parser.parse_args([*args, "--confirm", preview["confirm"]])
        with mock.patch.object(storage.os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                profile.dispatch(command)
        self.assertEqual(self.dna.read_bytes(), original)
        self.assertFalse(list(self.home.rglob(".pending-*")))
        self.assertEqual(profile.dispatch(command)["revision"], 3)
        self.assertEqual(self.effective(), ["中"])
