"""Unit tests for engines/video_director (dual-theme skinning + 5 hard gates)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.video_director.src.director import build_plan, render_storyboard_html, validate_shotlist


class TestVideoDirector(unittest.TestCase):
    def test_dual_theme_skinning_and_zero_cdn_storyboard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            sc = td / "script.md"
            sc.write_text(
                "先直接看结果，这套流程三步就能搭建完成，省掉大量重复试错。\n"
                "先初始化个人风格档案，明确赛道定位、视觉配色与出镜比例。\n"
                "接着看终端门禁输出，每一项结构与合规指标都会自动校验。\n"
                "再把核心演示片段放到满屏展示，配合清晰聚焦突出关键参数。\n"
                "把改前和改后的结果放到同一屏对比，差异一眼就能看清楚。\n"
                "最后对照检查单核验精简字幕、封面对比度与双版母带参数。\n",
                encoding="utf-8",
            )
            for preset, expected_bg, expected_accent in (
                ("tech-warm-paper", "#FAF7F2", "#B4531A"),
                ("geek-dark-minimal", "#111318", "#38BDF8"),
            ):
                prof = REPO_ROOT / "community-profiles" / preset
                res = build_plan(prof, sc, mode="auto", out_dir=td / preset)
                self.assertTrue(res["ok"], res["report"])
                self.assertEqual(res["shotlist"]["theme"]["palette"]["bg"], expected_bg)
                self.assertEqual(res["shotlist"]["theme"]["palette"]["accent"], expected_accent)

                html_fp = td / preset / "storyboard.html"
                render_storyboard_html(res["shotlist"], html_fp, res["report"])
                html_txt = html_fp.read_text(encoding="utf-8")
                self.assertIn(expected_bg, html_txt)
                self.assertIn(expected_accent, html_txt)
                self.assertIn("全局时间轴", html_txt)
                self.assertIn("下游执行清单", html_txt)
                self.assertIn("节奏稳定", html_txt)
                self.assertIn("画面强相关", html_txt)
                self.assertIn("底部单字幕", html_txt)
                self.assertIn("平台合规", html_txt)
                for forbidden in (
                    "https://",
                    "http://",
                    "GitHub",
                    "B站",
                    "motion_card",
                    "paper_fold_reveal",
                    "split_paper_slide",
                    "warm_counter_card",
                    "terminal_gate",
                    "screencast",
                    "before_after",
                    "outro_card",
                    "avatar: none",
                    "avatar:none",
                ):
                    self.assertNotIn(forbidden, html_txt, f"Unexpected token {forbidden!r} in storyboard HTML")

    def test_standalone_pause_click_play_and_short_script_avatar_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            sc = td / "script.md"
            sc.write_text(
                "【全屏开场】先直接看结果，三步搭好流程。\n"
                "【PAUSE_CLICK_PLAY: demo_01】\n"
                "接着看门禁校验输出结果。\n",
                encoding="utf-8",
            )
            cues_fp = td / "cues.json"
            cues_fp.write_text(json.dumps({
                "cues": [
                    {"cue_id": "cue_001", "beat_index": 1, "action_type": "visual_cut", "text": "全屏开场"},
                    {"cue_id": "cue_002", "beat_index": 1, "action_type": "audio_insert", "standalone": True, "insert_after_beat": 1, "text": "PAUSE_CLICK_PLAY: demo_01"},
                ]
            }), encoding="utf-8")
            prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
            res = build_plan(prof, sc, cues_path=cues_fp, mode="auto")
            self.assertTrue(res["ok"], res["report"])
            shots = res["shotlist"]["shots"]
            # Standalone audio insert does NOT overwrite S01 cold open
            self.assertEqual(len(shots), 3)
            self.assertEqual(shots[0]["phase"], "hook")
            self.assertEqual(shots[1]["visual_kind"], "audio_wave_stage")
            self.assertEqual(shots[1]["phase"], "insert")
            # Short script budget pre-check guarantees avatar_ratio <= max_ratio
            self.assertLessEqual(res["report"]["avatar_ratio"], 0.15)

    def test_circle_only_mode_skips_full_open_and_spaces_circle_pips(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            sc = td / "script_long.md"
            lines = [f"第{i}段演示具体操作与结果对比。" for i in range(1, 15)]
            lines[0] = "先直接看结果，三步搭好工作流。"
            sc.write_text("\n".join(lines) + "\n", encoding="utf-8")
            prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
            res = build_plan(prof, sc, mode="review", open_mode="circle_only")
            self.assertTrue(res["ok"], res["report"])
            shots = res["shotlist"]["shots"]
            self.assertEqual(shots[0]["avatar_role"], "none")
            self.assertNotEqual(shots[0]["visual_kind"], "avatar_full_open")
            circle_count = sum(1 for s in shots if s["avatar_role"] == "round_corner")
            self.assertGreaterEqual(circle_count, 1)
            self.assertLessEqual(circle_count, 3)

            dark = REPO_ROOT / "community-profiles" / "geek-dark-minimal"
            with self.assertRaisesRegex(ValueError, "E_AVATAR_FORBIDDEN_IN_NONE_MODE"):
                build_plan(dark, sc, open_mode="circle_only")

    def test_five_hard_gates_block_violations(self) -> None:
        bad_shotlist = {
            "avatar_policy": {"mode": "none", "max_ratio": 0.0, "fullscreen_open_max_sec": 0.0, "silent_listen_enabled": False},
            "shots": [
                {
                    "shot_id": "S01",
                    "t_start": 1.0,
                    "t_end": 9.0,
                    "visual_kind": "static_text_card",
                    "is_static": True,
                    "narration_excerpt": "之前我录过一期视频。",
                    "viewer_gain": "",
                    "avatar_role": "full_open",
                    "avatar_sec": 5.0,
                    "bottom_caption_layers": 2,
                    "is_decorative_waveform": True,
                }
            ],
        }
        rep = validate_shotlist(bad_shotlist)
        self.assertFalse(rep["ok"])
        codes = {e["code"] for e in rep["errors"]}
        for exp in (
            "E_LATE_FIRST_SHOT",
            "E_STATIC_OPENING",
            "E_SLOW_OPENING_PHRASE",
            "E_STATIC_HOLD_TOO_LONG",
            "E_AVATAR_FORBIDDEN_IN_NONE_MODE",
            "E_MISSING_VIEWER_GAIN",
            "E_DECORATIVE_WAVEFORM_FILLER",
            "E_DOUBLE_BOTTOM_CAPTION",
        ):
            self.assertIn(exp, codes, f"Missing {exp} in {codes}")

    def test_plan_strips_yaml_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sc = Path(tmp) / "obsidian_script.md"
            sc.write_text(
                "---\n"
                "title: 测试稿件\n"
                "status: locked\n"
                "tags:\n"
                "  - demo\n"
                "---\n"
                "# 正文标题\n\n"
                "直接看结果，这段没有被 frontmatter 偏移。\n"
                "第二句对比步骤和实操效果。\n",
                encoding="utf-8",
            )
            mf = Path(tmp) / "audio_manifest.json"
            mf.write_text(
                json.dumps(
                    {
                        "beats": [
                            {"start_s": 0.0, "end_s": 3.5},
                            {"start_s": 3.5, "end_s": 8.0},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            warm = REPO_ROOT / "community-profiles" / "tech-warm-paper"
            res = build_plan(warm, sc, audio_manifest_path=mf, mode="auto")
            self.assertTrue(res["ok"])
            shots = res["shotlist"]["shots"]
            self.assertEqual(len(shots), 2)
            self.assertTrue(shots[0]["narration_excerpt"].startswith("直接看结果"))
            self.assertEqual(shots[0]["duration_sec"], 3.5)
            self.assertEqual(shots[1]["duration_sec"], 4.5)

    def test_frontmatter_edge_cases_never_swallow_body(self) -> None:
        warm = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # 1. Leading --- followed by prose and later HR must NOT swallow prose
            s1 = td / "prose_hr.md"
            s1.write_text("---\n直接看结果，这句是正文不是 frontmatter。\n---\n第二句依然保留。\n", encoding="utf-8")
            r1 = build_plan(warm, s1, mode="auto")
            self.assertTrue(r1["ok"])
            self.assertEqual(len(r1["shotlist"]["shots"]), 2)
            self.assertTrue(r1["shotlist"]["shots"][0]["narration_excerpt"].startswith("直接看结果"))

            # 2. UTF-8 BOM + CRLF frontmatter + body HR ignored cleanly
            s2 = td / "bom_crlf.md"
            s2.write_bytes(b"\xef\xbb\xbf---\r\ntitle: demo\r\n---\r\n\xe7\xac\xac\xe4\xb8\x80\xe5\x8f\xa5\xe6\xad\xa3\xe6\x96\x87\xe3\x80\x82\r\n---\r\n\xe7\xac\xac\xe4\xba\x8c\xe5\x8f\xa5\xe6\xad\xa3\xe6\x96\x87\xe3\x80\x82\r\n")
            r2 = build_plan(warm, s2, mode="auto")
            self.assertEqual(len(r2["shotlist"]["shots"]), 2)
            self.assertNotIn("---", r2["shotlist"]["shots"][0]["narration_excerpt"])

            # 3. Empty frontmatter stripped cleanly
            s3 = td / "empty_fm.md"
            s3.write_text("---\n---\n直接看结果。\n", encoding="utf-8")
            r3 = build_plan(warm, s3, mode="auto")
            self.assertEqual(len(r3["shotlist"]["shots"]), 1)

            # 4. Frontmatter-only script raises ValueError
            s4 = td / "only_fm.md"
            s4.write_text("---\ntitle: empty\n---\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                build_plan(warm, s4, mode="auto")

    def test_v12_layout_grammar_flywheel_hud_and_title_validation(self) -> None:
        warm = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        dark = REPO_ROOT / "community-profiles" / "geek-dark-minimal"
        with tempfile.TemporaryDirectory() as tmp:
            sc = Path(tmp) / "loop_script.md"
            sc.write_text(
                "直接看结果，这套流程三步自动出片。\n"
                "先演示实操步骤，打开窗口完成参数配置。\n"
                "再跑一遍终端命令核对门禁输出。\n"
                "线上数据反哺个人档案，形成自循环闭环迭代。\n"
                "最后总结核心收获，方便照着复现。\n",
                encoding="utf-8",
            )
            res_w = build_plan(warm, sc, mode="auto", title="我搭了一套全自动视频生产的工作流！", platform="bilibili")
            self.assertTrue(res_w["ok"], res_w["report"])
            sl_w = res_w["shotlist"]
            # Warm-paper forbids terminal_gate -> maps to screencast with split_theory_demo
            self.assertFalse(any(s["visual_kind"] == "terminal_gate" for s in sl_w["shots"]))
            demo_shots = [s for s in sl_w["shots"] if s["visual_kind"] == "screencast"]
            self.assertTrue(demo_shots)
            self.assertEqual(demo_shots[0]["layout_mode"], "split_theory_demo")
            self.assertAlmostEqual(demo_shots[0]["max_zoom_scale"], 1.15)
            self.assertEqual(demo_shots[0]["card_max_chars"], 28)
            self.assertIn("skill_scope_hud", demo_shots[0])
            # Self-loop beat gets circular_flywheel hint
            loop_shots = [s for s in sl_w["shots"] if s.get("loop_visual_hint") == "circular_flywheel"]
            self.assertEqual(len(loop_shots), 1)

            # Geek-dark allows terminal_gate and disables split_theory_demo & skill_scope_hud
            res_d = build_plan(dark, sc, mode="auto")
            self.assertTrue(res_d["ok"], res_d["report"])
            sl_d = res_d["shotlist"]
            self.assertTrue(any(s["visual_kind"] == "terminal_gate" for s in sl_d["shots"]))
            self.assertTrue(all(s["layout_mode"] == "full_frame" for s in sl_d["shots"]))
            self.assertTrue(all("skill_scope_hud" not in s for s in sl_d["shots"]))

            # validate_shotlist catches v1.2 violations against warm-paper DNA
            bad_sl = dict(sl_w)
            bad_sl["title"] = "这是一个远远超过小红书二十字硬上限的冗长测试标题文本内容"
            bad_sl["platform"] = "xiaohongshu"
            bad_sl["shots"] = [
                dict(sl_w["shots"][0], zoom_scale=1.5, card_text="这是一段远远超过二十八个字符上限的密集卡片文字内容用来触发测试拦截"),
                dict(sl_w["shots"][1], visual_kind="terminal_gate", loop_visual_hint="static_linear"),
            ]
            rep = validate_shotlist(bad_sl, profile_dir=warm)
            self.assertFalse(rep["ok"])
            codes = {e["code"] for e in rep["errors"]}
            for exp in (
                "E_ZOOM_SCALE_EXCEEDED",
                "E_CARD_TEXT_TOO_DENSE",
                "E_TERMINAL_FORBIDDEN_BY_DNA",
                "E_LOOP_REQUIRES_FLYWHEEL",
                "E_TITLE_GRAMMAR_VIOLATION",
            ):
                self.assertIn(exp, codes, f"Missing {exp} in {codes}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
