"""Unit & security regression tests for engines/growth_retro (zero personal data)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = PROJECT_ROOT.parent.parent
for p in (str(PROJECT_ROOT), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.diagnose import diagnose_snapshot, render_diagnosis_markdown, run_diagnose
from src.evolve import analyze_script_diff, run_evolve
from src.guide import build_guide, parse_platforms_arg
from src.ingest import ingest_metrics, load_snapshot
from src.patcher import apply_patch
from src.security_lint import scan_directory, scan_python_source


class TestCreatorGrowthRetro(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="retro_test_")
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_01_security_lint_engine_clean(self) -> None:
        report = scan_directory(PROJECT_ROOT)
        self.assertTrue(report["ok"], f"Security violations found: {report['violations']}")
        self.assertEqual(report["violation_count"], 0)
        self.assertGreaterEqual(report["scanned_python_files"], 8)

    def test_02_security_lint_blocks_all_24_bypass_vectors(self) -> None:
        bad_cases = [
            f"im{'port'} req{'uests'}\n",
            f"fr{'om'} play{'wright'}.sync_api im{'port'} sync_playwright\n",
            f"im{'port'} sel{'enium'}\n",
            f"fr{'om'} urll{'ib'}.req{'uest'} im{'port'} urlopen\n",
            f"im{'port'} yt_{'dlp'}\n",
            f"im{'port'} http{'x'}\n",
            f"im{'port'} aio{'http'}\n",
            f"im{'port'} browser_{'cookie3'}\n",
            f"m = __imp{'ort__'}('req' + 'uests')\n",
            f"__imp{'ort__'}('url' + 'lib.request')\n",
            f"im{'port'} import{'lib'}\n",
            f"im{'port'} c{'types'}\n",
            f"im{'port'} web{'browser'}\n",
            f"im{'port'} xml{'rpc'}.client\n",
            f"ev{'al'}('1+1')\n",
            f"ex{'ec'}('x=1')\n",
            f"com{'pile'}('1', 'a', 'exec')\n",
            "im" + "port os as o\no.sys" + "tem('echo hi')\n",
            "fr" + "om os im" + "port sys" + "tem as run_cmd\nrun_cmd('echo hi')\n",
            "im" + "port os\nos.ex" + "ecvp('ls', ['ls'])\n",
            "im" + "port os\nos.sp" + "awnl(0, 'ls', 'ls')\n",
            "im" + "port os\nos.posix_" + "spawn('ls', ['ls'], {})\n",
            "fr" + "om built" + "ins im" + "port ev" + "al as e\ne('1')\n",
            "im" + "port sub" + "process\n",
        ]
        self.assertEqual(len(bad_cases), 24)
        for snippet in bad_cases:
            violations = scan_python_source(snippet, "bad.py", is_src=True)
            self.assertGreater(len(violations), 0, f"Should have caught: {snippet!r}")
        dyn_literal = "import importlib\nimportlib.import_module('req" + "uests')\n"
        self.assertGreater(len(scan_python_source(dyn_literal, "dyn.py", is_src=False)), 0)

    def test_03_guide_md_and_json(self) -> None:
        plats = parse_platforms_arg("bilibili,xiaohongshu,douyin")
        self.assertEqual(plats, ["bilibili", "xiaohongshu", "douyin"])
        md = build_guide(plats, fmt="md")
        self.assertIsInstance(md, str)
        self.assertIn("BYOD", md)
        js = build_guide(parse_platforms_arg("all"), fmt="json")
        self.assertIsInstance(js, dict)
        self.assertEqual(
            set(js["platforms"].keys()),
            {"bilibili", "douyin", "xiaohongshu", "wechat_channels", "youtube"},
        )

    def test_04_ingest_compact_json_and_template(self) -> None:
        hub = self.tmp / "hub"
        tpl = PROJECT_ROOT / "templates" / "quick_input_template.json"
        res = ingest_metrics(hub, tpl, capture_id="2026-12-24_r1")
        self.assertTrue(res["ok"])
        self.assertEqual(res["total_records"], 2)
        self.assertFalse(res["had_previous_snapshot"])
        self.assertTrue((hub / "snapshots" / "2026-12-24_r1.json").exists())
        self.assertTrue((hub / "latest" / "summary.json").exists())

    def test_05_ingest_csv_partial_upsert_and_delta(self) -> None:
        hub = self.tmp / "hub"
        ingest_metrics(hub, PROJECT_ROOT / "templates" / "quick_input_template.json", capture_id="r1")

        csv_round2 = self.tmp / "round2.csv"
        csv_round2.write_text(
            "work_key,platform,platform_id,title,duration_sec,aspect,views,likes,favorites,comments,new_followers\n"
            "ep01-local-workflow,bilibili,demo_bili_0001,AI 本地工作流 5 步搭建实测,420,16:9,1550,45,78,12,20\n",
            encoding="utf-8",
        )
        res2 = ingest_metrics(hub, csv_round2, capture_id="r2")
        self.assertTrue(res2["had_previous_snapshot"])
        self.assertEqual(res2["total_records"], 2)

        latest = load_snapshot(hub / "latest" / "summary.json")
        b_rec = next(
            r for w in latest["works_cross_platform"] if w["work_key"] == "ep01-local-workflow"
            for r in w["records"] if r["platform"] == "bilibili"
        )
        self.assertEqual(b_rec["delta_since_prev"]["views"], 350)
        self.assertEqual(b_rec["metrics"]["avg_watch_pct"], 35.7)
        self.assertEqual(b_rec["cover_style"], "high_contrast_object_keyword")
        self.assertIsNone(b_rec["delta_since_prev"].get("avg_watch_pct"))

    def test_06_ingest_no_cross_version_delta_mismatch(self) -> None:
        hub = self.tmp / "hub_sep"
        r1 = self.tmp / "r1.json"
        r1.write_text(
            json.dumps({"records": [{"work_key": "wk1", "platform": "bilibili", "platform_id": "demo_old_1", "duration_sec": 400, "aspect": "16:9", "views": 1000}]}),
            encoding="utf-8",
        )
        ingest_metrics(hub, r1, capture_id="sep1")

        r2 = self.tmp / "r2.json"
        r2.write_text(
            json.dumps({"records": [{"work_key": "wk1", "platform": "bilibili", "duration_sec": 400, "aspect": "16:9", "views": 50}]}),
            encoding="utf-8",
        )
        ingest_metrics(hub, r2, capture_id="sep2")
        snap = load_snapshot(hub / "latest" / "summary.json")
        recs = [r for r in snap["works_cross_platform"][0]["records"] if r["platform"] == "bilibili"]
        self.assertEqual(len(recs), 2)
        new_rec = next(r for r in recs if not r.get("platform_id"))
        self.assertIsNone(new_rec["delta_since_prev"]["views"])

    def test_07_unique_snapshot_no_overwrite(self) -> None:
        hub = self.tmp / "hub"
        tpl = PROJECT_ROOT / "templates" / "quick_input_template.csv"
        r1 = ingest_metrics(hub, tpl, capture_id="dup_cap")
        r2 = ingest_metrics(hub, tpl, capture_id="dup_cap")
        self.assertNotEqual(r1["snapshot_path"], r2["snapshot_path"])

    def test_08_ingest_validation_errors(self) -> None:
        hub = self.tmp / "hub"
        bad_plat = self.tmp / "bad_plat.json"
        bad_plat.write_text(json.dumps({"work_key": "x", "platform": "Bad Platform!", "views": 10}), encoding="utf-8")
        with self.assertRaises(ValueError):
            ingest_metrics(hub, bad_plat)

        # Generic lowercase platform slugs (e.g. tiktok) must be accepted cleanly
        good_tiktok = self.tmp / "good_tiktok.json"
        good_tiktok.write_text(json.dumps({"work_key": "x", "platform": "tiktok", "views": 100}), encoding="utf-8")
        ok_res = ingest_metrics(hub, good_tiktok, capture_id="tk_ok")
        self.assertTrue(ok_res["ok"])

        bad_neg = self.tmp / "bad_neg.json"
        bad_neg.write_text(json.dumps({"work_key": "x", "platform": "bilibili", "views": -5}), encoding="utf-8")
        with self.assertRaises(ValueError):
            ingest_metrics(hub, bad_neg)

        bad_pct = self.tmp / "bad_pct.json"
        bad_pct.write_text(json.dumps({"work_key": "x", "platform": "douyin", "bounce_2s_pct": 120}), encoding="utf-8")
        with self.assertRaises(ValueError):
            ingest_metrics(hub, bad_pct)

    def test_09_diagnose_keywords_and_ctr_missing_denom(self) -> None:
        snap = {
            "schema_version": "1.0",
            "capture_id": "t9",
            "captured_at": "2026-12-24T10:00:00+08:00",
            "platforms_status": {},
            "works_cross_platform": [
                {
                    "work_key": "kw-test",
                    "canonical_title": "测试视频",
                    "topic_tags": ["AI"],
                    "records": [
                        {
                            "platform": "bilibili",
                            "title": "做了一个小工具分享",
                            "duration_sec": 360,
                            "aspect": "16:9",
                            "metrics": {"views": 120, "impressions": 200, "likes": 3, "favorites": 1},
                        },
                        {
                            "platform": "xiaohongshu",
                            "duration_sec": 150,
                            "aspect": "3:4",
                            "metrics": {"impressions": 50, "views": 2, "cover_ctr_pct": 2.0, "likes": 0, "favorites": 0},
                        },
                    ],
                }
            ],
        }
        diag = diagnose_snapshot(snap, required_keywords=["AI", "工作流"])
        codes = {f["code"] for f in diag["findings"]}
        self.assertIn("D_COLD_START_STALL", codes)
        self.assertIn("D_MISSING_HOT_KEYWORDS", codes)
        self.assertIn("D_CTR_SAMPLE_MISSING", codes)
        self.assertNotIn("D_LOW_COVER_CTR", codes)

    def test_10_diagnose_full_funnel_and_duration_compare(self) -> None:
        hub = self.tmp / "hub"
        ingest_metrics(hub, PROJECT_ROOT / "templates" / "quick_input_template.json", capture_id="d10")
        diag = run_diagnose(hub)
        codes = {f["code"] for f in diag["findings"]}
        for expected in ("D_LOW_COVER_CTR", "D_WEAK_THUMBNAIL_STYLE", "D_HIGH_EARLY_BOUNCE", "D_SLOW_HOOK_PATTERN", "D_PROMOTION_REJECTED"):
            self.assertIn(expected, codes)
        self.assertIn("跨平台分诊矩阵", render_diagnosis_markdown(diag))

    def test_11_script_diff_and_roadmap_readonly_idempotent(self) -> None:
        draft = "# 开场\n【切特写】 00:00-00:05 哈喽大家好，在这样的场景下，进行一个详细背景介绍。"
        final = "# 开场\n【切全屏】 00:00-00:03 咱直接看结果，三步照抄就行。"
        diff = analyze_script_diff(draft, final)
        self.assertGreater(diff["changed_blocks"], 0)
        for p in diff["removed_phrases"] + diff["added_phrases"]:
            self.assertLessEqual(len(p), 12)

        hub = self.tmp / "hub"
        ingest_metrics(hub, PROJECT_ROOT / "templates" / "quick_input_template.json", capture_id="hist_r1")
        diag_fp = self.tmp / "d1.json"
        run_diagnose(hub, out_json=diag_fp)

        ext_rm = self.tmp / "profile_pub" / "growth_roadmap.md"
        ext_rm.parent.mkdir(parents=True)
        seed = "# 爆款自循环迭代路谱（Growth Roadmap）\n\n## 四、历史迭代日志\n\n### 迭代记录 · `hist_seed`（2026-12-20）\n- 种子。\n"
        ext_rm.write_text(seed, encoding="utf-8")

        out_dir = self.tmp / "evo"
        res1 = run_evolve(diag_fp, out_dir, roadmap_path=ext_rm)
        self.assertEqual(ext_rm.read_text(encoding="utf-8"), seed)
        self.assertIn("hist_seed", Path(res1["roadmap_path"]).read_text(encoding="utf-8"))

        res2 = run_evolve(diag_fp, out_dir)
        self.assertEqual(Path(res2["roadmap_path"]).read_text(encoding="utf-8").count("### 迭代记录 · `hist_r1`"), 1)

    def test_12_apply_patch_security_blocks(self) -> None:
        pub = self.tmp / "public"
        pub.mkdir()
        priv = self.tmp / "private"
        priv.mkdir()

        def make_patch(change: dict) -> Path:
            p = self.tmp / "bad_patch.json"
            p.write_text(
                json.dumps({
                    "schema_version": "1.0",
                    "patch_id": "p_bad",
                    "generated_at": "2026-12-24T12:00:00+08:00",
                    "requires_user_approval": True,
                    "summary": "bad",
                    "changes": [change],
                }),
                encoding="utf-8",
            )
            return p

        ok_patch = make_patch({"id": "C01", "target_file": "style_dna.json", "json_path": "a", "op": "set", "after": "ok", "confidence": "low", "evidence": [], "rationale": "x"})
        with self.assertRaisesRegex(ValueError, "private directory"):
            apply_patch(ok_patch, priv, confirm=True)
        with self.assertRaisesRegex(ValueError, "Unknown patch change ID"):
            apply_patch(ok_patch, pub, confirm=True, selected_ids=["C99"])
        self.assertEqual(list(pub.glob(".backup_*")), [])

        trav = make_patch({"id": "C01", "target_file": "../private/style_dna.json", "json_path": "a", "op": "set", "after": "x", "confidence": "low", "evidence": [], "rationale": "x"})
        with self.assertRaisesRegex(ValueError, "Path traversal|private"):
            apply_patch(trav, pub, confirm=True)

        media = make_patch({"id": "C01", "target_file": "brand_visual.json", "json_path": "ref", "op": "set", "after": "https://x.invalid/w.safetensors?dl=1", "confidence": "low", "evidence": [], "rationale": "x"})
        with self.assertRaisesRegex(ValueError, "binary/media/weight"):
            apply_patch(media, pub, confirm=True)

        pii = make_patch({"id": "C01", "target_file": "style_dna.json", "json_path": "meta", "op": "merge_dict", "after": {"api_key": "demo"}, "confidence": "low", "evidence": [], "rationale": "x"})
        with self.assertRaisesRegex(ValueError, "privacy key"):
            apply_patch(pii, pub, confirm=True)

        (pub / "style_dna.json").write_text("{}\n", encoding="utf-8")
        link = pub / "channel_dna.json"
        link.symlink_to(pub / "style_dna.json")
        sym = make_patch({"id": "C01", "target_file": "channel_dna.json", "json_path": "a", "op": "set", "after": "x", "confidence": "low", "evidence": [], "rationale": "x"})
        with self.assertRaisesRegex(ValueError, "Symlink target forbidden"):
            apply_patch(sym, pub, confirm=True)

    def test_13_retro_sh_cli_help_and_security_check(self) -> None:
        retro_sh = PROJECT_ROOT / "retro.sh"
        self.assertTrue(os.access(retro_sh, os.X_OK))
        out = subprocess.run([str(retro_sh), "--help"], capture_output=True, text=True, check=True)
        for cmd in ("guide", "ingest", "diagnose", "evolve", "apply-patch", "security-check"):
            self.assertIn(cmd, out.stdout)
        sec = subprocess.run([str(retro_sh), "security-check"], capture_output=True, text=True, check=True)
        self.assertTrue(json.loads(sec.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
