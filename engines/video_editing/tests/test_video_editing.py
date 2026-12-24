"""Unit tests for engines/video_editing."""
from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.video_editing.src.editing import (
    audit_cover,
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

            # Without bgm_wav: no fake <BGM_WAV> placeholder
            mp_no = build_master_plan(prof, td / "base.mp4", td / "voice.wav", None, td / "master_no", platform="xiaohongshu")
            self.assertTrue(mp_no["ok"])
            self.assertTrue(mp_no["plan"]["requires_bgm_wav"])
            self.assertIsNone(mp_no["plan"]["commands"]["with_bgm"])
            no_cmd = mp_no["plan"]["commands"]["no_bgm"]
            self.assertIn("0:v:0", no_cmd)
            self.assertIn("1:a:0", no_cmd)
            self.assertIn("-shortest", no_cmd)

            # With bgm_wav: verify every [N:a]/[N:v] stream index is strictly < number of -i inputs
            mp = build_master_plan(prof, td / "base.mp4", td / "voice.wav", td / "bgm.wav", td / "master", platform="xiaohongshu")
            self.assertTrue(mp["ok"])
            self.assertFalse(mp["plan"]["requires_bgm_wav"])
            w_cmd = mp["plan"]["commands"]["with_bgm"]
            n_inputs = w_cmd.count("-i")
            self.assertEqual(n_inputs, 2)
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
