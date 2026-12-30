"""Exercise both entry points and simulated host directories with an isolated HOME."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
OCS = ROOT / "scripts/ocs"
INSTALL = ROOT / "scripts/install_skills.sh"
SKILLS = sorted(p.parent.name for p in (ROOT / "skills").glob("creator-*/SKILL.md"))
ENTRIES = ["creator-video-editing"]
PREVIOUS = ["creator-" + key for key in (
    "digital-human", "insights", "materials", "profile-coach", "qa-reviewer",
    "video-director", "video-editing", "voice-tts",
)]


def previous_volume(record, offset=1):
    """Simulate a v1 receipt written before the filesystem was remounted."""
    data = json.loads(record.read_bytes())
    del data["checksum"]
    device = record.stat().st_dev + offset
    data["directory"][0] = data["record"][0] = device

    def update(entries):
        for entry in entries.values():
            entry["identity"][0] = device
            if isinstance(entry["content"], dict):
                update(entry["content"])

    update(data["managed"])
    return data


def write_v1(record, data):
    checksum = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    record.write_text(json.dumps({**data, "checksum": checksum}, ensure_ascii=False, sort_keys=True) + "\n")


class FirstRunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "空 用户"
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"], "PYTHONUTF8": "1",
                    "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}

    def cli(self, *args, ok=True):
        proc = subprocess.run(args, text=True, capture_output=True, env=self.env,
                              cwd=self.root, timeout=30)
        self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
        return proc.stdout if ok else proc.stderr

    def test_discovery_without_installation(self):
        for args in (("--version",), ("workbench", "--version")):
            self.assertEqual(self.cli(OCS, *args).strip(), "Open Creator Studio 2.0")
        self.assertEqual(SKILLS, ENTRIES)
        self.assertEqual(self.cli(OCS, "--list").splitlines(), ENTRIES)
        for name in ENTRIES:
            self.assertIn("usage", self.cli(OCS, name, "--help").lower())
            body = (ROOT / "skills" / name / "SKILL.md").read_text()
            self.assertIn(f"name: {name}\n", body)
            self.assertLessEqual(len(body.splitlines()), 18)
        help_text = self.cli(OCS, "--help")
        listing = self.cli(INSTALL, "--list")
        for output in (help_text, listing):
            self.assertIn("peek --help", output)
            self.assertIn("render --help", output)
            self.assertIn("workbench --help", output)
            self.assertIn("docs/guides/workbench.md", output)
            self.assertIn("docs/guides/skill-installation.md", output)
            self.assertNotIn(str(ROOT), output)
        self.assertEqual(re.findall(r"^  - (\S+)$", listing, re.M), SKILLS)
        guide = (ROOT / "docs/guides/skill-installation.md").read_text(encoding="utf-8")
        for name in SKILLS:
            self.assertIn(f"../../skills/{name}/SKILL.md", guide)
        for page in ("README.md", "README_EN.md"):
            doc = (ROOT / page).read_text(encoding="utf-8")
            self.assertLessEqual(len(doc.splitlines()), 120)
            self.assertIn("docs/guides/workbench.md", doc)
            self.assertIn("docs/guides/skill-installation.md", doc)
            self.assertIn("./scripts/ocs peek", doc)
            self.assertIn("./scripts/ocs render", doc)
            self.assertNotIn("workbench create", doc)
        self.assertEqual(json.loads(self.cli(OCS, "workbench", "route", "discuss"))["writes"], [])
        self.assertEqual(list(self.home.iterdir()), [])

    def test_readme_cuts_without_a_project(self):
        examples = []
        for page in ("README.md", "README_EN.md"):
            doc = (ROOT / page).read_text(encoding="utf-8")
            examples.append(re.search(r"```bash\n(.+?)\n```", doc, re.S).group(1))
        self.assertEqual(examples[0], examples[1])
        lines = examples[0].replace("\\\n  ", " ").splitlines()
        self.assertEqual(lines[:2], ["./scripts/ocs --list", 'sample="$(mktemp -d)"'])
        self.assertEqual(len(lines), 5)
        self.assertTrue(lines[2].startswith("ffmpeg -nostdin -v error -f lavfi -i testsrc2="))
        self.assertTrue(lines[3].startswith("./scripts/ocs peek --source"))
        self.assertTrue(lines[4].startswith("./scripts/ocs render --source"))
        # Run the documented arguments without evaluating arbitrary Markdown as shell code.
        sample = self.root / "sample"
        sample.mkdir()
        outputs = []
        for line in [lines[0], *lines[2:]]:
            command = [arg.replace("$sample/", str(sample) + "/") for arg in shlex.split(line)]
            outputs.append(subprocess.run(command, cwd=ROOT, env=self.env, capture_output=True,
                                          text=True, check=True, timeout=45).stdout)
        skill, _, peek, cut = outputs
        self.assertEqual(skill.splitlines(), ENTRIES)
        for row, duration in ((peek, 5500), (cut, 14000)):
            data = json.loads(row)
            self.assertEqual(data["video_ms"], duration)
            self.assertTrue(Path(data["output"]).is_file())
        self.assertFalse(list(self.root.rglob("本期.md")))
        self.assertFalse(list(self.root.rglob(".工作台.json")))

    def test_optional_project_navigation_and_edit_preserving_removal(self):
        home = self.home / "创作工作台"
        init = json.loads(self.cli(OCS, "workbench", "init", "--root", home))
        project = json.loads(self.cli(OCS, "workbench", "create", "--root", home,
                                      "--title", "练习", "--platform", "youtube"))
        nav = (home / init["navigation"]).read_text()
        self.assertIn("无需建期", nav)
        for href in re.findall(r"\]\(([^)]+)\)", nav):
            self.assertTrue((home / href).exists(), href)
        record = home / project["directory"] / "本期.md"
        original = record.read_bytes()
        target = self.home / ".agents/skills"
        args = [INSTALL, "--agent", "codex"]
        self.cli(*args, "--copy", "--dry-run")
        self.assertFalse(target.exists())
        self.cli(*args, "--copy")
        before = {p.name: p.lstat().st_ino for p in target.iterdir()}
        self.assertNotIn("[installed]", self.cli(*args, "--copy"))
        self.assertEqual(before, {p.name: p.lstat().st_ino for p in target.iterdir()})
        status = self.cli(target / "ocs", "workbench", "status", "--root", home, "--id", project["id"])
        self.assertEqual(json.loads(status)["base"], project["base"])
        changed = target / SKILLS[0] / "SKILL.md"
        self.assertFalse(changed.parent.is_symlink())
        modified = changed.read_bytes() + b"\nLocal note\n"
        changed.write_bytes(modified)
        self.assertIn(f"[preserved] {SKILLS[0]}", self.cli(*args, "--uninstall"))
        self.assertEqual(list(target.iterdir()), [changed.parent])
        self.assertEqual(changed.read_bytes(), modified)
        self.assertEqual(record.read_bytes(), original)

    def test_presets_and_repeatable_install_and_uninstall(self):
        for agent, relative in (("antigravity", ".gemini/config/skills"), ("codex", ".agents/skills"),
                                ("claude", ".claude/skills"), ("agents", ".agents/skills")):
            with self.subTest(agent=agent):
                target = self.home / relative
                args = [INSTALL, "--agent", agent]
                preview = self.cli(*args, "--dry-run")
                self.assertNotIn(str(self.home), preview)
                # The dry-run target must resolve exactly, even when HOME contains spaces.
                printed = next(s.removeprefix("[target] ") for s in preview.splitlines() if s.startswith("[target] "))
                self.assertEqual(printed, f'"$HOME"/{relative}')
                self.assertEqual(self.cli("/bin/sh", "-c", f"printf %s {printed}"), str(target))
                self.assertFalse(target.exists())
                output = self.cli(*args)
                self.assertIn("peek --help", output)
                self.assertNotIn(str(self.home), output)
                self.assertNotIn(str(ROOT), output)
                verify = next(s.removeprefix("[verify] ") for s in output.splitlines() if s.startswith("[verify] "))
                self.assertEqual(verify, f'{printed}/ocs peek --help')
                self.assertIn("--source", self.cli("/bin/sh", "-c", verify))
                self.assertEqual(sorted(p.name for p in target.iterdir()), [".ocs-source.json", *SKILLS, "ocs"])
                for name in SKILLS:
                    self.assertEqual((target / name).readlink(), ROOT / "skills" / name)
                launcher = target / "ocs"
                self.assertEqual(self.cli(launcher, "--list").splitlines(), ENTRIES)
                self.assertNotIn(str(ROOT), self.cli(launcher, "--help"))
                self.assertIn("init", self.cli(launcher, "workbench", "--help"))
                before = {p.name: p.lstat().st_ino for p in target.iterdir()}
                self.assertNotIn("[installed]", self.cli(*args))
                self.assertIn("[dry-run] remove ocs", self.cli(*args, "--uninstall", "--dry-run"))
                self.assertEqual({p.name: p.lstat().st_ino for p in target.iterdir()}, before)
                self.cli(*args, "--uninstall")
                self.cli(*args, "--uninstall")
                self.assertEqual(list(target.iterdir()), [])
                target.rmdir()  # The agents and codex presets intentionally share a path.
        self.assertFalse((self.home / ".codex").exists())
        self.assertFalse((self.home / ".gemini/antigravity").exists())

    def test_custom_target_and_chinese_project_from_another_directory(self):
        target = self.home / "另选 工具" / "skills"
        args = [INSTALL, "--agent", "antigravity", "--target", target]
        self.cli(*args, "--copy")
        self.cli(*args, "--copy")
        self.assertFalse((self.home / ".gemini").exists())
        self.assertTrue((target / SKILLS[0] / "SKILL.md").is_file())
        self.assertFalse((target / SKILLS[0]).is_symlink())
        workbench = self.home / "创作 工作台"
        launcher = target / "ocs"
        first = json.loads(self.cli(launcher, "workbench", "init", "--root", workbench))
        self.assertTrue((workbench / first["navigation"]).is_file())
        episode = json.loads(self.cli(launcher, "workbench", "create", "--root", workbench,
                                      "--series", "练习", "--title", "日期筛选", "--platform", "youtube"))
        folder = workbench / episode["directory"]
        self.assertTrue((folder / "本期.md").is_file())
        self.assertTrue((folder / "素材/视频").is_dir())
        self.assertIsNone(episode["published"])
        self.assertEqual(json.loads(self.cli(OCS, "workbench", "init", "--root", workbench))["created"], [])
        self.cli(*args, "--uninstall")
        self.assertEqual(list(target.iterdir()), [])
        current = json.loads(self.cli(OCS, "workbench", "status", "--root", workbench, "--id", episode["id"]))
        self.assertEqual(current["base"], episode["base"])

    def test_replacement_does_not_hide_still_discoverable_skill_copies(self):
        target = self.home / "skills"
        custom = target / SKILLS[0] / "SKILL.md"
        custom.parent.mkdir(parents=True)
        custom.write_text("old instructions")
        self.cli(INSTALL, "--target", target, "--copy", "--replace")
        self.assertEqual(len(list(target.rglob("SKILL.md"))), 1)
        backup, = self.home.glob(".ocs-backup-*")
        self.assertEqual((backup / SKILLS[0] / "SKILL.md").read_text(), "old instructions")

    def test_replacement_isolates_nested_instructions_and_foreign_links(self):
        target = self.home / "skills"
        nested = target / SKILLS[0] / "previous" / "SKILL.md"
        nested.parent.mkdir(parents=True)
        nested.write_text("unmanaged instructions")
        self.cli(INSTALL, "--target", target, "--copy", "--replace")
        self.assertEqual(len(list(target.rglob("SKILL.md"))), 1)
        backup, = self.home.glob(".ocs-backup-*")
        self.assertEqual((backup / nested.relative_to(target)).read_text(), "unmanaged instructions")
        # A second host may follow directory links even inside a dot-directory.
        host = self.root / "second" / "skills"
        host.mkdir(parents=True)
        pointer = host / SKILLS[0]
        pointer.symlink_to(backup / SKILLS[0] / "previous")
        self.cli(INSTALL, "--target", host, "--copy", "--replace")
        self.assertEqual(sum("SKILL.md" in files for _, _, files in os.walk(host, followlinks=True)), 1)
        saved, = host.parent.glob(".ocs-backup-*")
        self.assertEqual((saved / pointer.name).readlink(), backup / SKILLS[0] / "previous")

    def test_unmanaged_entries_are_never_adopted_even_if_identical(self):
        target = self.home / "技能"
        target.mkdir()
        args = [INSTALL, "--target", target]
        prior = target / SKILLS[0]
        prior.symlink_to(ROOT / "skills" / prior.name)
        launcher = target / "ocs"
        shutil.copy2(OCS, launcher)
        self.cli(*args, ok=False)
        self.cli(*args, "--uninstall")
        self.cli(*args, "--replace", "--dry-run")
        self.assertEqual(set(target.iterdir()), {prior, launcher})
        self.cli(*args, "--replace")
        backup, = self.home.glob(".ocs-backup-*")
        self.assertEqual(sum("SKILL.md" in files for _, _, files in os.walk(target, followlinks=True)), 1)
        self.cli(*args, "--uninstall")
        self.assertEqual(list(target.iterdir()), [])
        self.assertTrue((backup / prior.name).is_symlink())
        self.assertEqual((backup / prior.name).readlink(), ROOT / "skills" / prior.name)
        self.assertEqual((backup / "ocs").read_bytes(), OCS.read_bytes())

    def test_copy_edits_and_other_skills_survive(self):
        target = self.home / "skills"
        args = [INSTALL, "--target", target]
        self.cli(*args, "--copy")
        custom = target / SKILLS[0] / "notes.md"
        custom.write_text("original")
        other = target / "other-skill"
        other.mkdir()
        (target / "ocs").write_text("custom command")
        self.cli(*args, "--copy", ok=False)
        preview = self.cli(*args, "--uninstall", "--dry-run")
        self.assertIn(f"[preserved] {SKILLS[0]}", preview)
        self.assertIn("[preserved] ocs", preview)
        self.assertTrue((target / SKILLS[0]).is_dir())
        self.cli(*args, "--uninstall")
        self.assertEqual(set(target.iterdir()), {custom.parent, other, target / "ocs"})
        self.assertEqual(custom.read_text(), "original")
        self.assertEqual((target / "ocs").read_text(), "custom command")

    def test_byte_identical_replacements_still_belong_to_the_user(self):
        target = self.home / "skills"
        args = [INSTALL, "--target", target]
        self.cli(*args, "--copy")
        record = target / ".ocs-source.json"
        original = record.rename(self.home / "original")
        shutil.copy2(original, record)
        self.cli(*args, "--uninstall", ok=False)
        self.assertEqual(record.read_bytes(), original.read_bytes())
        original.replace(record)
        launcher = target / "ocs"
        saved = launcher.rename(self.home / "saved")
        shutil.copy2(saved, launcher)
        self.cli(*args, "--copy", ok=False)
        self.cli(*args, "--uninstall")
        self.assertEqual(list(target.iterdir()), [launcher])
        self.assertEqual(launcher.read_bytes(), saved.read_bytes())

    def test_repointed_link_and_invalid_record(self):
        target = self.home / "skills"
        args = [INSTALL, "--target", target]
        self.cli(*args)
        link = target / SKILLS[-1]
        link.unlink()
        link.symlink_to(self.home)
        missing = target / "ocs"
        missing.unlink()
        self.cli(*args, ok=False)
        self.assertFalse(missing.exists())  # Preflight prevented a partial reinstall.
        record = target / ".ocs-source.json"
        original = record.read_bytes()
        for invalid in (b'{"repository":"legacy"}', original + b" ", b"not JSON"):
            record.write_bytes(invalid)
            self.cli(*args, "--uninstall", ok=False)
            self.assertEqual(link.readlink(), self.home)
        record.write_bytes(original)
        self.cli(*args, "--uninstall")
        self.assertEqual(list(target.iterdir()), [link])
        self.assertEqual(link.readlink(), self.home)

    def legacy(self, target, *, link=False, eight=False):
        from scripts import install_skills as installer
        old = {"creator-" + key for key in ("clone-mentor", "growth-retro", "script-style", "topic-scout")}
        old.update(set(PREVIOUS) - {"creator-materials", "creator-insights"})
        if eight:
            old = set(PREVIOUS)
        target.mkdir(parents=True)
        for key in old:
            if link:
                # Links to now-retired checkout directories can legitimately dangle.
                (target / key).symlink_to(ROOT / "skills" / key)
            else:
                (target / key).mkdir()
                (target / key / "SKILL.md").write_text("legacy " + key)
        launcher = target / "ocs"
        launcher.write_text("legacy launcher")
        launcher.chmod(0o755)
        config = target / installer.CONFIG
        managed = {p.name: installer.fingerprint(p) for p in target.iterdir()}
        config.touch()
        config.write_bytes(installer.receipt(target, config, managed))
        return old

    def test_eight_to_one_in_all_three_host_sandboxes(self):
        for agent, relative in (("antigravity", ".gemini/config/skills"), ("codex", ".agents/skills"),
                                ("claude", ".claude/skills")):
            with self.subTest(agent=agent):
                target = self.home / relative
                self.legacy(target, link=agent != "claude", eight=True)
                before = {p.name: p.lstat().st_ino for p in target.iterdir()}
                cmd = (INSTALL, "--agent", agent)
                self.cli(*cmd, "--upgrade", "--dry-run")
                self.assertEqual(before, {p.name: p.lstat().st_ino for p in target.iterdir()})
                self.cli(*cmd, "--upgrade")
                self.assertEqual(sorted(p.name for p in target.iterdir()), [".ocs-source.json", *ENTRIES, "ocs"])
                self.assertEqual(self.cli(target / "ocs", "--list").splitlines(), ENTRIES)
                self.assertIn("--segment", self.cli(target / "ocs", "render", "--help"))
                backup, = target.parent.glob(".ocs-rollback-*")
                self.assertEqual({p.name for p in backup.glob("creator-*")}, set(PREVIOUS))
                self.cli(*cmd, "--restore", backup)
                self.assertEqual(before, {p.name: p.lstat().st_ino for p in target.iterdir()})

    def test_remounted_upgrade_and_restore_across_another_remount(self):
        from scripts import install_skills as installer
        for mode in ([], ["--copy"]):
            with self.subTest(mode=mode):
                target = self.home / ("copied" if mode else "linked")
                self.legacy(target, link=not mode, eight=True)
                record = target / installer.CONFIG
                write_v1(record, previous_volume(record))
                original = record.read_bytes()
                before = {p.name: p.lstat().st_ino for p in target.iterdir()}
                cmd = (INSTALL, "--target", target, *mode)
                self.cli(*cmd, "--uninstall", "--dry-run", ok=False)
                preview = self.cli(*cmd, "--upgrade", "--dry-run")
                self.assertEqual(preview.count("[back up] creator-"), 8)
                self.assertIn("[dry-run] install creator-video-editing", preview)
                self.assertEqual(record.read_bytes(), original)
                self.assertFalse(list(self.home.glob(".ocs-rollback-*")))
                self.assertIn("[restore]", self.cli(*cmd, "--upgrade"))
                backup, = self.home.glob(".ocs-rollback-*")
                self.assertEqual((backup / record.name).read_bytes(), original)
                self.assertEqual({p.name for p in backup.iterdir()}, set(before) | {"inventory.json"})
                self.assertEqual(sorted(p.name for p in target.iterdir()), [record.name, *ENTRIES, "ocs"])
                current = {name: installer.fingerprint(target / name) for name in [*ENTRIES, "ocs"]}
                self.assertEqual(record.read_bytes(), installer.receipt(target, record, current))
                # The current install and its backup can come from different boots.
                write_v1(record, previous_volume(record, offset=2))
                self.assertIn("[dry-run] restore", self.cli(*cmd, "--restore", backup, "--dry-run"))
                self.cli(*cmd, "--restore", backup)
                self.assertEqual(record.read_bytes(), original)
                self.assertEqual(before, {p.name: p.lstat().st_ino for p in target.iterdir()})
                self.assertFalse(backup.exists())

    def test_remounted_upgrade_rejects_mixed_devices_and_changed_entries(self):
        for case in ("directory", "record", "entry", "mixed-record", "mixed-entry", "mixed-child",
                     "checkout", "checksum", "link", "link-digest", "mode", "mtime", "content"):
            with self.subTest(case=case):
                target = self.home / case / "skills"
                self.legacy(target, link=case != "mixed-child", eight=True)
                record = target / ".ocs-source.json"
                data = previous_volume(record)
                retired = data["managed"]["creator-voice-tts"]
                if case in ("directory", "record"):
                    data[case][1] += 1
                elif case == "entry":
                    retired["identity"][1] += 1
                elif case == "mixed-record":
                    data["record"][0] += 1
                elif case == "mixed-entry":
                    retired["identity"][0] = target.stat().st_dev
                elif case == "mixed-child":
                    retired["content"]["SKILL.md"]["identity"][0] += 1
                elif case == "checkout":
                    data["repository"] += "/other"
                elif case == "link-digest":
                    retired["content"] = data["managed"]["creator-materials"]["content"]
                elif case == "mode":
                    retired["identity"][2] ^= 1
                elif case == "mtime":
                    retired["identity"][3] += 1
                write_v1(record, data)
                if case == "checksum":
                    record.write_bytes(record.read_bytes().replace(b'"checksum": "', b'"checksum": "0'))
                elif case == "link":
                    link = target / "creator-voice-tts"
                    link.unlink()
                    link.symlink_to(self.home)
                elif case == "content":
                    launcher = target / "ocs"
                    info = launcher.stat()
                    launcher.write_text("changed command")
                    os.utime(launcher, ns=(info.st_atime_ns, info.st_mtime_ns))
                before = {p.name: p.lstat().st_ino for p in target.iterdir()}
                original = record.read_bytes()
                cmd = (INSTALL, "--target", target, "--upgrade")
                self.cli(*cmd, "--dry-run", ok=False)
                self.cli(*cmd, ok=False)
                self.assertEqual(record.read_bytes(), original)
                self.assertEqual(before, {p.name: p.lstat().st_ino for p in target.iterdir()})
                self.assertFalse(list(target.parent.glob(".ocs-rollback-*")))

    def test_remounted_inventory_requires_one_live_device(self):
        from scripts import install_skills as installer
        target = self.home / "skills"
        names = self.legacy(target, eight=True) | {"ocs"}
        record = target / installer.CONFIG
        write_v1(record, previous_volume(record))
        lstat = Path.lstat

        def mixed_device(path):
            info = lstat(path)
            if path == moved:
                return mock.Mock(st_dev=info.st_dev + 1, st_ino=info.st_ino,
                                 st_mode=info.st_mode, st_mtime_ns=info.st_mtime_ns)
            return info

        retired = target / "creator-voice-tts"
        for moved in (record, retired, retired / "SKILL.md"):
            with self.subTest(moved=moved), mock.patch.object(Path, "lstat", mixed_device):
                self.assertIsNone(installer.inventory(target, names, migration=True))

    def test_remounted_restore_rejects_edits_on_either_side(self):
        target = self.home / "skills"
        self.legacy(target, link=True, eight=True)
        record = target / ".ocs-source.json"
        write_v1(record, previous_volume(record))
        cmd = (INSTALL, "--target", target)
        self.cli(*cmd, "--upgrade")
        backup, = self.home.glob(".ocs-rollback-*")
        write_v1(record, previous_volume(record, offset=2))
        for folder in (backup, target):
            launcher = folder / "ocs"
            original, info = launcher.read_bytes(), launcher.stat()
            launcher.write_bytes(b"x" * len(original))
            os.utime(launcher, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.cli(*cmd, "--restore", backup, "--dry-run", ok=False)
            self.cli(*cmd, "--restore", backup, ok=False)
            self.assertEqual(launcher.read_bytes(), b"x" * len(original))
            self.assertTrue((backup / "inventory.json").is_file())
            launcher.write_bytes(original)
            os.utime(launcher, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.cli(*cmd, "--restore", backup, "--dry-run")

    def test_failed_upgrade_restores_the_old_receipt_and_every_entry(self):
        from scripts import install_skills as installer
        target = self.home / "skills"
        names = self.legacy(target, eight=True)
        before = {p.name: p.lstat().st_ino for p in target.iterdir()}
        managed = installer.inventory(target, names | {"ocs"})
        with mock.patch.object(installer, "install", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            installer.upgrade(target, [ROOT / "skills" / ENTRIES[0]], managed, True, False)
        self.assertEqual(before, {p.name: p.lstat().st_ino for p in target.iterdir()})
        self.assertEqual(installer.inventory(target, names | {"ocs"}), managed)
        self.assertFalse(list(self.home.glob(".ocs-rollback-*")))

    def test_upgrade_preview_preserves_manual_edits_and_restore_is_exact(self):
        for mode in ([], ["--copy"]):
            target = self.home / ("copied" if mode else "linked")
            old = self.legacy(target, link=not mode, eight=True)
            changed = target / "creator-voice-tts"
            if mode:
                (changed / "SKILL.md").write_text("edited")
            else:
                changed.unlink()
                changed.symlink_to(self.home / "other")
            before = {p.name: p.lstat().st_ino for p in target.iterdir()}
            cmd = (INSTALL, "--target", target, *mode)
            self.cli(*cmd, ok=False)
            self.assertIn("[preserved] creator-voice-tts", self.cli(*cmd, "--upgrade", "--dry-run"))
            self.assertEqual(before, {p.name: p.lstat().st_ino for p in target.iterdir()})
            self.cli(*cmd, "--upgrade")
            backup, = self.home.glob(".ocs-rollback-*")
            self.assertEqual(before[changed.name], changed.lstat().st_ino)
            self.assertFalse(os.path.lexists(backup / changed.name))
            self.assertEqual({p.name for p in target.glob("creator-*")}, set(SKILLS) | {changed.name})
            self.assertEqual(self.cli(target / "ocs", "--list").splitlines(), SKILLS)
            self.assertNotIn("[installed]", self.cli(*cmd, "--upgrade"))
            self.cli(*cmd, "--restore", backup, "--dry-run")
            self.assertEqual(self.cli(target / "ocs", "--list").splitlines(), SKILLS)
            self.cli(*cmd, "--restore", backup)
            self.assertFalse(backup.exists())
            self.assertEqual(before, {p.name: p.lstat().st_ino for p in target.iterdir()})
            self.assertEqual({p.name for p in target.glob("creator-*")}, old)
            self.cli(*cmd, "--uninstall")
            self.assertEqual(list(target.iterdir()), [changed])

    def test_upgrade_never_moves_unrecorded_entries_or_discards_new_edits(self):
        target = self.home / "skills"
        self.legacy(target)
        cmd = (INSTALL, "--target", target, "--copy")
        different = target / "creator-materials"
        different.mkdir()
        self.cli(*cmd, "--upgrade", ok=False)
        different.rmdir()
        self.cli(*cmd, "--upgrade")
        backup, = self.home.glob(".ocs-rollback-*")
        different = target / SKILLS[0]
        (different / "SKILL.md").write_text("manual change")
        self.cli(*cmd, "--restore", backup, ok=False)
        self.assertEqual((different / "SKILL.md").read_text(), "manual change")
        self.assertTrue((backup / "creator-clone-mentor/SKILL.md").exists())
        self.cli(*cmd, "--uninstall")
        self.assertEqual(list(target.iterdir()), [different])

    def test_ambiguous_or_missing_targets_do_not_write(self):
        for args in ([], ["--agent", "unknown"], ["--target", ""], ["--agent", "codex", "--target", ""],
                     ["--agent", "codex", "--uninstall", "--replace"]):
            self.cli(INSTALL, *args, ok=False)
        self.cli(INSTALL, "--agent", "codex", "--uninstall")
        self.assertEqual(list(self.home.iterdir()), [])
        link = self.root / "redirect"
        link.symlink_to(self.home)
        self.cli(INSTALL, "--target", link, ok=False)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_unknown_install_format_and_indirect_link_are_read_only(self):
        target = self.home / "安装"
        args = [INSTALL, "--target", target, "--copy"]
        self.cli(*args)
        self.assertEqual(self.cli(target / "ocs", "--version"), self.cli(OCS, "--version"))
        record = target / ".ocs-source.json"
        unknown = json.loads(record.read_bytes())
        unknown["format"] = "ocs-install-v99"
        record.write_text(json.dumps(unknown))
        files = {p: p.read_bytes() for p in target.rglob("*") if p.is_file()}
        for extra in ([], ["--replace"], ["--uninstall"]):
            self.cli(*args, *extra, ok=False)
        self.cli(target / "ocs", "workbench", "init", "--root", self.home / "不得新建", ok=False)
        self.assertFalse((self.home / "不得新建").exists())
        self.assertEqual(files, {p: p.read_bytes() for p in target.rglob("*") if p.is_file()})
        alias = self.root / "间接位置"
        alias.symlink_to(self.home, target_is_directory=True)
        self.cli(INSTALL, "--target", alias / "新安装", ok=False)
        self.assertFalse((self.home / "新安装").exists())

    def test_redirected_preset_requires_the_explicit_destination(self):
        other = self.root / "unrelated"
        other.mkdir()
        (self.home / ".agents").symlink_to(other, target_is_directory=True)
        self.cli(INSTALL, "--agent", "codex", ok=False)
        self.cli(INSTALL, "--agent", "codex", "--uninstall", ok=False)
        self.assertEqual(list(other.iterdir()), [])
        target = other / "skills"
        self.cli(INSTALL, "--agent", "codex", "--target", target)
        self.assertEqual(self.cli(target / "ocs", "--list").splitlines(), ENTRIES)
        self.cli(INSTALL, "--target", target, "--uninstall")
        self.assertEqual(list(target.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
