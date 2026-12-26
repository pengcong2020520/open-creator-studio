"""Unit tests for creator-qa-reviewer: DNA rubric divergence, E_DNA_DRIFT guard & 3-round breaker."""
from __future__ import annotations

import sys
import tempfile
import unittest

from tests.media_fixtures import attach_media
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

            sl_warm = attach_media(build_plan(self.warm, sp)["shotlist"], Path(tmp))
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
            {"reviews": [{"reviewer": "r1", "total_score": 86, "p0_count": 0, "issues": ["fix hook"]}]},
            round_num=2,
        )
        self.assertFalse(v_repair["ok"])
        self.assertEqual(v_repair["verdict"], "REPAIR_REQUIRED")
        self.assertFalse(v_repair["p0_veto"])
        self.assertIsNotNone(v_repair["repair_ticket"])

        # Any P0 item MUST force REJECT even with a 99/100 score on any round!
        v_reject_r1 = evaluate_verdict(
            {"reviews": [{"reviewer": "r1", "total_score": 99, "p0_count": 1, "issues": ["0 real media"]}]},
            round_num=1,
        )
        self.assertFalse(v_reject_r1["ok"])
        self.assertEqual(v_reject_r1["verdict"], "REJECT")
        self.assertTrue(v_reject_r1["p0_veto"])
        self.assertEqual(v_reject_r1["repair_ticket"]["verdict"], "REJECT")

        v_reject_r3 = evaluate_verdict(
            {"reviews": [{"reviewer": "r1", "total_score": 97, "p0_count": 1, "issues": ["single text-card monotony"]}]},
            round_num=3,
        )
        self.assertFalse(v_reject_r3["ok"])
        self.assertEqual(v_reject_r3["verdict"], "REJECT")
        self.assertTrue(v_reject_r3["p0_veto"])

        v_esc = evaluate_verdict(
            {"reviews": [{"reviewer": "r1", "total_score": 88, "p0_count": 0, "issues": ["still flat"]}]},
            round_num=3,
        )
        self.assertFalse(v_esc["ok"])
        self.assertEqual(v_esc["verdict"], "ESCALATE_TO_OWNER")

    def test_v12_dual_preset_contrasting_dna_verdicts_on_identical_artifacts(self) -> None:
        """Identical artifact set yields opposite DNA-aligned verdicts between warm-paper and geek-dark presets."""
        # 1. Rubrics expose contrasting v1.2 card/zoom/evidence rules
        rw = build_rubric(self.warm, stage="all")["rubric"]
        rd = build_rubric(self.dark, stage="all")["rubric"]
        self.assertTrue(rw["forbid_left_accent_stripe"])
        self.assertFalse(rd["forbid_left_accent_stripe"])
        self.assertAlmostEqual(rw["max_zoom_scale"], 1.15)
        self.assertAlmostEqual(rd["max_zoom_scale"], 1.35)
        self.assertTrue(rw["require_4d_source_evidence"])
        self.assertFalse(rd["require_4d_source_evidence"])

        # 2. Same source_gates_report (borderLeft=2, zoom=1.28), cover_spec (wireframe=True, 15 chars),
        #    and partial evidence_bundle -> FAILS warm-paper DNA, PASSES geek-dark DNA!
        shared_source_gates = {
            "gate_3b": {"passed": True, "border_left_hits_count": 2, "thin_stripe_div_hits_count": 0},
            "gate_3c": {"passed": True, "observed_max_scale": 1.28, "object_fit_cover_count": 0},
        }
        shared_cover = {
            "headline": "三款模型延迟吞吐实测数据对比",  # 14 chars: >12 (warm), <=16 (dark)
            "has_face": False,
            "has_wireframe": True,
            "text_layers": 3,
        }
        partial_evidence = {"code_diff": "ok", "gates_report": "ok"}  # missing skill_tests & invocation_trace

        rep_warm = audit_dna_alignment(
            self.warm,
            source_gates_report=shared_source_gates,
            cover_spec=shared_cover,
            evidence_bundle=partial_evidence,
            vertical_subtitle_spec={"source_mode": "shared_srt_restyle", "safe_bottom_min_pct": 25.0, "safe_right_max_pct": 85.0},
            avatar_plan={"segments": [{"id": "AV_01", "role": "round_corner", "aspect_distortion": 0.12}], "alphamerge_before_setpts": False},
        )
        self.assertFalse(rep_warm["ok"])
        w_fields = {d["field"] for d in rep_warm["drifts"]}
        for exp in (
            "card_surface_style.forbid_left_accent_stripe",
            "layout_grammar.max_zoom_scale",
            "cover_policy.forbid_wireframe_and_crosshair",
            "cover_policy.max_headline_chars",
            "qa_and_delivery_policy.require_4d_source_evidence",
            "vertical_subtitle_policy.source_mode",
            "vertical_subtitle_policy.safe_bottom_min_pct",
            "segments.AV_01.aspect_distortion",
            "avatar_crop_policy.alphamerge_at_t0_before_setpts",
        ):
            self.assertIn(exp, w_fields, f"Missing {exp} in {w_fields}")

        # Identical source_gates + cover + partial evidence PASSES geek-dark DNA (no homogenization!)
        rep_dark = audit_dna_alignment(
            self.dark,
            source_gates_report=shared_source_gates,
            cover_spec=shared_cover,
            evidence_bundle=partial_evidence,
            vertical_subtitle_spec={"source_mode": "shared_srt_restyle", "safe_bottom_min_pct": 28.0, "safe_right_max_pct": 84.0},
        )
        self.assertTrue(rep_dark["ok"], rep_dark)

    def test_v122_real_media_bespoke_p0_veto_and_blank_neutral_opt_in(self) -> None:
        blank = REPO_ROOT / "community-profiles" / "blank-neutral"

        # 1. build_rubric exposes visual_authenticity_policy & bespoke_motion_policy + criteria in director & editing
        rw = build_rubric(self.warm, stage="all")["rubric"]
        rb = build_rubric(blank, stage="all")["rubric"]
        self.assertEqual(rw["visual_authenticity_policy"]["min_real_media_duration_ratio"], 0.55)
        self.assertEqual(rw["bespoke_motion_policy"]["max_saas_text_card_ratio"], 0.2)
        self.assertEqual(rb["visual_authenticity_policy"], {})
        self.assertEqual(rb["bespoke_motion_policy"], {})
        for st in ("director", "editing"):
            keys = {c["key"] for c in rw["rubrics"][st]["criteria"]}
            self.assertIn("real_media_evidence_coverage", keys)
            self.assertIn("visual_medium_diversity_and_bespoke_motion", keys)

        # 2. Zero real media + all SaaS text cards + unfulfilled P0 gap + blank brief -> P0 REJECT on warm-paper
        bad_shotlist = {
            "theme": {"polarity": "light", "palette": {"bg": "#FAF7F2"}},
            "motion_fx_profile": {
                "fx_family": "editorial_paper_glide",
                "transition_style": "soft_cross_dissolve",
                "bgm_energy": "warm_lo_fi",
            },
            "narrative_logic": {"reasoning_pattern": "conversational_step_by_step"},
            "fx_ratio": 0.38,
            "asset_gap_list": [
                {"gap_id": "G01", "shot_id": "S01", "priority": "P0", "gap_type": "ai_video_generation", "status": "pending"}
            ],
            "shots": [
                {
                    "shot_id": f"S0{i}",
                    "duration_sec": 4.0,
                    "visual_kind": "motion_card",
                    "visual_medium": "saas_text_card",
                    "avatar_role": "none",
                    "bespoke_motion_brief": "",
                }
                for i in range(1, 5)
            ],
        }
        bad_audit = audit_dna_alignment(self.warm, shotlist=bad_shotlist)
        self.assertFalse(bad_audit["ok"])
        self.assertEqual(bad_audit["verdict"], "REJECT")
        self.assertGreaterEqual(bad_audit["p0_count"], 5)
        p0_codes = {d["code"] for d in bad_audit["drifts"] if d.get("severity") == "P0"}
        for exp in (
            "E_MISSING_REQUIRED_REAL_MEDIA",
            "E_UNFULFILLED_P0_ASSET_GAP",
            "E_SINGLE_TEMPLATE_MONOTONY",
            "E_CONSECUTIVE_SAME_MEDIUM",
            "E_MISSING_BESPOKE_MOTION_BRIEF",
        ):
            self.assertIn(exp, p0_codes, f"Missing {exp} in {p0_codes}")

        # 3. Feeding P0 dna_audit into evaluate_verdict forces REJECT even if reviewers scored 98/100 with p0_count=0!
        high_score_verdict = evaluate_verdict(
            {"reviews": [{"reviewer": "r1", "total_score": 98, "p0_count": 0}, {"reviewer": "r2", "total_score": 97, "p0_count": 0}]},
            round_num=1,
            profile_dir=self.warm,
            dna_audit=bad_audit,
        )
        self.assertFalse(high_score_verdict["ok"])
        self.assertEqual(high_score_verdict["verdict"], "REJECT")
        self.assertTrue(high_score_verdict["p0_veto"])
        self.assertGreaterEqual(high_score_verdict["total_p0"], 5)

        # 4. Also catches P0 violations coming from source_gates_report directly
        sg_audit = audit_dna_alignment(
            self.warm,
            source_gates_report={
                "real_media_ratio": 0.10,
                "unfulfilled_p0_asset_gaps": ["G01"],
                "saas_text_card_ratio": 0.85,
                "max_single_visual_medium_ratio": 0.85,
                "distinct_visual_media_count": 1,
                "max_consecutive_same_medium": 4,
                "missing_bespoke_brief_shots": ["S01", "S02"],
            },
        )
        self.assertFalse(sg_audit["ok"])
        self.assertEqual(sg_audit["verdict"], "REJECT")
        self.assertGreaterEqual(sg_audit["p0_count"], 5)

        # 5. Opt-In by Presence: blank-neutral does NOT trigger P0 checks on the same monotonous payload
        blank_sl = {
            "theme": {"polarity": "light", "palette": {"bg": "#FFFFFF"}},
            "asset_gap_list": bad_shotlist["asset_gap_list"],
            "shots": bad_shotlist["shots"],
        }
        blank_audit = audit_dna_alignment(blank, shotlist=blank_sl)
        self.assertTrue(blank_audit["ok"], blank_audit)
        self.assertEqual(blank_audit["verdict"], "PASS")
        self.assertEqual(blank_audit["p0_count"], 0)

        # 6. Compliant multi-medium real-media shotlist with fulfilled P0 gaps passes cleanly
        good_shotlist = dict(
            bad_shotlist,
            asset_gap_list=[
                {"gap_id": "G01", "shot_id": "S01", "priority": "P0", "gap_type": "ai_video_generation", "status": "fulfilled", "resolved_path": "s01.mp4"}
            ],
            shots=[
                {"shot_id": "S01", "duration_sec": 4.0, "visual_kind": "motion_card", "visual_medium": "real_ai_video", "avatar_role": "none", "bespoke_motion_brief": "Full-bleed generated video clip"},
                {"shot_id": "S02", "duration_sec": 4.0, "visual_kind": "before_after", "visual_medium": "real_before_after_media", "avatar_role": "none", "bespoke_motion_brief": "Full-travel real comparison slider"},
                {"shot_id": "S03", "duration_sec": 4.0, "visual_kind": "screencast", "visual_medium": "real_screencast", "avatar_role": "none", "bespoke_motion_brief": "Live browser tool walkthrough"},
                {"shot_id": "S04", "duration_sec": 4.0, "visual_kind": "motion_card", "visual_medium": "filmstrip_relay", "avatar_role": "none", "bespoke_motion_brief": "Physical filmstrip last-frame handoff"},
            ],
        )
        with tempfile.TemporaryDirectory() as tmp:
            attach_media(good_shotlist, Path(tmp))
            evidence = dict(code_diff="diff", gates_report="pass", skill_tests="pass", invocation_trace="completed")
            good_audit = audit_dna_alignment(self.warm, shotlist=good_shotlist, evidence_bundle=evidence)
        self.assertTrue(good_audit["ok"], good_audit)
        self.assertEqual(good_audit["verdict"], "PASS")
        self.assertEqual(good_audit["p0_count"], 0)
        good_verdict = evaluate_verdict(
            {"reviews": [{"reviewer": "r1", "total_score": 95}, {"reviewer": "r2", "total_score": 96}]},
            round_num=1,
            profile_dir=self.warm,
            dna_audit=good_audit,
        )
        self.assertTrue(good_verdict["ok"])
        self.assertEqual(good_verdict["verdict"], "PASS")


if __name__ == "__main__":
    unittest.main(verbosity=2)
