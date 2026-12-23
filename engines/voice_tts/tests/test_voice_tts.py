"""Unit tests for engines/voice_tts (v2.6 engineering locks)."""
from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.voice_tts.src.audio_ops import _rms_db, audit_wav, overlap_stitch, read_wav_mono, repair_tail_with_room_tone, write_wav_mono
from engines.voice_tts.src.normalizer import normalize_script_to_plan, spoken_unit_len
from engines.voice_tts.src.pace import build_pace_plan, compute_safe_tempo
from engines.voice_tts.src.render_cmd import build_render_command


class TestVoiceTTS(unittest.TestCase):
    def test_zero_cue_residue_guard(self) -> None:
        with self.assertRaises(ValueError):
            normalize_script_to_plan("【未剥离标记】先看结果。")

    def test_tilt_span_db_voiced_segment_average_ignores_short_transients(self) -> None:
        sr = 16000
        # 4s steady voiced tone with a brief 20ms high-frequency consonant burst at start
        samples = [
            0.3 * math.sin(2.0 * math.pi * (4200.0 if i < int(0.02 * sr) else 260.0) * (i / sr))
            for i in range(int(4.0 * sr))
        ]
        with tempfile.TemporaryDirectory() as tmp:
            wp = Path(tmp) / "voiced_4s.wav"
            write_wav_mono(wp, samples, sr=sr, bit_depth=16)
            aud = audit_wav(wp)
            tilt_check = next(c for c in aud["checks"] if c["metric"] == "tilt_span_db")
            self.assertTrue(tilt_check["pass"], tilt_check)
            self.assertLessEqual(tilt_check["value"], 3.0)

    def test_boundary_protected_polyphone_and_mixed_spoken_units(self) -> None:
        txt = "这2句很关键，但第2句、12句和22句不能乱改。今天试试 Qwen3-TTS 的 Workflow。"
        plan = normalize_script_to_plan(
            txt + "这里注意口癖、还得、空档和调优。",
            profile_dir=REPO_ROOT / "community-profiles" / "tech-warm-paper",
        )
        tts = plan["beats"][0]["tts_text"]
        self.assertIn("这两句", tts)
        self.assertIn("第2句", tts)
        self.assertIn("12句", tts)
        self.assertIn("22句", tts)
        self.assertIn("Work Flow", tts)
        # Polyphone hints activated from tech-warm-paper voice_lexicon.json
        ph_phrases = {h["phrase"] for h in plan["beats"][0]["polyphone_hints"]}
        for expected in ("口癖", "还得", "空档", "调优"):
            self.assertIn(expected, ph_phrases)
        self.assertGreaterEqual(plan["polyphone_hints_count"], 4)
        # Mixed ZH+EN spoken units must exceed raw Han char count
        self.assertGreater(spoken_unit_len("用 Qwen3-TTS 跑 Workflow"), 6)

        # Optional tts_replace performs literal TTS replacement
        with tempfile.TemporaryDirectory() as tmp:
            prof = Path(tmp) / "p"
            (prof / "public").mkdir(parents=True)
            (prof / "public" / "voice_lexicon.json").write_text(
                json.dumps({
                    "schema_version": "creator-dna/v1",
                    "english_terms": [],
                    "domain_acronyms": [],
                    "polyphones": [{"phrase": "调优", "reading_hint": "tiáo yōu", "tts_replace": "条优"}],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            p2 = normalize_script_to_plan("参数调优很关键。", profile_dir=prof)
            self.assertIn("条优", p2["beats"][0]["tts_text"])
            self.assertEqual(p2["beats"][0]["polyphone_hints"][0]["phrase"], "调优")

    def test_overspeed_anti_boost_lock(self) -> None:
        # Already fast beat (fast_clause_count >= 2) must NEVER get tempo > 1.00
        tempo, _, locked = compute_safe_tempo(raw_rate=4.2, desired_rate=4.8, fast_clause_count=2)
        self.assertLessEqual(tempo, 1.00)
        self.assertTrue(locked)

        # Max voiced han/s >= 5.9 must also lock tempo <= 1.00
        tempo2, _, locked2 = compute_safe_tempo(raw_rate=4.3, desired_rate=4.9, max_voiced_han_s=6.1)
        self.assertLessEqual(tempo2, 1.00)
        self.assertTrue(locked2)

        # Normal beat can accelerate gently within [0.93, 1.07]
        tempo3, _, locked3 = compute_safe_tempo(raw_rate=4.5, desired_rate=4.8, fast_clause_count=0, max_voiced_han_s=5.0)
        self.assertGreater(tempo3, 1.00)
        self.assertFalse(locked3)

        pp = build_pace_plan(
            {"target_spoken_units_per_sec": 4.8, "beats": [{"id": "B01"}, {"id": "B02"}]},
            observed_rates={"B01": {"raw_rate": 4.2, "fast_clause_count": 3}, "B02": {"raw_rate": 4.7}},
        )
        self.assertEqual(pp["overspeed_locked_beats"], 1)

    def test_room_tone_tail_repair_eliminates_digital_zero_cliff(self) -> None:
        sr = 24000
        # 0.3s tone followed by 0.12s pure digital zero (-120 dB)
        samples = [0.4 * math.sin(2.0 * math.pi * 240.0 * (i / sr)) for i in range(int(sr * 0.3))]
        samples.extend([0.0] * int(sr * 0.12))
        self.assertLess(_rms_db(samples[-1200:]), -100.0)

        repaired = repair_tail_with_room_tone(samples, sr, floor_dbfs=-48.0)
        tail_db = _rms_db(repaired[-1200:])
        self.assertGreater(tail_db, -53.0, f"Expected real room-tone floor, got {tail_db} dB")
        self.assertLess(tail_db, -42.0, f"Expected quiet tail, got {tail_db} dB")

    def test_stitch_exact_timeline_gap_overlap_and_plan_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            sr = 24000
            b1 = td / "b1.wav"
            b2 = td / "b2.wav"
            for fp, freq in ((b1, 220.0), (b2, 240.0)):
                s = [0.35 * math.sin(2.0 * math.pi * freq * (i / sr)) for i in range(int(sr * 0.5))]
                s.extend([0.0] * int(sr * 0.1))
                write_wav_mono(fp, s, sr=sr, bit_depth=16)

            plan_fp = td / "tts_plan.json"
            plan_fp.write_text(json.dumps({
                "beats": [
                    {"id": "B01", "display_text": "第一拍演示文本", "gap_after_ms": 500},
                    {"id": "B02", "display_text": "第二拍演示文本", "gap_after_ms": 300},
                ]
            }, ensure_ascii=False), encoding="utf-8")

            out_wav = td / "stitched.wav"
            out_mf = td / "audio_manifest.json"
            res = overlap_stitch([b1, b2], gaps_ms=[], out_wav=out_wav, manifest_path=out_mf, xfade_ms=36.0, plan_path=plan_fp)
            self.assertTrue(res["ok"])
            beats = res["manifest"]["beats"]
            self.assertEqual(len(beats), 2)
            self.assertAlmostEqual(beats[0]["start_s"], 0.0, places=4)
            self.assertAlmostEqual(beats[0]["end_s"], 0.6, places=4)
            self.assertAlmostEqual(beats[1]["start_s"], 1.1, places=4)
            self.assertAlmostEqual(beats[1]["end_s"], 1.7, places=4)
            self.assertEqual(beats[0]["text"], "第一拍演示文本")
            self.assertEqual(beats[1]["text"], "第二拍演示文本")

            # gap=0 equal-power crossfade must align B02 start_s to len(b1) - xfade
            ov_wav = td / "ov.wav"
            res_ov = overlap_stitch([b1, b2], gaps_ms=[0], out_wav=ov_wav, xfade_ms=36.0)
            b_ov = res_ov["manifest"]["beats"]
            self.assertAlmostEqual(b_ov[1]["start_s"], 0.6 - 0.036, places=3)
            self.assertAlmostEqual(b_ov[1]["end_s"], 1.2 - 0.036, places=3)

            aud = audit_wav(out_wav)
            self.assertTrue(aud["ok"], aud)
            self.assertEqual(aud["verdict"], "PASS")

    def test_read_wav_mono_picks_highest_rms_channel(self) -> None:
        import struct
        import wave
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "stereo.wav"
            sr = 16000
            raw = bytearray()
            for i in range(1600):
                left = 0  # silent channel 0
                right = int(0.4 * 32767 * math.sin(2.0 * math.pi * 220.0 * (i / sr)))
                raw.extend(struct.pack("<hh", left, right))
            with wave.open(str(fp), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(bytes(raw))
            mono, out_sr, _ = read_wav_mono(fp)
            self.assertEqual(out_sr, sr)
            self.assertGreater(_rms_db(mono), -15.0)

    def test_render_cmd_l0_and_l1_config_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            plan_fp = td / "tts_plan.json"
            plan_fp.write_text("{}", encoding="utf-8")
            dry_wav = td / "dry.wav"

            r0 = build_render_command(plan_fp, td / "out", tier="L0", dry_run_wav=dry_wav)
            self.assertTrue(r0["ok"])
            self.assertIn("Qwen/Qwen3-TTS-12Hz-1.7B-Base", r0["command"])
            self.assertIn("adapter_note", r0)
            self.assertTrue(dry_wav.exists())
            mono, sr, _ = read_wav_mono(dry_wav)
            self.assertEqual(sr, 24000)
            self.assertGreater(len(mono), 1000)

            prof = td / "prof"
            (prof / "private" / "voice").mkdir(parents=True)
            (prof / "private" / "voice" / "voice_config.json").write_text(
                json.dumps({
                    "finetuned_model_path": "local_model_dir",
                    "ref_audio_path": "local_ref.wav",
                    "wrapper_cli": "./custom_tts_wrapper.sh",
                    "target_lufs_video": -11.0,
                }),
                encoding="utf-8",
            )
            r1 = build_render_command(plan_fp, td / "out", tier="L1", profile_dir=prof)
            self.assertIn("local_model_dir", r1["command"])
            self.assertIn("local_ref.wav", r1["command"])
            self.assertEqual(r1["wrapper_cli"], "./custom_tts_wrapper.sh")
            self.assertEqual(r1["wrapper_command"][0], "./custom_tts_wrapper.sh")


if __name__ == "__main__":
    unittest.main(verbosity=2)
