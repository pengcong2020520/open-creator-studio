"""Unit tests for engines/video_editing."""
from __future__ import annotations

import json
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
    def test_subtitle_lint_passes_clean_and_blocks_bad(self) -> None:
        prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            ok = subtitle_lint_and_emit(
                [{"start_s": 0.0, "end_s": 2.2, "text": "三步搭好自动化"}],
                profile_dir=prof,
                out_srt=td / "clean.srt",
                out_qa=td / "qa.json",
            )
            self.assertTrue(ok["ok"])
            self.assertTrue((td / "clean.srt").exists())

            bad = subtitle_lint_and_emit(
                [
                    {"start_s": 0.0, "end_s": 1.0, "text": "啊"},
                    {"start_s": 1.0, "end_s": 3.0, "text": "这是一条明显超过十四个字数限制的冗长字幕内容"},
                ],
                profile_dir=prof,
                double_bottom_caption=True,
            )
            self.assertFalse(bad["ok"])
            codes = {i["code"] for i in bad["qa"]["issues"]}
            self.assertIn("E_DOUBLE_BOTTOM_CAPTION", codes)
            self.assertIn("E_SINGLE_CHAR_ORPHAN", codes)
            self.assertIn("E_LINE_TOO_LONG", codes)

    def test_theme_tokens_switch_with_profile(self) -> None:
        t1 = build_theme_tokens(REPO_ROOT / "community-profiles" / "tech-warm-paper")
        t2 = build_theme_tokens(REPO_ROOT / "community-profiles" / "geek-dark-minimal")
        self.assertIn("#FAF7F2", t1["css"])
        self.assertIn("#111318", t2["css"])
        self.assertTrue(t1["tokens"]["underline_pixel_rule"]["require_bbox_measurement"])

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

    def test_master_plan_and_package_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof = REPO_ROOT / "community-profiles" / "tech-warm-paper"
            mp = build_master_plan(prof, td / "base.mp4", td / "voice.wav", td / "bgm.wav", td / "master", platform="xiaohongshu")
            self.assertTrue(mp["ok"])
            self.assertTrue(mp["plan"]["clean_no_external_links"])
            self.assertTrue(mp["plan"]["dual_version_outputs"]["same_video_stream_copy"])

            pkg = package_delivery(prof, "AI 工作流实测", [{"time": "00:00", "label": "开场"}], "点击 https://example.com 看最强方案", td / "delivery")
            self.assertTrue(pkg["ok"])
            copy_txt = Path(pkg["publish_copy_path"]).read_text(encoding="utf-8")
            # Xiaohongshu clean block strips URLs and extreme words
            xhs_section = copy_txt.split("## xiaohongshu")[1].split("## ")[0]
            self.assertNotIn("https://", xhs_section)
            self.assertNotIn("最强", xhs_section)


if __name__ == "__main__":
    unittest.main(verbosity=2)
