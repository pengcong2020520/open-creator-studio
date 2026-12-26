"""Cross-engine checks for delivery evidence, the narration clock and encoded files."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from engines.digital_human.src.digital_human import plan_avatar
from engines.profile_coach.src.init_profile import init_profile
from engines.profile_coach.src.validator import validate_profile
from engines.qa_reviewer.src.reviewer import audit_dna_alignment as audit, evaluate_verdict
from engines.video_director.src.director import build_plan, export_asset_copyboard, validate_shotlist
from engines.video_editing.src import fx_engine as fx
from engines.video_editing.src.editing import (
    audit_real_media_and_variety_gate as media_gate, audit_source_visual_gates, build_fx_plan,
    build_master_plan, package_delivery, subtitle_lint_and_emit, verify_master,
)
from engines.video_editing.src.master_checks import contact_pages
from engines.voice_tts.src.audio_ops import overlap_stitch, write_wav_mono
from engines.voice_tts.src.normalizer import normalize_script_to_plan as normalize
from tests.media_fixtures import attach_media, sample_shotlist

ROOT = Path(__file__).resolve().parents[1]
WARM = ROOT / "community-profiles" / "tech-warm-paper"
BLANK = WARM.parent / "blank-neutral"
VOICE = ROOT / "engines" / "voice_tts" / "voice.sh"
EDIT = ROOT / "engines" / "video_editing" / "edit.sh"
SCRIPT = "\n".join(f"实测第{i}个工具，先看生成的视频效果。" for i in range(1, 7))
EVIDENCE = dict(code_diff="diff", gates_report="pass", skill_tests="pass", invocation_trace="completed")
REVIEWS = [{"reviewer": "review-a", "total_score": 98}, {"reviewer": "review-b", "total_score": 99}]


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run(*cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode:
        raise AssertionError(proc.stderr[-1200:] + proc.stdout[-1200:])
    return proc.stdout


def video(path, duration, size="160x90"):
    run("ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=teal:s={size}:r=25:d={duration}",
        "-c:v", "mpeg4", str(path))
    return path


def codes(report):
    return {item["code"] for item in report["drifts"]}


class DeliveryChecks(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.td = Path(scratch.name)
        self.script = self.td / "script.md"
        self.script.write_text(SCRIPT, encoding="utf-8")
        self.plan, self.manifest = self.td / "plan.json", self.td / "manifest.json"
        self.wav, self.base = self.td / "voice.wav", self.td / "base.mp4"

    def recordings(self, text=SCRIPT):
        self.script.write_text(text, encoding="utf-8")
        plan = normalize(text, WARM, self.plan)
        recordings = [self.td / (b["id"] + ".wav") for b in plan["beats"]]
        samples = [0.1 * math.sin(i / 8) for i in range(24000)]
        for path in recordings:
            write_wav_mono(path, samples)
        return recordings

    def decisions(self, profile, shots, manifest=None):
        return [validate_shotlist(shots, profile, asset_manifest=manifest)["ok"],
                media_gate(shots, profile_dir=profile, asset_manifest=manifest)["ok"],
                audit(profile, shotlist=shots, asset_manifest=manifest)["ok"]]

    def test_q01_planned_labels_are_not_proof(self):
        plan = build_plan(WARM, self.script)
        shots = plan["shotlist"]
        self.assertTrue(plan["ok"])
        self.assertTrue(shots["asset_gap_list"])
        report = media_gate(shots, profile_dir=WARM)
        self.assertGreater(report["planned_real_media_ratio"], 0.55)
        self.assertEqual(report["real_media_ratio"], 0)
        all_ids = {"fulfilled_gap_ids": [g["gap_id"] for g in shots["asset_gap_list"]]}
        self.assertEqual(self.decisions(WARM, shots, all_ids), [False] * 3)
        attach_media(shots, self.td)
        self.assertEqual(self.decisions(WARM, shots), [True] * 3)
        gap = shots["asset_gap_list"][0]
        gap["tool_name"] = "Web capture"
        board = self.td / "board.html"
        board.write_text("empty", encoding="utf-8")
        shots["copyboard_path"] = str(board)
        self.assertEqual(self.decisions(WARM, shots), [False] * 3)
        export_asset_copyboard(shots, board)
        self.assertEqual(self.decisions(WARM, shots), [True] * 3)
        for name in ("absent.mp4", "empty.mp4", "text.mp4"):
            p = self.td / name
            if name != "absent.mp4":
                p.write_bytes(b"" if name == "empty.mp4" else b"not video")
            gap["resolved_path"] = str(p)
            self.assertEqual(self.decisions(WARM, shots, all_ids), [False] * 3)

    def test_q02_one_gap_contract_across_all_commands(self):
        profile = self.td / "profile"
        init_profile(profile)
        path = profile / "public" / "edit_grammar.json"
        grammar = read(path)
        shots = sample_shotlist(profile, self.td)
        shots["asset_gap_list"].append({"gap_id": "approval", "priority": "P0"})
        for value in (None, False, True):
            policy = {"forbid_mock_ui_as_real_demo": True}
            if value is not None:
                policy["block_render_on_unfulfilled_p0_gaps"] = value
            grammar["visual_authenticity_policy"] = policy
            write(path, grammar)
            self.assertEqual(self.decisions(profile, shots), [not bool(value)] * 3)
            external = {"fulfilled_gap_ids": ["approval"]}
            self.assertEqual(self.decisions(profile, shots, external), [True] * 3)
        with self.assertRaisesRegex(ValueError, "E_MISSING_SHOTLIST"):
            build_master_plan(profile, self.base, self.wav, None, self.td)
        self.assertTrue(build_master_plan(profile, self.base, self.wav, None, self.td,
                                          shotlist=shots, asset_manifest=external)["ok"])

    def test_q03_endpoints_override_stale_duration_and_reject_invalid_ranges(self):
        profile = self.td / "test"
        init_profile(profile)
        path = profile / "public" / "edit_grammar.json"
        grammar = read(path)
        grammar["visual_authenticity_policy"] = {"min_real_media_duration_ratio": 0.55}
        grammar.pop("bespoke_motion_policy")
        write(path, grammar)
        shots = sample_shotlist(profile, self.td)
        first, second = shots["shots"][:2]
        shots.update(shots=[first, second], asset_gap_list=[], total_duration_sec=10)
        first.update(t_start=0, t_end=1, duration_sec=9, visual_medium="real_screencast")
        second.update(t_start=1, t_end=10, duration_sec=1, visual_medium="text_card")
        second.pop("real_media_path", None)
        report = media_gate(shots, profile_dir=profile)
        self.assertAlmostEqual(report["real_media_ratio"], 0.1)
        self.assertEqual(self.decisions(profile, shots), [False] * 3)
        for invalid in (float("nan"), 0, -1, "9"):
            first["t_end"] = invalid
            self.assertFalse(media_gate(shots, profile_dir=profile)["ok"])
        for duration in (5.4999, 5.5):
            first.update(t_end=duration, duration_sec=duration)
            second.update(t_start=duration, duration_sec=10 - duration)
            self.assertEqual(media_gate(shots, profile_dir=profile)["ok"], duration == 5.5)

    def test_q04_independent_reviewers_and_complete_evidence_gate_verdict(self):
        good = audit(WARM, evidence_bundle=EVIDENCE)
        assess = lambda reviews, report: evaluate_verdict({"reviews": reviews}, profile_dir=WARM, dna_audit=report)
        self.assertTrue(assess(REVIEWS, good)["ok"])
        self.assertFalse(assess(REVIEWS[:1], good)["ok"])
        self.assertFalse(assess([REVIEWS[0], dict(REVIEWS[0], reviewer=" REVIEW-A ")], good)["ok"])
        for invalid in (120, -1, float("nan"), True):
            with self.assertRaises(ValueError):
                assess([dict(REVIEWS[0], total_score=invalid), REVIEWS[1]], good)
        for missing in [None, audit(WARM, evidence_bundle={}), dict(good, profile_version="0.0.0")]:
            self.assertFalse(assess(REVIEWS, missing)["ok"])
        self.assertTrue(evaluate_verdict({"reviews": REVIEWS[:1]}, profile_dir=BLANK)["ok"])

    def test_q05_real_avatar_segments_and_source_failures_survive_audit(self):
        plan = plan_avatar(WARM, 60)
        self.assertTrue(audit(WARM, avatar_plan=plan)["ok"])
        plan["segments"] = [{"id": "A", "t_start": 0, "t_end": 36, "role": "round_corner"}]
        for declared in (0.6, 0.1, float("nan")):
            self.assertFalse(audit(WARM, avatar_plan=dict(plan, avatar_ratio=declared))["ok"])
        for key in ("avatar_plan", "subtitle_qa", "source_gates_report", "cover_spec", "vertical_subtitle_spec"):
            self.assertFalse(audit(WARM, **{key: {}})["ok"])
        slider = self.td / "Slider.tsx"
        for gutter in (12, 96):
            slider.write_text(f"const centerGutterPx = {gutter}", encoding="utf-8")
            upstream = audit_source_visual_gates(self.td, profile_dir=WARM)
            report = audit(WARM, source_gates_report=upstream)
            self.assertEqual(report["ok"], gutter == 96, report)
            if gutter == 12:
                self.assertIn("E_SLIDER_TRAVEL_OR_GUTTER_VIOLATION", codes(report))

    def test_m01_narration_clock_and_no_truncation(self):
        for text in [SCRIPT, "测" * 151 + "\n" + "试" * 151]:
            files = self.recordings(text)
            mf = overlap_stitch(files, [], self.wav, self.manifest, plan_path=self.plan)["manifest"]
            shots = build_plan(WARM, self.script, self.manifest)["shotlist"]
            self.assertEqual([s["t_start"] for s in shots["shots"]], [b["start_s"] for b in mf["beats"]])
            self.assertEqual([s["narration_end_s"] for s in shots["shots"]], [b["end_s"] for b in mf["beats"]])
            self.assertEqual(shots["total_duration_sec"], mf["total_duration_s"])
            bad = copy.deepcopy(mf)
            bad["beats"][1]["start_s"] = 0
            with self.assertRaises(ValueError):
                build_plan(WARM, self.script, write(self.manifest, bad))
            if text == SCRIPT:
                self.assertAlmostEqual(mf["total_duration_s"], 8.2)
                attach_media(shots, self.td)
                with self.assertRaisesRegex(ValueError, "E_MASTER_DURATION"):
                    build_master_plan(WARM, video(self.base, 6), self.wav, None, self.td, shotlist=shots)
                plan = build_master_plan(WARM, video(self.base, 8.2), self.wav, None, self.td, shotlist=shots)["plan"]
                self.assertNotIn("-shortest", plan["commands"]["no_bgm"])
                run(*plan["commands"]["no_bgm"])
                from engines.video_editing.src.master_checks import media_duration
                self.assertAlmostEqual(media_duration(Path(plan["dual_version_outputs"]["no_bgm"]), "a:0"), 8.2, delta=0.03)

    def test_m02_stitch_requires_ordered_distinct_beat_ids(self):
        files = self.recordings("第一段示例。\n第二段示例。")
        for seq in (files[:1], files + files[:1], files[::-1], [files[0]] * 2):
            with self.assertRaises(ValueError):
                overlap_stitch(seq, [], self.wav, self.manifest, plan_path=self.plan)
        first = files[0].rename(self.td / "custom.wav")
        self.assertTrue(overlap_stitch([first, files[1]], [], self.wav, self.manifest, plan_path=self.plan,
                                        beat_ids=["B01", "B02"])["ok"])
        bad_plan = read(self.plan)
        bad_plan["beats"][1]["id"] = "B01"
        with self.assertRaises(ValueError):
            overlap_stitch([first, files[1]], [], self.wav, self.manifest, plan_path=write(self.plan, bad_plan))

    def test_m03_cli_checks_measured_pauses_and_pace_exit_codes(self):
        files = self.recordings("第一段示例。\n第二段示例。")
        pace = self.td / "pace.json"
        observed = write(self.td / "rates.json", {"B01": {"raw_rate": 2}, "B02": {"raw_rate": 10}})
        cmd = [VOICE, "pace-plan", "--plan", self.plan, "--out", pace]
        bad = subprocess.run([*cmd, "--observed", observed], capture_output=True)
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse(read(pace)["gates_ok"])
        run(*cmd)
        audit_config = write(self.td / "config.json", {"max_tilt_span_db": 200})
        for gap in ("50", "380"):
            proc = subprocess.run([VOICE, "stitch", "--wavs", *files, "--gaps-ms", gap, "--plan", self.plan,
                                   "--out-wav", self.wav, "--out-manifest", self.manifest], capture_output=True)
            self.assertEqual(proc.returncode == 0, gap == "380", proc.stdout)
            self.assertEqual(read(self.manifest)["pause_checks"][0]["pass"], gap == "380")
            check = subprocess.run([VOICE, "audit", "--wav", self.wav, "--manifest", self.manifest,
                                    "--pace-plan", pace, "--audit-config", audit_config], capture_output=True)
            self.assertEqual(check.returncode == 0, gap == "380", check.stdout)
        self.assertNotIn("sentence_break_pause_min_ms", normalize(SCRIPT, BLANK))

    def test_m04_six_avatar_modes_survive_director_to_avatar(self):
        for mode in ("none", "circle_only", "hybrid_restrained", "talking_head", "full_host", "custom"):
            profile = self.td / mode
            init_profile(profile, avatar_mode=mode)
            shots = build_plan(profile, self.script)["shotlist"]
            avatar = plan_avatar(profile, shots["total_duration_sec"], write(self.td / "shots.json", shots))
            self.assertEqual(bool(avatar["segments"]), mode != "none", mode)
            self.assertLessEqual(avatar["avatar_ratio"], shots["avatar_policy"]["max_ratio"])
            if mode in {"talking_head", "full_host", "custom"}:
                self.assertAlmostEqual(avatar["avatar_ratio"], shots["avatar_policy"]["target_ratio"], delta=0.001)
            if mode == "circle_only":
                self.assertTrue(all(s["role"] == "round_corner" for s in avatar["segments"]))
            self.assertTrue(audit(profile, avatar_plan=avatar)["ok"], mode)
        with self.assertRaisesRegex(ValueError, "E_AVATAR_FORBIDDEN"):
            build_plan(self.td / "none", self.script, open_mode="full_host")

    def test_m05_split_unbounded_text_and_preserve_latin_spaces(self):
        for original in ("甲" * 401, "示例，" * 158):
            plan = normalize(original, WARM)
            self.assertGreater(plan["beat_count"], 1)
            self.assertTrue(all(max(b["spoken_units"], b["tts_spoken_units"]) <= plan["max_units"]
                                for b in plan["beats"]))
            self.assertEqual("".join(b["display_text"] for b in plan["beats"]), original)
        self.assertEqual(normalize("Ready? Then continue.", BLANK)["beats"][0]["display_text"],
                         "Ready? Then continue.")

    def test_e02_verify_clip_sha_alpha_frames_and_scaled_safe_zone(self):
        video(self.base, 2, "640x360")
        plan = {"shots": [dict(shot_id="FX01", t_start=0, t_end=1, fx_enabled=True, fx_tag="highlight")]}
        mf = fx.generate_fx_assets(WARM, plan, self.td / "fx", width=320, height=180)["manifest"]
        clip = mf["clips"][0]
        args = (self.base, mf, self.td / "out.mp4", self.td / "audit.json")
        report = fx.insert_fx_into_video(*args, profile_dir=WARM)["report"]
        proof = report["resolutions_verified"][0]
        self.assertEqual(proof["scaled_box"]["x"], 2 * clip["safe_zone"]["x"])
        self.assertTrue(audit(WARM, fx_insert_report=report)["ok"])
        clip["frame_count"] -= 1
        with self.assertRaisesRegex(ValueError, "E_FX_FRAME_MISMATCH"):
            fx.insert_fx_into_video(*args)
        clip["frame_count"] += 1
        path = Path(clip["path"])
        video(path, 0.16, "320x180")
        self.assertIn("E_FX_CLIP_EVIDENCE", codes(audit(WARM, fx_insert_report=report)))
        with self.assertRaisesRegex(ValueError, "E_FX_DIGEST_MISMATCH"):
            fx.insert_fx_into_video(*args)
        clip["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "E_FX_ALPHA_MISSING"):
            fx.insert_fx_into_video(*args)
        run("ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=s=320x180:r=25:d=0.16",
            "-pix_fmt", "argb", "-c:v", "qtrle", str(path))
        clip["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "E_FX_FRAME_MISMATCH"):
            fx.insert_fx_into_video(*args)

    def test_e03_predict_cost_and_resume_verified_batches(self):
        shots = [dict(shot_id=f"S{i}", t_start=i, t_end=i + 1, fx_enabled=True, fx_tag="highlight")
                 for i in range(2)]
        plan = {"shots": shots}
        out = self.td / "render"
        with mock.patch.object(fx, "MAX_TOTAL_PIXEL_FRAMES", 160 * 90 * 25):
            budget = build_fx_plan(BLANK, plan, canvas_width=160, canvas_height=90)["plan"]["render_budget"]
            self.assertEqual(len(budget["batches"]), 2)
            self.assertEqual(budget["total_frames"], 50)
            def render(**kwargs):
                return fx.generate_fx_assets(BLANK, plan, out, width=160, height=90, **kwargs)["manifest"]
            with self.assertRaisesRegex(ValueError, "2 batches"):
                render()
            self.assertFalse(out.exists())
            shots[1]["t_end"] = 3
            with self.assertRaisesRegex(ValueError, "pixel-frames"):
                render(batch_index=1)
            self.assertFalse(out.exists())
            shots[1]["t_end"] = 2
            first = render(batch_index=1)
            self.assertFalse(first["complete"])
            self.assertEqual(first["rendered_count"], 1)
            with mock.patch.object(fx, "_render_native_mov", wraps=fx._render_native_mov) as renderer:
                last = render(resume=True)
                self.assertTrue(last["complete"])
                self.assertEqual(last["rendered_count"], 2)
                self.assertEqual(renderer.call_count, 1)
                Path(last["clips"][0]["path"]).write_bytes(b"stale")
                self.assertTrue(render(resume=True)["complete"])
                self.assertEqual(renderer.call_count, 2)
        large = [dict(s, shot_id=str(i), t_start=i * 4, t_end=(i + 1) * 4) for i, s in enumerate(shots * 12)]
        budget = fx.render_budget(large, 1920, 1080, 25)
        self.assertEqual(len(budget["batches"]), 2)
        self.assertTrue(all(b["pixel_frames"] <= budget["limit_per_batch"] for b in budget["batches"]))

    def test_e04_real_paginated_contact_sheet(self):
        video(self.base, 50)
        sl = sample_shotlist(WARM, self.td)
        plan = build_master_plan(WARM, self.base, self.wav, None, self.td, shotlist=sl)["plan"]
        pages = plan["qa_pack_24mb_guard"]["pages"]
        self.assertEqual([p["end_s"] for p in pages], [24, 48, 50])
        shutil.copyfile(self.base, plan["dual_version_outputs"]["no_bgm"])
        run(*plan["commands"]["qa_contact_sheet"])
        for page in pages:
            self.assertGreater(Path(page["path"]).stat().st_size, 0)
        for duration, count in ((24, 1), (24.04, 2), (240, 10)):
            self.assertEqual(len(contact_pages("p%03d.jpg", duration, 0.5, "4x3")), count)

    def test_e05_chapter_and_copy_rules_match_per_platform(self):
        chapters = [{"time": "00:00", "label": "开场 GitHub https://example.invalid/ 最好"}]
        result = package_delivery(WARM, "演示", chapters, "摘要", self.td)
        manifest = read(result["manifest_path"])
        self.assertEqual(manifest["chapters"][0]["label"], "开场")
        self.assertEqual(manifest["platform_copies"]["xiaohongshu"]["chapters"], manifest["chapters"])
        self.assertEqual(manifest["dedicated_assets"]["xiaohongshu"]["status"], "pending")
        self.assertTrue(any("chapters" in w for w in result["compliance_warnings"]))
        self.assertIn("GitHub", manifest["platform_copies"]["bilibili"]["chapters"][0]["label"])
        section = Path(result["publish_copy_path"]).read_text(encoding="utf-8").split("## xiaohongshu")[1].split("## ")[0]
        for bad in ("GitHub", "https://", "最好", manifest["publish_notes"]["xiaohongshu"]):
            self.assertNotIn(bad, section)
        with self.assertRaisesRegex(ValueError, "chapter time"):
            package_delivery(WARM, "演示", [dict(chapters[0], time="https://example.invalid/")], "摘要", self.td)

    def test_e06_subtitle_intervals_and_nonempty_output(self):
        valid = {"text": "实际操作录制演示", "start_s": 0, "end_s": 1}
        srt = self.td / "sub.srt"
        for payload in ({}, [], [dict(valid, text="")], [dict(valid, start_s=3)], [dict(valid, start_s=-1)],
                        [dict(valid, end_s=math.inf)], [dict(valid, end_s=0)], [valid, valid], [{"text": "测试"}]):
            report = subtitle_lint_and_emit(payload, WARM, out_srt=srt)
            self.assertFalse(report["ok"], payload)
            self.assertFalse(srt.exists())
            self.assertFalse(audit(WARM, subtitle_qa=report["qa"])["ok"])
        good = subtitle_lint_and_emit([valid], WARM, out_srt=srt)
        self.assertTrue(audit(WARM, subtitle_qa=good["qa"])["ok"])
        self.assertIn("00:00:01,000", srt.read_text(encoding="utf-8"))
        self.assertFalse(audit(WARM, subtitle_qa=dict(good["qa"], entry_count=0))["ok"])

    def test_e07_both_encoded_mixes_are_measured_before_delivery(self):
        sl = sample_shotlist(WARM, self.td)
        video(self.base, 8)
        bgm = self.td / "music.wav"
        for path, freq in ((self.wav, 700), (bgm, 1013)):
            volume = "if(lt(mod(t,1),0.33),6.96,0.2088)" if path == self.wav else "7.28"
            run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=8:sample_rate=48000",
                "-af", f"volume='{volume}':eval=frame,afade=t=in:d=0.067,afade=t=out:st=7.933:d=0.067", str(path))
        result = build_master_plan(WARM, self.base, self.wav, bgm, self.td, shotlist=sl)
        plan = result["plan"]
        for cmd in plan["commands"].values():
            run(*cmd)
        report = json.loads(run(EDIT, "verify-master", "--plan", result["plan_path"]))
        self.assertEqual(set(report["masters"]), {"no_bgm", "with_bgm"})
        for measured in report["masters"].values():
            self.assertLessEqual(measured["true_peak_dbtp"], plan["loudness_target"]["true_peak_dbtp"])
        self.assertTrue(report["ok"])
        plan["loudness_target"]["true_peak_dbtp"] = -40
        self.assertFalse(verify_master(plan)["ok"])
        with self.assertRaisesRegex(ValueError, "verification failed"):
            package_delivery(WARM, "演示", [], "摘要", self.td, master_plan=plan)
        plan["qa_pack_24mb_guard"]["max_single_jpg_kb"] = 0
        self.assertTrue(any("E_CONTACT_SHEET_SIZE" in item for item in verify_master(plan)["errors"]))

    def test_a01_optional_dual_export_and_qa_drift(self):
        profile = self.td / "profile"
        init_profile(profile, preset="blank-neutral")
        ch = profile / "public" / "channel_dna.json"
        dna = read(ch)
        for dual in (False, True, None):
            if dual is None:
                dna["publish_defaults"].pop("dual_bgm_export")
            else:
                dna["publish_defaults"]["dual_bgm_export"] = dual
            write(ch, dna)
            self.assertTrue(validate_profile(profile)["ok"])
            for bgm in (None, self.td / "music.wav"):
                plan = build_master_plan(profile, self.base, self.wav, bgm, self.td)["plan"]
                for key in ("commands", "dual_version_outputs"):
                    self.assertEqual("no_bgm" in plan[key], dual is not False)
                if dual is False:
                    self.assertNotIn("no_bgm", json.dumps(plan))
                    self.assertEqual(plan["commands"]["qa_contact_sheet"] is None, bgm is None)
                self.assertTrue(audit(profile, delivery_manifest=plan)["ok"])
            for evidence in ({"delivery_manifest": {"artifacts": ["out/master_nomusic.mp4"]}},
                             {"evidence_bundle": {"deliverables": {"no_bgm": "video.mp4"}}}):
                result = audit(profile, **evidence)
                self.assertEqual("E_UNWANTED_NOMUSIC_EXPORT" in codes(result), dual is False)

    def test_a02_duplicate_generated_images_exemptions_and_opt_in(self):
        for key, values in (("generated_image_id", ("image-a", "image-a")),
                            ("generated_image_path", ("frames/../shot.png", "shot.png")),
                            ("asset_path", ("shot.png", "shot.png"))):
            shots = sample_shotlist(WARM, self.td)
            for row, value in zip(shots["shots"][:2], values):
                row[key] = value
                row["visual_medium"] = "real_ai_image"
            def errors(profile):
                return {e["code"] for e in validate_shotlist(shots, profile)["errors"]}
            self.assertIn("E_DUP_GENERATED_IMAGE", errors(WARM))
            self.assertNotIn("E_DUP_GENERATED_IMAGE", errors(BLANK))
            shots["shots"][1]["reusable_reference"] = True
            self.assertNotIn("E_DUP_GENERATED_IMAGE", errors(WARM))
            shots["shots"][1].update({key: "different", "reusable_reference": False})
            self.assertNotIn("E_DUP_GENERATED_IMAGE", errors(WARM))

    def test_a03_structured_trace_validates_steps_and_review_family(self):
        def review(trace, **extra):
            return audit(WARM, evidence_bundle={**EVIDENCE, "invocation_trace": trace, **extra})

        completed = {"required_stages": ["script", "director"], "profile_dna_loaded": True,
                     "steps": [{"stage": "script", "status": "passed"}, {"stage": "director", "status": "completed"}]}
        for trace in ("legacy trace", completed, completed["steps"]):
            self.assertTrue(review(trace)["ok"])
        for flag, value, code in (("bypassed", True, "E_SKILL_BYPASS_DETECTED"),
                                  ("profile_dna_loaded", False, "E_DNA_NOT_LOADED")):
            for trace in ({flag: value}, [{flag: value}], {"steps": [{"stage": "director", flag: value}]}):
                self.assertIn(code, review(trace)["p0_codes"])
            self.assertIn(code, review(completed, **{flag: value})["p0_codes"])
        for steps in ([], [{"stage": "director", "status": "skipped"}], {"director": "failed"}):
            result = review({"required_stages": ["director"], "steps": steps})
            self.assertIn("E_WORKFLOW_STEP_SKIPPED", result["p0_codes"])
            self.assertEqual(result["verdict"], "REJECT")
        self.assertIn("E_WORKFLOW_STEP_SKIPPED", review([{"stage": "script"}], required_stages=["director"])["p0_codes"])
        audit_flag = {"script_audit": {"cross_family_verified": False}}
        for report in (review({**completed, **audit_flag}), review(completed, **audit_flag)):
            self.assertEqual(report["p0_count"], 0)
            self.assertIn("W_SAME_FAMILY_SCRIPT_AUDIT", codes(report))
        self.assertTrue(review(completed, script_audit={"cross_family_verified": True})["ok"])


if __name__ == "__main__":
    unittest.main()
