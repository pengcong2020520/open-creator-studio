"""Comprehensive Phase 1 regression tests for open-creator-studio (P0/P1/P2 covered)."""
from __future__ import annotations

import ast
import base64
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
import zipfile
import zlib
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.clone_mentor.src.cue_card import generate_cue_card, render_cue_card_markdown
from engines.clone_mentor.src.eval_report import build_eval_report, render_eval_markdown
from engines.clone_mentor.src.guide import build_guide, render_guide_markdown
from engines.clone_mentor.src.media_audit import audit_file, audit_metrics
from engines.clone_mentor.src.train_packer import (
    GPU_PROFILES,
    build_training_notebook,
    strip_ipython_magics,
    write_training_notebook,
)
from engines.profile_coach.src.benchmark_adopt import adopt_benchmark
from engines.profile_coach.src.init_profile import init_profile
from engines.profile_coach.src.pack_io import MAX_UNCOMPRESSED_BYTES, export_pack, import_pack
from engines.profile_coach.src.style_extractor import extract_style, sanitize_text
from engines.profile_coach.src.validator import PUBLIC_FILES, validate_profile
from scripts.privacy_release_gate import run_gate


def _write_synthetic_wav_pcm(
    path: Path,
    sr: int = 48000,
    dur_sec: float = 0.5,
    freqs_hz: tuple[float, ...] = (440.0,),
    bit_depth: int = 16,
    clip: bool = False,
    stereo_ch1_only: bool = False,
) -> None:
    """Synthesize a pure sine/multitone PCM WAV (16/24/32-bit) with trailing silence air."""
    n_total = int(sr * dur_sec)
    n_tone = int(sr * dur_sec * 0.7)
    n_ch = 2 if stereo_ch1_only else 1
    buf = bytearray()
    for i in range(n_total):
        if i < n_tone:
            amp = 1.0 if clip else (0.5 / max(1, len(freqs_hz)))
            val = sum(amp * math.sin(2.0 * math.pi * f * (i / sr)) for f in freqs_hz)
        else:
            val = 0.0002 if (i % 2 == 0) else -0.0002
        val = max(-1.0, min(1.0, val))
        for ch in range(n_ch):
            s = 0.0 if (stereo_ch1_only and ch == 0) else val
            if bit_depth == 16:
                iv = max(-32768, min(32767, int(s * 32767)))
                buf.extend(struct.pack("<h", iv))
            elif bit_depth == 24:
                iv = max(-8388608, min(8388607, int(s * 8388607)))
                if iv < 0:
                    iv += 0x1000000
                buf.extend(bytes((iv & 0xFF, (iv >> 8) & 0xFF, (iv >> 16) & 0xFF)))
            elif bit_depth == 32:
                iv = max(-2147483648, min(2147483647, int(s * 2147483647)))
                buf.extend(struct.pack("<i", iv))
            else:
                raise ValueError(bit_depth)

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(n_ch)
        wf.setsampwidth(bit_depth // 8)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def _write_synthetic_png(path: Path, text_chunk: tuple[str, str] | None = None) -> None:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    w, h = 16, 16
    raw = b"".join(b"\x00" + b"\xfa\xf7\xf2" * w for _ in range(h))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    parts = [b"\x89PNG\r\n\x1a\n", chunk(b"IHDR", ihdr)]
    if text_chunk is not None:
        k, v = text_chunk
        parts.append(chunk(b"tEXt", k.encode("latin-1") + b"\x00" + v.encode("utf-8")))
    parts.append(chunk(b"IDAT", zlib.compress(raw)))
    parts.append(chunk(b"IEND", b""))
    path.write_bytes(b"".join(parts))


SAMPLE_EMAIL = "sample" + "@" + "example.invalid"
SAMPLE_PHONE = "13" + "0" * 9


class TestSchemaAndCommunityProfiles(unittest.TestCase):
    def test_all_six_schemas_valid_json(self) -> None:
        schema_dir = REPO_ROOT / "spec" / "creator-dna-v1"
        spec_text = (schema_dir / "SPEC.md").read_text(encoding="utf-8")
        self.assertIn("growth_roadmap.md", spec_text)
        self.assertIn("voice/", spec_text)
        self.assertIn("avatar/", spec_text)
        for _, schema_file in PUBLIC_FILES:
            p = schema_dir / schema_file
            self.assertTrue(p.exists(), f"Missing schema: {schema_file}")
            data = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual(data.get("additionalProperties"), False)
            self.assertIn("required", data)

    def test_tech_warm_paper_profile_valid(self) -> None:
        prof_dir = REPO_ROOT / "community-profiles" / "tech-warm-paper"
        res = validate_profile(prof_dir)
        self.assertTrue(res["ok"], f"Errors: {res['errors']}")
        bv = json.loads((prof_dir / "public" / "brand_visual.json").read_text(encoding="utf-8"))
        eg = json.loads((prof_dir / "public" / "edit_grammar.json").read_text(encoding="utf-8"))
        self.assertEqual(bv["palette"]["bg"], "#FAF7F2")
        self.assertEqual(bv["palette"]["accent"], "#B4531A")
        self.assertEqual(eg["avatar_policy"]["mode"], "hybrid_restrained")
        self.assertAlmostEqual(eg["avatar_policy"]["target_ratio"], 0.1)
        self.assertLessEqual(eg["avatar_policy"]["fullscreen_open_sec"], 3.5)
        self.assertEqual(eg["avatar_policy"]["circle_diameter_px"], 252)
        self.assertFalse(eg["avatar_policy"]["silent_listen_enabled"])

    def test_geek_dark_minimal_profile_valid_and_distinct(self) -> None:
        prof_dir = REPO_ROOT / "community-profiles" / "geek-dark-minimal"
        res = validate_profile(prof_dir)
        self.assertTrue(res["ok"], f"Errors: {res['errors']}")
        bv = json.loads((prof_dir / "public" / "brand_visual.json").read_text(encoding="utf-8"))
        eg = json.loads((prof_dir / "public" / "edit_grammar.json").read_text(encoding="utf-8"))
        self.assertEqual(bv["polarity"], "dark")
        self.assertEqual(bv["palette"]["bg"], "#111318")
        self.assertEqual(bv["palette"]["accent"], "#38BDF8")
        self.assertEqual(eg["avatar_policy"]["mode"], "none")
        self.assertEqual(eg["avatar_policy"]["target_ratio"], 0.0)

    def test_validator_cross_field_and_schema_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "bad-profile"
            shutil.copytree(REPO_ROOT / "community-profiles" / "tech-warm-paper" / "public", dst / "public")

            bv_p = dst / "public" / "brand_visual.json"
            bv = json.loads(bv_p.read_text(encoding="utf-8"))
            bv["palette"]["bg"] = "not-a-hex"
            bv["unexpected_field"] = 123
            bv_p.write_text(json.dumps(bv), encoding="utf-8")

            sd_p = dst / "public" / "style_dna.json"
            sd = json.loads(sd_p.read_text(encoding="utf-8"))
            sd["pacing"]["sweet_spot_beat_chars"] = [80, 95]
            sd["pacing"]["max_beat_chars"] = 90
            sd["sentence_profile"]["p50_len_chars"] = 30.0
            sd["sentence_profile"]["p90_len_chars"] = 20.0
            sd_p.write_text(json.dumps(sd), encoding="utf-8")

            eg_p = dst / "public" / "edit_grammar.json"
            eg = json.loads(eg_p.read_text(encoding="utf-8"))
            eg["focus_overlays"]["underline_offset_px_range"] = [9, 5]
            eg_p.write_text(json.dumps(eg), encoding="utf-8")

            ch_p = dst / "public" / "channel_dna.json"
            ch = json.loads(ch_p.read_text(encoding="utf-8"))
            ch["platforms"][0]["target_duration_sec"] = [500, 200]
            ch["topic_weights"] = {"heat": 0.5, "outlier_ratio": 0.5, "audience_fit": 0.5, "conversion_potential": 0.1}
            ch_p.write_text(json.dumps(ch), encoding="utf-8")

            res = validate_profile(dst)
            self.assertFalse(res["ok"])
            joined = "\n".join(res["errors"])
            for expected in (
                "pattern",
                "unexpected_field",
                "sweet_spot_beat_chars[1] > max_beat_chars",
                "p50_len_chars > p90_len_chars",
                "underline_offset_px_range[0] > [1]",
                "target_duration_sec[0] > [1]",
                "topic_weights sum",
            ):
                self.assertIn(expected, joined)

    def test_v12_schema_extensions_cross_fields_and_v10_backward_compat(self) -> None:
        # 1. Both community presets contain contrasting v1.2 fields and pass strict validation
        warm_pub = REPO_ROOT / "community-profiles" / "tech-warm-paper" / "public"
        dark_pub = REPO_ROOT / "community-profiles" / "geek-dark-minimal" / "public"
        warm_bv = json.loads((warm_pub / "brand_visual.json").read_text(encoding="utf-8"))
        dark_bv = json.loads((dark_pub / "brand_visual.json").read_text(encoding="utf-8"))
        warm_eg = json.loads((warm_pub / "edit_grammar.json").read_text(encoding="utf-8"))
        dark_eg = json.loads((dark_pub / "edit_grammar.json").read_text(encoding="utf-8"))
        self.assertEqual(warm_bv["card_surface_style"]["design_language"], "mac_minimal_solid_block")
        self.assertTrue(warm_bv["card_surface_style"]["forbid_left_accent_stripe"])
        self.assertTrue(warm_eg["layout_grammar"]["forbid_code_and_dark_terminal"])
        self.assertEqual(dark_bv["card_surface_style"]["design_language"], "dark_neon_frame")
        self.assertFalse(dark_bv["card_surface_style"]["forbid_left_accent_stripe"])
        self.assertFalse(dark_eg["layout_grammar"]["forbid_code_and_dark_terminal"])

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # 2. Backward compatibility: stripping ALL 11 v1.2 optional objects must still pass 100%
            legacy = td / "legacy-v10"
            shutil.copytree(warm_pub, legacy / "public")
            for fn, keys in (
                ("brand_visual.json", ("card_surface_style", "cover_policy", "vertical_subtitle_policy", "audio_playback_distinction")),
                ("edit_grammar.json", ("layout_grammar", "sync_and_capture_policy", "avatar_crop_policy", "qa_and_delivery_policy")),
                ("style_dna.json", ("expression_guardrails",)),
                ("channel_dna.json", ("title_grammar", "platform_compliance_gates")),
            ):
                fp = legacy / "public" / fn
                d = json.loads(fp.read_text(encoding="utf-8"))
                for k in keys:
                    d.pop(k, None)
                fp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            legacy_res = validate_profile(legacy)
            self.assertTrue(legacy_res["ok"], f"Legacy v1.0/v1.1 compat failed: {legacy_res['errors']}")

            # 3. Cross-field invariants for v1.2 extensions catch invalid values
            bad = td / "bad-v12"
            shutil.copytree(warm_pub, bad / "public")
            eg_fp = bad / "public" / "edit_grammar.json"
            eg = json.loads(eg_fp.read_text(encoding="utf-8"))
            eg["layout_grammar"]["split_left_ratio"] = 0.5
            eg["layout_grammar"]["split_right_ratio"] = 0.7
            eg["layout_grammar"]["max_zoom_scale"] = 4.5
            eg["layout_grammar"]["slider_full_travel_pct"] = [80, 20]
            eg_fp.write_text(json.dumps(eg, ensure_ascii=False, indent=2), encoding="utf-8")

            bv_fp = bad / "public" / "brand_visual.json"
            bv = json.loads(bv_fp.read_text(encoding="utf-8"))
            bv["vertical_subtitle_policy"]["safe_bottom_min_pct"] = 5.0
            bv["vertical_subtitle_policy"]["safe_right_max_pct"] = 99.0
            bv_fp.write_text(json.dumps(bv, ensure_ascii=False, indent=2), encoding="utf-8")

            ch_fp = bad / "public" / "channel_dna.json"
            ch = json.loads(ch_fp.read_text(encoding="utf-8"))
            ch["title_grammar"]["preferred_char_range"] = [30, 12]
            ch_fp.write_text(json.dumps(ch, ensure_ascii=False, indent=2), encoding="utf-8")

            bad_res = validate_profile(bad)
            self.assertFalse(bad_res["ok"])
            joined = "\n".join(bad_res["errors"])
            for exp in (
                "split_left_ratio + split_right_ratio",
                "max_zoom_scale",
                "slider_full_travel_pct[0] >= [1]",
                "safe_bottom_min_pct",
                "safe_right_max_pct",
                "preferred_char_range[0] > [1]",
            ):
                self.assertIn(exp, joined, f"Missing {exp} in {joined}")


class TestProfileCoachEngine(unittest.TestCase):
    def test_init_profile_uses_master_plan_private_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "demo-channel"
            res = init_profile(
                target,
                preset="tech-warm-paper",
                profile_id="demo-channel-01",
                display_name="示例频道",
                niche="效率工具",
                avatar_mode="circle_only",
                accent_color="#D97706",
            )
            self.assertTrue(res["ok"], res)
            self.assertTrue((target / "public" / "profile.json").exists())
            for sub in ("corpus", "voice", "avatar", "analytics"):
                self.assertTrue((target / "private" / sub / ".gitkeep").exists(), f"missing private/{sub}")
            self.assertFalse((target / "private" / "media").exists())
            self.assertFalse((target / "private" / "weights").exists())

    def test_style_extractor_sanitizes_preserves_custom_fields_and_punct(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof = td / "my-prof"
            init_profile(prof, preset="tech-warm-paper", profile_id="preserve-test")
            sd_fp = prof / "public" / "style_dna.json"
            sd_old = json.loads(sd_fp.read_text(encoding="utf-8"))
            sd_old["persona_summary"] = "CUSTOM_PERSONA_KEEP"
            sd_old["pacing"]["target_chars_per_sec"] = 5.2
            sd_old["deai_rules"]["banned_cliches"] = ["CUSTOM_CLICHE"]
            sd_fp.write_text(json.dumps(sd_old, ensure_ascii=False, indent=2), encoding="utf-8")

            sample_home = base64.b64decode("L1VzZXJzL2RlbW8vc2VjcmV0LnR4dA==").decode("utf-8")
            corpus = td / "sample.md"
            corpus.write_text(
                "先说结论，做教程最怕绕弯子！\n"
                "你看啊，如果把步骤拆清楚，其实每个人都能复现。\n"
                f"先说结论，这一步千万别省，联系 {SAMPLE_EMAIL} 或 https://example.com/demo 或 "
                f"{sample_home} 都会被脱敏。\n"
                "那具体怎么做呢？把重复工作交给脚本吧！\n",
                encoding="utf-8",
            )
            chunks_out = td / "rag_chunks.jsonl"
            res = extract_style([corpus], profile_dir=prof, out_chunks_path=chunks_out)
            self.assertTrue(res["ok"])

            sd_new = json.loads(sd_fp.read_text(encoding="utf-8"))
            self.assertEqual(sd_new["persona_summary"], "CUSTOM_PERSONA_KEEP")
            self.assertEqual(sd_new["pacing"]["target_chars_per_sec"], 5.2)
            self.assertEqual(sd_new["deai_rules"]["banned_cliches"], ["CUSTOM_CLICHE"])

            chunk_text = chunks_out.read_text(encoding="utf-8")
            self.assertIn("[EMAIL]", chunk_text)
            self.assertIn("[URL]", chunk_text)
            self.assertIn("[LOCAL_PATH]", chunk_text)
            self.assertIn("？", chunk_text)
            self.assertIn("！", chunk_text)

    def test_sanitize_text_strips_phone(self) -> None:
        cleaned = sanitize_text(f"测试电话 {SAMPLE_PHONE} 和邮箱 {SAMPLE_EMAIL}")
        self.assertNotIn(SAMPLE_PHONE, cleaned)
        self.assertIn("[PHONE]", cleaned)
        self.assertIn("[EMAIL]", cleaned)

    def test_benchmark_adopt_merges_valid_and_atomic_rollback_on_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof = td / "my-prof"
            init_profile(prof, preset="tech-warm-paper", profile_id="bench-test")

            before_bytes = {
                fn: (prof / "public" / fn).read_bytes()
                for fn in ("style_dna.json", "edit_grammar.json", "channel_dna.json")
            }

            # Invalid edit_rhythm_hints must leave ALL files byte-for-byte untouched
            bad_fp = td / "bad_rhythm.json"
            bad_fp.write_text(
                json.dumps({
                    "label": "SHOULD_NOT_WRITE",
                    "narrative_logic": ["a"],
                    "pacing_pattern": "b",
                    "data_patterns": ["c"],
                    "growth_direction": "d",
                    "edit_rhythm_hints": {"avg_shot_sec": 999.0},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                adopt_benchmark(prof, bad_fp)
            for fn, raw in before_bytes.items():
                self.assertEqual((prof / "public" / fn).read_bytes(), raw, f"{fn} mutated on failed adopt!")

            # Valid adoption updates all 3 files atomically
            method_fp = td / "method.json"
            method_fp.write_text(
                json.dumps({
                    "label": "高密度实验拆解结构",
                    "category": "deep_review",
                    "narrative_logic": ["0秒抛实验结果", "拆解3组对照", "结尾给决策矩阵"],
                    "pacing_pattern": "每3秒切换一个关键对比视角",
                    "visual_structure": ["双画面同帧对照"],
                    "data_patterns": ["结论前置提升前30秒留存"],
                    "growth_direction": "形成可复现基准榜单系列",
                    "edit_rhythm_hints": {"avg_shot_sec": 3.1, "title_hold_sec": 1.4},
                    "channel_keywords": ["对照实验", "基准榜单"],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            res = adopt_benchmark(prof, method_fp)
            self.assertTrue(res["ok"], res)
            self.assertEqual(sorted(res["updated_files"]), ["channel_dna.json", "edit_grammar.json", "style_dna.json"])

    def test_benchmark_adopt_rejects_biometric_or_media_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            prof = td / "my-prof"
            init_profile(prof, preset="tech-warm-paper", profile_id="bench-reject")
            bad_fp = td / "bad_method.json"
            bad_fp.write_text(
                json.dumps({
                    "label": "invalid",
                    "narrative_logic": ["x"],
                    "pacing_pattern": "y",
                    "data_patterns": ["z"],
                    "growth_direction": "w",
                    "voice_sample": "should_be_rejected",
                }),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError) as ctx:
                adopt_benchmark(prof, bad_fp)
            self.assertIn("voice_sample", str(ctx.exception))

    def test_export_import_with_roadmap_sha256_and_zip_bomb_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            src = td / "src-prof"
            dst = td / "dst-prof"
            init_profile(src, preset="geek-dark-minimal", profile_id="pack-dark")
            init_profile(dst, preset="tech-warm-paper", profile_id="pack-warm")

            (src / "public" / "growth_roadmap.md").write_text("# 演进路线\n- 测试里程碑\n", encoding="utf-8")
            sentinel = dst / "private" / "corpus" / "my_secret_note.txt"
            sentinel.write_text("LOCAL_PRIVATE_KEEP_ME", encoding="utf-8")

            zip_path = td / "geek_dark.zip"
            exp = export_pack(src, zip_path)
            self.assertTrue(exp["ok"])
            self.assertIn("growth_roadmap.md", exp["included_optional_files"])

            imp = import_pack(zip_path, dst)
            self.assertTrue(imp["ok"])
            self.assertTrue(imp["private_preserved"])
            self.assertTrue((dst / "public" / "growth_roadmap.md").exists())
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "LOCAL_PRIVATE_KEEP_ME")

            # Tampered SHA-256 must fail
            tampered_zip = td / "tampered.zip"
            with zipfile.ZipFile(zip_path, "r") as zin, zipfile.ZipFile(tampered_zip, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if info.filename == "public/growth_roadmap.md":
                        data = b"# tampered\n"
                    zout.writestr(info.filename, data)
            with self.assertRaises(ValueError) as ctx:
                import_pack(tampered_zip, td / "dst2")
            self.assertIn("SHA-256 mismatch", str(ctx.exception))

            # Unlisted file must fail
            unlisted_zip = td / "unlisted.zip"
            with zipfile.ZipFile(zip_path, "r") as zin, zipfile.ZipFile(unlisted_zip, "w") as zout:
                for info in zin.infolist():
                    zout.writestr(info.filename, zin.read(info.filename))
                zout.writestr("public/extra.txt", "surprise")
            with self.assertRaises(ValueError) as ctx:
                import_pack(unlisted_zip, td / "dst3")
            self.assertIn("unlisted", str(ctx.exception).lower())

            # Zip bomb exceeding 10 MB uncompressed cap must fail
            bomb_zip = td / "bomb.zip"
            with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                zout.writestr("public/growth_roadmap.md", b"A" * (MAX_UNCOMPRESSED_BYTES + 1024))
                zout.writestr("manifest.json", json.dumps({"files": []}))
            with self.assertRaises(ValueError) as ctx:
                import_pack(bomb_zip, td / "dst4")
            self.assertIn("zip bomb", str(ctx.exception).lower())

    def test_import_pack_blocks_zip_slip_and_private_entries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            evil_zip = td / "evil.zip"
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../escape.txt", "boom")
            with self.assertRaises(ValueError):
                import_pack(evil_zip, td / "target")

            priv_zip = td / "priv.zip"
            with zipfile.ZipFile(priv_zip, "w") as zf:
                zf.writestr("private/secret.txt", "nope")
            with self.assertRaises(ValueError):
                import_pack(priv_zip, td / "target2")


class TestCloneMentorEngine(unittest.TestCase):
    def test_guide_renders_all_three_tiers(self) -> None:
        for tier in ("L0", "L1", "L2"):
            g = build_guide(tier=tier)
            self.assertTrue(g["ok"])
            self.assertIn(g["name"], render_guide_markdown(g))
        self.assertIn("87f", render_guide_markdown(build_guide("L2")))

    def test_cue_card_reads_profile_lexicon_and_domain_terms(self) -> None:
        card = generate_cue_card(
            domain_terms=["Kubernetes", "LangGraph"],
            profile_dir=REPO_ROOT / "community-profiles" / "tech-warm-paper",
            include_listening=True,
            creator_label="测试频道",
        )
        self.assertTrue(card["ok"])
        self.assertIsNotNone(card["lexicon_source"])
        md = render_cue_card_markdown(card)
        for term in ("Kubernetes", "LangGraph", "Qwen3-TTS", "Remotion"):
            self.assertIn(term, md)

    def test_media_audit_real_fft_catches_muffled_24bit_48khz_wav(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            muffled_wav = Path(tmp) / "muffled_24b.wav"
            _write_synthetic_wav_pcm(muffled_wav, sr=48000, dur_sec=0.5, freqs_hz=(3000.0,), bit_depth=24)
            res_muf = audit_file(muffled_wav)
            self.assertFalse(res_muf["ok"], res_muf)
            self.assertEqual(res_muf["media_probe"]["bit_depth"], 24)
            self.assertLess(res_muf["media_probe"]["bandwidth_hz"], 4500.0)

            wide_wav = Path(tmp) / "wide_24b.wav"
            _write_synthetic_wav_pcm(
                wide_wav, sr=48000, dur_sec=0.5, freqs_hz=(1000.0, 6000.0, 10500.0), bit_depth=24
            )
            res_wide = audit_file(wide_wav)
            self.assertGreaterEqual(res_wide["media_probe"]["bandwidth_hz"], 9500.0)

            stereo_wav = Path(tmp) / "stereo_ch1.wav"
            _write_synthetic_wav_pcm(
                stereo_wav, sr=48000, dur_sec=0.4, freqs_hz=(1000.0, 10000.0), bit_depth=16, stereo_ch1_only=True
            )
            res_st = audit_file(stereo_wav)
            self.assertEqual(res_st["media_probe"]["selected_channel"], 1)

            clip_wav = Path(tmp) / "clipped.wav"
            _write_synthetic_wav_pcm(clip_wav, sr=24000, dur_sec=0.4, freqs_hz=(440.0,), bit_depth=16, clip=True)
            res_clip = audit_file(clip_wav)
            self.assertFalse(res_clip["ok"])
            self.assertGreater(res_clip["media_probe"]["clipping_samples"], 0)

    def test_media_audit_video_container_marks_partial(self) -> None:
        fake_ffprobe_out = json.dumps({
            "streams": [{"codec_type": "video", "width": 1920, "height": 1080, "bit_rate": "8000000"}],
            "format": {"bit_rate": "8200000", "duration": "12.5"},
        })
        with tempfile.TemporaryDirectory() as tmp:
            vp = Path(tmp) / "sample.mp4"
            vp.write_bytes(b"placeholder")
            with mock.patch("shutil.which", return_value="/usr/bin/ffprobe"), mock.patch(
                "subprocess.run",
                return_value=subprocess.CompletedProcess(["ffprobe"], 0, stdout=fake_ffprobe_out, stderr=""),
            ):
                res = audit_file(vp, mode="video")
                self.assertTrue(res["ok"])
                self.assertEqual(res["verdict"], "PARTIAL_CONTAINER_PASS")
                self.assertIn("av_lag_frames", res["unmeasured_checks"])
                self.assertIn("mouth_lap_med", res["unmeasured_checks"])

    def test_media_audit_metrics_pass_and_fail(self) -> None:
        good = audit_metrics({
            "tts": {"tilt_span_db": 5.4, "bandwidth_hz": 10800, "clipping_samples": 0, "snr_db": 42.0, "speech_rate_ups": 4.7, "tail_air_ms": 150.0},
            "digital_human": {"bitrate_mbps": 8.2, "height_px": 1080, "av_lag_frames": 0, "face_lap_med": 68.0, "mouth_lap_med": 14.5, "single_face_rate": 1.0},
        })
        self.assertTrue(good["ok"])
        bad = audit_metrics({
            "tts": {"tilt_span_db": 11.2, "bandwidth_hz": 6800, "clipping_samples": 7},
            "digital_human": {"bitrate_mbps": 0.75, "height_px": 720, "av_lag_frames": 2, "is_listening_clip": True, "listen_mar_in_max": 0.14},
        })
        self.assertFalse(bad["ok"])
        self.assertGreaterEqual(bad["summary"]["fail_count"], 7)

    def test_train_packer_monotonic_gpu_real_stages_and_safe_escaping(self) -> None:
        self.assertEqual(GPU_PROFILES["L4"]["micro_bs"], 4)
        self.assertEqual(GPU_PROFILES["A100-40G"]["micro_bs"], 8)
        self.assertEqual(GPU_PROFILES["A100-80G"]["micro_bs"], 16)
        self.assertTrue(GPU_PROFILES["L4"]["chunked_vae"])
        self.assertFalse(GPU_PROFILES["A100-40G"]["allow_infinitetalk_720p"])
        self.assertTrue(GPU_PROFILES["A100-80G"]["allow_infinitetalk_720p"])

        with tempfile.TemporaryDirectory() as tmp:
            nb_path = Path(tmp) / "train.ipynb"
            meta = write_training_notebook(
                nb_path,
                mode="both",
                gpu_profile="A100-80G",
                drive_subdir="run'with\"quotes",
                archive_name="ds'test.tar",
            )
            self.assertTrue(meta["ok"])
            self.assertEqual(meta["nbformat"], "4.5")
            self.assertEqual(meta["code_cells_ast_verified"], 1)

            nb = json.loads(nb_path.read_text(encoding="utf-8"))
            all_code = ""
            for cell in nb["cells"]:
                if cell["cell_type"] == "code":
                    src = "".join(cell["source"])
                    ast.parse(strip_ipython_magics(src))
                    all_code += "\n" + src

            for required in (
                "TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD",
                "weights_only",
                "get_device_properties",
                "safe_extract_tar",
                "pip_install",
                "hf_transfer",
                "sft_12hz.py",
                "atomic_copy_to_drive",
                "polish_lr",
                "mouth_edge_grad_p2",
                "artifacts_sha256.json",
                "finally:",
                "os.sync()",
                "drive.flush_and_unmount()",
                "runtime.unassign()",
                "AUTO_UNASSIGN_AFTER_DONE",
                "fixed_closed_ref",
                "-35.0",
                '"audio_shift_frames": -1',
                '"allow_pingpong": False',
                '"it720_pad_to_frames": 87',
                '"mouth_lap_med_min": 6.4',
                'measure(stats, "mouth_lap_med") < lap_min',
            ):
                self.assertIn(required, all_code, f"Missing in notebook: {required}")

            self.assertNotIn("150.0", all_code)
            self.assertNotIn("files.download(", all_code)
            self.assertNotIn("cv2.addWeighted", all_code)

            # Single-stage modes also parse cleanly
            for m in ("tts", "avatar"):
                n = build_training_notebook(mode=m, gpu_profile="L4")
                for c in n["cells"]:
                    if c["cell_type"] == "code":
                        ast.parse(strip_ipython_magics("".join(c["source"])))

    def test_media_audit_ultrashort_wav_fft_window_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 300 samples (< 512) at 48 kHz containing a 6 kHz tone must NOT return 0.0 Hz
            short_wav = Path(tmp) / "short_300.wav"
            sr = 48000
            raw = bytearray()
            for i in range(300):
                s = 0.6 * math.sin(2.0 * math.pi * 6000.0 * (i / sr))
                raw.extend(struct.pack("<h", int(s * 32767)))
            with wave.open(str(short_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(bytes(raw))
            res = audit_file(short_wav)
            bw = res["media_probe"]["bandwidth_hz"]
            self.assertGreater(bw, 3000.0, f"Expected real FFT bandwidth on 300-sample WAV, got {bw}")

    def test_eval_report_requires_full_core_metrics(self) -> None:
        partial = build_eval_report({"digital_human": {"holdout_mouth_psnr_raw_db": 25.0}})
        self.assertFalse(partial["ok"])
        self.assertGreaterEqual(len(partial["missing_required_metrics"]), 4)

        full = build_eval_report({
            "label": "cand",
            "tts": {"cer_pct": 1.5, "speaker_cosine": 0.94, "br_spread_db": 0.9, "rate_ratio": 1.07, "f0_span_hz": 12.0},
            "digital_human": {
                "holdout_mouth_psnr_raw_db": 23.2,
                "holdout_mouth_psnr_aligned_db": 26.0,
                "zero_audio_mar_p95": 0.08,
                "av_lag_frames": 0,
                "p0_defects": 0,
            },
        })
        self.assertTrue(full["ok"])
        self.assertIn("PASS_READY_TO_PROMOTE", render_eval_markdown(full))


class TestPrivacyReleaseGate(unittest.TestCase):
    def test_extra_blocklist_file_blocks_content_and_filename(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            bl1 = td / "bl1.txt"
            bl2 = td / "bl2.txt"
            bl1.write_text("# comment\n\nSYNTHETIC_PRIVATE_TOKEN_99\n", encoding="utf-8")
            bl2.write_text("SECRET_FILENAME_MARKER\n", encoding="utf-8")

            scan_dir = td / "repo"
            scan_dir.mkdir()
            clean_fp = scan_dir / "note.md"
            clean_fp.write_text("hello synthetic_private_token_99 world\n", encoding="utf-8")
            named_fp = scan_dir / "doc_secret_filename_marker.txt"
            named_fp.write_text("ok text\n", encoding="utf-8")

            rep = run_gate(scan_dir, strict=True, extra_blocklist_files=[f"{bl1},{bl2}"])
            self.assertFalse(rep["ok"])
            checks = {v["check"] for v in rep["violations"]}
            self.assertIn("extra_blocklist_term", checks)
            self.assertIn("extra_blocklist_path", checks)

            clean_fp.write_text("clean world\n", encoding="utf-8")
            named_fp.unlink()
            rep2 = run_gate(scan_dir, strict=True, extra_blocklist_files=[str(bl1), str(bl2)])
            self.assertTrue(rep2["ok"], rep2)

    def test_gate_blocks_all_p1_bypass_vectors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            crawler_mod = base64.b64decode("c2VsZW5pdW0=").decode("utf-8")
            cli_cmd = base64.b64decode("eXQtZGxw").decode("utf-8")

            # Python dynamic kwarg + subprocess crawler
            (td / "dyn.py").write_text(
                f"import importlib, subprocess\n"
                f"importlib.import_module(name='{crawler_mod}')\n"
                f"subprocess.run(['{cli_cmd}', 'https://example.com'])\n",
                encoding="utf-8",
            )
            # Notebook magic crawler
            nb = {
                "nbformat": 4,
                "nbformat_minor": 5,
                "metadata": {},
                "cells": [{"cell_type": "code", "source": [f"!{cli_cmd} https://example.com\n"]}],
            }
            (td / "bad.ipynb").write_text(json.dumps(nb), encoding="utf-8")
            # Shell script cookie header
            (td / "fetch.sh").write_text("curl -H 'Coo" + "kie: a=b' https://example.com\n", encoding="utf-8")
            # Dependency manifest
            (td / "package.json").write_text(json.dumps({"dependencies": {"playwright": "^1.0.0"}}), encoding="utf-8")
            # Expanded forbidden suffixes
            (td / "model.gguf").write_bytes(b"GGUF")
            (td / "bundle.zip").write_bytes(b"PK")
            (td / "cert.pem").write_text("cert", encoding="utf-8")
            # Unknown extensionless binary
            (td / "mystery_blob").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
            # SVG embedded base64 image
            (td / "pic.svg").write_text("<svg><image href='data:image/png;base64,AAAA'/></svg>", encoding="utf-8")
            # private/README.md containing leaked path & secret
            priv = td / "private"
            priv.mkdir()
            (priv / "README.md").write_text(
                "leak " + "C:/" + "Users/demo " + "SESS" + "DATA=123456\n",
                encoding="utf-8",
            )
            # Image metadata containing leaked blocklist token
            bl = td / "bl.txt"
            bl.write_text("META_LEAK_TOKEN\n", encoding="utf-8")
            _write_synthetic_png(td / "meta.png", text_chunk=("Comment", "contains META_LEAK_TOKEN"))

            rep = run_gate(td, strict=True, extra_blocklist_files=[str(bl)])
            self.assertFalse(rep["ok"])
            checks = {v["check"] for v in rep["violations"]}
            for expected in (
                "crawler_dynamic_import",
                "crawler_subprocess",
                "crawler_notebook_magic",
                "shell_cookie_header",
                "crawler_dependency",
                "forbidden_suffix",
                "unknown_binary_file",
                "svg_embedded_image",
                "local_home_path",
                "platform_cookie_sessdata",
                "image_meta_extra_blocklist_term",
            ):
                self.assertIn(expected, checks, f"Missing check {expected} in {checks}")

    def test_gate_passes_strict_on_entire_repository(self) -> None:
        report = run_gate(REPO_ROOT, strict=True)
        self.assertTrue(report["ok"], f"Gate violations: {report['violations']}")
        self.assertEqual(report["summary"]["violation_count"], 0)
        self.assertEqual(report["summary"]["images_scanned"], 0)
        self.assertFalse(report["summary"]["vision_checked"])
        self.assertEqual(report["summary"]["vision_status"], "not_needed")

    def test_cli_wrappers_help_and_commands(self) -> None:
        coach_sh = REPO_ROOT / "engines" / "profile_coach" / "coach.sh"
        mentor_sh = REPO_ROOT / "engines" / "clone_mentor" / "mentor.sh"
        for sh in (coach_sh, mentor_sh):
            r = subprocess.run([str(sh), "--help"], capture_output=True, text=True, timeout=15)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
