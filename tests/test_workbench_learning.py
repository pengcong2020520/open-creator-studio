"""Exercise only explicit, temporary permits. No installed host, real data, network or scheduler."""
from __future__ import annotations

import json
import re
import subprocess
from unittest import mock

from engines.profile_coach.src.transactions import directory_lock
from engines.workbench import assets, learning, library, storage, trial
from engines.workbench.__main__ import dispatch, parser, route
from tests.workbench_fixture import ROOT, WorkbenchCase, read
from tests.workbench_learning import Lab, exercise, stamp


class Catalog(WorkbenchCase):
    def setUp(self):
        super().setUp()
        self.lab = Lab(self.root)

    def test_each_role_routes_and_7_kinds_have_accessible_indexes(self):
        p = self.lab
        skills = {path.parent.name for path in (ROOT / "skills").rglob("SKILL.md")}
        intents = ("brief", "compose", "dub", "portrait", "preview", "topic", "review", "profile")
        self.assertEqual(skills, {route(k, False, False)["skill"] for k in intents})
        self.assertEqual(len(skills), 8)
        self.assertEqual(route("retro", False, False)["skill"], route("topic", False, False)["skill"])
        self.assertEqual(len(library.KINDS), 7)
        for path in p.root.rglob("*.md"):
            for link in re.findall(r"\]\(([^)]+)\)", path.read_text()):
                self.assertTrue((path.parent / link).exists(), link)
        self.assertIn("总索引.md", (p.root / "导航.md").read_text())
        self.assertEqual(p.call("init")["created"], [])
        for kind, label in library.KINDS.items():
            self.assertIn(label, (p.root / "素材库/目录.md").read_text())
            self.assertIn("尚无", (p.root / "素材库" / label / "目录.md").read_text())
            self.assertEqual(p.call("library", "list", "--kind", kind)["items"], [])
        nav = p.root / "导航.md"
        nav.write_text("local instructions")
        self.assertEqual(p.call("init")["created"], [])
        self.assertEqual(nav.read_text(), "local instructions")

    def test_projection_tracks_the_original_and_respects_live_grants_and_manual_edits(self):
        p = self.lab
        p.prepare()
        row = p.cards["pulses"]
        show = ("library", "show", "--kind", "video", "--ref", row["ref"])
        self.assertEqual(p.call(*show)["project_use"], "preview")
        other = p.root / "素材库/图片/引用.json"
        other.symlink_to(self.root / "unrelated")
        self.assertEqual(library.cards(p.root, "video")["items"][0]["id"], row["id"])
        p.call("library", "list", "--kind", "image", ok=False)
        path = p.folder / "素材/视频/pulses.mov"
        path.rename(path.with_name("moved.mov"))
        p.call(*show, ok=False)
        idx = p.call("scan", "--id", p.project[1])
        self.assertEqual(p.call(*show)["card"], row)
        before = stamp(p.folder)
        duplicate = p.link("video", row["name"], row["source_ms"], *p.project, "--asset", row["source"]["asset"])
        self.assertEqual(row, duplicate)
        changed = p.link("video", "声音提示", [160, 2900], *p.project, "--asset", row["source"]["asset"])
        self.assertEqual(changed["id"], row["id"])
        self.assertEqual(changed["revision"], row["revision"] + 1)
        self.assertEqual(before, stamp(p.folder))
        p.call(*show, ok=False)
        with mock.patch.object(assets, "fingerprint", side_effect=AssertionError):
            library.source(p.root, changed)
        txt = p.root / "素材库/视频/目录.md"
        manual = txt.read_bytes() + b"manual note"
        txt.write_bytes(manual)
        drop = ("library", "drop", "--kind", "video", "--ref", changed["ref"],
                "--catalog", library.cards(p.root, "video")["catalog"])
        p.call(*drop, ok=False)
        self.assertEqual(txt.read_bytes(), manual)
        txt.unlink()
        self.assertIn("素材库/视频/目录.md", p.call("init")["created"])
        self.assertIn(changed["name"], txt.read_text())
        self.assertNotIn(changed["ref"], txt.read_text())
        self.assertEqual(library.lookup(p.root, "video", changed["ref"]), changed)
        p.call("grant", "--id", p.project[1], "--catalog", idx["catalog"], "--asset",
               row["source"]["asset"], "--kind", "generated", "--use", "revoked", "--permit", "end")
        with mock.patch.object(assets, "fingerprint", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "许可"):
                library.source(p.root, changed, media=True)
        p.call(*drop)
        p.call(*drop, ok=False)
        self.assertNotIn(changed["name"], txt.read_text())
        with self.assertRaises(ValueError):
            library.lookup(p.root, "video", changed["ref"])
        self.assertTrue((p.folder / "素材/视频/moved.mov").exists())
        self.assertFalse(list((p.root / "素材库").rglob("*.mov")))

    def test_partition_scope_and_external_reference_are_not_preview_permission(self):
        p = self.lab
        p.prepare()
        c = p.cards["reference"]
        self.assertEqual(p.call("library", "show", "--kind", "reference", "--ref", c["ref"])["status"],
                         "citation_only")
        with self.assertRaises(ValueError):
            library.source(p.root, c, media=True)
        for url in ("file:///example", "https://example.org/private?session=demo", "https://example.org/#private"):
            with self.assertRaises(ValueError):
                library.public_url(url)
        card = p.cards["pulses"]
        wrong = p.call("library", "link", "--kind", "sfx", "--source-ms", "[1,3000]",
                       "--asset", card["source"]["asset"], "--category", "video", *p.project,
                       "--name", "提示", "--summary", "标记", "--catalog", storage.digest(b""), ok=False)
        self.assertIn("分区", wrong["error"])
        self.assertFalse((p.root / "素材库/音效/引用.json").exists())


class Authorizations(WorkbenchCase):
    def setUp(self):
        super().setUp()
        self.lab = Lab(self.root)
        self.lab.prepare()
        self.proposal = dict(point="观察两次变化", observation="一前一后", variable="引导顺序", counterexample="引路时要提前")
        self.run_args = self.lab.run("history", "signal-2", "director", **self.proposal)
        self.approved = self.lab.request(["signal-2"], "video", roles=["director"])

    def invoke(self, *args):
        return dispatch(parser().parse_args([*args[:2], "--root", str(self.lab.root), *args[2:]]))

    def test_no_reads_when_discussing_disabled_paused_withdrawn_or_busy(self):
        p = self.lab
        self.assertEqual(route("learning", False, False)["writes"], [])
        unchanged = stamp(p.folder)
        for control, expected in ((None, "disabled"), ("busy", "busy"), ("stop", "stopped"),
                                  ("disable", "disabled"), ("revoke", "revoked")):
            if control:
                if control != "stop":
                    p.grant("history", self.approved)
                if control != "busy":
                    p.call("learn", control, "--mode", "history")
            args = tuple(a for a in self.run_args if not (control == "busy" and a == "--idle"))
            before = stamp(p.root)
            with (mock.patch.object(library, "records", side_effect=AssertionError),
                  mock.patch.object(assets, "records", side_effect=AssertionError),
                  mock.patch.object(subprocess, "Popen", side_effect=AssertionError),
                  mock.patch.object(storage, "locate", side_effect=AssertionError)):
                result = self.invoke(*args)
                self.assertEqual((result["status"], result["writes"]), (expected, []))
            self.assertEqual(p.call(*args)["status"], expected)
            self.assertEqual(before, stamp(p.root))
        self.assertEqual(unchanged, stamp(p.folder))
        self.assertFalse((p.root / "实验/候选").exists())

    def test_authorization_requires_current_scope_no_job_self_grant_or_cross_root_replay(self):
        p = self.lab
        cmd = ("learn", "enable", "--mode", "history", "--request")
        data = json.dumps(self.approved)
        token = p.call(*cmd, data)["confirm"]
        p.call(*cmd, json.dumps(dict(self.approved, roles=["editor"])), "--confirm", token, ok=False)
        p.call(*cmd, json.dumps(dict(self.approved, until="2001-01-01T00:00:00Z")), ok=False)
        bad_range = dict(self.approved, sources=[dict(self.approved["sources"][0], source_ms=[0, 3200])])
        p.call(*cmd, json.dumps(bad_range), ok=False)
        p.call(*cmd, data, "--confirm", token)
        other = self.root / "second"
        other.mkdir()
        moved = Lab(other)
        copied = moved.root / "实验/开关/history.json"
        copied.parent.mkdir()
        copied.write_bytes((p.root / "实验/开关/history.json").read_bytes())
        self.assertIn("不属于", moved.call(*self.run_args, ok=False)["error"])
        p.call(*p.run("history", "signal-2", "editor", **self.proposal), ok=False)
        p.call(*p.run("history", "signal-2", "director", **self.proposal, granted=True), ok=False)
        with mock.patch.object(learning.time, "time", return_value=9999999999):
            self.assertEqual(self.invoke(*self.run_args)["status"], "expired")
        p.call("learn", "revoke", "--mode", "history")
        p.call(*cmd, data, "--confirm", token, ok=False)
        self.assertFalse((p.root / "实验/候选").exists())

    def test_live_project_lock_budget_and_stop_during_measurement(self):
        p = self.lab
        p.grant("history", dict(self.approved, budget_ms=100))
        with mock.patch.object(assets, "fingerprint", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "预算"):
                self.invoke(*self.run_args)
        p.grant("history", self.approved)
        with mock.patch.object(learning.shutil, "which", return_value=None), \
                mock.patch.object(assets, "fingerprint", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "FFmpeg"):
                self.invoke(*self.run_args)
        self.assertFalse((p.root / "实验/候选").exists())
        with directory_lock(p.folder), mock.patch.object(assets, "fingerprint", side_effect=AssertionError):
            self.assertEqual(self.invoke(*self.run_args)["status"], "busy")
        before = stamp(p.folder)
        self.assertEqual(p.call("learn", "status")["modes"]["history"]["spent_ms"], 0)
        with mock.patch.object(trial, "measure", side_effect=ValueError("解码中断")):
            with self.assertRaisesRegex(ValueError, "解码中断"):
                self.invoke(*self.run_args)
        charged = p.call("learn", "status")["modes"]["history"]
        self.assertGreater(charged["spent_ms"], 0)
        self.assertEqual(charged["entries"], [])

        def interrupt(*args):
            p.call("learn", "stop", "--mode", "history")
            args[-1]()
            self.fail("an interrupted experiment should not publish")

        with mock.patch.object(trial, "measure", side_effect=interrupt):
            with self.assertRaisesRegex(ValueError, "停止"):
                self.invoke(*self.run_args)
        self.assertEqual(stamp(p.folder), before)
        self.assertEqual(list((p.root / "实验/候选").iterdir()), [])
        self.assertEqual(p.call("learn", "status")["modes"]["history"]["status"], "stopped")

    def test_method_reference_must_be_authorized_for_the_actual_experiment(self):
        p = self.lab
        permission = p.request(["pulses"], "both")
        cmd = ("learn", "enable", "--mode", "experiment", "--request")
        source = permission["sources"][0]
        before = p.call(*cmd, json.dumps(permission))["confirm"]
        method, = learning.techniques.list_cards(query="T04")
        source.update(technique=method["ref"])
        p.call(*cmd, json.dumps(permission), ok=False)
        source.update(conditions="两个声音都能完整听到")
        p.call(*cmd, json.dumps(permission), "--confirm", before, ok=False)
        for ref in ("T04", f'T04@{method["revision"] + 1}', "T07@1", "original.mp4"):
            source.update(technique=ref)
            p.call(*cmd, json.dumps(permission), ok=False)
        self.assertEqual(p.call("learn", "status")["modes"]["experiment"]["status"], "disabled")
        self.assertFalse((p.root / "实验/候选").exists())

    def test_historical_method_grant_cannot_approve_a_new_revision(self):
        p = self.lab
        request = p.request(["pulses"], "both")
        command = ("learn", "enable", "--mode", "experiment", "--request")
        source = request["sources"][0]
        source.update(technique="T04@1", conditions="分别听完两次示例再揭晓")
        first = p.call(*command, json.dumps(request))
        current, = learning.techniques.list_cards(query="先别告诉我答案")
        self.assertEqual(current["ref"], "T04@2")
        source.update(technique=current["ref"])
        second = p.call(*command, json.dumps(request))
        for review, ref in ((first, "T04@1"), (second, current["ref"])):
            self.assertEqual(review["writes"], [])
            chosen, = review["change"]["proposed"]["sources"]
            card, = learning.techniques.list_cards(query=ref)
            self.assertEqual(chosen["technique"], ref)
            self.assertEqual(chosen["technique_sha256"], storage.digest(storage.encode(card)))
        self.assertNotEqual(first["confirm"], second["confirm"])
        p.call(*command, json.dumps(request), "--confirm", first["confirm"], ok=False)
        self.assertEqual(p.call("learn", "status")["modes"]["experiment"]["status"], "disabled")
        self.assertFalse((p.root / "实验/候选").exists())

    def test_incremental_amendment_retains_only_matching_sources_and_budget(self):
        p = self.lab
        p.grant("history", self.approved)
        first = p.call(*self.run_args)
        amended = dict(self.approved, roles=["editor", "director"])
        p.grant("history", amended)
        with (mock.patch.object(assets, "fingerprint", side_effect=AssertionError),
              mock.patch.object(trial, "measure", side_effect=AssertionError)):
            result = self.invoke(*self.run_args)
            self.assertEqual((result["status"], result["ref"]), ("reused", first["ref"]))
        self.assertEqual(p.call("learn", "status")["modes"]["history"]["spent_ms"], first["charged_ms"])
        second = p.call(*p.run("history", "signal-2", "editor", **self.proposal))
        self.assertNotEqual(first["ref"], second["ref"])
        p.decide(first["ref"], "reference", "节奏讨论")
        self.assertEqual(learning.read_reference(p.root.resolve(), first["ref"])["role"], "director")
        p.decide(first["ref"], "withdraw", "已有更合适的表达")
        p.call(*self.run_args, ok=False)
        p.call("learn", "show", "--ref", second["ref"])
        p.call("learn", "show", "--ref", first["ref"], ok=False)

    def test_same_material_in_a_different_partition_is_not_a_holdout(self):
        p = self.lab
        p.grant("history", self.approved)
        parent = p.call(*self.run_args)["ref"]
        asset = p.cards["signal-2"]["source"]["asset"]
        p.cards["alias"] = p.link("video", "另一名称", [1000, 3000], *p.project, "--asset", asset)
        p.grant("experiment", p.request(["alias"], "both"))
        request = dict(self.proposal, parent=parent, cue={})
        del request["point"]
        duplicate = p.run("experiment", "alias", "director", **request)
        self.assertIn("留出", p.call(*duplicate, ok=False)["error"])
        denied = p.run("experiment", "alias", "editor", **request)
        self.assertIn("角色", p.call(*denied, ok=False)["error"])

    def test_project_withdrawal_or_content_replacement_prevents_reuse(self):
        p = self.lab
        p.grant("history", self.approved)
        ref = p.call(*self.run_args)["ref"]
        source = p.folder / "素材/视频/signal-2.mov"
        original = source.read_bytes()
        source.write_bytes(b"changed")
        self.assertIn("变化", p.call(*self.run_args, ok=False)["error"])
        source.write_bytes(original)
        index = p.call("scan", "--id", p.project[1])
        p.call("grant", "--id", p.project[1], "--kind", "generated", "--catalog", index["catalog"],
               "--asset", p.cards["signal-2"]["source"]["asset"], "--use", "revoked", "--permit", "end")
        with mock.patch.object(assets, "fingerprint", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "许可"):
                self.invoke(*self.run_args)
        p.call("learn", "show", "--ref", ref, ok=False)

    def test_withdrawal_between_streams_prevents_starting_the_next_decoder(self):
        p = self.lab
        p.grant("history", p.request(["signal-2"], "both", roles=["director"]))
        source = p.cards["signal-2"]["source"]
        index = p.call("scan", "--id", p.project[1])
        execute = trial._execute
        decoded = []

        def revoke_after_video(command, remaining):
            data = execute(command, remaining)
            decoded.append(command[command.index("-map") + 1])
            if len(decoded) == 1:
                p.call("grant", "--id", p.project[1], "--kind", "generated", "--catalog", index["catalog"],
                       "--asset", source["asset"], "--use", "revoked", "--permit", "stop-before-audio")
            return data

        with mock.patch.object(trial, "_execute", side_effect=revoke_after_video):
            with self.assertRaisesRegex(ValueError, "许可"):
                self.invoke(*self.run_args)
        self.assertEqual(decoded, ["0:v:0"])
        self.assertEqual(list((p.root / "实验/候选").iterdir()), [])

    def test_external_notes_are_citation_only_even_without_tools(self):
        p = self.lab
        p.grant("external", p.request(["reference"], "notes"))
        note = p.run("external", "reference", "director", **self.proposal)
        with (mock.patch.object(subprocess, "Popen", side_effect=AssertionError),
              mock.patch.object(assets, "records", side_effect=AssertionError)):
            result = self.invoke(*note)
            self.assertEqual(result["evidence"], {"access": "notes"})
        folder = p.root / "实验/候选" / result["ref"]
        self.assertEqual([q.name for q in folder.iterdir()], ["记录.json"])
        self.assertEqual(read(folder / "记录.json")["source"]["origin"], "https://example.org/notes")
        denied = p.run("external", "reference", "director", **self.proposal, author_words="copy")
        p.call(*denied, ok=False)


class Transfer(WorkbenchCase):
    def test_actual_same_signal_experiment_and_serialized_reference(self):
        p = Lab(self.root)
        report = exercise(p)
        pulses, button = (report["trials"][key] for key in ("pulses", "button"))
        self.assertEqual(pulses["evidence"]["changed_frames"], 44)
        self.assertLess(report["facts"]["pulses"][-1][-1], pulses["evidence"]["cue"]["variant_ms"])
        self.assertEqual(button["evidence"]["changed_frames"], 36)
        self.assertGreater(button["evidence"]["cue"]["variant_ms"], report["facts"]["action_ms"])
        self.assertEqual(p.call("learn", "show", "--ref", button["ref"])["choice"], "original")
        scoped = p.call("learn", "show", "--ref", pulses["ref"])["candidate"]["source"]
        self.assertEqual(scoped["technique"], learning.techniques.list_cards(query="T04")[0]["ref"])
        self.assertTrue(scoped["conditions"])
        card, = learning.techniques.list_cards(query=scoped["technique"])
        with mock.patch.object(learning.techniques, "list_cards", return_value=[dict(card, when="条件已变")]):
            with self.assertRaisesRegex(ValueError, "技法条件"):
                learning.read_reference(p.root, pulses["ref"])
        p.call("profile", "read", "--scene", "演示", "--reference", button["ref"], ok=False)
        folder = p.root / "实验/候选" / pulses["ref"]
        altered = folder / "variant.mp4"
        altered.write_bytes(b"unrelated")
        p.call("status", "--id", p.project[1], "--reference", pulses["ref"], ok=False)
        p.call("learn", "revoke", "--mode", "history")
        self.assertIn("停用", p.call("learn", "show", "--ref", button["ref"], ok=False)["error"])
        self.assertTrue((folder / "original.mp4").is_file())


class Hypotheses(WorkbenchCase):
    def test_public_topic_works_offline_without_root_or_side_effects(self):
        from tests.workbench_insights import proposal

        for prefix in (["workbench", "insights"], ["creator-insights"]):
            run = subprocess.run([ROOT / "scripts/ocs", *prefix, "topic"], text=True, capture_output=True,
                                 cwd=self.root, input=json.dumps(proposal()), env=self.env, timeout=30, check=True)
            result = json.loads(run.stdout)
            self.assertEqual(result["proposal"], proposal()["proposal"])
            self.assertEqual((result["stop"], result["writes"]), ("author_decision", []))
        self.assertFalse(list(self.root.iterdir()))

    def test_only_verified_hypotheses_can_be_selected_and_each_revoke_is_live(self):
        from tests.workbench_insights import example

        lab = Lab(self.root)
        folder = lab.root / "数据与复盘/待核"
        folder.mkdir(parents=True)
        project_before = stamp(lab.folder)
        before = stamp(lab.root / "档案")
        for key, raw in (("a", example("a")), ("b", dict(example("b"), duration_ms=111000)),
                         ("preview", example("preview")), ("unknown", example("unknown"))):
            (folder / (key + ".json")).write_bytes(storage.encode(raw))

        def observe(action, *args, **kw):
            return lab.call("insights", action, "--permit", "example", *args, **kw)

        standalone = stamp(lab.root)
        long = observe("retro", "--input", "a.json", "--against", "b.json")
        self.assertFalse(long["comparison"]["comparable"])
        self.assertIn("默认", long["comparison_policy"])
        self.assertIn("10%", " ".join(long["limitations"]))
        self.assertEqual(stamp(lab.root), standalone)

        def store(key):
            src = folder / (key + ".json")
            sha = storage.fingerprint(src)
            observe("import", "--input", src.name, "--sha256", sha)
            return observe("cards", "--snapshot", sha), sha

        for missing in ("preview", "unknown"):
            unavailable, _ = store(missing)
            self.assertEqual((unavailable["candidate_ref"], unavailable["cards"]), (None, []))
        result, snapshot = store("a")
        candidate = result["candidate_ref"]
        self.assertEqual(candidate["scope"], "hypothesis_only")
        self.assertEqual(set(candidate), {"scope", "ref", "release"})
        self.assertIsNone(result["cards"][0]["preview"])
        self.assertFalse((lab.root / "实验/开关").exists())
        self.assertFalse((lab.root / "档案/候选").exists())
        job = {"kind": "work", "ref": candidate["ref"], "role": "director", "variable": "说明次序",
               "point": "实验前说明观察窗口", "observation": "只能推测，未检验",
               "counterexample": "曝光来源变化时不能归因"}
        request = ("learn", "run", "--mode", "history", "--idle", "--request", json.dumps(job))
        self.assertEqual(lab.call(*request)["status"], "disabled")
        config = {"permit": "study-only", "budget_ms": 15000, "until": lab.until, "roles": ["director"],
                  "sources": [{"candidate": candidate, "permit": "example"}]}
        for wrong in (dict(candidate, scope="preview"), dict(candidate, release="0"*64),
                      dict(candidate, ref="insights/../local"), result["cards"][0]):
            bad = dict(config, sources=[{"candidate": wrong, "permit": "example"}])
            lab.call("learn", "enable", "--mode", "history", "--request", json.dumps(bad), ok=False)
        lab.grant("history", config)
        trial_ref = lab.call(*request)["ref"]
        detail = lab.call("learn", "show", "--ref", trial_ref)["candidate"]
        self.assertEqual(detail["evidence"], {"access": "hypothesis_only"})
        for private in ("metric", "title", "preview", "permit", "score", "file", "sample_size"):
            self.assertNotIn('"' + private + '"', json.dumps(detail))
        lab.decide(trial_ref, "reference", "只作为提出新问题的依据")
        lab.call("learn", "revoke", "--mode", "history")
        lab.call("learn", "show", "--ref", trial_ref, ok=False)
        self.assertEqual(observe("cards", "--snapshot", snapshot)["candidate_ref"], candidate)
        lab.grant("history", config)
        second = lab.call(*request)["ref"]
        self.assertNotEqual(trial_ref, second)
        lab.call("learn", "show", "--ref", trial_ref, ok=False)
        lab.call("insights", "revoke", "--permit", "wrong", "--snapshot", snapshot, ok=False)
        observe("revoke", "--snapshot", snapshot)
        self.assertEqual(observe("revoke", "--snapshot", snapshot)["writes"], [])
        observe("cards", "--snapshot", snapshot, ok=False)
        observe("retro", "--input", snapshot, ok=False)
        observe("recover", "--snapshot", snapshot, "--copy", "again.json", ok=False)
        observe("import", "--input", "a.json", "--sha256", snapshot, ok=False)
        self.assertIn("撤回", lab.call("learn", "show", "--ref", second, ok=False)["error"])
        lab.call(*request, ok=False)
        self.assertEqual(stamp(lab.folder), project_before)
        self.assertEqual(stamp(lab.root / "档案"), before)
