"""One approved script and its live, revocable media permissions."""
import json
from pathlib import Path
from unittest import mock

from engines.profile_coach.src.transactions import directory_lock
from engines.workbench import casting, handoff, storage
from tests.workbench_casting import Practice, exercise
from tests.workbench_fixture import WorkbenchCase, read


class Casting(WorkbenchCase):
    def test_public_entry_changes_only_one_line_and_rechecks_appearance(self):
        report = exercise(self.root)
        events = read(self.root / "events.json")
        self.assertEqual(report["stop"], "audition")
        self.assertEqual(report["delta_ms"], 400)
        self.assertEqual(events["unconfirmed"]["status"], "needs_confirmation")
        self.assertIn("过期", events["expired"]["error"])
        self.assertEqual(events["retry"]["status"], "reused")
        self.assertEqual(events["proposal"]["impact"]["optional_listen"],
                         [{"line": "S2-L1", "term": "行云", "compare": ["S1-L1"]}])
        self.assertEqual(events["proposal"]["impact"]["lines"], ["S2-L1"])
        self.assertEqual(events["checked"]["spoken_text"], "这个项目叫航云。")
        self.assertEqual(events["checked"]["display_text"], events["S2-L1"]["display_text"])
        self.assertEqual(events["checked"]["review"]["state"], "pending")
        self.assertEqual(events["checked"]["alignment"]["words"], [])
        self.assertTrue(events["edit"]["lines"][0]["portrait"]["pcm_verified"])
        self.assertEqual(events["reopen"]["takes"]["S2-L1"]["portrait"]["status"], "unavailable")
        self.assertEqual(events["handoff"]["lines"][0]["portrait"]["status"], "skipped")
        self.assertEqual(events["handoff"]["lines"][0]["voice"], events["checked"]["artifact"])
        self.assertIsNone(events["reopen"]["plan"])
        self.assertFalse(events["reopen"]["ready_for_delivery"])
        self.assertNotIn("voice", events["reopen"])
        self.assertEqual(events["checked"], read(self.root / "to-repairs.json"))

    def test_no_unselected_identity_or_revoked_media_read_and_replay(self):
        p = Practice(self.root)
        p.cli("confirm_voice", "approve", "--scope", "voice", "--lines", "S1-L1", "S2-L1")
        permits = {}
        for key in ("S1-L1", "S2-L1"):
            permits[key] = p.permit(key)
            p.take(key, key=key)
        take = p.events["S2-L1"]["artifact"]
        p.take("no_picture", "portrait", audio=take["ref"], ok=False)
        p.take("old", "check", base=p.events["S1-L1"]["base"], ok=False)
        opened = []
        original = Path.open

        def trace(path, *args, **kwargs):
            opened.append(path)
            return original(path, *args, **kwargs)

        with directory_lock(p.folder), mock.patch.object(Path, "open", trace):
            current = p.project()
            self.assertEqual(handoff.status(current)["takes"]["S2-L1"]["voice"]["status"], "not_checked")
            self.assertFalse(any("许可" in path.parts or path.suffix == ".wav" for path in opened))
            self.assertTrue(casting.check_voice(current, "S2-L1", take["ref"])["ok"])
            self.assertIn(p.folder / take["file"], opened)
            self.assertNotIn(permits["S1-L1"], opened)
            self.assertFalse(any(path.name in ("one.wav", "pattern.mp4") for path in opened))
        p.permit(state="revoked")
        opened.clear()
        with directory_lock(p.folder), mock.patch.object(Path, "open", trace):
            self.assertFalse(casting.check_voice(p.project(), "S2-L1", take["ref"])["ok"])
            self.assertFalse(any(path.suffix == ".wav" for path in opened))
        state = p.cli("reopen", "status", "--line", "S2-L1")
        self.assertEqual(state["takes"]["S2-L1"]["voice"]["status"], "unavailable")
        self.assertNotIn(take["file"], json.dumps(state, ensure_ascii=False))
        p.take("revoked", ok=False)
        self.assertEqual(storage.fingerprint(p.folder / take["file"]), take["sha256"])

    def test_manual_edits_source_and_approval_changes_do_not_reuse(self):
        p = Practice(self.root)
        p.cli("approve", "approve", "--scope", "both", "--lines", "S2-L1")
        p.permit()
        audio = p.take("take")["artifact"]
        current = p.base
        for path in (p.folder / storage.SCRIPT, p.folder / "素材/声音/two.wav",
                     p.folder / p.project().data["arrangement"]["approvals"]["S2-L1"]["file"],
                     p.folder / audio["file"]):
            raw = path.read_bytes()
            path.write_bytes(raw + b"manual")
            p.take("stale", "check", ok=False)
            p.cli("edit", "handoff", "--use", "edit", "--lines", "S2-L1", ok=False)
            self.assertEqual(path.read_bytes(), raw + b"manual")
            self.assertEqual(p.base, current)
            path.write_bytes(raw)
        self.assertEqual(p.take("restored", "check")["artifact"], audio)
        index = p.cli("scan", "scan", "--category", "audio")
        p.cli("withdraw", "grant", "--category", "audio", "--kind", "generated",
              "--use", "revoked", "--catalog", index["catalog"], "--asset", p.refs["two"],
              "--permit", "withdrawn")
        p.take("denied", "check", ok=False)
        p.cli("denied_edit", "handoff", "--use", "edit", "--lines", "S2-L1", ok=False)

    def test_board_cannot_grant_itself_or_relabel_protected_assets(self):
        p = Practice(self.root)
        p.mid["voice"]["authorized"] = True
        p.cli("self", "compose", payload=p.board, ok=False)
        del p.mid["voice"]["authorized"]
        p.mid["evidence"] = [{"type": "illustration", "claim": "画面", "ref": p.refs["pattern"],
                              "source_ms": [0, 1000]}]
        p.cli("relabeled", "compose", payload=p.board, ok=False)
        report = p.cli("brief", "brief", "--assets", p.refs["pattern"])
        self.assertTrue(report["gaps"])
