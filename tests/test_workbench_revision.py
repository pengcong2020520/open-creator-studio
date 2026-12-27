"""Local, independent integration tests. Only copies receive simulated review records."""
import copy
from pathlib import Path
import shutil
import tempfile

from engines.video_editing.src import repair_media as media
from engines.workbench import storage
from tests.workbench_fixture import WorkbenchCase, read
from tests.workbench_revision import Revision, exercise


class Integration(WorkbenchCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.original = Revision(Path(scratch.name))
        cls.summary = exercise(cls.original)

    def setUp(self):
        super().setUp()
        p = self.p = copy.deepcopy(self.original)
        shutil.copytree(p.root, self.root / "工作台")
        p.folder = self.root / p.folder.relative_to(p.temp)
        p.root = self.root / "工作台"
        p.temp = self.root
        p.env = self.env

    def restore(self, snapshot):
        return self.p.cli("restore", "restore", "--snapshot", snapshot)

    def test_two_original_resolution_masters_and_absolute_moves(self):
        p = self.p
        log = p.events
        self.assertEqual(self.summary["frames"], 200)
        self.assertEqual(self.summary["samples"], 384000)
        self.assertEqual(log["no_timeline"]["status"], "replacement_only")
        self.assertEqual(log["draft"]["advice"]["effective"][0]["source"], "episode")
        self.assertEqual(log["repeat"]["delta_ms"], 0)
        self.assertEqual(log["second_take_proposed"]["consumed_ms"], 150)
        self.assertEqual(log["second_take_proposed"]["overflow_ms"], 250)
        cue = log["second_take_proposed"]["listen"]
        self.assertEqual((cue["at_ms"], cue["next"], cue["blocking"]), (2300, "S1-L2", False))
        self.assertEqual(log["second_take"]["listen"], cue)
        self.assertNotIn("listen", log["first_take_proposed"])
        self.assertEqual(self.summary["moves"], [{"segment_id": "S1", "sentence_id": "S1-L2",
                                                "from_ms": [2050, 2850], "to_ms": [2300, 3100]}])
        self.assertEqual(log["second_take"]["repairs"]["timeline"]["lines"][2]["caption"], "看细节")
        self.assertEqual(log["preview"]["preview"]["technical"]["size"], [960, 540])
        for version in ("first_master", "second_master"):
            final = log[version]["delivery"]
            self.assertEqual(final["technical"]["size"], [1024, 576])
            self.assertEqual(final["review"]["state"], "pending")
            self.assertNotEqual(final["sha256"], final["repair"]["patch"])
            report = read(p.folder / final["report"])
            self.assertFalse(report["downscaled"])
            self.assertEqual(report["checks"]["steps"][-1]["changed_frames"], 100)
            self.assertEqual(report["checks"]["steps"][-1]["frames_outside_match"], 100)
            self.assertTrue(report["checks"]["steps"][-1]["caption_readback"])
            self.assertTrue(media.inspect_media(p.folder / final["file"])[2].startswith("ocs-cut-v1:final:repair-"))
        self.assertNotEqual(log["first_master"]["delivery"]["sha256"], log["second_master"]["delivery"]["sha256"])
        self.assertIsNone(log["reopen"]["package"])

    def test_restore_clears_new_fields_reopens_and_rolls_back_again(self):
        p = self.p
        old_base = p.base
        last = p.events["reopen"]
        before = self.restore(p.events["prepared"]["snapshot"])
        self.assertIsNone(before.get("repairs"))
        self.assertIsNone(before["confirmed"])
        self.assertIsNone(before["delivery"])
        self.assertIsNone(p.cli("clean", "status").get("repairs"))
        self.assertFalse(p.cli("check", "status")["ready_for_delivery"])
        p.cli("no_cut", "confirm", ok=False)
        again = self.restore(old_base)
        self.assertEqual(again["repairs"], last["repairs"])
        self.assertEqual(again["delivery"], last["delivery"])
        self.assertGreater(again["revision"], before["revision"])
        self.assertEqual(p.events["new"]["base"], p.events["selected"]["snapshot"])
        initial = self.restore(p.events["new"]["base"])
        current = p.project()
        for field in ("arrangement", "voice", "portrait", "repairs", "profile_decisions"):
            self.assertNotIn(field, current.data)
        self.assertIsNone(initial["delivery"])
        self.assertIsNone(current.script_bytes())
        self.assertTrue(current.data["used_ids"])
        restored = self.restore(initial["snapshot"])
        self.assertEqual(restored["delivery"], last["delivery"])
        self.assertEqual(restored["snapshot"], initial["base"])
        self.assertEqual(p.cli("reopen", "status")["repairs"], last["repairs"])

    def simulated_package(self):
        p = self.p
        p.cli("simulate", "review", "--verdict", "reviewed", "--watched", "[[0,8000]]",
              "--heard", "[[0,8000]]", "--note", "仅在临时副本模拟复核，未作人工看听")
        result = p.cli("pack", "package")
        self.assertTrue(result["ready_for_delivery"])
        manifest = read(p.folder / result["package"]["file"])
        self.assertEqual(manifest["platforms"], ["youtube"])
        self.assertEqual(manifest["files"], [self.summary["second"]])
        self.assertEqual(manifest["repair"], result["delivery"]["repair"])
        self.assertIsNone(manifest["published"])
        return result

    def test_revoked_voice_never_restored_or_repackaged(self):
        p = self.p
        packaged = self.simulated_package()
        p.permit("S1-L1", state="revoked")
        stale = p.cli("stale", "status", "--line", "S1-L1")
        for field in ("delivery", "package", "confirmed", "repairs"):
            self.assertIsNone(stale[field])
        self.assertFalse(stale["ready_for_delivery"])
        p.cli("reject", "package", ok=False)
        p.repair("reset", "reset")
        after = self.restore(packaged["base"])
        self.assertFalse(after["ready_for_delivery"])
        self.assertIsNone(after["delivery"])
        p.cli("reject_again", "final", ok=False)

    def test_new_caption_invalidates_package_and_manual_files_are_kept(self):
        p = self.p
        prior = self.simulated_package()
        changed = p.repair("new_caption", "caption", line_id="S2-L1", caption="看提示")
        self.assertEqual(changed["repairs"]["timeline"]["lines"][2]["text"], "留意画面细节")
        fresh = p.cli("fresh", "status")
        self.assertFalse(fresh["ready_for_delivery"])
        self.assertIsNone(fresh["confirmed"])
        self.assertIsNone(fresh["delivery"])
        p.cli("no_reuse", "package", ok=False)
        self.assertEqual(storage.fingerprint(p.folder / prior["delivery"]["file"]), prior["delivery"]["sha256"])
        pair = changed["repairs"]["files"]["captions"]
        path = p.folder / pair["file"]
        path.write_bytes(b"hand edit")
        p.cli("blocked", "confirm", ok=False)
        p.repair("clash", "caption", line_id="S2-L1", caption="看提示", ok=False)
        self.assertEqual(path.read_bytes(), b"hand edit")

    def test_rights_and_manual_timeline_rechecked_after_proposal(self):
        p = self.p
        self.restore(p.events["second_take"]["snapshot"])
        key = "S1-L1"
        changed = p.repair("new_proposal", "take", line_id=key)
        prior = p.base
        self.assertEqual(changed["writes"], [])
        self.assertNotEqual(changed["accept"], p.events["second_take_proposed"]["accept"])
        p.repair("stale", "take", line_id=key, accept=p.events["second_take_proposed"]["accept"], ok=False)
        path = p.folder / p.project().data["repairs"]["files"]["patch"]["file"]
        raw = path.read_bytes()
        path.write_bytes(raw + b"manual")
        p.repair("conflict", "take", line_id=key, accept=changed["accept"], ok=False)
        self.assertEqual(path.read_bytes(), raw + b"manual")
        path.write_bytes(raw)
        p.permit(key, state="revoked")
        p.repair("revoked", "take", line_id=key, accept=changed["accept"], ok=False)
        self.assertEqual(p.base, prior)
        self.assertFalse(p.cli("reopen", "status")["ready_for_delivery"])

    def test_withdrawing_permission_to_move_a_later_line_blocks_an_older_timeline(self):
        p = self.p
        self.restore(p.events["second_take"]["snapshot"])
        p.board["lines"][1]["movable"] = False
        preview = p.cli("check", "compose", "--check", payload=p.board)
        p.cli("change", "compose", "--accept", preview["decision"]["accept"], payload=p.board)
        p.cli("approve_edit", "approve", "--scope", "edit", "--lines", "S1-L2")
        before = p.project().data["repairs"]["timeline_digest"]
        issue = p.repair("cannot_move", "take", line_id="S1-L1", ok=False)
        self.assertEqual(issue["error"], "CHECK_MANUAL_TIMING")
        self.assertEqual(p.project().data["repairs"]["timeline_digest"], before)

    def test_picture_permission_and_master_tamper_block_handoff(self):
        p = self.p
        package = self.simulated_package()
        for field in ("report", "file"):
            path = p.folder / package["delivery"][field]
            raw = path.read_bytes()
            path.write_bytes(raw + b"changed")
            self.assertFalse(p.cli("reopen", "status")["ready_for_delivery"])
            p.cli("cannot_reuse", "final", ok=False)
            self.assertEqual(path.read_bytes(), raw + b"changed")
            path.write_bytes(raw)
        self.assertTrue(p.cli("reopen", "status")["ready_for_delivery"])
        index = p.cli("scan", "scan")
        p.cli("withdraw", "grant", "--kind", "generated", "--asset", p.refs["insert"],
              "--use", "revoked", "--catalog", index["catalog"], "--permit", "withdrawn")
        self.assertFalse(p.cli("reopen", "status")["ready_for_delivery"])
        p.cli("blocked", "package", ok=False)

    def test_optional_framing_on_public_entry_is_time_scoped(self):
        p = self.p
        old = p.base
        args = dict(shot_id=p.shots[0]["shot_id"], box=[480, 0, 480, 270],
                    output_ms=[2000, 3000], reason="聚焦右侧")
        left = {"label": "提示灯", "output_ms": [2100, 3200], "box": [40, 60, 120, 120]}
        blocked = p.repair("cropped", "focus", **args, keep_visible=[left], ok=False)
        self.assertEqual(blocked["error"], "FOCUS_CROPS_REFERENCE")
        self.assertEqual(blocked["change"]["framing"]["missing"][0]["output_ms"], [2100, 3000])
        self.assertEqual(p.project().base, old)
        result = p.repair("unassessed", "focus", **args)
        self.assertEqual(result["repairs"]["change"]["framing"]["status"], "unassessed")
        self.assertEqual(result["repairs"]["checks"]["frames_outside_match"], 175)
        self.assertIsNone(p.cli("only_candidate", "status")["delivery"])
