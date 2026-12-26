"""Phase 3 E2E test: 10-Skill DNA divergence + two-generation closed-loop viral-gene evolution."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest

from tests.media_fixtures import attach_media
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.growth_retro.src.evolve import run_evolve
from engines.growth_retro.src.patcher import apply_patch
from engines.profile_coach.src.feedback_loop import (
    apply_dna_patch,
    distill_preferences,
    record_feedback,
    record_feedback_batch,
    rollback_dna,
)
from engines.profile_coach.src.validator import validate_profile
from engines.qa_reviewer.src.reviewer import audit_dna_alignment, build_rubric
from engines.script_style.src.linter import lint_script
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


SAMPLE_EMAIL = "sample" + "@" + "example.invalid"
SAMPLE_PHONE = "13" + "0" * 9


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
            sl_w = attach_media(build_plan(self.warm, sp)["shotlist"], td)
            sl_d = attach_media(build_plan(self.dark, sp)["shotlist"], td)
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

            mp_w = build_master_plan(self.warm, td / "b.mp4", td / "v.wav", None, td / "mw", shotlist=sl_w)["plan"]
            mp_d = build_master_plan(self.dark, td / "b.mp4", td / "v.wav", None, td / "md", shotlist=sl_d)["plan"]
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
                {"id": "gene_match", "title": "可收藏的实操教程与实战对比", "summary": "验证爆款结构", "pain_point": "留存低", "keywords": ["AI"], "heat_score": 72, "outlier_ratio": 1.6, "age_days": 3},
            ], ensure_ascii=False), encoding="utf-8")

            # === Generation 1 baseline ===
            scout_v1 = score_candidates(prof_dir, cand_path)["pool"]
            script_v1 = retrieve_style_anchors(prof_dir, "开场钩子", top_k=3)
            s_rub_v1 = build_review_rubric(prof_dir)
            sl_v1 = attach_media(build_plan(prof_dir, sp)["shotlist"], td)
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
            sl_v2 = attach_media(build_plan(prof_dir, sp)["shotlist"], td)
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

    def test_inner_loop_conversational_feedback_and_rollback(self) -> None:
        """record-feedback (one_off vs recurring) -> distill -> apply-dna-patch --confirm --append-rag -> downstream change -> byte-exact rollback."""
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof_dir = td / "my_profile"
            shutil.copytree(self.dark, prof_dir)  # Start from geek-dark-minimal (neon_glitch_box)
            pub_dir = prof_dir / "public"
            orig_bytes = {
                fn: (pub_dir / fn).read_bytes()
                for fn in ("style_dna.json", "edit_grammar.json")
            }

            sp = td / "script.md"
            sp.write_text(SAMPLE_SCRIPT, encoding="utf-8")

            # Log 1 one_off (MUST be excluded!) + 2 recurring corrections
            record_feedback(
                prof_dir,
                stage="script",
                category="avoid_phrase",
                scope="one_off",
                note="本期临时不用这个词",
                proposed_value="临时一次性测试词",
            )
            record_feedback(
                prof_dir,
                stage="script",
                category="avoid_phrase",
                scope="recurring",
                note="长期禁用空洞总结词",
                before="毋庸置疑",
                after="直接拿实测结果说话，少绕弯子",
                proposed_value="毋庸置疑",
            )
            record_feedback(
                prof_dir,
                stage="editing",
                category="visual_fx",
                scope="recurring",
                note="偏好黄色荧光笔划重点",
                target_file="edit_grammar.json",
                target_path="motion_fx_profile.highlight_style",
                operation="set",
                proposed_value="yellow_marker_underline",
            )

            patch_fp = td / "dna_pref_patch.json"
            dist = distill_preferences(prof_dir, patch_fp)
            self.assertTrue(dist["ok"])
            self.assertEqual(dist["ignored_one_off_count"], 1)
            patch_txt = patch_fp.read_text(encoding="utf-8")
            self.assertNotIn("临时一次性测试词", patch_txt)
            self.assertIn("毋庸置疑", patch_txt)
            self.assertIn("yellow_marker_underline", patch_txt)

            # Dry run leaves public/ untouched
            dry = apply_dna_patch(prof_dir, patch_fp, dry_run=True)
            self.assertEqual(dry["mode"], "dry_run")
            self.assertEqual((pub_dir / "style_dna.json").read_bytes(), orig_bytes["style_dna.json"])

            # Confirm apply with --append-rag
            applied = apply_dna_patch(prof_dir, patch_fp, confirm=True, append_rag=True)
            self.assertTrue(applied["ok"])
            self.assertEqual(applied["mode"], "applied")
            self.assertEqual(applied["rag_chunks_added"], 1)
            snap_id = applied["snapshot_id"]

            # 1. New banned phrase is immediately blocked by script_style lint!
            bad_script = "直接看结果：毋庸置疑这套流程很有用。\n" + SAMPLE_SCRIPT
            lint_res = lint_script(bad_script, profile_dir=prof_dir)
            self.assertIn("毋庸置疑", json.dumps(lint_res, ensure_ascii=False))
            self.assertFalse(lint_res["ok"])

            # 2. Approved `after` sentence is retrieved from local private RAG!
            ret_res = retrieve_style_anchors(prof_dir, "实测结果 少绕弯子", top_k=3)
            self.assertEqual(ret_res["source_mode"], "private_rag")
            self.assertTrue(any("直接拿实测结果说话" in r["text"] for r in ret_res["results"]))

            # 3. Updated highlight_style takes effect immediately in director, editing fx-plan & qa-reviewer!
            sl = attach_media(build_plan(prof_dir, sp)["shotlist"], td)
            fx = build_fx_plan(prof_dir, sl)["plan"]
            rub = build_rubric(prof_dir, stage="editing")["rubric"]
            self.assertEqual(sl["motion_fx_profile"]["highlight_style"], "yellow_marker_underline")
            self.assertEqual(fx["highlight_style"], "yellow_marker_underline")
            self.assertEqual(rub["rubrics"]["editing"]["highlight_style"], "yellow_marker_underline")

            # 4. Feedback log marks promoted recurring items as promoted, keeps one_off pending!
            log_lines = [
                json.loads(ln)
                for ln in (prof_dir / "private/feedback/feedback_log.jsonl").read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
            by_scope = {e["scope"]: [] for e in log_lines}
            for e in log_lines:
                by_scope[e["scope"]].append(e["status"])
            self.assertEqual(by_scope["one_off"], ["pending"])
            self.assertEqual(by_scope["recurring"], ["promoted", "promoted"])

            # 5. rollback-dna restores byte-exact original public/ JSON files!
            rb = rollback_dna(prof_dir, snap_id)
            self.assertTrue(rb["ok"])
            self.assertTrue(rb["validation_ok"])
            self.assertEqual((pub_dir / "style_dna.json").read_bytes(), orig_bytes["style_dna.json"])
            self.assertEqual((pub_dir / "edit_grammar.json").read_bytes(), orig_bytes["edit_grammar.json"])

    def test_distill_warns_on_unstructured_recurring_feedback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof_dir = td / "prof"
            shutil.copytree(self.warm, prof_dir)
            rec = record_feedback(
                prof_dir,
                stage="script",
                category="tone",
                scope="recurring",
                note="多用平实汇报语气，少用主持人报幕词",
            )
            self.assertIsNone(rec["record"]["proposed_value"])
            dist = distill_preferences(prof_dir, td / "unstructured_patch.json")
            self.assertTrue(dist["ok"])
            self.assertEqual(dist["changes_count"], 0)
            self.assertEqual(len(dist["unstructured_recurring_notes"]), 1)
            self.assertEqual(
                dist["unstructured_recurring_notes"][0]["feedback_id"],
                rec["record"]["feedback_id"],
            )
            self.assertIn("proposed_value", dist["warning"])
            self.assertIn("warning", dist["patch"])

    def test_distill_mixed_group_and_pii_defense_in_depth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof_dir = td / "prof"
            shutil.copytree(self.warm, prof_dir)
            r_struct = record_feedback(
                prof_dir,
                stage="script",
                category="avoid_phrase",
                scope="recurring",
                note="禁用空泛词",
                proposed_value="总而言之",
            )
            r_unstruct = record_feedback(
                prof_dir,
                stage="script",
                category="avoid_phrase",
                scope="recurring",
                note="手工补充备注",
            )
            # Inject raw PII into the unstructured log record simulating manual edit/import
            log_fp = prof_dir / "private" / "feedback" / "feedback_log.jsonl"
            rows = [json.loads(ln) for ln in log_fp.read_text(encoding="utf-8").splitlines() if ln.strip()]
            raw_phone = "138" + "0013" + "8000"
            raw_email = "test" + "@" + "example.com"
            raw_path = "/" + "Users" + "/alice/secret.txt"
            rows[1]["note"] = f"备注 {raw_phone} {raw_email} {raw_path}"
            log_fp.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")

            patch_fp = td / "mixed_patch.json"
            dist = distill_preferences(prof_dir, patch_fp)
            self.assertTrue(dist["ok"])
            self.assertEqual(dist["changes_count"], 1)
            self.assertEqual(dist["patch"]["changes"][0]["feedback_ids"], [r_struct["record"]["feedback_id"]])
            self.assertEqual(len(dist["unstructured_recurring_notes"]), 1)
            self.assertEqual(dist["unstructured_recurring_notes"][0]["feedback_id"], r_unstruct["record"]["feedback_id"])
            sanitized_note = dist["unstructured_recurring_notes"][0]["note"]
            self.assertNotIn(raw_phone, sanitized_note)
            self.assertNotIn(raw_email, sanitized_note)
            self.assertNotIn(raw_path, sanitized_note)
            self.assertIn("warning", dist)

            # Applying confirmed patch must promote ONLY the structured entry, keeping unstructured pending!
            apply_dna_patch(prof_dir, patch_fp, confirm=True)
            after_rows = [json.loads(ln) for ln in log_fp.read_text(encoding="utf-8").splitlines() if ln.strip()]
            status_map = {r["feedback_id"]: r["status"] for r in after_rows}
            self.assertEqual(status_map[r_struct["record"]["feedback_id"]], "promoted")
            self.assertEqual(status_map[r_unstruct["record"]["feedback_id"]], "pending")

    def test_pr13_round1_security_idempotency_and_bounds(self) -> None:
        """Regression tests for PR #13 Neon Round 1 findings (P0-1, P0-2, P1-2, P1-3, P2-1)."""
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof_dir = td / "prof"
            shutil.copytree(self.warm, prof_dir)
            pub_dir = prof_dir / "public"

            # P0-1: rollback_dna rejects path traversal & external directories
            ext_dir = td / "outside_snap"
            ext_dir.mkdir()
            for bad_snap in ("../outside_snap", str(ext_dir), "a/b", "a\\b"):
                with self.assertRaises(ValueError):
                    rollback_dna(prof_dir, bad_snap)

            # P0-2: PII (phone, email, URL, 2-segment home path, Windows path) never enters public/style_dna.json
            sample_posix_path = "/" + "Users" + "/alice"
            sample_win_path = "C:" + "\\Users\\bob"
            draft_fp = td / "draft.md"
            final_fp = td / "final.md"
            draft_fp.write_text(f"联系电话 {SAMPLE_PHONE}，发到 {SAMPLE_EMAIL}，打开 https://example.com，路径 {sample_posix_path} 或 {sample_win_path}。", encoding="utf-8")
            final_fp.write_text("直接拿实测结果说话，干脆利落。", encoding="utf-8")
            pii_patch_fp = td / "pii_patch.json"
            distill_preferences(prof_dir, pii_patch_fp, draft_path=draft_fp, final_path=final_fp)
            pii_txt = pii_patch_fp.read_text(encoding="utf-8")
            for bad in (SAMPLE_PHONE, SAMPLE_EMAIL, "https://example.com", sample_posix_path, sample_win_path):
                self.assertNotIn(bad, pii_txt)

            # Direct PII injection into apply_dna_patch must raise ValueError
            evil_patch = td / "evil.json"
            evil_patch.write_text(json.dumps({
                "changes": [{"id": "X1", "target_file": "style_dna.json", "target_path": "deai_rules.banned_cliches", "operation": "append_unique", "after": [SAMPLE_PHONE]}],
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                apply_dna_patch(prof_dir, evil_patch, confirm=True)

            # P1-3: Single-sided --draft or --final must raise ValueError
            with self.assertRaises(ValueError):
                distill_preferences(prof_dir, td / "one.json", draft_path=draft_fp)

            # P1-3: rag-only patch (changes=[]) with append_rag=True still appends RAG and marks feedback promoted
            fb = record_feedback(prof_dir, stage="script", category="tone", scope="recurring", note="保留好句子", after="少讲空话直接看对比")
            rag_only_patch = td / "rag_only.json"
            rag_only_patch.write_text(json.dumps({
                "changes": [],
                "rag_candidates": [{"feedback_id": fb["record"]["feedback_id"], "category": "tone", "text": "少讲空话直接看对比"}],
            }, ensure_ascii=False), encoding="utf-8")
            rag_res = apply_dna_patch(prof_dir, rag_only_patch, confirm=True, append_rag=True)
            self.assertEqual(rag_res["mode"], "applied")
            self.assertEqual(rag_res["rag_chunks_added"], 1)

            # P1-2: Outer-loop evolve + apply-patch on the SAME source_capture_id is idempotent (no gen++ double bump!)
            diag = {
                "schema_version": "1.0",
                "source_capture_id": "idem_cap_01",
                "generated_at": "2026-12-24T10:00:00+08:00",
                "summary": {"severity_counts": {"P0": 1, "P1": 0, "P2": 0}},
                "findings": [{"code": "D_HIGH_EARLY_BOUNCE", "severity": "P0", "work_key": "ep1", "platform": "douyin", "evidence": "bounce_2s=55%", "action": "hook"}],
                "winning_genes": [{"gene_type": "STRONG_2S_HOOK", "work_key": "ep2", "platform": "douyin", "evidence": "bounce_2s=18%"}],
            }
            dfp = td / "d_idem.json"
            dfp.write_text(json.dumps(diag, ensure_ascii=False), encoding="utf-8")
            e1 = run_evolve(dfp, td / "eo1", profile_dir=pub_dir)
            apply_patch(Path(e1["patch_path"]), pub_dir, confirm=True)
            vg_after_1 = json.loads((pub_dir / "channel_dna.json").read_text(encoding="utf-8"))["viral_genes"]
            fx_after_1 = json.loads((pub_dir / "edit_grammar.json").read_text(encoding="utf-8"))["motion_fx_profile"]["fx_density_ratio"]

            e2 = run_evolve(dfp, td / "eo2", profile_dir=pub_dir)
            apply_patch(Path(e2["patch_path"]), pub_dir, confirm=True)
            vg_after_2 = json.loads((pub_dir / "channel_dna.json").read_text(encoding="utf-8"))["viral_genes"]
            fx_after_2 = json.loads((pub_dir / "edit_grammar.json").read_text(encoding="utf-8"))["motion_fx_profile"]["fx_density_ratio"]
            self.assertEqual(vg_after_1["generation"], vg_after_2["generation"])
            self.assertEqual(fx_after_1, fx_after_2)

            # P2-1: validator catches inverted viral_genes [min, max] ranges
            ch_fp = pub_dir / "channel_dna.json"
            ch_bad = json.loads(ch_fp.read_text(encoding="utf-8"))
            ch_bad["viral_genes"]["optimal_duration_sec"] = [500, 200]
            ch_fp.write_text(json.dumps(ch_bad, ensure_ascii=False), encoding="utf-8")
            self.assertFalse(validate_profile(prof_dir)["ok"])

    def test_inner_loop_batch_retro_evolves_v12_extensions_and_rolls_back(self) -> None:
        """Batch episode feedback separates recurring vs one_off and promotes v1.2 DNA extensions safely."""
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof_dir = td / "prof_v12"
            shutil.copytree(self.dark, prof_dir)
            pub_dir = prof_dir / "public"
            orig_bv = (pub_dir / "brand_visual.json").read_bytes()
            orig_eg = (pub_dir / "edit_grammar.json").read_bytes()

            batch = record_feedback_batch(
                prof_dir,
                [
                    {
                        "stage": "editing",
                        "category": "visual_fx",
                        "scope": "recurring",
                        "note": "禁用卡片左侧竖向强调条",
                        "target_file": "brand_visual.json",
                        "target_path": "card_surface_style.forbid_left_accent_stripe",
                        "operation": "set",
                        "proposed_value": True,
                    },
                    {
                        "stage": "director",
                        "category": "visual_fx",
                        "scope": "recurring",
                        "note": "收紧实操画面最大缩放倍率至 1.15",
                        "target_file": "edit_grammar.json",
                        "target_path": "layout_grammar.max_zoom_scale",
                        "operation": "set",
                        "proposed_value": 1.15,
                    },
                    {
                        "stage": "editing",
                        "category": "visual_fx",
                        "scope": "one_off",
                        "note": "本期临时放大局部看参数",
                        "target_file": "edit_grammar.json",
                        "target_path": "layout_grammar.max_zoom_scale",
                        "operation": "set",
                        "proposed_value": 1.8,
                    },
                ],
            )
            self.assertTrue(batch["ok"])
            self.assertEqual(batch["recurring_count"], 2)
            self.assertEqual(batch["one_off_count"], 1)

            patch_fp = td / "v12_batch_patch.json"
            dist = distill_preferences(prof_dir, patch_fp)
            self.assertTrue(dist["ok"])
            self.assertEqual(dist["ignored_one_off_count"], 1)
            self.assertEqual(dist["changes_count"], 2)

            applied = apply_dna_patch(prof_dir, patch_fp, confirm=True)
            self.assertTrue(applied["ok"])
            self.assertTrue(validate_profile(prof_dir)["ok"])

            new_bv = json.loads((pub_dir / "brand_visual.json").read_text(encoding="utf-8"))
            new_eg = json.loads((pub_dir / "edit_grammar.json").read_text(encoding="utf-8"))
            self.assertTrue(new_bv["card_surface_style"]["forbid_left_accent_stripe"])
            self.assertAlmostEqual(new_eg["layout_grammar"]["max_zoom_scale"], 1.15)

            rb = rollback_dna(prof_dir, applied["snapshot_id"])
            self.assertTrue(rb["ok"])
            self.assertEqual((pub_dir / "brand_visual.json").read_bytes(), orig_bv)
            self.assertEqual((pub_dir / "edit_grammar.json").read_bytes(), orig_eg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
