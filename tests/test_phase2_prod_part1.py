"""Phase 2 PR #2 end-to-end pipeline test: topic_scout -> script_style -> voice_tts."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
COACH_SH = REPO_ROOT / "engines" / "profile_coach" / "coach.sh"
SCOUT_SH = REPO_ROOT / "engines" / "topic_scout" / "scout.sh"
SCRIPT_SH = REPO_ROOT / "engines" / "script_style" / "script.sh"
VOICE_SH = REPO_ROOT / "engines" / "voice_tts" / "voice.sh"


class TestPhase2ProdPart1Pipeline(unittest.TestCase):
    def _run(self, cmd: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30)

    def test_scout_script_voice_chain_for_both_presets(self) -> None:
        for preset in ("tech-warm-paper", "geek-dark-minimal"):
            with self.subTest(preset=preset), tempfile.TemporaryDirectory() as tmp:
                td = Path(tmp)
                prof = td / f"prof-{preset}"
                self._run([str(COACH_SH), "init", "--target", str(prof), "--preset", preset])

                # 1. topic_scout: template -> score -> brief
                tpl_fp = td / "cands.json"
                self._run([str(SCOUT_SH), "template", "--profile", str(prof), "--out", str(tpl_fp)])
                pool_dir = td / "scout_out"
                sc_res = self._run([
                    str(SCOUT_SH), "score",
                    "--profile", str(prof),
                    "--candidates", str(tpl_fp),
                    "--top", "5",
                    "--out-dir", str(pool_dir),
                ])
                top_id = json.loads(sc_res.stdout)["top_topic_ids"][0]
                brief_fp = td / "topic_brief.json"
                self._run([
                    str(SCOUT_SH), "brief",
                    "--pool", str(pool_dir / "topic_pool.json"),
                    "--topic-id", top_id,
                    "--out", str(brief_fp),
                ])
                self.assertTrue(brief_fp.exists())

                # 2. script_style: retrieve -> lint -> review-gate -> strip-cues
                ret_res = self._run([
                    str(SCRIPT_SH), "retrieve",
                    "--profile", str(prof),
                    "--query", "先说结论 实操步骤",
                    "--top", "3",
                ])
                self.assertTrue(json.loads(ret_res.stdout)["ok"])

                final_script = td / "FINAL_SCRIPT.md"
                final_script.write_text(
                    "【全屏开场】先说结论，这套流程三步就能跑起来，省掉重复试错。\n"
                    "【左下圆窗】咱们按顺序走，这2句参数很关键，但第2句先别急着改。今天测试 Qwen3-TTS 的 Workflow。\n",
                    encoding="utf-8",
                )
                lint_res = self._run([
                    str(SCRIPT_SH), "lint",
                    "--script", str(final_script),
                    "--profile", str(prof),
                    "--platform", "xiaohongshu",
                ])
                self.assertTrue(json.loads(lint_res.stdout)["ok"])

                scores_fp = td / "scores.json"
                scores_fp.write_text(json.dumps({
                    "round_num": 1,
                    "reviews": [
                        {"reviewer": "perspective_a", "total_score": 93, "p0_count": 0},
                        {"reviewer": "perspective_b", "total_score": 91, "p0_count": 0},
                    ],
                }), encoding="utf-8")
                rg_res = self._run([str(SCRIPT_SH), "review-gate", "--scores", str(scores_fp), "--threshold", "90"])
                self.assertTrue(json.loads(rg_res.stdout)["ok"])

                clean_txt = td / "spoken_clean.txt"
                cues_json = td / "director_cues.json"
                self._run([
                    str(SCRIPT_SH), "strip-cues",
                    "--script", str(final_script),
                    "--out-text", str(clean_txt),
                    "--out-cues", str(cues_json),
                ])
                self.assertNotIn("【", clean_txt.read_text(encoding="utf-8"))

                # 3. voice_tts: normalize -> pace-plan -> render-cmd (dry-run WAV) -> stitch -> audit
                plan_fp = td / "tts_plan.json"
                self._run([
                    str(VOICE_SH), "normalize",
                    "--script", str(clean_txt),
                    "--profile", str(prof),
                    "--out", str(plan_fp),
                ])
                pace_fp = td / "pace_plan.json"
                self._run([
                    str(VOICE_SH), "pace-plan",
                    "--plan", str(plan_fp),
                    "--out", str(pace_fp),
                ])

                wavs = []
                for beat in json.loads(plan_fp.read_text())["beats"]:
                    wav = td / (beat["id"] + ".wav")
                    self._run([str(VOICE_SH), "render-cmd", "--plan", str(plan_fp), "--out-dir", str(td),
                               "--tier", "L0", "--dry-run-wav", str(wav)])
                    wavs.append(str(wav))

                out_wav = td / "main_voice.wav"
                out_mf = td / "audio_manifest.json"
                self._run([
                    str(VOICE_SH), "stitch",
                    "--wavs", *wavs, "--plan", str(plan_fp),
                    "--out-wav", str(out_wav),
                    "--out-manifest", str(out_mf),
                ])
                aud_res = self._run([str(VOICE_SH), "audit", "--wav", str(out_wav), "--pace-plan", str(pace_fp), "--manifest", str(out_mf)])
                aud_data = json.loads(aud_res.stdout)
                self.assertTrue(aud_data["ok"], aud_data)
                self.assertTrue(out_mf.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
