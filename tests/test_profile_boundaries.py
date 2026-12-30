"""Regression coverage for sharing, whole-profile writes, and output isolation."""
import io
import json
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from engines.growth_retro.src.evolve import run_evolve
from engines.growth_retro.src.patcher import apply_patch
from engines.profile_coach.src import feedback_loop as feedback, pack_io, transactions
from engines.profile_coach.src.benchmark_adopt import adopt_benchmark
from engines.profile_coach.src.init_profile import init_profile
from engines.profile_coach.src.style_extractor import extract_style
from engines.profile_coach.src.validator import REPO_ROOT, validate_profile
from engines.video_editing.src.fx_engine import insert_fx_into_video
from scripts.privacy_release_gate import run_gate


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def snapshot(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


class ProfileBoundaries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.td = Path(tmp.name)
        self.profile = self.td / "demo"
        self.pub = self.profile / "public"
        self.pack = self.td / "demo.zip"
        self.roadmap = self.pub / "growth_roadmap.md"
        self.assertTrue(init_profile(self.profile)["ok"])

    def test_d01_regular_snapshot_only(self):
        raw = self.profile / "private" / "raw.md"
        raw.write_text("private sentinel")
        self.roadmap.symlink_to(raw)
        with self.assertRaisesRegex(ValueError, "Symlink"):
            pack_io.export_pack(self.profile, self.pack)
        self.roadmap.unlink()
        self.roadmap.hardlink_to(raw)
        with self.assertRaises(ValueError):
            pack_io.export_pack(self.profile, self.pack)
        self.roadmap.unlink()
        self.roadmap.write_text("shareable")
        alias = self.td / "other" / "public"
        alias.parent.mkdir()
        alias.symlink_to(self.pub, target_is_directory=True)
        for path in (alias, alias.parent):
            with self.assertRaises(ValueError):
                pack_io.export_pack(path, self.pack)
        self.assertFalse(self.pack.exists())

        def after_snapshot(stage, **kwargs):
            result = run_gate(stage, **kwargs)
            self.roadmap.write_bytes(raw.read_bytes())
            return result

        gate = pack_io._load_gate_module()
        with patch.object(gate, "run_gate", after_snapshot), patch.object(pack_io, "_load_gate_module", return_value=gate):
            pack_io.export_pack(self.profile, self.pack)
        with zipfile.ZipFile(self.pack) as archive:
            self.assertEqual(archive.read("public/growth_roadmap.md"), b"shareable")

        source = self.pub / "profile.json"
        source.replace(raw)
        source.symlink_to(raw)
        with self.assertRaises(ValueError):
            pack_io.export_pack(self.pub, self.pack)

    def test_d02_install_preflight_backup_and_replay(self):
        host = self.td / "skills"
        custom = host / "creator-video-editing" / "custom.md"
        custom.parent.mkdir(parents=True)
        custom.write_text("local customization")

        def install(*args):
            return subprocess.run([str(REPO_ROOT / "scripts/install_skills.sh"), "--target", host, *args],
                                  cwd=self.td, capture_output=True, text=True)

        self.assertNotEqual(install().returncode, 0)
        self.assertNotEqual(install("--copy").returncode, 0)
        self.assertEqual(list(host.iterdir()), [custom.parent])
        self.assertTrue(custom.is_file())
        self.assertEqual(install("--replace").returncode, 0)
        self.assertTrue(custom.parent.is_symlink())
        self.assertEqual(next(host.glob(".ocs-backup-*/*/custom.md")).read_text(), "local customization")
        self.assertEqual(install().returncode, 0)
        host = self.td / "copy"
        self.assertEqual(install("--copy", "--dry-run").returncode, 0)
        self.assertFalse(host.exists())
        self.assertEqual(install("--copy").returncode, 0)
        self.assertFalse((host / custom.parent.name).is_symlink())
        self.assertEqual(install("--copy").returncode, 0)

    def test_d03_no_destructive_init_or_failed_import(self):
        original = snapshot(self.profile)
        with self.assertRaises(ValueError):
            init_profile(self.profile, bg_color="red")
        fresh = self.td / "fresh"
        self.assertFalse(init_profile(fresh, bg_color="red")["ok"])
        self.assertFalse((fresh / "public").exists())
        pack_io.export_pack(REPO_ROOT / "community-profiles/geek-dark-minimal", self.pack)
        for target in ("shutil.copytree", "engines.profile_coach.src.transactions._exchange"):
            with patch(target, side_effect=OSError("simulated write failure")), self.assertRaises(OSError):
                pack_io.import_pack(self.pack, self.profile)
            self.assertEqual(snapshot(self.profile), original)
        with patch.object(transactions, "validate_profile", side_effect=[{"ok": True}, {"ok": False}]):
            with self.assertRaises(ValueError):
                pack_io.import_pack(self.pack, self.profile)
        self.assertEqual(snapshot(self.profile), original)
        self.assertTrue(pack_io.import_pack(self.pack, self.profile)["ok"])
        self.assertNotEqual(snapshot(self.profile), original)

    def test_d04_contacts_in_structured_and_text_exports(self):
        metadata = self.pub / "profile.json"
        original = read(metadata)
        for value in ("sample" + "@" + "example.invalid", "13" + "0" * 9):
            write(metadata, dict(original, notes=value))
            metadata.write_text(metadata.read_text().replace("@", r"\u0040"))
            with self.assertRaisesRegex(ValueError, "contact_"):
                pack_io.export_pack(self.profile, self.pack)
            write(metadata, original)
            self.roadmap.write_text(value)
            with self.assertRaisesRegex(ValueError, "contact_"):
                pack_io.export_pack(self.profile, self.pack)
            self.roadmap.unlink()
        terms = self.td / "terms.txt"
        terms.write_text("never-share-this")
        self.roadmap.write_text("never-share-this")
        cmd = [REPO_ROOT / "engines/profile_coach/coach.sh", "export-pack", "--profile", self.profile,
               "--out", self.pack, "--extra-blocklist-file", terms]
        self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
        self.assertFalse(self.pack.exists())
        self.roadmap.write_text("shareable")
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_d05_preserve_author_fields_and_invalid_original(self):
        corpus = self.td / "text.md"
        corpus.write_text("分享一个小技巧。用两步完成演示。")
        for preset in ("tech-warm-paper", "geek-dark-minimal", "blank-neutral"):
            profile = self.td / preset
            init_profile(profile, preset)
            fp = profile / "public/style_dna.json"
            old = read(fp)
            extract_style([corpus], profile_dir=profile)
            new = read(fp)
            for key in old.keys() - {"sentence_profile", "transitions", "colloquial_markers"}:
                self.assertEqual(new[key], old[key])
            self.assertTrue(validate_profile(profile)["ok"])
            fp.write_text("{")
            with self.assertRaises(ValueError):
                extract_style([corpus], profile_dir=profile)
            self.assertEqual(fp.read_text(), "{")

    def test_d06_defaults_follow_schema(self):
        bad = write(self.td / "mapping.json", {"bad": ["style_dna.json", "missing", "set"]})
        with patch.object(feedback, "FEEDBACK_TARGETS_PATH", bad), self.assertRaises(ValueError):
            feedback._load_default_targets()
        for preset in ("tech-warm-paper", "geek-dark-minimal", "blank-neutral"):
            profile = self.td / preset
            init_profile(profile, preset)
            for category, value in (("layout_grammar", "split"), ("title_grammar", "short"),
                                    ("expression_guardrails", "example")):
                feedback.record_feedback(profile, stage="review", category=category, note="test", proposed_value=value)
            fp = self.td / "review.json"
            feedback.distill_preferences(profile, fp)
            self.assertEqual(feedback.apply_dna_patch(profile, fp, dry_run=True)["changes_count"], 3)
            self.assertTrue(feedback.apply_dna_patch(profile, fp, confirm=True)["ok"])
            self.assertTrue(validate_profile(profile)["ok"])

    def test_d07_invalid_shapes_and_nonfinite_numbers_report_paths(self):
        fp = self.pub / "edit_grammar.json"
        data = read(fp)
        for value in (float("nan"), float("inf"), float("-inf"), 1.5):
            data["visual_authenticity_policy"]["min_real_media_duration_ratio"] = value
            write(fp, dict(data, avatar_policy=None))
            issues = " ".join(validate_profile(self.profile)["errors"])
            self.assertIn("edit_grammar.json: $.avatar_policy", issues)
            self.assertIn("$.visual_authenticity_policy.min_real_media_duration_ratio", issues)
        data["visual_authenticity_policy"]["min_real_media_duration_ratio"] = 0
        write(fp, data)
        self.assertTrue(validate_profile(self.profile)["ok"])

    def preference(self):
        feedback.record_feedback(self.profile, stage="script", category="pacing", note="tempo", proposed_value=5.1)
        fp = self.td / "preference.json"
        feedback.distill_preferences(self.profile, fp)
        return fp

    def retro(self):
        diag = write(self.td / "diag.json", {
            "source_capture_id": "internal-capture",
            "summary": {"severity_counts": {"P0": 0, "P1": 1, "P2": 0}},
            "findings": [{"code": "D_LOW_RETENTION", "severity": "P1", "work_key": "private-work",
                          "platform": "sample", "evidence": "individual performance", "action": "review"}],
            "winning_genes": [
                {"gene_type": code, "work_key": "private-work", "platform": "sample",
                 "evidence": "hook_type=private-hook, favorites=62/views=1200"}
                for code in ("STRONG_2S_HOOK", "HIGH_FAVORITE_VALUE")
            ],
        })
        result = run_evolve(diag, self.td / "work", profile_dir=self.pub)
        return Path(result["patch_path"])

    def test_d08_whole_candidate_and_atomic_commit(self):
        pref, retro = self.preference(), self.retro()
        method = write(self.td / "method.json", {
            "label": "pattern", "narrative_logic": ["test"], "pacing_pattern": "fast",
            "data_patterns": ["test"], "growth_direction": "further", "channel_keywords": ["sample"],
        })
        lex = self.pub / "voice_lexicon.json"
        original = read(lex)
        for broken in (dict(original, typo=True), None):
            if broken:
                write(lex, broken)
            else:
                lex.unlink()
            before = snapshot(self.pub)
            for operation in (lambda: feedback.apply_dna_patch(self.profile, pref, confirm=True),
                              lambda: apply_patch(retro, self.pub, confirm=True),
                              lambda: adopt_benchmark(self.profile, method)):
                with self.assertRaises(ValueError):
                    operation()
                self.assertEqual(snapshot(self.pub), before)
        write(lex, original)
        before = snapshot(self.pub)
        with patch.object(transactions, "_exchange", side_effect=OSError), self.assertRaises(OSError):
            adopt_benchmark(self.profile, method)
        self.assertEqual(snapshot(self.pub), before)
        self.assertTrue(adopt_benchmark(self.profile, method)["ok"])

    def test_d09_stale_patch_is_rejected_and_replay_is_idempotent(self):
        pref, retro = self.preference(), self.retro()
        profile = self.pub / "profile.json"
        data = read(profile)
        write(profile, dict(data, version="2.0.0"))
        for fn in (lambda: feedback.apply_dna_patch(self.profile, pref, confirm=True),
                   lambda: apply_patch(retro, self.pub, confirm=True)):
            with self.assertRaisesRegex(ValueError, "version"):
                fn()
        write(profile, data)
        style = self.pub / "style_dna.json"
        edit = self.pub / "edit_grammar.json"
        old_style, old_edit = read(style), read(edit)
        changed = read(style)
        changed["pacing"]["target_chars_per_sec"] = 4.5
        write(style, changed)
        changed = read(edit)
        changed["motion_fx_profile"]["fx_density_ratio"] = 0.42
        write(edit, changed)
        before = snapshot(self.pub)
        with self.assertRaisesRegex(ValueError, "conflict"):
            feedback.apply_dna_patch(self.profile, pref, confirm=True)
        with self.assertRaisesRegex(ValueError, "conflict"):
            apply_patch(retro, self.pub, confirm=True)
        self.assertEqual(snapshot(self.pub), before)
        write(style, old_style)
        write(edit, old_edit)
        feedback.apply_dna_patch(self.profile, pref, confirm=True)
        replay = feedback.apply_dna_patch(self.profile, pref, confirm=True)
        self.assertEqual(replay["modified_files"], [])

    def test_d10_roundtrip_budget_includes_manifest_and_bounds_reads(self):
        size = pack_io.export_pack(self.profile, self.pack)["uncompressed_bytes"]
        self.roadmap.write_bytes(b"a" * 1024)
        with patch.object(pack_io, "MAX_UNCOMPRESSED_BYTES", size + 1024):
            with self.assertRaisesRegex(ValueError, "exceeds"):
                pack_io.export_pack(self.profile, self.pack)
            self.assertTrue(pack_io.import_pack(self.pack, self.td / "smaller")["ok"])
        actual = pack_io.export_pack(self.profile, self.pack)["uncompressed_bytes"]
        with patch.object(pack_io, "MAX_UNCOMPRESSED_BYTES", actual):
            self.assertEqual(pack_io.import_pack(self.pack, self.td / "equal")["uncompressed_bytes"], actual)
            self.assertEqual(pack_io.export_pack(self.profile, self.pack)["uncompressed_bytes"], actual)
        with patch.object(pack_io, "MAX_UNCOMPRESSED_BYTES", 8):
            source = io.BytesIO(b"x" * 512)
            with self.assertRaises(ValueError):
                pack_io._copy_bounded(source, io.BytesIO(), 0)
            self.assertEqual(source.tell(), 9)

    def test_g01_publish_abstract_patterns_only(self):
        fp = self.retro()
        self.assertIn("private-work", fp.read_text())
        apply_patch(fp, self.pub, confirm=True)
        pack_io.export_pack(self.profile, self.pack)
        with zipfile.ZipFile(self.pack) as archive:
            payload = "\n".join(archive.read(k).decode() for k in archive.namelist())
        for item in ("private-work", "private-hook", "internal-capture", "favorites=62", "views=1200"):
            self.assertNotIn(item, payload)
        self.assertIn("可收藏的实操教程", payload)

    def test_g02_protect_public_and_history_aliases(self):
        self.retro()
        diagnosis = self.td / "diag.json"
        self.roadmap.write_text("retain")
        for output in (self.pub, self.pub / "nested"):
            with self.assertRaises(ValueError):
                run_evolve(diagnosis, output, profile_dir=self.pub)
        history = self.td / "history.md"
        history.hardlink_to(self.roadmap)
        folder = self.td / "elsewhere"
        folder.mkdir()
        (folder / "growth_roadmap.md").hardlink_to(history)
        with self.assertRaises(ValueError):
            run_evolve(diagnosis, folder, roadmap_path=history)
        self.assertFalse((folder / "profile_patch.json").exists())
        self.assertEqual(self.roadmap.read_text(), "retain")
        self.assertTrue(run_evolve(diagnosis, self.td / "new", roadmap_path=history)["ok"])

    def test_e01_protect_all_inputs_and_output_aliases(self):
        base, fx, sfx, output, report = [self.td / f for f in ("base", "fx", "sfx", "output", "report")]
        for path in base, fx, sfx:
            path.write_bytes(b"sentinel")
        alias = self.td / "alias"
        alias.hardlink_to(base)
        for dest in (base, alias, fx, sfx, output):
            with self.assertRaisesRegex(ValueError, "overwrite"):
                insert_fx_into_video(base, {"clips": [{"path": str(fx), "sfx_path": str(sfx)}]},
                                     output, dest, plan_only=True)
        info = {"has_video": True, "duration": 1, "height": 180, "width": 320, "has_audio": False}
        with patch("engines.video_editing.src.fx_engine._probe_media", return_value=info):
            self.assertTrue(insert_fx_into_video(base, {}, output, report, plan_only=True)["ok"])
        self.assertEqual(base.read_bytes(), b"sentinel")

    def test_t02_only_root_git_pointer_exempt(self):
        root = self.td / "project"
        root.mkdir()
        pointer = root / ".git"
        pointer.mkdir()
        sample = "gitdir: " + "/" + "home" + "/sample/tree"
        (pointer / "config").write_text(sample)
        self.assertTrue(run_gate(root, strict=True)["ok"])
        shutil.rmtree(pointer)
        pointer.write_text(sample + "\n")
        self.assertTrue(run_gate(root, strict=True)["ok"])
        (root / "untracked").write_text(sample)
        self.assertEqual([v["file"] for v in run_gate(root, strict=True)["violations"]], ["untracked"])
        pointer.write_text(sample + "\nsecond line")
        self.assertFalse(run_gate(root, strict=True)["ok"])
