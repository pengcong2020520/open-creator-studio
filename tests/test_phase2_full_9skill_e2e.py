"""Phase 2 full 9-Skill deterministic end-to-end integration test on BOTH community profiles."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

COACH_SH = REPO_ROOT / "engines" / "profile_coach" / "coach.sh"
MENTOR_SH = REPO_ROOT / "engines" / "clone_mentor" / "mentor.sh"
RETRO_SH = REPO_ROOT / "engines" / "growth_retro" / "retro.sh"
SCOUT_SH = REPO_ROOT / "engines" / "topic_scout" / "scout.sh"
SCRIPT_SH = REPO_ROOT / "engines" / "script_style" / "script.sh"
VOICE_SH = REPO_ROOT / "engines" / "voice_tts" / "voice.sh"
DIRECTOR_SH = REPO_ROOT / "engines" / "video_director" / "director.sh"
AVATAR_SH = REPO_ROOT / "engines" / "digital_human" / "avatar.sh"
EDIT_SH = REPO_ROOT / "engines" / "video_editing" / "edit.sh"
RETRO_TPL = REPO_ROOT / "engines" / "growth_retro" / "templates" / "quick_input_template.json"


class TestPhase2Full9SkillE2E(unittest.TestCase):
    def _run(self, cmd: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30)

    def test_all_nine_skills_switch_cleanly_between_community_profiles(self) -> None:
        expectations = [
            ("tech-warm-paper", "#FAF7F2", "#B4531A", "hybrid_restrained", True),
            ("geek-dark-minimal", "#111318", "#38BDF8", "none", False),
        ]
        for preset, exp_bg, exp_accent, exp_avatar_mode, exp_has_avatar_seg in expectations:
            with self.subTest(preset=preset), tempfile.TemporaryDirectory() as tmp:
                td = Path(tmp)
                prof = td / f"prof-{preset}"

                # Skill 1: creator-profile-coach
                self._run([str(COACH_SH), "init", "--target", str(prof), "--preset", preset])
                self._run([str(COACH_SH), "validate", "--profile", str(prof)])

                # Skill 2: creator-clone-mentor
                cue_out = td / "cue_card.md"
                self._run([str(MENTOR_SH), "cue-card", "--profile", str(prof), "--out", str(cue_out)])
                self.assertTrue(cue_out.exists())

                # Skill 3: creator-growth-retro (ingest -> diagnose -> evolve -> apply-patch --confirm)
                self._run([str(RETRO_SH), "ingest", "--profile", str(prof), "--input", str(RETRO_TPL), "--capture_id", "e2e_r1"])
                diag_fp = td / "diag.json"
                self._run([str(RETRO_SH), "diagnose", "--profile", str(prof), "--out_json", str(diag_fp)])
                evo_dir = td / "evo"
                evo_res = json.loads(self._run([str(RETRO_SH), "evolve", "--profile", str(prof), "--diagnosis", str(diag_fp), "--out_dir", str(evo_dir)]).stdout)
                self._run([str(RETRO_SH), "apply-patch", "--profile", str(prof), "--patch", evo_res["patch_path"], "--confirm"])
                self._run([str(COACH_SH), "validate", "--profile", str(prof)])

                # Skill 4: creator-topic-scout
                cands_fp = td / "cands.json"
                self._run([str(SCOUT_SH), "template", "--profile", str(prof), "--out", str(cands_fp)])
                scout_dir = td / "scout"
                sc_out = json.loads(self._run([str(SCOUT_SH), "score", "--profile", str(prof), "--candidates", str(cands_fp), "--out-dir", str(scout_dir)]).stdout)
                brief_fp = td / "topic_brief.json"
                self._run([str(SCOUT_SH), "brief", "--pool", str(scout_dir / "topic_pool.json"), "--topic-id", sc_out["top_topic_ids"][0], "--out", str(brief_fp)])

                # Skill 5: creator-script-style
                self._run([str(SCRIPT_SH), "retrieve", "--profile", str(prof), "--query", "先说结论 实操步骤"])
                script_fp = td / "FINAL_SCRIPT.md"
                script_fp.write_text(
                    "【全屏开场】先说结论，三步就能把自动化工作流搭起来，省掉大量重复操作。\n"
                    "【演示】先初始化个人风格档案，明确赛道定位与目标受众。\n"
                    "【演示】接着整理历史文稿或公开方法论，形成可复用的结构资产。\n"
                    "【终端】再运行本地确定性检查脚本，确认每项指标都满足验收基线。\n"
                    "【对比】把改前和改后的结果放到同一屏对比，差异一眼就能看出来。\n"
                    "【演示】配音环节自动处理多音字边界和自然房声气口，听感更连贯平稳。\n"
                    "【演示】分镜导演按档案配色自动生成离线审稿板，换主题只需要切换档案。\n"
                    "【收尾】最后对照检查单核验精简字幕、封面对比度与双版母带参数。\n",
                    encoding="utf-8",
                )
                self._run([str(SCRIPT_SH), "lint", "--script", str(script_fp), "--profile", str(prof), "--platform", "xiaohongshu"])
                clean_txt = td / "clean.txt"
                cues_fp = td / "cues.json"
                self._run([str(SCRIPT_SH), "strip-cues", "--script", str(script_fp), "--out-text", str(clean_txt), "--out-cues", str(cues_fp)])

                # Skill 6: creator-voice-tts
                plan_fp = td / "tts_plan.json"
                self._run([str(VOICE_SH), "normalize", "--script", str(clean_txt), "--profile", str(prof), "--out", str(plan_fp)])
                pace_fp = td / "pace_plan.json"
                self._run([str(VOICE_SH), "pace-plan", "--plan", str(plan_fp), "--out", str(pace_fp)])
                b1 = td / "b1.wav"
                self._run([str(VOICE_SH), "render-cmd", "--plan", str(plan_fp), "--out-dir", str(td), "--tier", "L0", "--dry-run-wav", str(b1)])
                out_wav = td / "main.wav"
                out_mf = td / "audio_manifest.json"
                self._run([str(VOICE_SH), "stitch", "--wavs", str(b1), "--out-wav", str(out_wav), "--out-manifest", str(out_mf)])
                self._run([str(VOICE_SH), "audit", "--wav", str(out_wav), "--pace-plan", str(pace_fp)])

                # Skill 7: creator-video-director
                dir_out = td / "director"
                self._run([str(DIRECTOR_SH), "plan", "--profile", str(prof), "--script", str(script_fp), "--cues", str(cues_fp), "--mode", "auto", "--out-dir", str(dir_out)])
                sb_html = dir_out / "storyboard.html"
                self._run([str(DIRECTOR_SH), "storyboard", "--shotlist", str(dir_out / "shotlist.json"), "--out", str(sb_html)])
                sb_txt = sb_html.read_text(encoding="utf-8")
                self.assertIn(exp_bg, sb_txt)
                self.assertIn(exp_accent, sb_txt)

                # Skill 8: creator-digital-human
                av_plan_fp = td / "avatar_plan.json"
                av_out = json.loads(self._run([str(AVATAR_SH), "plan", "--profile", str(prof), "--total-duration-sec", "120", "--out", str(av_plan_fp)]).stdout)
                self.assertEqual(av_out["avatar_mode"], exp_avatar_mode)
                self.assertEqual(av_out["segment_count"] > 0, exp_has_avatar_seg)

                # Skill 9: creator-video-editing
                tok = json.loads(self._run([str(EDIT_SH), "theme-tokens", "--profile", str(prof)]).stdout)
                self.assertEqual(tok["palette"]["bg"], exp_bg)
                self.assertEqual(tok["palette"]["accent"], exp_accent)
                self._run([str(EDIT_SH), "master-plan", "--profile", str(prof), "--base-video", str(td / "base.mp4"), "--voice-wav", str(out_wav), "--platform", "xiaohongshu", "--out-dir", str(td / "master")])
                self._run([str(EDIT_SH), "package-delivery", "--profile", str(prof), "--title", "AI 工作流实测", "--summary", "三步复现完整工作流", "--out-dir", str(td / "delivery")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
