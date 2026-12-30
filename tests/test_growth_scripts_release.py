"""Cross-engine checks for snapshot fidelity, script handoff, and release tooling."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from engines.growth_retro.src import ingest
from engines.growth_retro.src.diagnose import diagnose_snapshot
from engines.growth_retro.src.evolve import generate_profile_patch
from engines.growth_retro.src.patcher import apply_patch
from engines.growth_retro.src.receipts import RECEIPTS
from engines.profile_coach.src.pack_io import export_pack
from engines.profile_coach.src.validator import validate_profile
from engines.qa_reviewer.src.reviewer import evaluate_verdict
from engines.script_style.src.cues import strip_director_cues
from engines.script_style.src.linter import lint_script, lint_title
from engines.script_style.src.review_gate import evaluate_review_gate
from engines.topic_scout.src.scoring import lock_topic_brief, score_candidates
from engines.video_director.src.director import build_plan, export_asset_copyboard
from engines.video_editing.src.editing import package_delivery
from engines.voice_tts.src.normalizer import normalize_script_to_plan

ROOT = Path(__file__).resolve().parents[1]
WARM = ROOT / "community-profiles" / "tech-warm-paper"
BLANK = WARM.parent / "blank-neutral"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profile = self.root / "profile"
        self.pub = self.profile / "public"
        shutil.copytree(WARM / "public", self.pub)
        self.hub = self.profile / "private" / "analytics"
        self.latest = self.hub / "latest" / "summary.json"


def record(key="a", **fields):
    return dict(work_key=key, platform="demo", platform_id="ref-" + key, **fields)


class SnapshotChecks(Workspace):
    def ingest(self, capture, *rows, **kwargs):
        source = write(self.root / "input.json", {"records": rows})
        ingest.ingest_metrics(self.hub, source, capture_id=capture, **kwargs)
        return read(self.latest)

    def test_g03_per_rule_receipts_partial_replay_and_rollback(self):
        negative = record(views=1000, duration_sec=80, likes=60, bounce_2s_pct=60, completion_rate_pct=1)
        diag = diagnose_snapshot(self.ingest("first", negative))
        self.assertFalse(diag["winning_genes"])

        def propose(src=diag):
            return generate_profile_patch(src, profile_dir=self.pub)

        def apply(data, **kwargs):
            return apply_patch(write(self.root / "patch.json", data), self.pub, confirm=True, **kwargs)

        def state():
            return {f.name: f.read_bytes() for f in self.pub.iterdir() if f.is_file()}

        first = propose()
        field = "motion_fx_profile.fx_density_ratio"
        fx = next(c for c in first["changes"] if c["json_path"] == field)
        before = state()
        apply(first, dry_run=True)
        with patch("engines.growth_retro.src.patcher.commit_files", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                apply(first)
        self.assertEqual(state(), before)
        apply(first, selected_ids=[fx["id"]])
        left = propose()
        self.assertNotIn(field, [c["json_path"] for c in left["changes"]])
        self.assertIn("shot_rhythm.max_static_hold_sec", [c["json_path"] for c in left["changes"]])
        apply(left)
        self.assertEqual(read(self.pub / "edit_grammar.json")["motion_fx_profile"]["fx_density_ratio"], fx["after"])
        self.assertEqual(propose()["changes"], [])
        apply(propose(diagnose_snapshot(self.ingest("second", negative))))
        after = state()
        for data in (propose(), first):
            self.assertEqual(apply(data)["changes_count"], 0)
            self.assertEqual(state(), after)
        self.assertNotIn("first", (self.pub / RECEIPTS).read_text())
        archive = self.root / "shared.zip"
        export_pack(self.profile, archive)
        with zipfile.ZipFile(archive) as packed:
            self.assertFalse(any(RECEIPTS in name for name in packed.namelist()))

        positive = diagnose_snapshot(self.ingest("third", dict(negative, favorites=100)))
        patch_data = propose(positive)
        genes = next(c for c in patch_data["changes"] if c["json_path"] == "viral_genes")
        apply(patch_data, selected_ids=[genes["id"]])
        remaining = propose(positive)
        self.assertIn(field, [c["json_path"] for c in remaining["changes"]])
        self.assertNotIn("viral_genes", [c["json_path"] for c in remaining["changes"]])

    def test_g04_missing_partial_zero_and_ctr_sample_limits(self):
        def diagnosis(**metrics):
            return diagnose_snapshot(self.ingest("measure", record(**metrics), merge_mode="replace"))

        for fields in ({}, {"likes": 0}, {"favorites": 12, "comments": 1}):
            result = diagnosis(views=1000, **fields)
            row = result["cross_platform_matrix"][0]["platforms"][0]
            self.assertIsNone(row["weighted_engagement_pct"])
            self.assertNotIn("D_LOW_ENGAGEMENT", row["codes"])
            self.assertIn("D_ENGAGEMENT_SAMPLE_MISSING", row["codes"])
        result = diagnosis(views=1000, likes=0, coins=0, comments=0, shares=0, favorites=0)
        row = result["cross_platform_matrix"][0]["platforms"][0]
        self.assertEqual(row["weighted_engagement_pct"], 0)
        self.assertIn("D_LOW_ENGAGEMENT", row["codes"])
        for n in (None, 0, 10, 499, 500):
            result = diagnosis(cover_ctr_pct=9, impressions=n)
            self.assertEqual("HIGH_CTR_COVER" in {g["gene_type"] for g in result["winning_genes"]}, n == 500)
            median = result["platform_medians"]["demo"].get("ctr")
            self.assertEqual(median, 9 if (n or 0) >= 100 else None)
            if (n or 0) < 100:
                self.assertIn("D_CTR_SAMPLE_MISSING", {f["code"] for f in result["findings"]})
        fresh = diagnose_snapshot(self.ingest("partial", record(cover_ctr_pct=10)))
        self.assertNotIn("HIGH_CTR_COVER", {g["gene_type"] for g in fresh["winning_genes"]})
        self.assertNotIn("ctr", fresh["platform_medians"]["demo"])

    def test_g05_unique_identity_and_current_deltas(self):
        a, b = record(views=100), record(views=210)
        for mode in ("upsert", "replace"):
            with self.assertRaisesRegex(ValueError, "rows 1 and 2"):
                self.ingest("bad", a, b, merge_mode=mode)
        self.assertFalse(self.latest.exists())
        self.ingest("a", a)
        second = self.ingest("b", b, captured_at="2026-01-02T00:00:00Z")
        self.assertEqual(second["works_cross_platform"][0]["records"][0]["delta_since_prev"]["views"], 110)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.ingest("duplicate", record("other"), record("other"))
        self.assertEqual(read(self.latest), second)
        grouped = copy.deepcopy(second)
        grouped["works_cross_platform"] *= 2
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            ingest.ingest_metrics(self.hub, write(self.root / "grouped.json", grouped))
        third = self.ingest("c", record("other", views=8, delta_since_prev={"views": 22}))
        old, new = [w["records"][0] for w in third["works_cross_platform"]]
        self.assertFalse(old["observed_in_capture"])
        self.assertEqual(old["last_observed_at"], second["captured_at"])
        self.assertEqual(old["metrics"]["views"], 210)
        self.assertTrue(new["observed_in_capture"])
        for row in (old, new):
            self.assertIsNone(row["delta_since_prev"]["views"])
        fourth = self.ingest("d", record(views=320))
        self.assertEqual(fourth["works_cross_platform"][0]["records"][0]["delta_since_prev"]["views"], 110)

    def test_g06_promotion_changes_as_one_state(self):
        rejected = record(promotion_eligible=False, promotion_status="rejected", promotion_reject_reason="past")
        original = self.ingest("no", rejected)
        self.assertTrue(any(a["type"] == "promo_rejected" for a in original["alerts"]))
        accepted = self.ingest("yes", record(promotion_eligible=True, promotion_status="approved"))
        promo = accepted["works_cross_platform"][0]["records"][0]["promotion_audit"]
        self.assertEqual(promo, dict(eligible=True, status="approved", reject_reason=None))
        self.assertFalse(any(a["type"] == "promo_rejected" for a in accepted["alerts"]))
        diag = diagnose_snapshot(accepted)
        self.assertNotIn("D_PROMOTION_REJECTED", {f["code"] for f in diag["findings"]})
        self.assertNotIn("compliance_rules.json", [c["target_file"] for c in generate_profile_patch(diag)["changes"]])
        self.assertEqual(read(self.hub / "snapshots/no.json"), original)
        retained = self.ingest("keep", record("other"))
        self.assertEqual(retained["works_cross_platform"][0]["records"][0]["promotion_audit"], promo)
        revoked = self.ingest("revoked", record(promotion_audit={"status": "revoked"}))
        self.assertTrue(any(a["type"] == "promo_rejected" for a in revoked["alerts"]))
        cleared = self.ingest("clear", record(promotion_audit=None))
        self.assertFalse(any(a["type"] == "promo_rejected" for a in cleared["alerts"]))
        self.ingest("again", rejected)
        approved = self.ingest("status-only", record(promotion_status="approved"))
        self.assertFalse(approved["alerts"])
        with self.assertRaisesRegex(ValueError, "Contradictory"):
            self.ingest("invalid", record(promotion_status="restricted", promotion_eligible=True))

    def test_g07_process_lock_exclusive_history_and_recovery(self):
        workers = []
        for i in range(6):
            path = write(self.root / f"input-{i}.json", record(str(i), views=100 + i))
            cmd = [str(ROOT / "engines/growth_retro/retro.sh"), "ingest", "--data_dir", str(self.hub),
                   "--capture_id", "same" if i < 4 else f"run-{i}", "--input", str(path)]
            workers.append(subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        ids = set()
        for worker in workers:
            out, err = worker.communicate(timeout=20)
            self.assertEqual(worker.returncode, 0, err + out)
            ids.add(json.loads(out)["capture_id"])
        self.assertEqual(len(ids), 6)
        history = self.hub / "snapshots"
        snapshots = [read(path) for path in history.glob("*.json")]
        self.assertEqual(sorted(len(s["works_cross_platform"]) for s in snapshots), list(range(1, 7)))
        self.assertEqual({s["capture_id"] for s in snapshots}, ids)
        self.assertEqual(len(read(self.latest)["works_cross_platform"]), 6)
        prior = self.latest.read_bytes()
        original = ingest._atomic_write_json

        def fail_latest(path, *args, **kwargs):
            if path == self.latest:
                raise OSError("injected latest failure")
            return original(path, *args, **kwargs)

        with patch.object(ingest, "_atomic_write_json", side_effect=fail_latest), self.assertRaises(OSError):
            self.ingest("interrupted", record("recover"))
        self.assertEqual(self.latest.read_bytes(), prior)
        recovered = self.ingest("resume", record("after"))
        self.assertEqual(len(recovered["works_cross_platform"]), 8)
        self.assertFalse((self.hub / ".pending-capture.json").exists())
        with self.assertRaises(FileExistsError):
            original(history / "resume.json", {}, exclusive=True)
        self.assertEqual(read(history / "resume.json"), recovered)


class ScriptChecks(Workspace):
    def test_s01_recheck_titles_after_template_keywords_and_truncation(self):
        candidates = write(self.root / "input.json", {"candidates": [
            {"id": "useful", "title": "GitHub 工具三步拆解开源项目的实测效果"},
            {"id": "term", "title": "最好"}, {"id": "url", "title": "https://example.invalid"},
            {"id": "short", "title": "GitHub 项目实测"},
        ]})
        pool_file, brief_file = self.root / "topic_pool.json", self.root / "brief.json"

        def score():
            result = score_candidates(self.profile, candidates, out_dir=self.root)
            return {t["topic_id"]: t for t in result["pool"]["topics"]}

        platform = "xiaohongshu"
        topics = score()
        for key in ("term", "url"):
            self.assertFalse(topics[key]["title_ideas"])
            self.assertEqual(topics[key]["title_review"][platform]["status"], "needs_rewrite")
            with self.assertRaisesRegex(ValueError, "Rewrite"):
                lock_topic_brief(pool_file, key, brief_file)
        self.assertNotIn("github", topics["short"]["title_review"][platform]["draft"].lower())
        ideas = topics["useful"]["title_ideas"]
        self.assertIn("GitHub", ideas["bilibili"])
        self.assertNotIn("GitHub", ideas[platform])
        for plat, title in ideas.items():
            self.assertTrue(lint_title(title, self.profile, plat)["ok"])
        locked = lock_topic_brief(pool_file, "useful", brief_file, self.profile)
        title = locked["brief"]["topic"]["title_ideas"][platform]
        package = package_delivery(self.profile, title, [], "摘要", self.root / "publish")
        self.assertEqual(read(Path(package["manifest_path"]))["platform_copies"][platform]["title"], title)

        channel = self.pub / "channel_dna.json"
        dna = read(channel)
        dna["title_keywords"] = ["GitHub", "test"]
        dna["title_grammar"]["platform_templates"] = {platform: "最好 GitHub {title} 更多实测"}
        write(channel, dna)
        self.assertTrue(validate_profile(self.pub)["ok"])
        with self.assertRaisesRegex(ValueError, "Score candidates"):
            lock_topic_brief(pool_file, "useful", brief_file, self.profile)
        revised = score()["useful"]["title_ideas"][platform]
        self.assertLessEqual(len(revised), 20)
        self.assertTrue(lint_title(revised, self.profile, platform)["ok"])
        self.assertNotIn("github", revised.lower())
        self.assertIn("test", revised)
        for template in ("{unknown}", "{title", "fixed copy", "{title:>30}"):
            dna["title_grammar"]["platform_templates"][platform] = template
            write(channel, dna)
            topic = score()["useful"]
            self.assertIn("bilibili", topic["title_ideas"])
            self.assertNotIn(platform, topic["title_ideas"])
            self.assertEqual(topic["title_review"][platform]["codes"], ["invalid_title_template"])

    def test_s02_real_cue_sheet_frontmatter_source_mapping_and_empty_input(self):
        text = "\ufeff---\r\ntitle: 演示\r\ntags:\r\n  - sample\r\n---\r\n# 标题\n这是第一句。\n【PAUSE_CLICK_PLAY】\n* * *\n这是第二句。"
        script, clean, cues = (self.root / f for f in ("script.md", "clean.txt", "cues.json"))
        script.write_text(text, encoding="utf-8")
        subprocess.run([str(ROOT / "engines/script_style/script.sh"), "strip-cues", "--script", str(script),
                        "--out-text", str(clean), "--out-cues", str(cues)], check=True, capture_output=True)
        self.assertEqual(clean.read_text(), "这是第一句。\n这是第二句。\n")
        sheet = read(cues)
        self.assertEqual(sheet["source_lines"], [7, 10])
        self.assertEqual(sheet["cues"][0]["insert_after_beat"], 1)
        self.assertEqual(lint_script(text)["spoken_chars"], len("这是第一句。这是第二句。"))
        self.assertEqual(normalize_script_to_plan(clean.read_text(), WARM)["beat_count"], 2)
        plain = normalize_script_to_plan(text.replace("【PAUSE_CLICK_PLAY】", ""), WARM)
        self.assertEqual([b["script_line"] for b in plain["beats"]], [7, 10])
        with self.assertRaisesRegex(ValueError, "strip-cues"):
            normalize_script_to_plan(text, WARM)
        for source, cue_path in ((script, None), (script, cues), (clean, cues)):
            shots = build_plan(WARM, source, cues_path=cue_path)["shotlist"]["shots"]
            self.assertEqual([s["phase"] for s in shots], ["hook", "insert", "outro"])
        manifest = write(self.root / "audio.json", {"total_duration_s": 6, "beats": [
            {"start_s": 0, "end_s": 2, "source_line": 1}, {"start_s": 4, "end_s": 6, "source_line": 2},
        ]})
        timed = build_plan(WARM, clean, cues_path=cues, audio_manifest_path=manifest)["shotlist"]["shots"]
        self.assertEqual([(s["t_start"], s["t_end"]) for s in timed], [(0, 2), (2, 4), (4, 6)])
        for broken in ({"beat_index": 9}, {"insert_after_beat": 9}, {"beat_index": True}, {"beat_index": 1.5}):
            bad = copy.deepcopy(sheet)
            bad["cues"][0].update(broken)
            with self.assertRaises(ValueError):
                build_plan(WARM, clean, cues_path=write(cues, bad))
        write(cues, sheet)
        clean.write_text("换过的台词。\n另一句。", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "different script"):
            build_plan(WARM, clean, cues_path=cues)
        for bad in ("", "---\ntitle: demo\n---\n# Only\n***\n【PAUSE_CLICK_PLAY】", "【外层【内层】】"):
            self.assertFalse(lint_script(bad)["ok"])
            script.write_text(bad, encoding="utf-8")
            for fn in (lambda: strip_director_cues(bad), lambda: normalize_script_to_plan(bad),
                       lambda: build_plan(WARM, script)):
                with self.assertRaises(ValueError):
                    fn()

    def test_s03_shared_review_veto_and_cli_exit_codes(self):
        base = {"reviews": [{"reviewer": "first", "total_score": 97}, {"reviewer": "second", "total_score": 95}]}
        for update, count in (({}, 0), ({"p0_count": 1}, 1), ({"p0_issues": ["issue"]}, 1)):
            request = {**base, **update}
            for gate in (evaluate_review_gate, evaluate_verdict):
                result = gate(request)
                self.assertEqual(result["total_p0"], count)
                self.assertEqual(result["ok"], count == 0)
        for field, invalid in (("p0_count", -1), ("p0_count", False), ("p0_count", "1"),
                               ("p0_issues", "issue"), ("total_score", float("nan")), ("total_score", 101)):
            request = copy.deepcopy(base)
            request["reviews"][0]["p0_count"] = 1
            request["reviews"][1][field] = invalid
            for gate in (evaluate_review_gate, evaluate_verdict):
                with self.assertRaises(ValueError):
                    gate(request)
        invalid = copy.deepcopy(base)
        invalid["reviews"][0].update(p0_issues=["blocker"], p0_count=0)
        for command, op in (("script_style/script.sh", "review-gate"), ("qa_reviewer/review.sh", "verdict")):
            for request, expected in [(base, 0), (invalid, 1), (dict(invalid, p0_count=-1), 1)]:
                path = write(self.root / "scores.json", request)
                cli = subprocess.run([str(ROOT / "engines" / command), op, "--scores", str(path)],
                                     text=True, capture_output=True)
                self.assertEqual(cli.returncode, expected)
                if request is invalid:
                    self.assertEqual(json.loads(cli.stdout)["total_p0"], 1)

    def test_s04_copyboard_waits_for_success_and_selects_on_failure(self):
        harness = """
const vm = require("node:vm"), assert = require("node:assert/strict");
const source = require("node:fs").readFileSync(0, "utf8");
async function run(mode) {
  let click, selected, requested, resolve, reject;
  const box = {textContent: 'test prompt'};
  const button = {getAttribute: () => '1', textContent: 'initial',
    addEventListener(name, handler) { if (name === 'click') click = handler; }};
  const navigator = {};
  if (mode !== 'missing') navigator.clipboard = {
    writeText(text) {
      requested = text;
      if (mode === 'throw') throw Error('blocked');
      return new Promise((ok, no) => {resolve=ok; reject=no});
    }
  };
  const document = {querySelectorAll: selector => selector === '.copy-btn' ? [button] : [],
    getElementById: id => id === 'prompt-1' ? box : null,
    createRange: () => ({selectNodeContents(node) { this.node=node }})};
  const window = {getSelection: () => ({removeAllRanges(){}, addRange(range) {selected=range.node}})};
  vm.runInNewContext(source, {navigator, document, window, setTimeout(){}, clearTimeout(){}});
  const pending = click();
  if (resolve) {
    assert.equal(requested, box.textContent);
    assert.equal(button.disabled, true);
    assert.notEqual(button.textContent, process.argv[1]);
    if (mode === 'success') resolve(); else reject(Error('permission denied'));
  }
  await pending;
  assert.equal(button.disabled, false);
  assert.equal(button.textContent, process.argv[mode === 'success' ? 1 : 2]);
  assert.equal(selected, mode === 'success' ? undefined : box);
}
(async () => { for (const mode of ['success','missing','rejected','throw']) await run(mode) })()
  .catch(error => { console.error(error); process.exitCode=1; });
"""
        for language in ("zh-CN", "en-US"):
            out = self.root / "copy.html"
            export_asset_copyboard({"language": language, "asset_gap_list": [{"prompt": "test prompt"}]}, out)
            html = out.read_text(encoding="utf-8")
            source, = re.findall(r"<script>(.*?)</script>", html, re.S)
            labels = read(ROOT / f"engines/video_director/presets/i18n/{language}.json")["copyboard"]
            result = subprocess.run(["node", "-e", harness, labels["btn_copied"], labels["btn_copy_manually"]],
                                    input=source, text=True, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)


class ReleaseChecks(Workspace):
    def test_t01_real_community_stage_discovers_and_rejects_new_profiles(self):
        # Execute the exact last stage with a disposable community tree, including its success marker.
        test_script = (ROOT / "scripts/run_all_tests.sh").read_text(encoding="utf-8")
        stage = test_script[test_script.index('echo "=== [15/15]'):]
        self.assertIn("scripts/check_community_profiles.py", stage)
        (self.root / "scripts").symlink_to(ROOT / "scripts", target_is_directory=True)
        community = self.root / "community-profiles"
        community.mkdir()
        shutil.copytree(BLANK, community / BLANK.name)
        new = community / "new-style"
        new.mkdir()

        def run(ok):
            result = subprocess.run(["bash", "-euc", stage], cwd=self.root, capture_output=True, text=True)
            self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
            self.assertEqual("ALL_TESTS_AND_GATES_PASSED" in result.stdout, ok)
            self.assertIn("new-style", result.stdout + result.stderr)
            self.assertIn("[verified] blank-neutral", result.stdout)

        run(False)
        (new / "public").mkdir()
        write(new / "public/profile.json", {})
        run(False)
        shutil.copytree(WARM / "public", new / "public", dirs_exist_ok=True)
        profile = new / "public/profile.json"
        write(profile, dict(read(profile), profile_id="new-style"))
        run(True)
        (new / "private").mkdir()
        run(False)
        (new / "private").rmdir()
        write(new / "public" / RECEIPTS, [])
        run(False)
        (new / "public" / RECEIPTS).unlink()
        (new / "public/growth_roadmap.md").write_text("demo" + chr(64) + "sample.invalid", encoding="utf-8")
        run(False)

    def test_t03_both_install_modes_from_an_unrelated_project(self):
        project = self.root / "working project"
        project.mkdir()
        for package in ("src", "engines"):
            (project / package).mkdir()
            (project / package / "__init__.py").write_text("raise RuntimeError('wrong checkout')\n")
        for mode in ("copy", "link"):
            host = self.root / (mode + " skills")
            args = [str(ROOT / "scripts/install_skills.sh"), "--target", str(host)]
            if mode == "copy":
                args.append("--copy")
            install = subprocess.run(args, cwd=project, capture_output=True, text=True, check=True)
            self.assertIn("[verify]", install.stdout)
            launcher = host / "ocs"
            self.assertTrue(os.access(launcher, os.X_OK))
            daily = subprocess.check_output([str(launcher), "--list"], cwd=project, text=True).splitlines()
            self.assertEqual(daily, ["creator-video-editing"])
            engines = subprocess.check_output([str(launcher), "--engines"], cwd=project, text=True).splitlines()[1:]
            self.assertEqual(set(engines), {p.name for p in (ROOT / "engines").iterdir() if list(p.glob("*.sh"))})
            self.assertTrue({"clone_mentor", "script_style", "growth_retro", "topic_scout"} <= set(engines))
            for name in engines:
                result = subprocess.run([str(launcher), name, "--help"], cwd=project, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, (name, result.stderr))
            profile = mode + " local"
            subprocess.run([str(launcher), "creator-profile-coach", "init", "--target", profile,
                            "--preset", BLANK.name], cwd=project, check=True, capture_output=True)
            self.assertTrue((project / profile / "public/profile.json").is_file())
            self.assertFalse((host / profile).exists())
            result = subprocess.run([str(launcher), "profile_coach", "validate", "--profile", profile],
                                    cwd=project, capture_output=True, text=True, check=True)
            self.assertTrue(json.loads(result.stdout)["ok"])
            self.assertEqual(subprocess.run([str(launcher), "../unknown"], cwd=project, capture_output=True).returncode, 2)
            launcher.write_text("custom launcher\n")
            self.assertNotEqual(subprocess.run(args, cwd=project, capture_output=True).returncode, 0)
            self.assertEqual(launcher.read_text(), "custom launcher\n")
            subprocess.run(args + ["--replace"], cwd=project, capture_output=True, check=True)
            self.assertEqual(next(host.glob(".ocs-backup-*/ocs")).read_text(), "custom launcher\n")


if __name__ == "__main__":
    unittest.main()
