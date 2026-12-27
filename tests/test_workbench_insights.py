"""Exercise the installed-style contract without touching accounts, personal data or learning."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import shutil
import subprocess
import sys
from unittest import mock, skipUnless

from engines.workbench import insight_store as store
from engines.workbench import insights, storage
from tests.workbench_fixture import ROOT, WorkbenchCase, read, write
from tests.workbench_insights import example, feedback, observation, proposal


class InsightTests(WorkbenchCase):
    def setUp(self):
        super().setUp()
        self.home = self.root / "台"
        self.ocs("workbench", "init", "--root", self.home)
        self.inbox = self.home / "数据与复盘/待核"
        self.inbox.mkdir(parents=True)
        for key in ("a", "b", "live", "preview", "short", "unknown"):
            write(self.inbox / f"{key}.json", example(key))
        self.scope = ("--root", self.home, "--permit", "example")
        self.a = self.inbox / "a.json"
        self.sha = storage.fingerprint(self.a)
        self.save = ("import", *self.scope, "--input", self.a.name, "--sha256", self.sha)
        self.cards = ("cards", *self.scope, "--snapshot", self.sha)

    def cli(self, *args, data=None, ok=True):
        p = subprocess.run([sys.executable, "-B", "-m", "engines.workbench.insights", *args],
                           input=json.dumps(data, ensure_ascii=False) if data is not None else "",
                           env=self.env, cwd=ROOT, text=True, capture_output=True, timeout=20)
        self.assertEqual(p.returncode, 0 if ok else 1, p.stdout + p.stderr)
        self.assertNotIn(str(self.root), p.stdout + p.stderr)
        self.assertFalse(p.stderr)
        result = json.loads(p.stdout)
        self.assertIs(result["ok"], ok)
        return result

    def retro(self, *args, ok=True):
        result = self.cli("retro", *self.scope, "--input", *args, ok=ok)
        if ok:
            self.assertEqual(result["writes"], [])
        return result

    def state(self):
        return {p.relative_to(self.home): (p.stat().st_mtime_ns, storage.fingerprint(p)) if p.is_file() else None
                for p in self.home.rglob("*")}

    def test_retro_then_topic_independent_no_side_effects(self):
        initial = self.state()
        data = self.retro("a.json", "--against", "b.json")
        self.assertEqual(data["comparison"], {"comparable": True, "right_minus_left": 4, "unit": "百分点"})
        self.assertEqual(data["inputs"][0]["sha256"], self.sha)
        a, b = data["observations"]
        self.assertEqual((a["release"]["version"], b["release"]["version"]), ("cut-a", "cut-b"))
        self.assertEqual(a["metric"], example("a")["metric"])
        self.assertEqual(data["next_test"]["measure"]["window_s"], a["metric"]["window_s"])
        self.assertIn("未提高", data["next_test"]["check"])
        self.assertTrue(data["alternatives"])
        self.assertEqual(self.state(), initial)
        blank = self.cli("retro")
        self.assertEqual((blank["status"], blank["observations"]), ("missing_input", []))
        self.assertIsNone(blank["next_test"])
        brief = self.cli("topic", data={"question": "为什么纸角翘起来？"})
        self.assertEqual(brief["status"], "needs_agent")
        self.assertTrue(brief["gaps"])
        draft = proposal()
        result = self.cli("topic", data=draft)
        self.assertEqual(result["proposal"], draft["proposal"])
        self.assertEqual(result["brief"]["evidence"], draft["evidence"])
        self.assertEqual((result["stop"], result["writes"]), ("author_decision", []))
        draft.pop("evidence")
        self.assertEqual(self.cli("topic", data=draft)["basis"], "untested")
        draft["proposal"]["alternative"] = draft["proposal"]["claim"]
        self.cli("topic", data=draft, ok=False)
        self.assertEqual(self.state(), initial)

    def test_unknown_and_high_scores_have_no_reach_or_ref(self):
        for key, row in [("unknown", example("unknown")), *[(s, feedback(s)) for s in ("draft", "preview", "delivered")]]:
            with self.subTest(stage=key):
                row["capture"] = "case-" + key
                write(self.a, row)
                data = self.retro(self.a.name)
                self.assertFalse(data["observations"])
                self.assertIsNone(data["next_test"])
                if key == "unknown":
                    self.assertIsNone(data["unresolved"][0]["release"]["version"])
                else:
                    self.assertEqual(data["creative_feedback"][0]["score"], 99)
                sha = storage.fingerprint(self.a)
                self.cli("import", *self.scope, "--input", self.a.name, "--sha256", sha)
                refs = self.cli("cards", *self.scope, "--snapshot", sha)
                self.assertEqual((refs["cards"], refs["candidate_ref"]), ([], None))
        for row in (dict(observation(), score=99), dict(feedback(), metric=observation()["metric"]),
                    dict(feedback(), stage="published")):
            write(self.a, row)
            self.retro(self.a.name, ok=False)
        self.assertFalse((self.home / "档案/个人DNA.json").exists())
        self.assertFalse((self.home / "档案/候选").exists())
        self.assertEqual([p.name for p in (self.home / "项目").iterdir()], ["素材说明.md"])

    def test_exclusions_keep_raw_values_and_no_inferred_deltas(self):
        for key, reason in (("live", "实时观看"), ("short", "窗口不同"), ("unknown", "实际版本"),
                            ("preview", "创作反馈"), ("a", "同一作品")):
            result = self.retro("a.json", "--against", f"{key}.json")
            self.assertIn(reason, str(result["limitations"]))
            self.assertEqual(result["comparison"], {"comparable": False})
            self.assertIsNone(result["next_test"])
        live = self.retro("a.json", "--against", "live.json")["observations"][1]
        self.assertEqual(live["metric"], example("live")["metric"])
        for key, value, reason in (
            ("platform", "other", "平台"), ("topic", "其他", "题材"), ("duration_ms", 110000, "时长"),
            ("aspect", "9:16", "画幅"), ("variant", "口播", "形式"), ("traffic", "推荐", "流量"),
            ("promotion", "unknown", "推广"), ("promotion", "paid", "推广"), ("title_changed", True, "标题"),
            ("sample_size", None, "样本"), ("sample_size", 0, "样本"), ("window_s", None, "窗口"),
            ("denominator", None, "分母"), ("denominator", 0, "分母"), ("basis", "所有点击", "分母"),
            ("definition", "只计完整观看", "定义"), ("value", None, "实测值"), ("at_ms", 100, "时点"),
            ("observed_at", None, "观察时间"), ("window_s", [0, 300], "未到次日"),
        ):
            with self.subTest(key=key, value=value):
                other = example("b")
                target = other if key in other else other["metric"]
                target[key] = value
                write(self.inbox / "b.json", other)
                result = self.retro("a.json", "--against", "b.json")
                self.assertIn(reason, str(result["limitations"]))
                self.assertEqual(result["comparison"], {"comparable": False})
                self.assertIsNone(result["next_test"])
                records = result["observations"] + result["unresolved"]
                self.assertEqual(records[1]["metric"], other["metric"])

    def test_different_but_comparable_samples_and_explicit_pair_permissions(self):
        for key, value in (("a", 36.7), ("b", 0)):
            row = observation(key, value)
            row["metric"].update(kind="retention", definition="到达操作位置的占比", at_ms=1900)
            if key == "b":
                row.update(permit="different", duration_ms=96000)
                row["metric"].update(denominator=300, sample_size=400)
            write(self.inbox / f"{key}.json", row)
        pair = ("a.json", "--against", "b.json")
        self.retro(*pair, ok=False)
        data = self.retro(*pair, "--against-permit", "different")
        self.assertEqual(data["comparison"]["right_minus_left"], -36.7)
        self.assertEqual(data["next_test"]["measure"]["at_ms"], 1900)

    def test_incomplete_release_never_falls_back_to_current_or_delivered(self):
        for version in (None, "latest", "current", "draft", "preview"):
            row = observation()
            row["release"]["version"] = version
            row["delivery"] = {"base": "4-" + "a" * 64, "sha256": "b" * 64}
            write(self.a, row)
            data = self.retro(self.a.name)
            self.assertFalse(data["observations"])
            self.assertEqual(data["unresolved"][0]["release"]["version"], version)
            self.assertNotIn("project_record", data)
        write(self.a, dict(observation(), metric=None))
        result = self.retro(self.a.name)
        self.assertNotIn("value", result["unresolved"][0]["metric"])
        self.assertIsNone(result["next_test"])

    def test_copy_cannot_claim_local_project_or_delegate_reads_to_gallery(self):
        fake = "P" + "1" * 12
        row = dict(observation(), work=fake)
        row["release"]["title"] = '<script src="../external"></script>'
        write(self.a, row)
        key = storage.fingerprint(self.a)
        self.cli(*self.save[:-1], key)
        self.cli("cards", "--root", self.home, "--snapshot", key, "--permit", "wrong", ok=False)
        data = self.cli(*self.cards[:-1], key)
        self.assertNotIn(fake, str(data))
        self.assertNotIn("<script", str(data))
        self.assertNotIn("external", str(data))
        self.assertTrue(data["cards"])

    def test_permit_schema_and_time_are_not_trusted(self):
        self.cli("retro", "--root", self.home, "--input", self.a.name, ok=False)
        self.cli("retro", "--root", self.home, "--input", self.a.name, "--permit", "wrong", ok=False)
        for change in ({"format": 2}, {"format": True}, {"source": "feedback"}, {"file": "../bad"},
                       {"work": "../x"}, {"observed_at": "2025-05-10T08:00:00"},
                       {"observed_at": "2025-05-03T10:00:00+08:00"},
                       {"observed_at": "2025-05-03T08:00:00+08:00"}):
            write(self.a, dict(observation(), **change))
            self.retro(self.a.name, ok=False)
        for key, value in (("sample_size", False), ("value", -1), ("value", 101), ("value", float("nan")),
                           ("at_ms", 90000), ("window_s", [50, 2]), ("window_s", [0, True])):
            item = observation()
            item["metric"][key] = value
            write(self.a, item)
            self.retro(self.a.name, ok=False)
        self.a.write_text('{"format":2,' + json.dumps(observation())[1:])
        self.retro(self.a.name, ok=False)
        self.a.write_bytes(b" " * 65536 + storage.encode(observation()))
        self.retro(self.a.name, ok=False)
        self.assertFalse((self.home / store.INDEX).exists())

    def test_untrusted_paths_and_confined_reads(self):
        out = write(self.root / "elsewhere.json", observation())
        (self.inbox / "link.json").symlink_to(out)
        os.link(out, self.inbox / "hard.json")
        os.mkfifo(self.inbox / "pipe.json")
        for path in ("link.json", "hard.json", "pipe.json", str(out), "../elsewhere.json",
                     "..\\elsewhere.json", "file:outside", "not-a-snapshot"):
            self.retro(path, ok=False)
        self.retro("a.json")
        self.cli("retro", "--root", ROOT, "--permit", "example", "--input", self.a.name, ok=False)
        (self.home / store.ARCHIVE).symlink_to(self.root)
        self.cli(*self.save, ok=False)
        self.assertFalse((self.root / (self.sha + ".json")).exists())
        self.assertEqual(read(out), observation())

    def test_duplicate_import_recovery_and_redaction(self):
        original = self.a.read_bytes()
        self.cli(*self.save[:-1], "0" * 64, ok=False)
        self.assertFalse((self.home / store.INDEX).exists())
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(lambda _: self.cli(*self.save), range(2)))
        self.assertEqual(sorted(row["status"] for row in outcomes), ["completed", "reused"])
        blob = self.home / store.snapshot(self.sha)
        self.assertEqual((self.a.read_bytes(), blob.read_bytes()), (original, original))
        self.assertEqual(read(self.home / store.INDEX)["revision"], 1)
        state = self.state()
        item = self.cli(*self.cards)
        card, = item["cards"]
        self.assertEqual(card["ref"], item["candidate_ref"]["ref"])
        self.assertEqual(card["scope"], "summary_only")
        self.assertIsNone(card["preview"])
        self.assertEqual(item["cards"], insights.cards(self.home, self.sha, "example")["cards"])
        for private in ("paper", "纸盒", "fold-a", "example", "cut-a", "capture", "permit", "value", "post-a", ".json"):
            self.assertNotIn(private, json.dumps(item, ensure_ascii=False))
        self.assertFalse(self.cli(*self.save)["writes"])
        self.assertEqual(self.state(), state)
        write(self.a, observation(value=77))
        self.retro(self.a.name, ok=False)
        self.assertEqual(self.retro(self.sha)["observations"][0]["metric"]["value"], 26)
        restore = ("recover", *self.scope, "--snapshot", self.sha, "--copy")
        self.cli(*restore, "../outside.json", ok=False)
        self.cli(*restore, self.a.name, ok=False)
        self.cli(*restore, "copied.json")
        self.assertEqual((self.inbox / "copied.json").read_bytes(), original)
        self.assertEqual(read(self.a)["metric"]["value"], 77)
        blob.write_text("tampered")
        self.cli(*self.cards, ok=False)
        self.cli(*restore, "again.json", ok=False)
        self.assertEqual(blob.read_text(), "tampered")

    def test_release_is_frozen_across_capture_and_title_changes(self):
        self.cli(*self.save)
        for key, value in (("version", "new-cut"), ("title", "改名"), ("published_at", "2025-05-02T09:00:00+08:00")):
            row = observation()
            row["capture"] = "new"
            row["release"][key] = value
            write(self.a, row)
            self.cli(*self.save[:-1], storage.fingerprint(self.a), ok=False)
            self.retro(self.a.name, ok=False)
        later = dict(observation(), capture="later", title_changed=True, observed_at="2025-05-08T12:00:00Z")
        write(self.a, later)
        self.assertEqual(self.cli(*self.save[:-1], storage.fingerprint(self.a))["revision"], 2)
        self.assertEqual(self.retro(self.sha)["observations"][0]["release"], observation()["release"])
        self.assertIn("标题", str(self.retro(self.a.name)["limitations"]))

    def test_shared_registration_interrupted_publication_and_damaged_index(self):
        parser = argparse.ArgumentParser()
        insights.configure(parser.add_subparsers(dest="action").add_parser("insights"))
        args = parser.parse_args(["insights", *map(str, self.save)])
        self.assertEqual(args.action, "insights")
        with mock.patch.object(storage.os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                insights.dispatch(args)
        self.cli(*self.cards, ok=False)
        self.retro("a.json", "--against", self.sha, ok=False)
        self.assertEqual(insights.dispatch(args)["status"], "completed")
        self.assertEqual(self.cli(*self.save)["status"], "reused")
        index = self.home / store.INDEX
        write(index, dict(read(index), releases={}))
        self.cli(*self.cards, ok=False)
        self.cli(*self.save, ok=False)
        index.unlink()
        self.cli(*self.save, ok=False)

    @skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local synthetic pulse fixture")
    def test_real_workbench_delivery_snapshot_survives_title_and_revision(self):
        from tests.workbench_journey import journey

        summary = journey(self.root, 8)
        self.assertTrue(summary["ok"], summary)
        folder = self.root / summary["project"]
        home = folder.parents[2]
        project_id = summary["id"]
        self.assertEqual(storage.locate(home, project_id), folder)
        project = ("--root", home, "--id", project_id)
        delivered = self.ocs("workbench", "status", *project)
        self.assertIsNone(delivered["published"])
        link = {"base": delivered["base"], "sha256": delivered["delivery"]["sha256"]}
        row = dict(observation(), work=project_id, delivery=link, platform=delivered["platform"], duration_ms=7000)
        source = home / store.inbox("source.json")
        source.parent.mkdir(parents=True)
        write(source, row)
        key = storage.fingerprint(source)
        scope = ("--root", home, "--permit", "example")
        archive = ("import", *scope, "--input", source.name, "--sha256", key)
        self.cli(*archive, ok=False)
        self.cli(*archive, "--project", project_id)
        card = self.cli("cards", *scope, "--snapshot", key)["cards"][0]
        self.assertEqual(card["work"], project_id)
        change = self.ocs("workbench", "title", *project, "--base", delivered["base"], "--title", "下一稿")
        result = self.cli("retro", *scope, "--input", key, "--project", project_id)
        self.assertEqual(result["project_record"]["current_base"], change["base"])
        self.assertIsNone(result["project_record"]["current_delivery"])
        self.assertEqual(result["project_record"]["historical_delivery"], link)
        self.assertEqual(result["observations"][0]["release"], row["release"])
        self.assertEqual(self.cli("cards", *scope, "--snapshot", key)["cards"][0], card)
        public = self.ocs("workbench", "insights", "retro", *scope, "--input", key, "--project", project_id)
        self.assertEqual(public, result)
        self.assertEqual(self.ocs("workbench", "insights", "cards", *scope, "--snapshot", key)["cards"], [card])
        self.assertIsNone(self.ocs("workbench", "status", *project)["published"])
        row.update(capture="mismatch", delivery=dict(link, sha256="0" * 64))
        row["release"]["post"] = "different"
        write(source, row)
        self.cli("retro", *scope, "--input", source.name, "--project", project_id, ok=False)
