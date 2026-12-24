"""Unit tests for creator-qa-reviewer: DNA rubric divergence, E_DNA_DRIFT guard & 3-round breaker."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.qa_reviewer.src.reviewer import audit_dna_alignment, build_rubric, evaluate_verdict
from engines.video_director.src.director import build_plan
from engines.video_editing.src.editing import build_fx_plan


class TestQAReviewer(unittest.TestCase):
    def setUp(self) -> None:
        self.warm = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        self.dark = REPO_ROOT / "community-profiles" / "geek-dark-minimal"
        self.script_lines = "\n".join([
            "直接看结果：同一套流程两种风格输出完全不同。",
            "先看步骤一，搭建公私双层档案目录。",
            "对比两组数据指标，差距出现在第三个场景。",
            "注意这个参数坑，避免触发边界报错。",
            "实操跑一遍终端命令，查看完整门禁输出。",
            "最后用一页检查单收束，方便复查。",
        ])

    def test_rubrics_diverge_deeply_between_two_dna_presets(self) -> None:
        rw = build_rubric(self.warm, stage="all")["rubric"]
        rd = build_rubric(self.dark, stage="all")["rubric"]

        self.assertNotEqual(rw["fx_family"], rd["fx_family"])
        self.assertNotEqual(rw["bgm_energy"], rd["bgm_energy"])
        self.assertNotEqual(rw["reasoning_pattern"], rd["reasoning_pattern"])
        self.assertNotEqual(rw["avatar_mode"], rd["avatar_mode"])
        self.assertNotEqual(rw["polarity"], rd["polarity"])
        self.assertNotEqual(
            rw["rubrics"]["director"]["fx_density_ratio"],
            rd["rubrics"]["director"]["fx_density_ratio"],
        )

    def test_audit_dna_passes_matching_profile_and_blocks_cross_profile_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "script.md"
            sp.write_text(self.script_lines, encoding="utf-8")

            sl_warm = build_plan(self.warm, sp)["shotlist"]
            fx_warm = build_fx_plan(self.warm, sl_warm)["plan"]

            # Warm artifacts audited against warm DNA -> PASS
            ok_rep = audit_dna_alignment(self.warm, shotlist=sl_warm, fx_plan=fx_warm)
            self.assertTrue(ok_rep["ok"], ok_rep)
            self.assertEqual(ok_rep["drift_count"], 0)

            # Warm artifacts audited against dark DNA -> MUST trigger E_DNA_DRIFT!
            bad_rep = audit_dna_alignment(self.dark, shotlist=sl_warm, fx_plan=fx_warm)
            self.assertFalse(bad_rep["ok"])
            self.assertGreaterEqual(bad_rep["drift_count"], 4)
            codes = {d["code"] for d in bad_rep["drifts"]}
            self.assertEqual(codes, {"E_DNA_DRIFT"})
            fields = {d["field"] for d in bad_rep["drifts"]}
            self.assertIn("theme.polarity", fields)
            self.assertIn("motion_fx_profile.fx_family", fields)
            self.assertIn("fx_ratio", fields)

    def test_audit_dna_blocks_avatar_in_none_mode_and_double_caption(self) -> None:
        rep = audit_dna_alignment(
            self.dark,
            avatar_plan={"segments": [{"id": "AV_01"}], "budget_summary": {"actual_ratio": 0.08}},
            subtitle_qa={"ok": False, "single_track_only": False, "char_range_rule": [6, 14]},
            cover_spec={"has_face": True},
        )
        self.assertFalse(rep["ok"])
        fields = {d["field"] for d in rep["drifts"]}
        self.assertIn("segments", fields)
        self.assertIn("subtitle_qa.single_track_only", fields)
        self.assertIn("cover_spec.has_face", fields)

    def test_audit_dna_blocks_empty_artifacts_missing_fields_and_circle_only_violations(self) -> None:
        # Empty artifact call must fail loudly with E_NO_ARTIFACTS_PROVIDED
        empty_rep = audit_dna_alignment(self.warm)
        self.assertFalse(empty_rep["ok"])
        self.assertEqual(empty_rep["drifts"][0]["code"], "E_NO_ARTIFACTS_PROVIDED")

        # Missing DNA fields inside shotlist / fx_plan must raise E_DNA_DRIFT instead of passing silently
        miss_rep = audit_dna_alignment(
            self.warm,
            shotlist={"shots": [{"shot_id": "S01", "avatar_role": "silent_listen"}]},
            fx_plan={"shot_count": 1},
        )
        self.assertFalse(miss_rep["ok"])
        miss_fields = {d["field"] for d in miss_rep["drifts"]}
        self.assertIn("theme.polarity", miss_fields)
        self.assertIn("motion_fx_profile.fx_family", miss_fields)
        self.assertIn("fx_plan.fx_family", miss_fields)
        self.assertIn("shots.S01.avatar_role", miss_fields)

        # circle_only mode rejects full_open in avatar_plan
        with tempfile.TemporaryDirectory() as tmp:
            import json, shutil
            cp = Path(tmp) / "p"
            shutil.copytree(self.warm, cp)
            eg_p = cp / "public/edit_grammar.json"
            eg = json.loads(eg_p.read_text(encoding="utf-8"))
            eg["avatar_policy"]["mode"] = "circle_only"
            eg_p.write_text(json.dumps(eg, ensure_ascii=False, indent=2), encoding="utf-8")
            co_rep = audit_dna_alignment(cp, avatar_plan={"segments": [{"id": "AV_01", "role": "full_open"}]})
            self.assertFalse(co_rep["ok"])
            self.assertTrue(any("full_open" in d["detail"] for d in co_rep["drifts"]))

    def test_verdict_pass_repair_and_circuit_breaker(self) -> None:
        v_pass = evaluate_verdict(
            {"reviews": [{"reviewer": "r1", "total_score": 94, "p0_count": 0}, {"reviewer": "r2", "total_score": 92, "p0_count": 0}]},
            round_num=1,
        )
        self.assertTrue(v_pass["ok"])
        self.assertEqual(v_pass["verdict"], "PASS")
        self.assertIsNone(v_pass["repair_ticket"])

        v_repair = evaluate_verdict(
            {"reviews": [{"reviewer": "r1", "total_score": 86, "p0_count": 1, "issues": ["fix hook"]}]},
            round_num=2,
        )
        self.assertFalse(v_repair["ok"])
        self.assertEqual(v_repair["verdict"], "REPAIR_REQUIRED")
        self.assertIsNotNone(v_repair["repair_ticket"])

        v_esc = evaluate_verdict(
            {"reviews": [{"reviewer": "r1", "total_score": 88, "p0_count": 0, "issues": ["still flat"]}]},
            round_num=3,
        )
        self.assertFalse(v_esc["ok"])
        self.assertEqual(v_esc["verdict"], "ESCALATE_TO_OWNER")


if __name__ == "__main__":
    unittest.main(verbosity=2)
