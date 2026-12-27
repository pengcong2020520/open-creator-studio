"""End-to-end smoke test: Minimal blank en-US + tiktok DNA across ALL 10 engines + SSOT regressions.

Verifies:
1. A minimal creator-dna/v1 profile containing ONLY required fields, language="en-US",
   platform="tiktok", and ZERO optional v1.2 aesthetic sections passes validation and runs
   cleanly through all 10 engines.
2. Zero Chinese false-positive triggers in linting / topic scoring / cues / QA.
3. Opt-In by Presence: unconfigured optional gates (card_surface_style, layout_grammar,
   sentence_break_pause_min_ms) report enforced=False, skipped=True instead of forcing defaults.
4. SSOT priority: omitting CLI overrides (--lufs, --diameter-px, --max-ratio-drift) reads
   exact DNA values without silent fallback overwrites; pack_avatar_bundle preserves OUT_DRIVE
   through setup, rendering and verification.
5. Permanent scripts/check_no_hardcoding.py passes with 0 violations on the repository and
   catches injected violations in temporary files.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.media_fixtures import sample_shotlist
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engines.clone_mentor.src.cue_card import generate_cue_card
from engines.clone_mentor.src.guide import build_guide
from engines.digital_human.src.digital_human import build_compose_overlay_command, pack_avatar_bundle, plan_avatar
from engines.growth_retro.src.diagnose import run_diagnose
from engines.growth_retro.src.evolve import run_evolve
from engines.growth_retro.src.ingest import ingest_metrics
from engines.profile_coach.src.validator import validate_profile
from engines.qa_reviewer.src.reviewer import audit_dna_alignment, build_rubric, evaluate_verdict
from engines.script_style.src.cues import strip_cues_file
from engines.script_style.src.linter import lint_script
from engines.script_style.src.review_gate import evaluate_review_gate
from engines.topic_scout.src.scoring import build_template, score_candidates
from engines.video_director.src.director import build_plan, render_storyboard_html, validate_shotlist
from engines.video_editing.src.editing import (
    audit_cover,
    audit_source_visual_gates,
    build_fx_plan,
    build_master_plan,
    build_theme_tokens,
    package_delivery,
    subtitle_lint_and_emit,
)
from engines.voice_tts.src.normalizer import normalize_script_to_plan
from engines.voice_tts.src.pace import check_sentence_break_pause, pace_plan_from_files
from engines.voice_tts.src.render_cmd import build_render_command
from scripts.check_no_hardcoding import scan_repository


def _create_minimal_en_tiktok_profile(root: Path) -> Path:
    """Create a strictly minimal en-US + tiktok creator-dna/v1 profile with ZERO optional v1.2 sections."""
    pub = root / "public"
    shutil.copytree(REPO_ROOT / "community-profiles" / "blank-neutral" / "public", pub)
    for sub in ("corpus", "voice", "avatar", "analytics"):
        (root / "private" / sub).mkdir(parents=True, exist_ok=True)

    # Restrict platforms strictly to tiktok only and customize loudness/ducking to verify SSOT propagation
    prof = json.loads((pub / "profile.json").read_text(encoding="utf-8"))
    prof["profile_id"] = "minimal-en-tiktok"
    prof["display_name"] = "Minimal Studio"
    prof["language"] = "en-US"
    (pub / "profile.json").write_text(json.dumps(prof, indent=2), encoding="utf-8")

    ch = json.loads((pub / "channel_dna.json").read_text(encoding="utf-8"))
    ch["platforms"] = [
        {
            "platform": "tiktok",
            "preferred_aspect": "9:16",
            "target_duration_sec": [45, 180],
            "compliance_profile": "clean_no_external_links",
        }
    ]
    ch["title_keywords"] = ["CLI", "Workflow"]
    (pub / "channel_dna.json").write_text(json.dumps(ch, indent=2), encoding="utf-8")

    bv = json.loads((pub / "brand_visual.json").read_text(encoding="utf-8"))
    bv["bgm_profile"]["target_lufs_narration"] = -13.0
    bv["bgm_profile"]["ducking_under_voice_db"] = -15.0
    (pub / "brand_visual.json").write_text(json.dumps(bv, indent=2), encoding="utf-8")

    return root


class TestZeroHardcodeEnTiktokE2E(unittest.TestCase):
    def test_all_10_engines_with_minimal_en_us_tiktok_dna(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            profile = _create_minimal_en_tiktok_profile(td / "en-tiktok-profile")

            # 1. profile_coach: validates minimal en-US + tiktok profile with 0 errors
            val = validate_profile(profile)
            self.assertTrue(val["ok"], val)
            self.assertEqual(val["errors"], [])

            # 2. clone_mentor: English cue-card & guide with DNA interpolation
            guide = build_guide(tier="L0", language="en-US")
            self.assertTrue(guide["ok"])
            self.assertEqual(guide["language"], "en-US")
            card = generate_cue_card(profile_dir=profile, domain_terms=["Docker"])
            self.assertTrue(card["ok"])
            self.assertEqual(card["language"], "en-US")
            self.assertEqual(card["creator_label"], "Minimal Studio")
            self.assertIn("-13.0 LUFS", "\n".join(card["speaking_blocks"][2]["lines"]))

            # 3. topic_scout: works with tiktok, zero Chinese suffixes appended
            tpl = build_template(profile)
            self.assertEqual(tpl["language"], "en-US")
            self.assertGreaterEqual(len(tpl["candidates"]), 1)
            cands_path = td / "cands.json"
            cands_path.write_text(json.dumps({
                "candidates": [
                    {
                        "id": "t01",
                        "title": "Fast CLI Workflow Benchmark in 60 Seconds",
                        "summary": "Live benchmark of local CLI automation.",
                        "heat_score": 88,
                        "outlier_ratio": 4.2,
                        "keywords": ["CLI", "Workflow"],
                    }
                ]
            }), encoding="utf-8")
            pool = score_candidates(profile, cands_path, out_dir=td / "topic_out")
            self.assertTrue(pool["ok"])
            tk_title = pool["pool"]["topics"][0]["title_ideas"]["tiktok"]
            self.assertNotIn("可复现攻略", tk_title)
            self.assertNotIn("直接看结果", tk_title)

            # 4. script_style: English script + tiktok passes with 0 Chinese false positives
            script_text = (
                "【CUT_DEMO】 Run one CLI workflow command and watch tests finish in two seconds.\n"
                "For example, local scripts catch broken configs before you ship it.\n"
                "Next up, check the final JSON report and verify every stage.\n"
            )
            script_path = td / "script.md"
            script_path.write_text(script_text, encoding="utf-8")
            lint_res = lint_script(script_text, profile_dir=profile, platform="tiktok")
            self.assertTrue(lint_res["ok"], lint_res)
            self.assertEqual(lint_res["summary"]["p0"], 0)
            cues_res = strip_cues_file(script_path, out_text=td / "clean.txt", out_cues=td / "cues.json")
            self.assertTrue(cues_res["ok"])
            rg = evaluate_review_gate(
                {
                    "reviews": [
                        {"reviewer": "j1", "total_score": 93.0, "p0_count": 0},
                        {"reviewer": "j2", "total_score": 92.0, "p0_count": 0},
                    ]
                },
                profile_dir=profile,
            )
            self.assertTrue(rg["ok"])

            # 5. voice_tts: normalize, pace-plan, opt-in pause gate skipped, render-cmd uses DNA -13.0 LUFS
            norm = normalize_script_to_plan(
                (td / "clean.txt").read_text(encoding="utf-8"),
                profile_dir=profile,
                out_path=td / "tts_plan.json",
            )
            self.assertGreaterEqual(len(norm["beats"]), 1)
            pace = pace_plan_from_files(td / "tts_plan.json", out_path=td / "pace_plan.json")
            self.assertGreaterEqual(len(pace["beats"]), 1)
            pause_chk = check_sentence_break_pause(120.0, profile_dir=profile)
            self.assertTrue(pause_chk["ok"])
            self.assertFalse(pause_chk["enforced"])
            self.assertTrue(pause_chk["skipped"])
            rcmd = build_render_command(td / "tts_plan.json", td / "voice_beats", profile_dir=profile)
            self.assertTrue(rcmd["ok"])
            self.assertEqual(rcmd["target_lufs"], -13.0)

            # 6. video_director: plan, validate, storyboard (no forced mac_minimal_solid_block or Chinese title)
            d_plan = build_plan(profile, script_path, cues_path=td / "cues.json", out_dir=td / "dir_out")
            self.assertTrue(d_plan["ok"], d_plan)
            shotlist = json.loads((td / "dir_out" / "shotlist.json").read_text(encoding="utf-8"))
            self.assertIsNone(shotlist.get("layout_grammar"))
            self.assertIsNone(shotlist.get("card_surface_style"))
            d_val = validate_shotlist(shotlist, profile_dir=profile)
            self.assertTrue(d_val["ok"], d_val)
            sb_path = render_storyboard_html(shotlist, td / "dir_out" / "sb.html")
            self.assertTrue(sb_path.exists())
            sb_html = sb_path.read_text(encoding="utf-8")
            self.assertNotIn("可视化暖白分镜板", sb_html)
            self.assertIn("Inter", sb_html)

            # 7. digital_human: none mode produces empty plan cleanly
            av_plan = plan_avatar(profile, total_duration_sec=60.0, shotlist_path=td / "dir_out" / "shotlist.json", out_path=td / "av_plan.json")
            self.assertEqual(av_plan["avatar_mode"], "none")
            self.assertEqual(av_plan["segments"], [])

            # 8. video_editing: Opt-In gates skipped, master-plan reads DNA -13.0 LUFS & -15.0 ducking, tiktok delivery clean
            tokens = build_theme_tokens(profile)
            self.assertTrue(tokens["ok"])
            self.assertIsNone(tokens["tokens"].get("card_surface_style"))
            self.assertIsNone(tokens["tokens"].get("layout_grammar"))
            src_dir = td / "dummy_src"
            src_dir.mkdir()
            (src_dir / "Dummy.tsx").write_text('const style = { borderLeft: "4px solid red", scale: 2.5 };', encoding="utf-8")
            src_gate = audit_source_visual_gates(src_dir, profile_dir=profile)
            self.assertTrue(src_gate["ok"], src_gate)
            for gate_key in ("gate_3b", "gate_3c", "slider_gate"):
                self.assertFalse(src_gate[gate_key]["enforced"], src_gate[gate_key])
                self.assertTrue(src_gate[gate_key]["skipped"], src_gate[gate_key])
                self.assertEqual(src_gate[gate_key]["code"], "SKIPPED_NOT_IN_DNA")

            sub_lines = [
                {"start_sec": 0.0, "end_sec": 2.5, "text": "Run one CLI command locally"},
                {"start_sec": 2.6, "end_sec": 5.0, "text": "Verify JSON output in seconds"},
            ]
            sub_qa = subtitle_lint_and_emit(sub_lines, profile_dir=profile, out_srt=td / "out.srt", out_qa=td / "sub_qa.json")
            self.assertTrue(sub_qa["ok"], sub_qa)

            fxp = build_fx_plan(profile, shotlist, out_path=td / "fx_plan.json")
            self.assertTrue(fxp["ok"])

            cover_spec_obj = {
                "headline": "Fast CLI Workflow",
                "subject_area_ratio": 0.42,
                "contrast_ratio_160px": 6.5,
                "has_owner_face": False,
                "plain_white_text_only": False,
                "video_has_avatar": False,
            }
            cover_spec = td / "cover.json"
            cover_spec.write_text(json.dumps(cover_spec_obj), encoding="utf-8")
            cov_res = audit_cover(cover_spec_obj, profile_dir=profile)
            self.assertTrue(cov_res["ok"], cov_res)

            mp = build_master_plan(
                profile,
                base_video=td / "base.mp4",
                voice_wav=td / "voice.wav",
                bgm_wav=td / "bgm.wav",
                platform="tiktok",
                out_dir=td / "master_out",
            )
            self.assertTrue(mp["ok"])
            self.assertEqual(mp["plan"]["loudness_target"]["lufs"], -13.0)
            self.assertEqual(mp["plan"]["loudness_target"]["bgm_ducking_db"], -15.0)
            bgm_cmd_str = " ".join(mp["plan"]["commands"]["with_bgm"])
            self.assertIn("volume=-15.0dB", bgm_cmd_str)
            self.assertNotIn("volume=-12.5dB", bgm_cmd_str)

            deliv = package_delivery(profile, title="CLI Workflow Demo", chapters=[], summary="Fast local verification.", out_dir=td / "deliv_out")
            self.assertTrue(deliv["ok"])
            deliv_mf = json.loads(Path(deliv["manifest_path"]).read_text(encoding="utf-8"))
            self.assertIn("tiktok", deliv_mf["platforms"])
            self.assertEqual(deliv_mf["chapters"], [])

            # 9. qa_reviewer: rubric reflects DNA -13.0 LUFS, audit-dna passes, verdict passes
            rubric_res = build_rubric(profile, stage="all")
            self.assertTrue(rubric_res["ok"])
            self.assertEqual(rubric_res["rubric"]["profile_id"], "minimal-en-tiktok")
            self.assertIn("-13.0 LUFS", json.dumps(rubric_res["rubric"]))
            dna_audit = audit_dna_alignment(
                profile,
                shotlist=shotlist,
                fx_plan=fxp["plan"],
                avatar_plan=av_plan,
                subtitle_qa=sub_qa["qa"],
                cover_spec=cover_spec_obj,
            )
            self.assertTrue(dna_audit["ok"], dna_audit)
            verdict = evaluate_verdict(
                {"reviews": [{"reviewer": "r1", "total_score": 94.0, "p0_count": 0}]},
                profile_dir=profile,
            )
            self.assertTrue(verdict["ok"])

            # 10. growth_retro: ingest tiktok metrics, diagnose, evolve
            byod = td / "tiktok_byod.json"
            byod.write_text(json.dumps({
                "records": [
                    {
                        "work_key": "ep01-cli-workflow",
                        "platform": "tiktok",
                        "title": "Fast CLI Workflow Benchmark",
                        "duration_sec": 95,
                        "aspect": "9:16",
                        "metrics": {
                            "impressions": 1500,
                            "views": 420,
                            "cover_ctr_pct": 8.5,
                            "bounce_2s_pct": 24.0,
                            "completion_rate_pct": 31.0,
                            "likes": 25,
                            "favorites": 20,
                            "comments": 5,
                            "shares": 4,
                        },
                    }
                ]
            }), encoding="utf-8")
            ing = ingest_metrics(profile / "private" / "analytics", byod, capture_id="tk_r1")
            self.assertTrue(ing["ok"])
            diag = run_diagnose(
                profile / "private" / "analytics",
                profile_dir=profile / "public",
                out_json=td / "diag.json",
            )
            self.assertEqual(diag["summary"]["records_analyzed"], 1)
            evo = run_evolve(td / "diag.json", td / "evo_out", profile_dir=profile / "public")
            self.assertTrue(evo["ok"])
            patch_data = json.loads((td / "evo_out" / "profile_patch.json").read_text(encoding="utf-8"))
            vg_changes = [c for c in patch_data["changes"] if c["json_path"] == "viral_genes"]
            if vg_changes:
                self.assertEqual(vg_changes[0]["after"]["effective_avatar_ratio_range"], [0.0, 0.0])

    def test_ssot_cli_defaults_and_digital_human_drive_subdir_fix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # geek-dark-minimal has target_lufs_narration = -12.0; omitting --lufs must pick -12.0
            geek_prof = REPO_ROOT / "community-profiles" / "geek-dark-minimal"
            shots = td / "shots.json"
            shots.write_text(json.dumps(sample_shotlist(geek_prof, td)), encoding="utf-8")
            proc = subprocess.run(
                [
                    sys.executable, "-m", "engines.video_editing.src.cli",
                    "master-plan",
                    "--profile", str(geek_prof),
                    "--shotlist", str(shots),
                    "--base-video", str(td / "base.mp4"),
                    "--voice-wav", str(td / "voice.wav"),
                    "--out-dir", str(td / "geek_master"),
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                check=True,
            )
            out_json = json.loads(proc.stdout)
            geek_plan = json.loads(Path(out_json["plan_path"]).read_text(encoding="utf-8"))
            self.assertEqual(geek_plan["loudness_target"]["lufs"], -12.0)

            # compose-overlay omitting --diameter-px reads DNA circle_diameter_px & circle_position_norm
            custom_prof = _create_minimal_en_tiktok_profile(td / "custom-av")
            eg_fp = custom_prof / "public" / "edit_grammar.json"
            eg = json.loads(eg_fp.read_text(encoding="utf-8"))
            eg["avatar_policy"] = {
                "mode": "circle_only",
                "target_ratio": 0.1,
                "max_ratio": 0.2,
                "fullscreen_open_sec": 0.0,
                "fullscreen_open_max_sec": 0.0,
                "circle_pip_enabled": True,
                "circle_diameter_px": 300,
                "circle_cooldown_sec": 10.0,
                "silent_listen_enabled": False,
                "circle_position_norm": [0.80, 0.72],
                "circle_fade_sec": 0.40,
            }
            eg_fp.write_text(json.dumps(eg, indent=2), encoding="utf-8")
            self.assertTrue(validate_profile(custom_prof)["ok"])
            ov = build_compose_overlay_command(
                base_video=td / "base.mp4",
                out_mp4=td / "out.mp4",
                clip_path=td / "c.mp4",
                clip_duration_sec=4.0,
                start_sec=5.0,
                profile_dir=custom_prof,
                dry_run=True,
            )
            self.assertEqual(ov["circle_diameter_px"], 300)
            self.assertEqual(ov["circle_position_norm"], [0.80, 0.72])
            self.assertEqual(ov["fade_out_sec"], 0.40)
            self.assertIn("fade=t=out", ov["filter_complex"])
            self.assertIn("d=0.4", ov["filter_complex"])

            # The protected runner must preserve the configured Drive subdirectory.
            av_plan = plan_avatar(custom_prof, total_duration_sec=120.0, out_path=td / "av_plan.json")
            self.assertEqual(av_plan["avatar_mode"], "circle_only")
            self.assertGreaterEqual(len(av_plan["segments"]), 1)
            packed = pack_avatar_bundle(
                td / "av_plan.json",
                td / "pack_out",
                drive_out_subdir="my_custom_drive_folder",
            )
            self.assertTrue(packed["ok"])
            nb = json.loads(Path(packed["notebook_path"]).read_text(encoding="utf-8"))
            code_cells = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
            self.assertIn("my_custom_drive_folder", code_cells[0])
            self.assertNotIn('OUT_DRIVE = Path("/content/drive/MyDrive/ocs_dh_out")', code_cells[0])
            self.assertIn("OUT_DRIVE", code_cells[0])

    def test_ci_anti_hardcoding_gate_passes_repo_and_blocks_regression(self) -> None:
        rep = scan_repository(REPO_ROOT)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["violation_count"], 0)

        with tempfile.TemporaryDirectory() as tmp:
            fake_repo = Path(tmp)
            bad_src = fake_repo / "engines" / "demo" / "src" / "bad.py"
            bad_src.parent.mkdir(parents=True, exist_ok=True)
            bad_src.write_text(
                'COLOR = "#FAF7F2"\n'
                'if plat == "douyin":\n'
                '    KEY = "' + "xiaohongshu_" + 'forbid_external_urls"\n',
                encoding="utf-8",
            )
            bad_rep = scan_repository(fake_repo)
            self.assertFalse(bad_rep["ok"])
            self.assertIn("E_HARDCODED_HEX_COLOR", bad_rep["by_rule"])
            self.assertIn("E_PLATFORM_BRANCH", bad_rep["by_rule"])
            self.assertIn("E_DEPRECATED_SCHEMA_KEY", bad_rep["by_rule"])
            # Exercise the distributed UI, documentation and test sources outside engine/src.
            paths = ("engines/workbench/entry.py", "engines/workbench/gallery/layout.js",
                     "engines/workbench/gallery/screen.css", "docs/guide.md", "tests/example.py", "scripts/ocs")
            for name in paths:
                target = fake_repo / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("/" + "home" + "/temporary/fixture", encoding="utf-8")
            expanded = scan_repository(fake_repo)
            self.assertEqual({row["file"] for row in expanded["violations"] if row["rule"] == "E_LOCAL_HOME_PATH"},
                             set(paths))

    def test_v122_blank_neutral_strict_opt_in_and_schema_bounds(self) -> None:
        blank_eg = json.loads(
            (REPO_ROOT / "community-profiles" / "blank-neutral" / "public" / "edit_grammar.json").read_text(encoding="utf-8")
        )
        self.assertNotIn("visual_authenticity_policy", blank_eg)
        self.assertNotIn("bespoke_motion_policy", blank_eg)

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            p_bad = _create_minimal_en_tiktok_profile(td / "bad-v122")
            eg_fp = p_bad / "public" / "edit_grammar.json"
            eg = json.loads(eg_fp.read_text(encoding="utf-8"))
            eg["visual_authenticity_policy"] = {
                "min_real_media_duration_ratio": 1.25,
                "unknown_flag": True,
            }
            eg["bespoke_motion_policy"] = {
                "max_consecutive_same_medium": 0,
                "min_distinct_visual_media": 0,
            }
            eg_fp.write_text(json.dumps(eg, indent=2), encoding="utf-8")
            val_bad = validate_profile(p_bad)
            self.assertFalse(val_bad["ok"])
            joined = "\n".join(val_bad["errors"])
            self.assertIn("min_real_media_duration_ratio", joined)
            self.assertIn("unknown_flag", joined)
            self.assertIn("max_consecutive_same_medium", joined)
            self.assertIn("min_distinct_visual_media", joined)


if __name__ == "__main__":
    unittest.main()
