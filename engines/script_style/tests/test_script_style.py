"""Unit tests for engines/script_style."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.script_style.src.cues import strip_director_cues
from engines.script_style.src.linter import lint_script, lint_title
from engines.script_style.src.retriever import retrieve_style_anchors
from engines.script_style.src.review_gate import build_review_rubric, evaluate_review_gate


class TestScriptStyle(unittest.TestCase):
    def test_retrieve_fallback_public_and_private_rag(self) -> None:
        res_pub = retrieve_style_anchors(REPO_ROOT / "community-profiles" / "tech-warm-paper", "先说结论 步骤", top_k=3)
        self.assertTrue(res_pub["ok"])
        self.assertEqual(res_pub["source_mode"], "public_style_dna")
        self.assertGreaterEqual(len(res_pub["results"]), 1)

        with tempfile.TemporaryDirectory() as tmp:
            prof = Path(tmp) / "p"
            (prof / "private" / "corpus").mkdir(parents=True)
            (prof / "public").mkdir(parents=True)
            (prof / "private" / "corpus" / "rag_chunks.jsonl").write_text(
                json.dumps({"chunk_id": "c1", "text": "咱们直接跑一遍自动化脚本看结果。"}, ensure_ascii=False) + "\n"
                + json.dumps({"chunk_id": "c2", "text": "今天聊聊咖啡豆烘焙曲线。"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            res_priv = retrieve_style_anchors(prof, "自动化脚本", top_k=1)
            self.assertEqual(res_priv["source_mode"], "private_rag")
            self.assertEqual(res_priv["results"][0]["chunk_id"], "c1")

            # Also accept snippet_id / pattern_tags / category / usage_note schema
            (prof / "private" / "corpus" / "rag_chunks.jsonl").write_text(
                json.dumps({
                    "snippet_id": "SNP_001",
                    "category": "opening",
                    "pattern_tags": ["低门槛开场"],
                    "usage_note": "借鉴干脆起手式",
                    "text": "只需要五分钟就能搭好。",
                }, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            res_snip = retrieve_style_anchors(prof, "低门槛开场", top_k=1)
            self.assertEqual(res_snip["results"][0]["chunk_id"], "SNP_001")
            self.assertEqual(res_snip["results"][0]["category"], "opening")
            self.assertEqual(res_snip["results"][0]["usage_note"], "借鉴干脆起手式")

    def test_lint_catches_cliches_extreme_url_and_circuit_breaker(self) -> None:
        bad_script = (
            "之前我录过一期视频，今天不仅讲方法更讲底层赋能。\n"
            "这是最好最强 100% 稳的方法，点击 https://example.com 查看。\n"
            "【未闭合导演指令\n"
        )
        # With explicit zh-CN ruleset + warm-paper profile, catches all clichés, extremes, URL & bracket error
        res = lint_script(bad_script, profile_dir=REPO_ROOT / "community-profiles" / "tech-warm-paper", platform="xiaohongshu", round_num=3, max_rounds=3, ruleset="zh-CN")
        self.assertFalse(res["ok"])
        codes = {f["code"] for f in res["findings"]}
        for exp in ("deai_cliche", "extreme_or_avoid_word", "clean_platform_url", "unclosed_cue_bracket"):
            self.assertIn(exp, codes)
        self.assertEqual(res["repair_ticket"]["status"], "CIRCUIT_BREAKER_TRIPPED")

        # Standalone with ruleset="zh-CN" catches default Chinese rules without profile
        res_rs = lint_script(bad_script, platform="generic", round_num=3, max_rounds=3, ruleset="zh-CN")
        rs_codes = {f["code"] for f in res_rs["findings"]}
        for exp in ("slow_cold_open", "deai_cliche", "deai_pattern_not_only_but_also", "extreme_or_avoid_word", "unclosed_cue_bracket"):
            self.assertIn(exp, rs_codes)

        # Standalone WITHOUT profile and WITHOUT ruleset: generic syntax check only (no hidden Chinese rules)
        neutral_res = lint_script("A clean English script with no brackets issues.\n")
        self.assertTrue(neutral_res["ok"], neutral_res)

    def test_lint_counts_transitions_and_catchphrases_for_quirks(self) -> None:
        text = (
            "先说结论，这套流程其实挺省心啊。咱们按顺序走，换句话说就是把规则写进脚本里吧。"
            + "接下来看具体操作和效果呢，其实这里有个容易忽略的点。" * 12
        )
        res = lint_script(text, profile_dir=REPO_ROOT / "community-profiles" / "tech-warm-paper", platform="bilibili")
        self.assertGreater(res["catchphrase_hits"], 0)
        self.assertGreater(res["transition_hits"], 0)
        self.assertGreaterEqual(res["quirks_per_1k"], 3.0)

    def test_strip_director_cues_zero_residue(self) -> None:
        raw = "【全屏开场】先直接看结果。\n【PAUSE_CLICK_PLAY: demo_01】\n【左下圆窗】咱们按三步走。"
        res = strip_director_cues(raw)
        self.assertTrue(res["ok"])
        self.assertEqual(res["cue_count"], 3)
        self.assertNotIn("【", res["clean_text"])
        self.assertNotIn("】", res["clean_text"])
        self.assertEqual(res["director_cues"][1]["action_type"], "audio_insert")
        self.assertTrue(res["director_cues"][1].get("standalone"))
        self.assertEqual(res["director_cues"][1].get("insert_after_beat"), 1)

        with self.assertRaises(ValueError):
            strip_director_cues("【没有闭合")

    def test_review_gate_rubric_pass_fail_and_circuit_breaker(self) -> None:
        rubric = build_review_rubric(REPO_ROOT / "community-profiles" / "tech-warm-paper")
        self.assertEqual(sum(d["weight_points"] for d in rubric["dimensions"]), 100)

        pass_res = evaluate_review_gate({
            "round_num": 1,
            "reviews": [
                {"reviewer": "r1", "total_score": 92, "p0_count": 0},
                {"reviewer": "r2", "total_score": 91, "p0_count": 0},
            ],
        })
        self.assertTrue(pass_res["ok"])
        self.assertEqual(pass_res["status"], "PASS")

        fail_res = evaluate_review_gate({
            "round_num": 3,
            "reviews": [
                {"reviewer": "r1", "total_score": 94, "p0_count": 0},
                {"reviewer": "r2", "total_score": 86, "p0_count": 1, "issues": ["开场拖沓"]},
            ],
        }, max_rounds=3)
        self.assertFalse(fail_res["ok"])
        self.assertEqual(fail_res["status"], "CIRCUIT_BREAKER_TRIPPED")

    def test_v12_expression_guardrails_title_grammar_and_platform_zero_terms(self) -> None:
        warm = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        dark = REPO_ROOT / "community-profiles" / "geek-dark-minimal"

        # 1. TOC opening blocked on warm-paper (forbid_table_of_contents_opening=true), allowed on geek-dark (false)
        toc_script = "今天咱们过四件事，直接看结果。\n这套配置不是为了炫技，而是为了提效。\n本期内容干货满满，建议收藏转发。\n"
        res_w = lint_script(toc_script, profile_dir=warm, platform="bilibili")
        self.assertFalse(res_w["ok"])
        codes_w = {f["code"] for f in res_w["findings"]}
        self.assertIn("toc_opening_forbidden", codes_w)
        self.assertIn("empty_not_a_but_b", codes_w)
        self.assertIn("marketing_soup_or_host_bridge", codes_w)

        res_d = lint_script("今天咱们过四件事，先看测试基线数据。\n", profile_dir=dark, platform="bilibili")
        codes_d = {f["code"] for f in res_d["findings"]}
        self.assertNotIn("toc_opening_forbidden", codes_d)

        # 2. XHS strict zero terms blocked from channel_dna.platform_compliance_gates
        xhs_bad = lint_script("代码开源在 GitHub 上，欢迎去 B站 关注我看完整版。\n", profile_dir=warm, platform="xiaohongshu")
        self.assertFalse(xhs_bad["ok"])
        self.assertTrue(any(f["code"] == "platform_strict_zero_term" for f in xhs_bad["findings"]))

        # 3. lint_title enforces short-title grammar & platform limits
        t_ok = lint_title("我搭了一套全自动视频工作流！实测", profile_dir=warm, platform="bilibili")
        self.assertTrue(t_ok["ok"], t_ok)

        t_bad = lint_title("震惊！建议立刻收藏：选题·写稿·配音·剪辑去GitHub看", profile_dir=warm, platform="xiaohongshu")
        self.assertFalse(t_bad["ok"])
        t_codes = {f["code"] for f in t_bad["findings"]}
        for exp in (
            "title_exceeds_platform_max",
            "title_clickbait_forbidden",
            "title_jargon_list_forbidden",
            "title_platform_zero_term",
        ):
            self.assertIn(exp, t_codes, f"Missing {exp} in {t_codes}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
