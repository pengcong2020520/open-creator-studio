"""Phase 2 end-to-end integration tests for creator-growth-retro + creator-dna/v1."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
COACH_SH = REPO_ROOT / "engines" / "profile_coach" / "coach.sh"
RETRO_SH = REPO_ROOT / "engines" / "growth_retro" / "retro.sh"
TEMPLATE_JSON = REPO_ROOT / "engines" / "growth_retro" / "templates" / "quick_input_template.json"


class TestPhase2GrowthRetroIntegration(unittest.TestCase):
    def _run(self, cmd: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30)

    def test_full_loop_for_both_community_presets(self) -> None:
        for preset in ("tech-warm-paper", "geek-dark-minimal"):
            with self.subTest(preset=preset), tempfile.TemporaryDirectory() as tmp:
                td = Path(tmp)
                profile_dir = td / f"prof-{preset}"
                work_out = td / "work"

                # 1. init profile
                self._run([str(COACH_SH), "init", "--target", str(profile_dir), "--preset", preset])

                # 2. retro guide
                guide_res = self._run([str(RETRO_SH), "guide", "--platforms", "bilibili,xiaohongshu,douyin", "--format", "json"])
                guide_data = json.loads(guide_res.stdout)
                self.assertIn("bilibili", guide_data["platforms"])

                # 3. retro ingest using native --profile (writes to private/analytics/)
                ing_res = self._run([
                    str(RETRO_SH), "ingest",
                    "--profile", str(profile_dir),
                    "--input", str(TEMPLATE_JSON),
                    "--capture_id", f"p2_{preset}_r1",
                ])
                ing_data = json.loads(ing_res.stdout)
                self.assertTrue(ing_data["ok"])
                self.assertTrue((profile_dir / "private" / "analytics" / "latest" / "summary.json").exists())

                # 4. retro diagnose using native --profile
                diag_json = work_out / "diagnosis.json"
                diag_md = work_out / "diagnosis.md"
                diag_res = self._run([
                    str(RETRO_SH), "diagnose",
                    "--profile", str(profile_dir),
                    "--out_json", str(diag_json),
                    "--out_md", str(diag_md),
                ])
                self.assertTrue(json.loads(diag_res.stdout)["ok"])
                self.assertTrue(diag_json.exists())
                self.assertTrue(diag_md.exists())

                # 5. retro evolve with synthetic script draft/final diff
                draft_fp = td / "draft.md"
                final_fp = td / "final.md"
                draft_fp.write_text("# 开场\n【镜头A】 00:00-00:04 哈喽大家好，我们来做一个非常详细的介绍。", encoding="utf-8")
                final_fp.write_text("# 开场\n【镜头B】 00:00-00:03 先直接看结果，三步搞定。", encoding="utf-8")

                evo_dir = work_out / "evolve"
                evo_res = self._run([
                    str(RETRO_SH), "evolve",
                    "--profile", str(profile_dir),
                    "--diagnosis", str(diag_json),
                    "--out_dir", str(evo_dir),
                    "--script_draft", str(draft_fp),
                    "--script_final", str(final_fp),
                ])
                evo_data = json.loads(evo_res.stdout)
                self.assertTrue(evo_data["ok"])
                patch_path = Path(evo_data["patch_path"])
                self.assertTrue(patch_path.exists())
                self.assertTrue(Path(evo_data["roadmap_path"]).exists())

                # 6. apply-patch --dry_run touches nothing
                dry_res = self._run([
                    str(RETRO_SH), "apply-patch",
                    "--profile", str(profile_dir),
                    "--patch", str(patch_path),
                    "--dry_run",
                ])
                self.assertEqual(json.loads(dry_res.stdout)["mode"], "dry_run")
                self.assertFalse((profile_dir / "public" / "growth_roadmap.md").exists())

                # 7. apply-patch --confirm validates creator-dna/v1 & applies atomically
                app_res = self._run([
                    str(RETRO_SH), "apply-patch",
                    "--profile", str(profile_dir),
                    "--patch", str(patch_path),
                    "--confirm",
                ])
                app_data = json.loads(app_res.stdout)
                self.assertEqual(app_data["mode"], "applied")
                self.assertTrue(Path(app_data["backup_dir"]).exists())
                self.assertTrue((profile_dir / "public" / "growth_roadmap.md").exists())

                # 8. coach.sh validate MUST pass 100% after growth-retro patch!
                val_res = self._run([str(COACH_SH), "validate", "--profile", str(profile_dir)])
                val_data = json.loads(val_res.stdout)
                self.assertTrue(val_data["ok"], val_data["errors"])
                self.assertIn("growth_roadmap.md", val_data["checked_files"])

                # 9. Verify private/analytics remained untouched by apply-patch
                self.assertTrue((profile_dir / "private" / "analytics" / "latest" / "summary.json").exists())

    def test_security_check_passes(self) -> None:
        sec_res = self._run([str(RETRO_SH), "security-check"])
        data = json.loads(sec_res.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["violation_count"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
