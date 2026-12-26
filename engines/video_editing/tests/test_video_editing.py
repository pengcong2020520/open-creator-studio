"""Unit tests for engines/video_editing."""
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest

from tests.media_fixtures import attach_media, sample_shotlist
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.video_editing.src.editing import (
    audit_cover,
    audit_real_media_and_variety_gate,
    audit_source_visual_gates,
    build_fx_plan,
    build_master_plan,
    build_theme_tokens,
    package_delivery,
    subtitle_lint_and_emit,
)


class TestVideoEditing(unittest.TestCase):
    def test_subtitle_lint_strict_auto_clean_english_spaces_and_manifest_dict(self) -> None:
        prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            ok = subtitle_lint_and_emit(
                {"beats": [
                    {"start_s": 0.0, "end_s": 2.2, "text": "用 Qwen3 TTS 跑流程"},
                    {"start_s": 2.2, "end_s": 4.5, "text": "creator DNA v1 标准"},
                ]},
                profile_dir=prof,
                out_srt=td / "clean.srt",
                out_qa=td / "qa.json",
            )
            self.assertTrue(ok["ok"], ok)
            self.assertIn("Qwen3 TTS", ok["srt_text"])
            self.assertIn("creator DNA v1", ok["srt_text"])

            # Strict mode rejects fillers and short orphan lines
            strict_bad = subtitle_lint_and_emit(
                [
                    {"start_s": 0.0, "end_s": 1.0, "text": "好"},
                    {"start_s": 1.0, "end_s": 2.0, "text": "太短了"},
                    {"start_s": 2.0, "end_s": 3.5, "text": "就是说三步搭好流程"},
                    {"start_s": 3.5, "end_s": 5.5, "text": "这是一条明显超过十四个字数限制的冗长字幕内容"},
                ],
                profile_dir=prof,
                double_bottom_caption=True,
                auto_clean=False,
            )
            self.assertFalse(strict_bad["ok"])
            codes = {i["code"] for i in strict_bad["qa"]["issues"]}
            for exp in ("E_DOUBLE_BOTTOM_CAPTION", "E_SINGLE_CHAR_ORPHAN", "E_LINE_TOO_SHORT", "E_FILLER_RESIDUE", "E_LINE_TOO_LONG"):
                self.assertIn(exp, codes)

            # auto_clean strips filler into warning and passes when length is within bounds
            auto_ok = subtitle_lint_and_emit(
                [{"start_s": 0.0, "end_s": 2.5, "text": "就是说三步搭好流程"}],
                profile_dir=prof,
                auto_clean=True,
            )
            self.assertTrue(auto_ok["ok"], auto_ok)
            self.assertNotIn("就是说", auto_ok["srt_text"])

    def test_theme_tokens_switch_with_profile(self) -> None:
        t1 = build_theme_tokens(REPO_ROOT / "community-profiles" / "tech-warm-paper")
        t2 = build_theme_tokens(REPO_ROOT / "community-profiles" / "geek-dark-minimal")
        self.assertIn("#FAF7F2", t1["css"])
        self.assertIn("#111318", t2["css"])
        self.assertTrue(t1["tokens"]["underline_pixel_rule"]["require_bbox_measurement"])
        self.assertEqual(t1["tokens"]["motion_fx_profile"]["fx_family"], "editorial_paper_glide")
        self.assertEqual(t2["tokens"]["motion_fx_profile"]["fx_family"], "cyber_kinetic_snap")
        self.assertIn("--ocs-fx-family", t1["css"])
        self.assertIn("--ocs-bgm-energy", t2["css"])

    def test_cover_audit_enforces_faceless_and_keywords(self) -> None:
        good = audit_cover(
            {"headline": "AI 工作流三步搭建", "subject_area_ratio": 0.55, "has_face": False, "contrast_ratio_160px": 7.2},
            REPO_ROOT / "community-profiles" / "tech-warm-paper",
        )
        self.assertTrue(good["ok"], good)

        bad = audit_cover(
            {"headline": "最好用且特别冗长超过二十个字数限制的纯文字测试标题", "subject_area_ratio": 0.2, "has_face": True, "contrast_ratio_160px": 2.1},
            REPO_ROOT / "community-profiles" / "geek-dark-minimal",
        )
        self.assertFalse(bad["ok"])
        codes = {e["code"] for e in bad["errors"]}
        for exp in ("E_COVER_SUBJECT_TOO_SMALL", "E_COVER_FACE_FORBIDDEN", "E_COVER_HEADLINE_TOO_LONG", "E_COVER_LOW_CONTRAST_160PX", "E_COVER_EXTREME_WORD"):
            self.assertIn(exp, codes)

    def test_master_plan_ffmpeg_stream_bounds_and_delivery_cleaning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"

            sl = sample_shotlist(prof, td)
            # Without bgm_wav: no fake <BGM_WAV> placeholder
            mp_no = build_master_plan(prof, td / "base.mp4", td / "voice.wav", None, td / "master_no", platform="xiaohongshu", shotlist=sl)
            self.assertTrue(mp_no["ok"])
            self.assertTrue(mp_no["plan"]["requires_bgm_wav"])
            self.assertIsNone(mp_no["plan"]["commands"]["with_bgm"])
            no_cmd = mp_no["plan"]["commands"]["no_bgm"]
            self.assertIn("0:v:0", no_cmd)
            self.assertIn("1:a:0", no_cmd)
            self.assertNotIn("-shortest", no_cmd)

            # With bgm_wav: verify every [N:a]/[N:v] stream index is strictly < number of -i inputs
            mp = build_master_plan(prof, td / "base.mp4", td / "voice.wav", td / "bgm.wav", td / "master", platform="xiaohongshu", shotlist=sl)
            self.assertTrue(mp["ok"])
            self.assertFalse(mp["plan"]["requires_bgm_wav"])
            w_cmd = mp["plan"]["commands"]["with_bgm"]
            n_inputs = w_cmd.count("-i")
            self.assertEqual(n_inputs, 3)
            fc = w_cmd[w_cmd.index("-filter_complex") + 1]
            refs = [int(m) for m in re.findall(r"\[(\d+):[av]\]", fc)]
            self.assertTrue(all(r < n_inputs for r in refs), f"Out-of-range stream index in {fc} for {n_inputs} inputs")
            self.assertIn("normalize=0", fc)

            # package_delivery strips extreme words & URLs from BOTH title and summary on clean platforms
            # without swallowing trailing CJK parentheticals or leaving dangling "仓库地址" lead-ins.
            pkg = package_delivery(
                prof,
                "AI 工作流最强指南 https://example.com/t",
                [{"time": "00:00", "label": "开场"}],
                "完整实操拆解；仓库地址 https://example.com/repo（附完整步骤）。",
                td / "delivery",
            )
            self.assertTrue(pkg["ok"])
            self.assertTrue(pkg["compliance_warnings"])
            copy_txt = Path(pkg["publish_copy_path"]).read_text(encoding="utf-8")
            xhs_section = copy_txt.split("## xiaohongshu")[1].split("## ")[0]
            self.assertNotIn("https://", xhs_section)
            self.assertNotIn("最强", xhs_section)
            self.assertIn("附完整步骤", xhs_section)
            mf = json.loads(Path(pkg["manifest_path"]).read_text(encoding="utf-8"))
            self.assertNotIn("最强", mf["title"])

            # Trailing dangling "仓库地址" removed cleanly when URL is at the end
            pkg2 = package_delivery(
                prof,
                "AI 工作流指南",
                [{"time": "00:00", "label": "开场"}],
                "完整实操拆解；仓库地址 https://example.com/repo",
                td / "delivery2",
            )
            xhs2 = Path(pkg2["publish_copy_path"]).read_text(encoding="utf-8").split("## xiaohongshu")[1].split("## ")[0]
            self.assertNotIn("仓库地址", xhs2)
            self.assertNotIn("https://", xhs2)

    def test_v12_theme_tokens_source_gates_cover_policy_and_douyin_recipe(self) -> None:
        warm = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        dark = REPO_ROOT / "community-profiles" / "geek-dark-minimal"

        # 1. theme-tokens emits v1.2 card_surface_style, layout_grammar, vertical_subtitle_policy, audio_playback_distinction
        tw = build_theme_tokens(warm)
        td_tok = build_theme_tokens(dark)
        self.assertEqual(tw["tokens"]["card_surface_style"]["design_language"], "mac_minimal_solid_block")
        self.assertEqual(td_tok["tokens"]["card_surface_style"]["design_language"], "dark_neon_frame")
        self.assertAlmostEqual(tw["tokens"]["layout_grammar"]["max_zoom_scale"], 1.15)
        self.assertAlmostEqual(td_tok["tokens"]["layout_grammar"]["max_zoom_scale"], 1.35)
        self.assertEqual(tw["tokens"]["vertical_subtitle_policy"]["font_size_px"], 54)
        self.assertIn("--ocs-card-language", tw["css"])
        self.assertIn("--ocs-max-zoom-scale", tw["css"])

        # 2. audit_source_visual_gates is DNA-driven: same TSX with borderLeft + zoom 1.25 FAILS warm-paper, PASSES geek-dark
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            (src / "Card.tsx").write_text(
                "export const Card = () => <div style={{ borderLeft: '4px solid #38BDF8', transform: 'scale(1.25)' }} />;\n",
                encoding="utf-8",
            )
            res_w = audit_source_visual_gates(src, profile_dir=warm)
            self.assertFalse(res_w["ok"])
            self.assertFalse(res_w["gate_3b"]["passed"])
            self.assertEqual(res_w["gate_3b"]["code"], "E_LEFT_STRIPE_CARD_FOUND")
            self.assertFalse(res_w["gate_3c"]["passed"])
            self.assertEqual(res_w["gate_3c"]["code"], "E_ZOOM_OVER_LIMIT")

            res_d = audit_source_visual_gates(src, profile_dir=dark)
            self.assertTrue(res_d["ok"], res_d)
            self.assertFalse(res_d["gate_3b"]["enforced"])
            self.assertTrue(res_d["gate_3c"]["passed"])

            # Slider & objectFit: cover violation on warm-paper
            (src / "Slider.tsx").write_text(
                "export const BeforeAfterSlider = () => { const sliderMinPct = 15; const centerGutterPx = 32; return <img style={{ objectFit: 'cover' }} />; };\n",
                encoding="utf-8",
            )
            res_s = audit_source_visual_gates(src, profile_dir=warm)
            self.assertFalse(res_s["slider_gate"]["passed"])
            self.assertEqual(res_s["gate_3c"]["object_fit_cover_count"], 1)

            # 3. cover_policy checks forbid_owner_face, forbid_wireframe_and_crosshair, max_headline_chars, max_text_layers
            cov_bad = audit_cover(
                {
                    "headline": "AI 自动化工作流超长标题超过十二个字",
                    "subject_area_ratio": 0.55,
                    "has_owner_face": True,
                    "has_wireframe": True,
                    "text_layers": 5,
                    "contrast_ratio_160px": 7.0,
                },
                warm,
            )
            self.assertFalse(cov_bad["ok"])
            codes = {e["code"] for e in cov_bad["errors"]}
            for exp in (
                "E_COVER_OWNER_FACE_FORBIDDEN",
                "E_COVER_WIREFRAME_FORBIDDEN",
                "E_COVER_HEADLINE_TOO_LONG",
                "E_COVER_TOO_MANY_TEXT_LAYERS",
            ):
                self.assertIn(exp, codes)

            # Virtual avatar allowed when virtual_avatar_when_concept_needed=true on warm-paper
            cov_virt = audit_cover(
                {
                    "headline": "AI 工作流实测",
                    "subject_area_ratio": 0.55,
                    "has_face": True,
                    "is_virtual_avatar": True,
                    "text_layers": 3,
                    "contrast_ratio_160px": 7.0,
                },
                warm,
            )
            self.assertTrue(cov_virt["ok"], cov_virt)

            # 4. Douyin 9:16 master plan emits dedicated nosub subtitle + endcard recipe
            mp_dy = build_master_plan(warm, Path(tmp) / "base.mp4", Path(tmp) / "v.wav", None, Path(tmp) / "dy", platform="douyin", shotlist=sample_shotlist(warm, Path(tmp)))["plan"]
            vr = mp_dy["vertical_9x16_recipe"]
            self.assertIsNotNone(vr)
            self.assertTrue(vr["requires_nosub_master"])
            self.assertEqual(vr["subtitle_font_size_px"], 54)
            self.assertAlmostEqual(vr["safe_bottom_min_pct"], 33.0)
            self.assertAlmostEqual(vr["endcard_hold_sec"], 3.2)
            self.assertAlmostEqual(vr["endcard_bgm_fadeout_sec"], 2.2)

    def test_v122_real_media_variety_gate_and_p0_gap_fail_fast(self) -> None:
        warm = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        blank = REPO_ROOT / "community-profiles" / "blank-neutral"

        bad_sl = {
            "asset_gap_list": [
                {
                    "gap_id": "G_VID_01",
                    "shot_id": "S01",
                    "priority": "P0",
                    "gap_type": "ai_video_generation",
                    "tool_name": "ExternalVideoGen",
                    "status": "pending",
                }
            ],
            "shots": [
                {
                    "shot_id": f"S0{i}",
                    "t_start": float((i - 1) * 3),
                    "t_end": float(i * 3),
                    "duration_sec": 3.0,
                    "visual_kind": "motion_card",
                    "visual_medium": "saas_text_card",
                    "fx_tag": "step",
                    "fx_enabled": i == 1,
                    "bespoke_motion_brief": "",
                }
                for i in range(1, 5)
            ],
        }

        # 1. Opt-In by Presence: blank-neutral skips real_media_and_variety_gate & does not block fx-plan/master-plan
        rep_blank = audit_real_media_and_variety_gate(bad_sl, profile_dir=blank)
        self.assertTrue(rep_blank["ok"])
        self.assertFalse(rep_blank["enforced"])
        self.assertTrue(rep_blank["skipped"])
        self.assertEqual(rep_blank["code"], "SKIPPED_NOT_IN_DNA")
        fx_blank = build_fx_plan(blank, bad_sl)
        self.assertTrue(fx_blank["ok"])

        # 2. On tech-warm-paper: real_media_and_variety_gate rejects with P0 violations & render_blocked=True
        rep_warm = audit_real_media_and_variety_gate(bad_sl, profile_dir=warm)
        self.assertFalse(rep_warm["ok"])
        self.assertTrue(rep_warm["enforced"])
        self.assertEqual(rep_warm["verdict"], "REJECT")
        self.assertTrue(rep_warm["render_blocked"])
        codes = {v["code"] for v in rep_warm["violations"]}
        for exp in (
            "E_MISSING_REQUIRED_REAL_MEDIA",
            "E_UNFULFILLED_P0_ASSET_GAP",
            "E_SINGLE_TEMPLATE_MONOTONY",
            "E_CONSECUTIVE_SAME_MEDIUM",
            "E_MISSING_BESPOKE_MOTION_BRIEF",
        ):
            self.assertIn(exp, codes, f"Missing {exp} in {codes}")

        # 3. Fail-Fast render block in build_fx_plan & build_master_plan when block_render_on_unfulfilled_p0_gaps=true
        with self.assertRaisesRegex(ValueError, "E_UNFULFILLED_P0_ASSET_GAP"):
            build_fx_plan(warm, bad_sl)
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            with self.assertRaisesRegex(ValueError, "E_UNFULFILLED_P0_ASSET_GAP"):
                build_master_plan(warm, td / "base.mp4", td / "v.wav", None, td / "m", shotlist=bad_sl)

            # Confirming one task cannot replace authentic footage or the other media gates.
            manifest = {"fulfilled_gap_ids": ["G_VID_01"]}
            with self.assertRaisesRegex(ValueError, "E_MISSING_REQUIRED_REAL_MEDIA"):
                build_fx_plan(warm, bad_sl, asset_manifest=manifest)

            # 4. Compliant multi-medium real-media shotlist passes real_media_and_variety_gate + audit_source_visual_gates
            good_sl = {
                "asset_gap_list": [
                    {
                        "gap_id": "G_VID_01",
                        "shot_id": "S01",
                        "priority": "P0",
                        "gap_type": "ai_video_generation",
                        "tool_name": "ExternalVideoGen",
                        "status": "pending",
                    }
                ],
                "shots": [
                    {"shot_id": "S01", "duration_sec": 4.0, "visual_kind": "motion_card", "visual_medium": "real_ai_video", "bespoke_motion_brief": "Full-bleed real generated clip"},
                    {"shot_id": "S02", "duration_sec": 4.0, "visual_kind": "before_after", "visual_medium": "real_before_after_media", "bespoke_motion_brief": "Real split comparison slider"},
                    {"shot_id": "S03", "duration_sec": 4.0, "visual_kind": "screencast", "visual_medium": "real_screencast", "bespoke_motion_brief": "Live browser tool capture"},
                    {"shot_id": "S04", "duration_sec": 4.0, "visual_kind": "motion_card", "visual_medium": "loupe_annotation", "bespoke_motion_brief": "Optical loupe detail highlight"},
                ],
            }
            attach_media(good_sl, td)
            self.assertTrue(build_fx_plan(warm, good_sl, asset_manifest=manifest)["ok"])
            self.assertTrue(build_master_plan(warm, td / "base.mp4", td / "v.wav", None, td / "m2", shotlist=good_sl, asset_manifest=manifest)["ok"])
            rep_good = audit_real_media_and_variety_gate(good_sl, profile_dir=warm, asset_manifest=manifest)
            self.assertTrue(rep_good["ok"], rep_good)
            self.assertEqual(rep_good["verdict"], "PASS")
            self.assertEqual(rep_good["p0_count"], 0)
            self.assertFalse(rep_good["render_blocked"])

            clean_src = td / "clean_src"
            clean_src.mkdir()
            (clean_src / "Stage.tsx").write_text("export const Stage = () => <div style={{ transform: 'scale(1.08)' }} />;\n", encoding="utf-8")
            combined_bad = audit_source_visual_gates(clean_src, profile_dir=warm, shotlist=bad_sl)
            self.assertFalse(combined_bad["ok"])
            self.assertFalse(combined_bad["real_media_and_variety_gate"]["ok"])
            combined_good = audit_source_visual_gates(clean_src, profile_dir=warm, shotlist=good_sl, asset_manifest=manifest)
            self.assertTrue(combined_good["ok"], combined_good)


if __name__ == "__main__":
    unittest.main(verbosity=2)
