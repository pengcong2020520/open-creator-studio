"""Exercise the public CLI with live episode versions and controlled offline media."""
from __future__ import annotations

from copy import deepcopy
import json
import subprocess
from unittest import mock

from engines.workbench import assets, direction, pages, storage, story
from tests.workbench_fixture import ROOT, WorkbenchCase, read
from tests.workbench_story import make_pair, measure

OCS = ROOT / "scripts/ocs"
CONTROLS = {"input": "左右色块", "setup": "同一设备", "sound": "同一提示音", "mask": "去标签"}
A, B, C, D = "S01-L01", "S02-L01", "S02-L02", "S03-L01"


def line(key, *, origin="trial", text="留意右侧。", audio="voice", evidence=None, **extra):
    return {"id": key, "origin": origin, "text": text, "visual": "两格同时入画", "sound": "保留间隙",
            "audio": audio, "evidence": evidence or [], **extra}


def board(*rows):
    return {"format": 1, "goal": "判断先后", "audience": "第一次逐帧看的人", "opening": "交给观众选",
            "stance": "只讨论样本", "tone": "轻声问", "style": "连续播放", "suspense": None,
            "reveal": None, "tradeoff": "无法兼顾放大细节", "recommendation": "先看全景再定位",
            "lines": list(rows)}


def evidence(ref, start=0, end=6000, kind="illustration"):
    return {"ref": ref, "type": kind, "claim": "对照填色顺序", "source_ms": [start, end]}


class Episode(WorkbenchCase):
    def setUp(self):
        super().setUp()
        self.home = self.root / "工作台"
        self.cmd = []
        self.cli("init")
        first = self.cli("create", "--title", "填色时点", "--platform", "youtube")
        self.cmd = ["--id", first["id"]]
        self.key = first["id"]
        self.base = first["base"]
        self.folder = self.home / first["directory"]
        self.file = self.folder / storage.SCRIPT
        self.record = self.folder / storage.DOC

    def cli(self, action, *args, ok=True, payload=None, base=None, launcher=OCS):
        cmd = [launcher, "workbench", action, "--root", self.home, *self.cmd, *args]
        if action not in ("init", "create", "grant", "scan", "brief", "status", "recover"):
            cmd.extend(["--base", base or self.base])
        request = json.dumps(payload, ensure_ascii=False) if isinstance(payload, dict) else payload
        p = subprocess.run(cmd, cwd=self.root, text=True, capture_output=True, env=self.env,
                           timeout=60, input=request or "")
        self.assertEqual(p.returncode, 0 if ok else 1, p.stderr + p.stdout)
        result = json.loads(p.stdout)
        self.assertIs(result["ok"], ok, p.stdout)
        self.assertNotIn(str(self.root), p.stdout)
        if result.get("base"):
            self.base = result["base"]
        return result

    def compose(self, draft, *args, **kw):
        return self.cli("compose", *args, payload=draft, **kw)

    def approve(self, *ids, scope="edit", **kw):
        return self.cli("approve", "--scope", scope, "--lines", *ids, **kw)

    def transfer(self, *ids, use="edit", **kw):
        return self.cli("handoff", "--use", use, "--lines", *ids, **kw)

    def grant(self, ref, *, kind="generated", use="final", controls=None, proof=None):
        scan = self.cli("scan")
        opts = []
        if controls is not None:
            opts += ["--conditions", json.dumps(controls)]
        if proof is not None:
            opts += ["--proof", json.dumps(proof)]
        return self.cli("grant", "--asset", ref, "--catalog", scan["catalog"], "--permit", "controlled",
                        "--kind", kind, "--use", use, *opts)

    def material(self, *, grant=True):
        self.files = make_pair(self.folder / "素材/视频")
        refs = [row["ref"] for row in self.cli("scan")["items"]]
        if grant:
            for ref in refs:
                self.grant(ref, controls=CONTROLS)
        return refs


class AuthorDecisions(Episode):
    def test_agent_input_is_preserved_and_never_executes_an_unapproved_batch(self):
        phrase = "  保留一整句，包含数字 11.20 和停顿……  "
        draft = board(line(A, text=phrase, origin="author"), line(B, text="先别动播放头。"), line(C, origin="cue"))
        preview = self.compose(draft, "--check")
        self.assertEqual((preview["status"], preview["writes"]), ("proposal", []))
        self.assertFalse(self.file.exists())
        initial = self.base
        out = self.compose(draft)
        self.assertEqual(out["arrangement"]["unconfirmed"], [A, B, C])
        self.assertEqual(self.file.read_bytes(), pages.manuscript(draft))
        self.assertEqual(story.parse(storage.Project(self.home, self.key).script_bytes(), document=True), draft)
        self.assertEqual(self.compose(draft)["base"], out["base"])
        self.approve(A, scope="voice", ok=False, base=initial)
        self.transfer(A, B, use="voice", ok=False)
        self.cli("preview", ok=False)
        self.approve(A, scope="voice")
        self.transfer(A, ok=False)
        self.transfer(A, B, use="voice", ok=False)
        self.approve(C, scope="voice", ok=False)
        self.approve(A, A, ok=False)
        self.approve(B, A, ok=False)
        before = self.record.read_bytes()
        report = self.transfer(A, use="voice")
        self.assertEqual(report["lines"][0]["text"].encode(), phrase.encode())
        self.assertEqual(report["lines"][0]["text_sha256"], storage.digest(phrase.encode()))
        self.assertEqual((report["stop"], report["synthesized"], report["voice_permission"]),
                         ("audition", False, "not_checked"))
        self.assertEqual([row["id"] for row in report["lines"]], [A])
        self.assertEqual(self.record.read_bytes(), before)
        for path in ("声音", "预览", "交付"):
            self.assertFalse((self.folder / path).exists())
        self.approve(A, scope="edit")
        self.assertEqual(self.transfer(A)["lines"][0]["origin"], "author")
        self.assertFalse(self.transfer(A, use="voice")["full"])

    def test_decision_is_bound_to_exact_candidate_and_scope(self):
        draft = board(line(A, origin="author"), line(B), line(D, depends_on=[B]))
        self.compose(draft)
        saved = self.approve(A, B, D, scope="both")
        previous = saved["arrangement"]["approvals"]
        raw, record = self.file.read_bytes(), self.record.read_bytes()
        for change in ({"style": "整片倒序"}, {"stance": "结论反向"}, {"rights": "增加转载"},
                       {"cost": "增加外包"}, {"tone": "用质疑语气"}):
            proposal = self.compose({**draft, **change})
            choice = proposal["decision"]
            self.assertEqual(proposal["status"], "needs_decision")
            self.assertIn(next(iter(change)), choice["reasons"])
            self.assertEqual(choice["tradeoff"], draft["tradeoff"])
            self.assertEqual(self.record.read_bytes(), record)
        edited = deepcopy(draft)
        edited["lines"][1]["text"] = "这次不作速度判断。"
        proposal = self.compose(edited)
        self.assertEqual(proposal["impact"]["lines"], [B, D])
        self.assertEqual(proposal["before_after"][B], [draft["lines"][1], edited["lines"][1]])
        token = proposal["decision"]["accept"]
        self.compose({**edited, "stance": "另一选择"}, "--accept", token, ok=False)
        self.assertEqual(self.file.read_bytes(), raw)
        new = self.compose(edited, "--accept", token)
        self.assertEqual(new["arrangement"]["approvals"], {A: previous[A]})
        self.assertEqual(self.transfer(A)["lines"][0]["text"], draft["lines"][0]["text"])
        self.transfer(B, ok=False)
        self.transfer(D, use="voice", ok=False)
        self.compose(draft, "--accept", token, ok=False)
        restored = self.cli("restore", "--snapshot", new["snapshot"])
        self.assertEqual(restored["arrangement"]["approvals"], previous)
        self.assertEqual(self.file.read_bytes(), raw)

    def test_hand_edits_are_adopted_only_by_content_and_stale_writers_fail(self):
        draft = board(line(A), line(B))
        self.compose(draft)
        saved = self.approve(A, B)
        raw = self.file.read_bytes()
        changed = raw.replace("留意右侧。".encode(), "先观察左边。".encode(), 1)
        self.file.write_bytes(changed)
        status = self.cli("status")
        self.assertEqual(status["manual_digest"], storage.digest(changed))
        self.assertEqual(status["arrangement"]["approvals"], {})
        self.assertIn("手改", status["blocked"])
        self.transfer(A, ok=False)
        self.compose(draft, ok=False)
        self.cli("restore", "--snapshot", saved["snapshot"], ok=False)
        self.assertEqual(self.file.read_bytes(), changed)
        token = self.cli("compose", "--adopt", status["manual_digest"])["decision"]["accept"]
        self.file.write_bytes(changed.replace(b"\n", b"\r\n"))
        self.cli("compose", "--adopt", status["manual_digest"], "--accept", token, ok=False)
        after = self.cli("status")
        choice = self.cli("compose", "--adopt", after["manual_digest"])["decision"]
        accepted = self.cli("compose", "--adopt", after["manual_digest"], "--accept", choice["accept"])
        self.assertEqual(accepted["arrangement"]["unconfirmed"], [A])
        self.assertEqual(self.file.read_bytes(), changed.replace(b"\n", b"\r\n"))
        self.cli("restore", "--snapshot", accepted["snapshot"])
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertEqual(self.compose(draft)["status"], "reused")

    def test_recovery_restores_only_verified_copies_with_unreadable_originals(self):
        draft = board(line(A))
        original = self.compose(draft)
        self.approve(A)
        archive = self.folder / "历史/编排" / (original["arrangement"]["digest"] + ".md")
        self.file.write_bytes(b"manual")
        self.record.write_bytes(b"damaged")
        archive.write_bytes(archive.read_bytes() + b" ")
        self.cli("recover", "--snapshot", original["base"], ok=False)
        archive.write_bytes(story.document(draft))
        recovered = self.cli("recover", "--snapshot", original["base"])
        self.assertEqual((self.folder / recovered["script_copy"]).read_bytes(), pages.manuscript(draft))
        self.assertEqual(archive.read_bytes(), story.document(draft))
        self.assertEqual(self.file.read_bytes(), b"manual")
        self.assertEqual(self.record.read_bytes(), b"damaged")

    def test_deleted_ids_do_not_return_after_rollback_and_split_merge_have_lineage(self):
        first = self.compose(board(line(A)))
        split = self.compose(board(line(B, **{"from": [A]}), line(C, **{"from": [A]})))
        self.compose(board(line(A)), ok=False)
        self.compose(board(line(D, **{"from": ["S90-L01"]})), ok=False)
        merged = self.compose(board(line(D, **{"from": [B, C]})))
        self.approve(D)
        self.assertEqual(self.transfer(D)["lines"][0]["from"], [B, C])
        self.cli("restore", "--snapshot", merged["snapshot"])
        self.assertEqual(self.cli("status")["arrangement"]["lines"], [B, C])
        self.cli("restore", "--snapshot", split["snapshot"])
        self.compose(board(line(A), line(B)), ok=False)
        self.cli("restore", "--snapshot", first["snapshot"])
        self.assertFalse(self.file.exists())
        self.assertNotIn("arrangement", self.cli("status"))
        self.compose(board(line(A)), ok=False)

    def test_malformed_candidates_and_linked_paths_are_rejected(self):
        raw = self.record.read_bytes()
        for bad in (board(line(A), line(A)), board(line(A, depends_on=[B])), board(line(A, text="  ")),
                    board(line(A, evidence=[{"claim":"缺画面", "type":"unknown"}])),
                    {**board(line(A)), "authorized": True}, {**board(line(A)), "format": 4},
                    '{"format":1,"format":1}', board(line("../../outside"))):
            self.compose(bad, ok=False)
        external = self.root / "unmanaged"
        external.mkdir()
        self.file.parent.symlink_to(external)
        self.compose(board(line(A)), ok=False)
        self.assertEqual(self.record.read_bytes(), raw)
        self.assertEqual(list(external.iterdir()), [])

    def test_publishing_failure_rolls_back_script_without_overwriting_manual_edit(self):
        self.compose(board(line(A)))
        project = storage.Project(self.home, self.key, self.base)
        previous = self.file.read_bytes()
        save = storage.save
        for manual in (False, True):
            def fail_doc(path, content, **kw):
                if path == self.record:
                    if manual:
                        self.file.write_bytes(b"concurrent change")
                    raise OSError("unavailable")
                save(path, content, **kw)
            with mock.patch.object(storage, "save", side_effect=fail_doc), self.assertRaises(OSError):
                direction.compose(project, storage.encode(board(line(A), line(B))))
            self.assertEqual(self.record.read_bytes(), project.raw)
            self.assertEqual(self.file.read_bytes(), b"concurrent change" if manual else previous)

    def test_receipt_changes_and_title_or_body_edits_cannot_reuse_approval(self):
        self.compose(board(line(A)))
        out = self.approve(A)
        token = self.folder / out["arrangement"]["approvals"][A]["file"]
        raw = token.read_bytes()
        token.write_bytes(raw + b" ")
        self.transfer(A, ok=False)
        self.assertIn(A, self.cli("status")["arrangement"]["gaps"])
        token.write_bytes(raw)
        self.record.write_bytes(self.record.read_bytes() + b"new")
        self.assertEqual(self.cli("status")["arrangement"]["unconfirmed"], [A])
        self.transfer(A, ok=False)
        self.approve(A)
        self.cli("title", "--title", "新主题")
        self.transfer(A, ok=False)

    def test_routes_and_installed_copy_preserve_legacy_entries(self):
        installer = ROOT / "scripts/install_skills.sh"
        for mode in ([], ["--copy"]):
            target = self.root / ("copy" if mode else "link")
            command = [installer, "--target", target, *mode]
            for _ in range(2):
                subprocess.run(command, env=self.env, cwd=self.root, check=True, capture_output=True)
            self.assertFalse((target / "creator-clone-mentor").exists())
            for entry in ("creator-clone-mentor", "creator-script-style", "creator-growth-retro", "creator-topic-scout"):
                subprocess.run([target / "ocs", entry, "--help"], env=self.env, cwd=self.root,
                               check=True, capture_output=True)
            for entry in ("creator-video-director", "creator-materials", "creator-insights"):
                self.assertIn("workbench", (target / entry / "SKILL.md").read_text())
                subprocess.run([target / "ocs", entry, "--help"], env=self.env, cwd=self.root,
                               check=True, capture_output=True)
            result = self.cli("compose", "--check", payload=board(line(A)), launcher=target / "ocs")
            self.assertEqual(result["writes"], [])
            for args, stop in ((["dub"], "audition"), (["compose", "--locked"], "locked_script"),
                               (["brief"], "source_check"), (["shot"], "edit_list")):
                route = subprocess.check_output([target / "ocs", "workbench", "route", *args], env=self.env)
                self.assertEqual(json.loads(route)["stop"], stop)
            subprocess.run([*command, "--uninstall"], env=self.env, cwd=self.root, check=True, capture_output=True)
            self.assertEqual(list(target.iterdir()), [])


class EvidenceAndEditing(Episode):
    def test_changed_terms_invalidate_author_choice_before_commit(self):
        one, two = self.material()
        draft = board(line(A, evidence=[evidence(one)]), line(B, evidence=[evidence(two)]))
        self.compose(draft)
        self.approve(A, B, scope="voice")
        changed = {**draft, "rights": "申请新的使用范围"}
        token = self.compose(changed)["decision"]["accept"]
        previous = self.file.read_bytes()
        self.grant(one, use="preview")
        self.compose(changed, "--accept", token, ok=False)
        self.assertEqual(self.file.read_bytes(), previous)
        self.transfer(A, use="voice", ok=False)
        self.assertEqual(self.transfer(B, use="voice")["lines"][0]["id"], B)

    def test_measured_pair_blind_controls_and_reveal_order(self):
        one, two = self.material(grant=False)
        for ref in (one, two):
            self.grant(ref)
        facts = [measure(path) for path in self.files]
        self.assertEqual(facts[0][1], facts[1][1])
        self.assertEqual([row["onsets_ms"] for row, _ in facts], [[2000, 2000], [2000, 2500]])
        self.assertTrue(all(abs(row["tone_ms"] - 2000) < 20 for row, _ in facts))
        draft = {**board(line(A), line(B, audio="original", evidence=[evidence(one)]),
                         line(C, audio="original", evidence=[evidence(two)]), line(D)),
                 "reveal": D, "blind": [B, C]}
        unchanged = self.record.read_bytes()
        self.assertTrue(self.cli("brief", "--assets", one, two, "--blind")["challenge"])
        self.assertEqual(self.record.read_bytes(), unchanged)
        gaps = self.compose(draft)["arrangement"]["gaps"]
        self.assertEqual(set(gaps), {B, C, D})
        self.approve(A)
        self.approve(D, ok=False)
        self.grant(one, controls=CONTROLS)
        self.grant(two, controls={**CONTROLS, "sound": "另一录音"})
        self.assertIn("sound", self.cli("brief", "--assets", one, two, "--blind")["challenge"])
        self.approve(B, C, ok=False)
        self.grant(two, controls=CONTROLS)
        self.assertIsNone(self.cli("brief", "--assets", one, two, "--blind")["challenge"])
        self.assertTrue(self.cli("brief", "--assets", one, one, "--blind")["challenge"])
        self.assertEqual(self.cli("status")["arrangement"]["gaps"], {})
        self.approve(B, C, D)
        self.cli("shot", "--line", C, "--asset", one, "--source-ms", "[0,6000]", "--reason", "换样本", ok=False)
        early = self.compose({**draft, "reveal": A}, "--check")["gaps"]
        self.assertEqual(set(early), {A, B, C})
        self.assertIn("揭晓", early[A][0]["reason"])
        varied = deepcopy(draft)
        varied["lines"][1]["evidence"][0]["source_ms"] = [0, 5800]
        self.assertIn(D, self.compose(varied, "--check")["gaps"])
        self.grant(one, use="revoked")
        self.transfer(D, ok=False)
        self.assertEqual(self.transfer(A)["lines"][0]["id"], A)

    def test_refusal_precedes_media_read_and_unrelated_lines_stay_available(self):
        one, two = self.material(grant=False)
        self.grant(two, use="preview")
        project = storage.Project(self.home, self.key)
        with mock.patch.object(assets, "fingerprint", side_effect=AssertionError("unauthorized media read")):
            self.assertTrue(story.brief(project, "video", [one], False)["gaps"])
            for ref, use in ((one, "preview"), (two, "final"), (two, "register")):
                with self.assertRaises(ValueError):
                    assets.resolve(project, ref, use=use)
            with self.assertRaises(ValueError):
                assets.resolve(project, two, grant_sha256="invalid")
            with self.assertRaises(ValueError):
                assets.authorize(project, one, "stale", "capture", "final", "test", [])
        draft = board(line(A, evidence=[evidence(one)]), line(B, depends_on=[A]),
                      line(C, depends_on=[B]), line(D, evidence=[evidence(two)]))
        state = self.compose(draft)
        self.assertEqual(set(state["arrangement"]["gaps"]), {A, B, C})
        self.approve(A, D, ok=False)
        self.assertEqual(self.cli("status")["arrangement"]["approvals"], {})
        self.approve(D, scope="both")
        self.grant(one)
        self.approve(A, B, C)
        self.grant(one, use="revoked")
        with mock.patch.object(assets, "fingerprint", wraps=assets.fingerprint) as opened:
            project = storage.Project(self.home, self.key)
            direction.handoff(project, [D], "voice")
            self.assertEqual([c.args[0] for c in opened.call_args_list], [self.files[1]])
        self.transfer(C, ok=False)
        self.grant(one)
        self.transfer(C, ok=False)
        self.approve(C)
        self.assertTrue(self.transfer(C))
        self.files[0].write_bytes(b"replacement")
        self.transfer(C, ok=False)
        self.assertEqual(self.transfer(D, use="voice")["stop"], "audition")

    def test_operation_needs_capture_not_an_illustration_or_result(self):
        one, two = self.material()
        op = evidence(one, 1200, 3200, "operation")
        proposal = board(line(A, evidence=[op]), line(B, evidence=[evidence(one, kind="result")]),
                         line(C, evidence=[evidence(two)]),
                         line(D, evidence=[{"type": "operation", "claim": "待核对"}]))
        self.assertEqual(set(self.compose(proposal)["arrangement"]["gaps"]), {A, B, D})
        self.grant(one, kind="replay")
        self.assertEqual(set(self.cli("status")["arrangement"]["gaps"]), {A, D})
        self.approve(B, C)
        # A controlled fixture stands in for an explicitly inspected recording.
        self.grant(one, kind="capture", proof=[[1200, 1600], [2000, 3200]])
        self.approve(A, ok=False)
        self.grant(one, kind="capture", proof=[[1000, 3300]])
        self.approve(A)
        for asset, span in ((two, "[0,6000]"), (one, "[1201,3200]")):
            self.cli("shot", "--line", A, "--asset", asset, "--source-ms", span, "--reason", "重排", ok=False)
        draft = deepcopy(proposal)
        draft["lines"][0]["evidence"][0]["source_ms"] = [1200, 6200]
        self.assertIn(A, self.compose(draft, "--check")["gaps"])

    def test_shot_keeps_entire_script_and_voice_handoff_identical(self):
        one, two = self.material()
        self.compose(board(line(A), line(B, evidence=[evidence(one)]), line(C)))
        self.approve(A, B, C, scope="both")
        script = self.file.read_bytes()
        voice = self.transfer(B, use="voice")["lines"]
        original = self.transfer(A, B, C)["lines"]
        args = ("shot", "--line", B, "--asset", two, "--source-ms", "[1000,3000]", "--reason", "留出观察间隙")
        changed = self.cli(*args)
        self.assertEqual(changed["arrangement"]["impact"]["lines"], [B])
        self.assertEqual(changed["arrangement"]["impact"]["check_joins"], [A, C])
        self.assertEqual(changed["arrangement"]["impact"]["rebuilt"], [])
        self.assertEqual(self.cli(*args)["base"], changed["base"])
        now = self.transfer(A, B, C)["lines"]
        self.assertEqual((now[0], now[2]), (original[0], original[2]))
        self.assertEqual(now[1]["shot"]["ref"], two)
        self.assertEqual(now[1]["shot"]["reason"], args[-1])
        self.assertEqual(self.transfer(B, use="voice")["lines"], voice)
        self.assertEqual(self.file.read_bytes(), script)
        self.cli("plan", "--asset", two, "--segments", "[[1000,3000]]", "--lines", B, ok=False)
        self.grant(two, use="revoked")
        self.transfer(B, ok=False)
        self.assertEqual(self.transfer(B, use="voice")["lines"], voice)
        self.cli("restore", "--snapshot", changed["snapshot"])
        self.assertEqual(self.transfer(A, B, C)["lines"], original)
        self.assertEqual(self.file.read_bytes(), script)

    def test_partial_preview_and_full_media_cannot_bypass_scope_or_manual_review(self):
        ref, _ = self.material()
        self.grant(ref, kind="capture", proof=[[1000, 6000]])
        draft = board(line(A, audio="original", origin="cue", evidence=[evidence(ref, 0, 1000)]),
                      line(B, audio="original", origin="cue", evidence=[evidence(ref, 1500, 6000, "operation")]))
        self.compose(draft)
        partial = ("plan", "--asset", ref, "--segments", "[[0,1000]]")
        all_lines = ("plan", "--asset", ref, "--segments", "[[0,1000],[1500,6000]]", "--lines", A, B)
        self.cli(*partial, ok=False)
        self.cli(*all_lines, ok=False)
        self.approve(A)
        self.cli(*all_lines, ok=False)
        self.cli(*partial, "--lines", A)
        preview = self.cli("preview")
        self.assertEqual(preview["preview"]["technical"]["duration_ms"], 1000)
        self.assertFalse(preview["delivery"])
        self.cli("confirm", ok=False)
        self.cli("final", ok=False)
        self.approve(B)
        outside = self.cli("shot", "--line", B, "--asset", ref, "--source-ms", "[1500,6000]",
                           "--reason", "第二处先看原图")
        self.assertEqual(outside["preview"], preview["preview"])
        self.cli(*all_lines, "--operations", "[[1600,5900]]", ok=False)
        full = self.cli(*all_lines)
        plan = self.folder / full["plan"]["file"]
        note = read(plan)
        self.assertEqual(note["operations"], [[1500, 6000]])
        self.assertEqual([s["output_ms"] for s in note["arrangement"]["lines"]], [[0, 1000], [1000, 5500]])
        project = storage.Project(self.home, self.key)
        self.assertEqual(note["arrangement"]["digest"], storage.digest(project.script_bytes()))
        self.assertEqual(project.data["arrangement"]["page_digest"], storage.digest(self.file.read_bytes()))
        self.cli("preview")
        self.cli("confirm")
        final = self.cli("final")
        self.assertEqual(final["delivery"]["review"]["state"], "pending")
        self.cli("package", ok=False)
        # Simulated receipt only in the temporary integration fixture.
        self.cli("review", "--verdict", "reviewed", "--watched", "[[0,5500]]", "--heard", "[[0,5500]]",
                 "--note", "模拟测试无实际听审")
        packed = self.cli("package")
        self.assertTrue(packed["ready_for_delivery"])
        prior = self.folder / final["delivery"]["file"]
        sha = storage.fingerprint(prior)
        raw = self.file.read_bytes()
        self.file.write_bytes(raw.replace("留意右侧".encode(), "留意左侧".encode()))
        self.assertFalse(self.cli("status")["ready_for_delivery"])
        for op in ("confirm", "final", "package"):
            self.cli(op, ok=False)
        self.file.write_bytes(raw)
        shot = ("shot", "--line", B, "--asset", ref, "--source-ms", "[1400,6000]", "--reason", "留起手")
        saved_plan = plan.read_bytes()
        plan.write_bytes(saved_plan + b" ")
        self.cli(*shot, ok=False)
        self.assertEqual(plan.read_bytes(), saved_plan + b" ")
        plan.write_bytes(saved_plan)
        changed = self.cli(*shot)
        self.assertFalse(changed["ready_for_delivery"])
        self.assertIsNone(changed["delivery"])
        self.cli("package", ok=False)
        self.cli(*all_lines, ok=False)
        self.assertEqual(storage.fingerprint(prior), sha)
        self.assertTrue(self.cli("restore", "--snapshot", changed["snapshot"])["ready_for_delivery"])
        self.grant(ref, use="revoked")
        state = self.cli("status")
        self.assertFalse(state["ready_for_delivery"])
        self.assertIsNone(state["delivery"])
        self.cli("package", ok=False)
