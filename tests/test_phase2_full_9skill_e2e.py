"""Phase 2 full 9-Skill deterministic end-to-end integration test on BOTH community profiles."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest

from tests.avatar_fixtures import measured_segment
from tests.media_fixtures import attach_media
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
                    "【全屏开场】先说结论，三步搭好工作流。\n"
                    "【PAUSE_CLICK_PLAY: demo_01】\n"
                    "【演示】先初始化个人风格档案。\n"
                    "【演示】整理公开方法论与结构。\n"
                    "【终端】运行确定性检查脚本。\n"
                    "【对比】改前改后同屏对比差异。\n"
                    "【演示】自动处理多音字与房声。\n"
                    "【收尾】核验精简字幕与双版母带。\n",
                    encoding="utf-8",
                )
                self._run([str(SCRIPT_SH), "lint", "--script", str(script_fp), "--profile", str(prof), "--platform", "xiaohongshu"])
                clean_txt = td / "clean.txt"
                cues_fp = td / "cues.json"
                self._run([str(SCRIPT_SH), "strip-cues", "--script", str(script_fp), "--out-text", str(clean_txt), "--out-cues", str(cues_fp)])

                # Skill 6: creator-voice-tts (chain clean.txt -> tts_plan -> stitch --plan -> audio_manifest with text)
                plan_fp = td / "tts_plan.json"
                self._run([str(VOICE_SH), "normalize", "--script", str(clean_txt), "--profile", str(prof), "--out", str(plan_fp)])
                tts_plan = json.loads(plan_fp.read_text(encoding="utf-8"))
                pace_fp = td / "pace_plan.json"
                self._run([str(VOICE_SH), "pace-plan", "--plan", str(plan_fp), "--out", str(pace_fp)])
                beat_wavs: list[str] = []
                for bi in range(len(tts_plan["beats"])):
                    bw = td / f"b{bi + 1}.wav"
                    self._run([str(VOICE_SH), "render-cmd", "--plan", str(plan_fp), "--out-dir", str(td), "--tier", "L0", "--dry-run-wav", str(bw)])
                    beat_wavs.append(str(bw))
                out_wav = td / "main.wav"
                out_mf = td / "audio_manifest.json"
                self._run([str(VOICE_SH), "stitch", "--wavs", *beat_wavs, "--plan", str(plan_fp), "--out-wav", str(out_wav), "--out-manifest", str(out_mf)])
                self._run([str(VOICE_SH), "audit", "--wav", str(out_wav), "--pace-plan", str(pace_fp), "--manifest", str(out_mf)])
                mf_data = json.loads(out_mf.read_text(encoding="utf-8"))
                self.assertTrue(all(b.get("text") for b in mf_data["beats"]), "stitch --plan must populate beat text")

                # Skill 7: creator-video-director (chain real audio_manifest.json + cues.json)
                dir_out = td / "director"
                self._run([
                    str(DIRECTOR_SH), "plan",
                    "--profile", str(prof),
                    "--script", str(script_fp),
                    "--audio-manifest", str(out_mf),
                    "--cues", str(cues_fp),
                    "--mode", "auto",
                    "--out-dir", str(dir_out),
                ])
                shotlist_fp = dir_out / "shotlist.json"
                collected = attach_media(json.loads(shotlist_fp.read_text(encoding="utf-8")), td / "collected")
                shotlist_fp.write_text(json.dumps(collected, ensure_ascii=False), encoding="utf-8")
                self._run([str(DIRECTOR_SH), "validate", "--shotlist", str(shotlist_fp), "--profile", str(prof)])
                sl_data = json.loads(shotlist_fp.read_text(encoding="utf-8"))
                self.assertEqual(sl_data["shots"][0]["phase"], "hook")
                self.assertTrue(any(s["visual_kind"] == "audio_wave_stage" and s["phase"] == "insert" for s in sl_data["shots"]))
                sb_html = dir_out / "storyboard.html"
                self._run([str(DIRECTOR_SH), "storyboard", "--shotlist", str(shotlist_fp), "--out", str(sb_html)])
                sb_txt = sb_html.read_text(encoding="utf-8")
                self.assertIn(exp_bg, sb_txt)
                self.assertIn(exp_accent, sb_txt)

                # Skill 8: creator-digital-human (chain real shotlist.json -> pack -> verify)
                av_plan_fp = td / "avatar_plan.json"
                av_out = json.loads(self._run([
                    str(AVATAR_SH), "plan",
                    "--profile", str(prof),
                    "--total-duration-sec", str(max(20.0, sl_data["total_duration_sec"])),
                    "--shotlist", str(shotlist_fp),
                    "--out", str(av_plan_fp),
                ]).stdout)
                self.assertEqual(av_out["avatar_mode"], exp_avatar_mode)
                self.assertEqual(av_out["segment_count"] > 0, exp_has_avatar_seg)
                bundle_dir = td / "avatar_bundle"
                self._run([str(AVATAR_SH), "pack", "--plan", str(av_plan_fp), "--out-dir", str(bundle_dir)])
                self.assertTrue((bundle_dir / "run_avatar_colab.ipynb").exists())
                if exp_has_avatar_seg:
                    audio, video, metrics = measured_segment(av_plan_fp, td / "measured")
                    metrics_fp = td / "avatar_metrics.json"
                    metrics_fp.write_text(json.dumps(metrics), encoding="utf-8")
                    self._run([str(AVATAR_SH), "verify", "--metrics", str(metrics_fp), "--plan", str(av_plan_fp),
                               "--audio", str(audio), "--video", str(video), "--profile", str(prof)])
                else:
                    self.assertEqual(json.loads(av_plan_fp.read_text(encoding="utf-8"))["segments"], [])

                # Skill 9: creator-video-editing (chain real audio_manifest.json into subtitle-lint!)
                tok = json.loads(self._run([str(EDIT_SH), "theme-tokens", "--profile", str(prof)]).stdout)
                self.assertEqual(tok["palette"]["bg"], exp_bg)
                self.assertEqual(tok["palette"]["accent"], exp_accent)
                sub_srt = td / "clean.srt"
                sub_qa = td / "subtitle_qa.json"
                sub_res = subprocess.run(
                    [str(EDIT_SH), "subtitle-lint", "--input", str(out_mf), "--profile", str(prof), "--out-srt", str(sub_srt), "--out-qa", str(sub_qa)],
                    capture_output=True, text=True, timeout=30,
                )
                self.assertTrue(sub_qa.exists())
                self.assertIn("entry_count", sub_res.stdout)
                # Ensure concise subtitle JSON list also passes cleanly
                concise_fp = td / "concise_subs.json"
                concise_fp.write_text(json.dumps([
                    {"start_s": 0.0, "end_s": 2.0, "text": "三步搭好工作流"},
                    {"start_s": 2.0, "end_s": 4.0, "text": "用 Qwen3 TTS 合成"},
                ], ensure_ascii=False), encoding="utf-8")
                self._run([str(EDIT_SH), "subtitle-lint", "--input", str(concise_fp), "--profile", str(prof), "--out-srt", str(sub_srt)])
                self._run([str(EDIT_SH), "master-plan", "--shotlist", str(shotlist_fp), "--profile", str(prof), "--base-video", str(td / "base.mp4"), "--voice-wav", str(out_wav), "--platform", "xiaohongshu", "--out-dir", str(td / "master")])
                self._run([str(EDIT_SH), "package-delivery", "--profile", str(prof), "--title", "AI 工作流实测", "--summary", "三步复现完整工作流", "--out-dir", str(td / "delivery")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
