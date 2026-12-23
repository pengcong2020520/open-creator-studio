"""Unit tests for engines/topic_scout."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.topic_scout.src.scoring import build_template, lock_topic_brief, score_candidates


class TestTopicScout(unittest.TestCase):
    def test_template_reads_channel_dna(self) -> None:
        tpl = build_template(REPO_ROOT / "community-profiles" / "tech-warm-paper")
        self.assertEqual(tpl["profile_id"], "tech-warm-paper")
        self.assertGreaterEqual(len(tpl["candidates"]), 2)
        self.assertIn("host_agent_prompt", tpl)

    def test_score_saturation_extreme_words_and_brief_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof = td / "prof"
            (prof / "public").mkdir(parents=True)
            (prof / "private" / "analytics" / "latest").mkdir(parents=True)
            # Copy community preset
            for src in (REPO_ROOT / "community-profiles" / "tech-warm-paper" / "public").glob("*.json"):
                (prof / "public" / src.name).write_bytes(src.read_bytes())
            (prof / "public" / "growth_roadmap.md").write_text("重点攻坚：自动化 工作流\n", encoding="utf-8")
            (prof / "private" / "analytics" / "latest" / "summary.json").write_text(
                json.dumps({"works_cross_platform": [{"canonical_title": "AI 重复选题实测教程"}]}),
                encoding="utf-8",
            )

            cands = td / "cands.json"
            cands.write_text(json.dumps({
                "candidates": [
                    {
                        "id": "good_1",
                        "title": "最好用的 AI 自动化工作流搭建教程 100%",
                        "summary": "开源复现参数清单与避坑",
                        "pain_point": "反复试错没标准",
                        "keywords": ["AI", "自动化", "工作流"],
                        "heat_score": 88,
                        "outlier_ratio": 3.0,
                        "age_days": 2,
                        "unique_angle": "前后对照",
                    },
                    {
                        "id": "repeat_1",
                        "title": "AI 重复选题实测教程",
                        "summary": "融资八卦传闻",
                        "heat_score": 40,
                        "outlier_ratio": 0.8,
                        "age_days": 20,
                    },
                ]
            }, ensure_ascii=False), encoding="utf-8")

            out_dir = td / "out"
            res = score_candidates(prof, cands, top_n=5, out_dir=out_dir)
            self.assertTrue(res["ok"])
            topics = res["pool"]["topics"]
            self.assertEqual(topics[0]["topic_id"], "good_1")
            self.assertGreater(topics[1]["score_breakdown"]["saturation_penalty"], 0.0)
            # Title drafts must strip extreme words
            for t in topics[0]["title_ideas"].values():
                self.assertNotIn("最好", t)
                self.assertNotIn("100%", t)

            brief_path = td / "topic_brief.json"
            br = lock_topic_brief(out_dir / "topic_pool.json", "good_1", brief_path)
            self.assertTrue(br["ok"])
            self.assertEqual(br["brief"]["downstream"], "creator-script-style")

    def test_score_accepts_topic_id_tags_and_heat_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            cands = td / "alias_cands.json"
            cands.write_text(json.dumps({
                "candidates": [
                    {
                        "topic_id": "T01",
                        "title": "AI 开源工作流实测",
                        "tags": ["AI", "开源", "工作流"],
                        "heat": 90,
                        "outlier_ratio": 2.5,
                    }
                ]
            }, ensure_ascii=False), encoding="utf-8")
            res = score_candidates(REPO_ROOT / "community-profiles" / "tech-warm-paper", cands)
            self.assertTrue(res["ok"])
            item = res["pool"]["topics"][0]
            self.assertEqual(item["topic_id"], "T01")
            self.assertGreater(item["score_breakdown"]["heat_timeliness"], 60.0)
            self.assertIn("AI", item["matched_keywords"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
