"""Phase 3 E2E test: 10-Skill DNA divergence + two-generation closed-loop viral-gene evolution."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.growth_retro.src.evolve import run_evolve
from engines.growth_retro.src.patcher import apply_patch
from engines.profile_coach.src.validator import validate_profile
from engines.qa_reviewer.src.reviewer import audit_dna_alignment, build_rubric
from engines.script_style.src.retriever import retrieve_style_anchors
from engines.script_style.src.review_gate import build_review_rubric
from engines.topic_scout.src.scoring import score_candidates
from engines.video_director.src.director import build_plan
from engines.video_editing.src.editing import build_fx_plan, build_master_plan, build_theme_tokens


SAMPLE_SCRIPT = "\n".join([
    "直接看结果：同一套流程两种风格输出完全不同。",
    "步骤一，把配置文件拆成公私两层。",
    "对比两组实测指标，差距出现在第三个场景。",
    "注意这个参数坑，避免触发边界报错。",
    "实操跑一遍终端命令，查看完整门禁输出。",
    "再看一步，按作者 DNA 切换动效节奏。",
    "补上精简字幕校验，保护英文词间空格。",
    "最后用一页检查单收束，方便复查。",
])


class TestPhase3TenSkillDNAE2E(unittest.TestCase):
    def setUp(self) -> None:
        self.warm = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        self.dark = REPO_ROOT / "community-profiles" / "geek-dark-minimal"

    def test_all_10_skills_diverge_on_two_presets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            sp = td / "script.md"
            sp.write_text(SAMPLE_SCRIPT, encoding="utf-8")

            cand_path = td / "cands.json"
            cand_path.write_text(json.dumps([
                {"id": "c1", "title": "AI 自动化工作流实测", "summary": "可复现步骤", "pain_point": "反复试错", "keywords": ["AI", "工作流"], "heat_score": 80, "outlier_ratio": 2.2, "age_days": 2},
                {"id": "c2", "title": "Benchmark 延迟吞吐横评", "summary": "控制变量压测", "pain_point": "选型难", "keywords": ["Benchmark", "实测"], "heat_score": 80, "outlier_ratio": 2.2, "age_days": 2},
            ], ensure_ascii=False), encoding="utf-8")

            # Validate both upgraded community presets against creator-dna/v1 schemas
            self.assertTrue(validate_profile(self.warm)["ok"])
            self.assertTrue(validate_profile(self.dark)["ok"])

            # Topic scout + script style divergence
            tw = score_candidates(self.warm, cand_path)["pool"]
            td_dark = score_candidates(self.dark, cand_path)["pool"]
            self.assertNotEqual(tw["topics"][0]["topic_id"], td_dark["topics"][0]["topic_id"])

            rw = retrieve_style_anchors(self.warm, "开场钩子", top_k=3)
            rd = retrieve_style_anchors(self.dark, "开场钩子", top_k=3)
            self.assertNotEqual(rw["narrative_logic"]["reasoning_pattern"], rd["narrative_logic"]["reasoning_pattern"])

            # Director + editing FX plan + theme tokens + master plan divergence
            sl_w = build_plan(self.warm, sp)["shotlist"]
            sl_d = build_plan(self.dark, sp)["shotlist"]
            fx_w = build_fx_plan(self.warm, sl_w)["plan"]
            fx_d = build_fx_plan(self.dark, sl_d)["plan"]

            self.assertNotEqual(fx_w["fx_family"], fx_d["fx_family"])
            self.assertLess(fx_w["actual_fx_ratio"], fx_d["actual_fx_ratio"])
            self.assertNotEqual(fx_w["highlight_style"], fx_d["highlight_style"])
            self.assertNotEqual(fx_w["transition_style"], fx_d["transition_style"])
            self.assertNotEqual(fx_w["subtitle_motion"], fx_d["subtitle_motion"])
            self.assertNotEqual(fx_w["bgm_energy"], fx_d["bgm_energy"])

            tok_w = build_theme_tokens(self.warm)["tokens"]
            tok_d = build_theme_tokens(self.dark)["tokens"]
            self.assertNotEqual(tok_w["motion_fx_profile"]["fx_family"], tok_d["motion_fx_profile"]["fx_family"])

            mp_w = build_master_plan(self.warm, td / "b.mp4", td / "v.wav", None, td / "mw")["plan"]
            mp_d = build_master_plan(self.dark, td / "b.mp4", td / "v.wav", None, td / "md")["plan"]
            self.assertNotEqual(mp_w["bgm_mix_profile"]["bgm_energy"], mp_d["bgm_mix_profile"]["bgm_energy"])

            # 10th skill: qa-reviewer rubric divergence + cross-profile E_DNA_DRIFT guard
            rub_w = build_rubric(self.warm, stage="all")["rubric"]
            rub_d = build_rubric(self.dark, stage="all")["rubric"]
            self.assertNotEqual(rub_w["fx_family"], rub_d["fx_family"])
            self.assertNotEqual(rub_w["avatar_mode"], rub_d["avatar_mode"])

            self.assertTrue(audit_dna_alignment(self.warm, shotlist=sl_w, fx_plan=fx_w)["ok"])
            self.assertTrue(audit_dna_alignment(self.dark, shotlist=sl_d, fx_plan=fx_d)["ok"])
            drift = audit_dna_alignment(self.dark, shotlist=sl_w, fx_plan=fx_w)
            self.assertFalse(drift["ok"])
            self.assertTrue(any(d["code"] == "E_DNA_DRIFT" for d in drift["drifts"]))

    def test_closed_loop_dna_evolution(self) -> None:
        """DNA v1 (gen=1) -> growth_retro evolve + apply-patch --confirm -> DNA v2 (gen=2) -> ALL downstream outputs change."""
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof_dir = td / "creator_profile"
            shutil.copytree(self.warm, prof_dir)
            pub_dir = prof_dir / "public"

            sp = td / "script.md"
            sp.write_text(SAMPLE_SCRIPT, encoding="utf-8")

            cand_path = td / "cands.json"
            cand_path.write_text(json.dumps([
                {"id": "generic", "title": "通用工具入门介绍", "summary": "基础功能概览", "pain_point": "新手入门", "keywords": ["AI"], "heat_score": 72, "outlier_ratio": 1.6, "age_days": 3},
                {"id": "gene_match", "title": "高留存模板实战对比", "summary": "验证爆款结构", "pain_point": "留存低", "keywords": ["AI"], "heat_score": 72, "outlier_ratio": 1.6, "age_days": 3},
            ], ensure_ascii=False), encoding="utf-8")

            # === Generation 1 baseline ===
            scout_v1 = score_candidates(prof_dir, cand_path)["pool"]
            script_v1 = retrieve_style_anchors(prof_dir, "开场钩子", top_k=3)
            s_rub_v1 = build_review_rubric(prof_dir)
            sl_v1 = build_plan(prof_dir, sp)["shotlist"]
            fx_v1 = build_fx_plan(prof_dir, sl_v1)["plan"]
            qa_rub_v1 = build_rubric(prof_dir, stage="all")["rubric"]

            self.assertEqual(scout_v1["viral_genes_generation"], 1)
            self.assertEqual(script_v1["viral_genes_generation"], 1)
            self.assertEqual(s_rub_v1["viral_genes_generation"], 1)
            self.assertEqual(script_v1["narrative_logic"]["hook_style"], "result_first_calm")
            self.assertAlmostEqual(fx_v1["target_fx_density_ratio"], 0.38, places=2)
            self.assertEqual(qa_rub_v1["viral_genes_generation"], 1)

            # === Growth retro diagnosis -> evolve -> apply-patch --confirm ===
            diag = {
                "schema_version": "1.0",
                "source_capture_id": "snap_gen2_test",
                "generated_at": "2026-12-24T09:00:00+08:00",
                "summary": {"severity_counts": {"P0": 1, "P1": 1, "P2": 0}},
                "findings": [
                    {"code": "D_HIGH_EARLY_BOUNCE", "severity": "P0", "work_key": "ep_old", "platform": "douyin", "evidence": "bounce_2s_pct=58%", "action": "0 秒强反差开场"},
                    {"code": "D_LOW_RETENTION", "severity": "P1", "work_key": "ep_old", "platform": "bilibili", "evidence": "avg_watch_ratio=18%", "action": "提升视觉变化密度"},
                ],
                "winning_genes": [
                    {"gene_type": "STRONG_2S_HOOK", "work_key": "高留存模板", "platform": "douyin", "evidence": "bounce_2s_pct=19%, hook_type=0秒实测前后翻车对比"},
                    {"gene_type": "HIGH_FAVORITE_VALUE", "work_key": "高留存模板", "platform": "bilibili", "evidence": "favorites=42/views=600 (7.0%)"},
                ],
            }
            diag_fp = td / "diag.json"
            diag_fp.write_text(json.dumps(diag, ensure_ascii=False, indent=2), encoding="utf-8")

            evo = run_evolve(diag_fp, td / "evolve_out", profile_dir=pub_dir)
            self.assertTrue(evo["ok"])
            applied = apply_patch(Path(evo["patch_path"]), pub_dir, confirm=True)
            self.assertTrue(applied["ok"])
            self.assertEqual(applied["mode"], "applied")

            # Evolved DNA v2 must remain strictly valid under creator-dna/v1 schema!
            val_v2 = validate_profile(prof_dir)
            self.assertTrue(val_v2["ok"], val_v2)

            # === Generation 2 downstream runs (SAME inputs!) ===
            scout_v2 = score_candidates(prof_dir, cand_path)["pool"]
            script_v2 = retrieve_style_anchors(prof_dir, "开场钩子", top_k=3)
            s_rub_v2 = build_review_rubric(prof_dir)
            sl_v2 = build_plan(prof_dir, sp)["shotlist"]
            fx_v2 = build_fx_plan(prof_dir, sl_v2)["plan"]
            qa_rub_v2 = build_rubric(prof_dir, stage="all")["rubric"]

            # 1. topic-scout reflects gen=2 viral genes & ranks matching candidate #1 with higher score!
            self.assertEqual(scout_v2["viral_genes_generation"], 2)
            v1_match = next(t for t in scout_v1["topics"] if t["topic_id"] == "gene_match")
            v2_match = next(t for t in scout_v2["topics"] if t["topic_id"] == "gene_match")
            self.assertTrue(v2_match["viral_gene_hits"])
            self.assertGreater(v2_match["total_score"], v1_match["total_score"])
            self.assertEqual(scout_v2["topics"][0]["topic_id"], "gene_match")

            # 2. script-style surfaces evolved hook_style & new viral_hook_patterns
            self.assertEqual(script_v2["viral_genes_generation"], 2)
            self.assertEqual(s_rub_v2["viral_genes_generation"], 2)
            self.assertNotEqual(script_v1["narrative_logic"]["hook_style"], script_v2["narrative_logic"]["hook_style"])
            self.assertGreater(len(script_v2["viral_hook_patterns"]), len(script_v1["viral_hook_patterns"]))

            # 3. video-director & video-editing fx-plan measurably increase FX ratio & tighten max_static_hold_sec
            self.assertGreater(fx_v2["target_fx_density_ratio"], fx_v1["target_fx_density_ratio"])
            self.assertGreater(fx_v2["actual_fx_ratio"], fx_v1["actual_fx_ratio"])
            self.assertGreater(sl_v2["fx_ratio"], sl_v1["fx_ratio"])

            # 4. qa-reviewer rubric evolves to gen=2 & updated hook_style/fx_density_ratio
            self.assertEqual(qa_rub_v2["viral_genes_generation"], 2)
            self.assertNotEqual(qa_rub_v1["hook_style"], qa_rub_v2["hook_style"])
            self.assertGreater(
                qa_rub_v2["rubrics"]["director"]["fx_density_ratio"],
                qa_rub_v1["rubrics"]["director"]["fx_density_ratio"],
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
