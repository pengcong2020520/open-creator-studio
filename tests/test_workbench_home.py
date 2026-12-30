"""A blank local desk, a legacy episode, and genuine interrupted writes in a child process."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from unittest import mock

from engines.workbench import assets, direction, gallery, library, pages, storage, story, welcome
from engines.workbench.gallery import store
from tests.test_workbench_direction import A, B, board, line
from tests.workbench_fixture import ROOT, WorkbenchCase, read
from tests.workbench_learning import stamp


class Home(WorkbenchCase):
    def setUp(self):
        super().setUp()
        self.home = self.root / "工作台"
        self.init = self.run_cli("init")

    def run_cli(self, action, *args, ok=True):
        prefix = 1 if action == "gallery" else 0
        command = [ROOT / "scripts/ocs", "workbench", action, *args[:prefix], "--root", self.home, *args[prefix:]]
        p = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True, text=True, timeout=45)
        self.assertEqual(p.returncode, int(not ok), p.stderr + p.stdout)
        report = json.loads(p.stdout)
        self.assertIs(report["ok"], ok)
        return report

    def create(self):
        data = self.run_cli("create", "--title", "雨后码头", "--platform", "youtube")
        return storage.Project(self.home, data["id"], data["base"])

    def test_guide_before_and_after_explicit_gallery_build(self):
        home = self.home / self.init["home"]
        self.assertEqual(home.name, store.HOME)
        page = home.read_bytes()
        self.assertEqual(read(self.home / store.MANIFEST)["files"], {store.HOME: storage.digest(page)})
        self.assertNotIn(b"https:", page)
        self.assertIn(b"default-src 'none'", page)
        for phrase in (*welcome.STEPS, welcome.REQUEST, welcome.ARCHIVE):
            self.assertIn(phrase, page.decode())
            self.assertIn(phrase, (self.home / "导航.md").read_text())
        self.assertNotIn("data-request", page.decode())
        self.assertNotIn("建立新项目", page.decode())
        self.assertEqual(page.count(b'id="copy"'), 1)
        self.assertFalse((self.home / "画廊").exists())
        self.assertFalse((self.home / "实验/开关").exists())
        before = stamp(self.home)
        with (mock.patch.object(assets, "scan", side_effect=AssertionError),
              mock.patch.object(library, "records", side_effect=AssertionError),
              mock.patch.object(gallery, "build", side_effect=AssertionError)):
            self.assertEqual(storage.initialize(self.home)["created"], [])
        self.assertEqual(stamp(self.home), before)
        build = self.run_cli("gallery", "build", "--kind", "image")
        self.assertEqual(build["navigation"], self.init["home"])
        self.assertEqual(build["shortlist"], store.SHORTLIST)
        destinations = [build["shortlist"], *build["pages"].values()]
        self.assertEqual(len(set(destinations)), 8)
        self.assertTrue(all((self.home / target).is_file() for target in destinations))
        formal = home.read_text()
        for target in destinations:
            self.assertIn(f'href="{target}"', formal)
        self.assertIn(welcome.REQUEST, formal)
        self.assertIn(welcome.ARCHIVE, formal)
        self.assertNotIn("<dt>", formal)
        self.assertTrue(all(step in formal for step in welcome.STEPS))
        self.assertNotIn("data-request", formal)
        self.assertEqual(build["generated"], 0)
        previous = stamp(self.home)
        reopened = self.run_cli("init")
        self.assertEqual(reopened["home"], self.init["home"])
        self.assertEqual(reopened["created"], [])
        self.assertEqual(self.run_cli("gallery", "build", "--kind", "image")["changed"], 0)
        self.assertEqual(stamp(self.home), previous)
        self.assertEqual(len(list(self.home.glob("*.html"))), 1)

    def test_personal_pages_are_not_replaced_or_adopted(self):
        home = self.home / store.HOME
        home.write_text("自制导航")
        nav = self.home / "导航.md"
        nav.write_text("今天只写稿")
        other = self.home / "档案/个人偏好.md"
        other.write_text("这里是手写说明")
        before = stamp(self.home)
        self.assertNotIn("home", self.run_cli("init"))
        self.run_cli("gallery", "build", "--kind", "image", ok=False)
        self.assertEqual(before, stamp(self.home))
        home.unlink()
        self.run_cli("init")
        self.assertFalse(home.exists())
        alias = self.root / "借用"
        alias.write_text("不能写入")
        home.symlink_to(alias)
        self.run_cli("init", ok=False)
        self.assertEqual(alias.read_text(), "不能写入")

    def test_interrupted_gallery_publication_keeps_the_original_landing_page(self):
        original = storage.save
        def fail(path, *args, **kw):
            if path == self.home / store.MANIFEST:
                raise OSError("模拟清单写入失败")
            original(path, *args, **kw)
        previous = {p: (self.home / p).read_bytes() for p in (store.HOME, store.MANIFEST)}
        with mock.patch.object(storage, "save", side_effect=fail), self.assertRaises(OSError):
            gallery.build(self.home, kinds=["image"])
        for path, raw in previous.items():
            self.assertEqual((self.home / path).read_bytes(), raw)
        self.assertFalse((self.home / "画廊/预览").exists())
        self.assertFalse(any((self.home / page).exists() for page in store.PAGES.values()))

    def test_example_directory_is_explicit_and_newer_records_survive_unchanged(self):
        from tests.workbench_showcase import destination

        folder = self.root / "七库 试用"
        self.assertEqual(destination(folder), folder)
        with self.assertRaises(FileExistsError):
            destination(folder)
        link = self.root / "粘贴位置"
        link.symlink_to(folder, target_is_directory=True)
        for unsafe in (link / "试用", ROOT / "试用", self.home):
            with self.assertRaises((ValueError, FileExistsError)):
                destination(unsafe)
        self.assertEqual(list(folder.iterdir()), [])
        p = self.create()
        new = read(p.state)
        new["format"] += 1
        p.state.write_bytes(storage.encode(new))
        before = stamp(self.home)
        self.run_cli("title", "--id", p.data["id"], "--base", p.base, "--title", "不得覆盖", ok=False)
        self.assertEqual(stamp(self.home), before)
        (self.home / storage.MARKER).write_bytes(storage.encode({"format": 99, "tool": "ocs"}))
        before = stamp(self.home)
        self.run_cli("init", ok=False)
        self.run_cli("gallery", "build", ok=False)
        self.assertEqual(stamp(self.home), before)

    def test_human_indexes_do_not_render_internal_ids_or_raw_preferences(self):
        project = self.create()
        manual = self.home / "档案/起点.json"
        raw = storage.encode({"format": 1, "preset": "blank-neutral", "preferences": {"note": "不应进入入口"}})
        manual.write_bytes(raw)
        self.run_cli("init")
        self.assertEqual(manual.read_bytes(), raw)
        self.assertEqual(project.folder.name, "雨后码头")
        for file in self.home.rglob("*.md"):
            text = file.read_text()
            for target in re.findall(r"\]\(([^)]+)\)", text):
                self.assertTrue((file.parent / target).exists())
                self.assertNotIn(".json", target)
            rendered = re.sub(r"\]\([^)]+\)", "]", text)
            if file == self.home / "导航.md":
                rendered = re.sub(r"\bocs (?:peek|render|workbench)\b", "", rendered)
            self.assertNotRegex(rendered, r"[A-Za-z/]|~~~|不应进入入口")
        self.assertIn("准备素材", project.path.read_text())
        self.assertIn("备注", project.path.read_text())
        self.assertIn("第 1 版", project.path.read_text())

    def test_same_name_and_title_edits_keep_independent_records_and_prevent_spoofing(self):
        first, second = self.create(), self.create()
        self.assertEqual(second.folder.name, "雨后码头（2）")
        original = stamp(second.folder)
        first.path.write_text(first.path.read_text() + "只保留海浪声。\n")
        self.run_cli("title", "--id", first.data["id"], "--base", first.base, "--title", "另一个标题", ok=False)
        saved = self.run_cli("status", "--id", first.data["id"])
        changed = self.run_cli("title", "--id", first.data["id"], "--base", saved["base"], "--title", "雨停了")
        self.assertIn("雨停了", first.path.read_text())
        self.assertIn("只保留海浪声", first.path.read_text())
        self.assertEqual(stamp(second.folder), original)
        moved = first.folder.rename(first.folder.with_name("雨停了"))
        found = self.run_cli("identify", "--directory", moved.relative_to(self.home))
        self.assertEqual(found["id"], saved["id"])
        self.assertEqual(self.run_cli("status", "--id", found["id"])["base"], changed["base"])
        restored = self.run_cli("restore", "--id", found["id"], "--base", changed["base"],
                                "--snapshot", changed["snapshot"])
        self.assertEqual(restored["title"], "雨后码头")
        self.assertEqual((self.home / restored["directory"]), moved)
        self.assertEqual(stamp(second.folder), original)
        self.run_cli("identify", "--directory", "../", ok=False)
        duplicate = shutil.copytree(moved, moved.with_name("重名副本"))
        self.run_cli("status", "--id", found["id"], ok=False)
        shutil.rmtree(duplicate)
        marker = moved / first.state.name
        marker.unlink()
        marker.symlink_to(second.state)
        self.run_cli("status", "--id", found["id"], ok=False)
        self.assertEqual(stamp(second.folder), original)

    def test_legacy_record_and_script_are_not_reformatted(self):
        first = self.create()
        key = first.data["id"]
        folder = self.home / "项目/往期" / f"{key} 雨后码头"
        folder.parent.mkdir()
        first.folder.rename(folder)
        (folder / first.state.name).unlink()
        doc = folder / storage.DOC
        old = storage.pack(first.data, "\n## 备注\n保留原样。\n")
        doc.write_bytes(old)
        before = stamp(folder)
        self.run_cli("init")
        state = self.run_cli("status", "--id", key)
        self.assertEqual(stamp(folder), before)
        self.assertEqual(state["base"], storage.version(first.data, old))
        self.assertEqual(self.run_cli("identify", "--directory", state["directory"])["id"], key)
        args = ("overview", "--id", key, "--base", state["base"])
        readable = folder / self.run_cli(*args)["file"]
        self.assertIn("雨后码头", readable.read_text())
        self.assertNotIn(key, readable.read_text())
        self.assertNotIn("保留原样", readable.read_text())
        self.assertEqual(self.run_cli(*args)["writes"], [])
        readable.write_text("人工概览")
        self.run_cli(*args, ok=False)
        self.assertEqual(readable.read_text(), "人工概览")
        self.assertEqual(doc.read_bytes(), old)
        p = storage.Project(self.home, key)
        self.assertTrue(p.legacy)
        draft = board(line(A))
        after = direction.compose(p, storage.encode(draft))
        self.assertEqual((folder / storage.SCRIPT).read_bytes(), story.document(draft))
        restored = self.run_cli("restore", "--id", key, "--base", after["base"], "--snapshot", state["base"])
        restored_data, notes = storage.unpack(doc.read_bytes(), key)
        self.assertEqual(restored_data["revision"], 3)
        self.assertEqual(notes, p.body)
        self.assertNotIn("arrangement", restored)

    def test_prose_edit_preserves_voice_rights_and_cannot_smuggle_authorization(self):
        p = self.create()
        item = line(A, text="  先听左边。\n再听右边。  ", origin="author",
                    voice={"identity": "controlled", "backend": "wav", "permit": "restricted"},
                    output_ms=[0, 2000])
        draft = board(item, line(B))
        first = direction.compose(p, storage.encode(draft))
        current = storage.Project(self.home, first["id"])
        doc = current.folder / storage.SCRIPT
        raw = doc.read_bytes()
        self.assertEqual(pages.amended(draft, raw), draft)
        self.assertNotRegex(raw.decode(), r"[a-zA-Z]|~~~")
        self.assertEqual(current.script_bytes(), story.document(draft))
        for old, change in (("第 1 句", "第 2 句"), ("作者原话", "试写"), ("画面　", "已授权　")):
            bad = raw.replace(old.encode(), change.encode())
            doc.write_bytes(bad)
            with self.assertRaises(ValueError):
                direction.compose(current, None, adopt=storage.digest(bad))
            self.assertEqual(doc.read_bytes(), bad)
        revised = raw.replace("左边".encode(), "上方".encode())
        doc.write_bytes(revised)
        proposal = direction.compose(current, None, adopt=storage.digest(revised))
        self.assertIn("author", proposal["decision"]["reasons"])
        direction.compose(current, None, adopt=storage.digest(revised), accept=proposal["decision"]["accept"])
        loaded = story.parse(storage.Project(self.home, first["id"]).script_bytes(), document=True)
        self.assertEqual(loaded["lines"][0]["voice"], item["voice"])
        self.assertEqual(loaded["lines"][0]["text"], item["text"].replace("左边", "上方"))
        self.assertEqual(doc.read_bytes(), revised)

    def interrupt(self, p, point):
        code = """
import os,sys
from pathlib import Path
from engines.workbench import storage,direction
from engines.profile_coach.src.transactions import directory_lock
home,key,point=sys.argv[1:]
with directory_lock(storage.locate(Path(home),key)):
    project=storage.Project(Path(home),key)
    original=storage.save
    def interrupt(path,*args,**kwargs):
        original(path,*args,**kwargs)
        if path=={'doc':project.path,'state':project.state,'draft':project.folder/storage.SCRIPT}[point]:
            os._exit(72)
    storage.save=interrupt
    direction.compose(project,sys.stdin.buffer.read())
"""
        result = subprocess.run([sys.executable, "-B", "-c", code, self.home, p.data["id"], point],
                                env=self.env, cwd=ROOT, timeout=35, capture_output=True,
                                input=storage.encode(board(line(A), line(B))))
        self.assertEqual(result.returncode, 72, result.stderr)
        self.assertTrue(p.pending.is_file())

    def test_crash_on_either_side_of_publication_never_exposes_a_mixed_revision(self):
        for point in ("draft", "doc", "state"):
            with self.subTest(point=point):
                p = self.create()
                key = p.data["id"]
                self.interrupt(p, point)
                self.assertIn("中断", self.run_cli("status", "--id", key, ok=False)["error"])
                with self.assertRaises(ValueError):
                    p.commit(title="不能继续写")
                recovered = self.run_cli("resume", "--id", key)
                self.assertEqual(recovered["committed"], point == "state")
                self.assertFalse(p.pending.exists())
                reopened = storage.Project(self.home, key)
                self.assertEqual(reopened.base, recovered["base"])
                if point == "state":
                    self.assertEqual(reopened.data["revision"], 2)
                    self.assertEqual(reopened.script_bytes(), story.document(board(line(A), line(B))))
                    self.assertEqual(reopened.data["arrangement"]["approvals"], {})
                    self.run_cli("restore", "--id", key, "--base", reopened.base, "--snapshot", p.base)
                    self.assertIsNone(storage.Project(self.home, key).script_bytes())
                else:
                    self.assertEqual(reopened.base, p.base)
                    self.assertEqual(p.path.read_bytes(), p.raw)
                    self.assertIsNone(reopened.script_bytes())

    def test_write_interrupted_after_atomic_replace_keeps_the_matching_pair(self):
        original = storage.save
        for commit_point in (False, True):
            with self.subTest(committed=commit_point):
                p = self.create()
                key = p.data["id"]
                target = p.state if commit_point else p.path

                def close_interrupted(path, *args, **kwargs):
                    original(path, *args, **kwargs)
                    if path == target:
                        raise OSError("模拟替换后中断")

                with mock.patch.object(storage, "save", side_effect=close_interrupted), self.assertRaises(OSError):
                    p.commit(title="新的标题")
                self.assertTrue(p.pending.exists())
                result = self.run_cli("resume", "--id", key)
                self.assertIs(result["committed"], commit_point)
                reopened = storage.Project(self.home, key, result["base"])
                self.assertEqual(reopened.data["title"], "新的标题" if commit_point else p.data["title"])
                self.assertIn(reopened.data["title"], reopened.path.read_text())

    def test_interleaved_manual_edits_and_swapped_state_are_never_overwritten(self):
        p, other = self.create(), self.create()
        self.interrupt(p, "doc")
        trusted = p.pending.read_bytes()
        changed = json.loads(trusted)
        changed["record"]["target"] = storage.digest(p.state_raw)
        p.pending.write_bytes(storage.encode(changed))
        untouched = stamp(p.folder)
        self.assertIn("中断记录", self.run_cli("resume", "--id", p.data["id"], ok=False)["error"])
        self.assertEqual(stamp(p.folder), untouched)
        p.pending.write_bytes(trusted)
        manual = p.path.read_bytes() + "手改内容".encode()
        p.path.write_bytes(manual)
        self.run_cli("resume", "--id", p.data["id"], ok=False)
        self.assertEqual(p.path.read_bytes(), manual)
        self.assertTrue(p.pending.exists())
        other.state.write_bytes(p.state_raw)
        self.run_cli("status", "--id", other.data["id"], ok=False)
        with self.assertRaises(ValueError):
            other.commit(title="不应提交")
        self.assertEqual(other.path.read_bytes(), other.raw)

    def test_index_is_chinese_revocation_still_works_with_a_handwritten_page(self):
        p = self.create()
        file = p.folder / "素材/图片" / "drawing.ppm"
        file.write_bytes(b"P6\n2 2\n255\n" + bytes([25, 54, 86]) * 4)
        scan = assets.scan(p, "image")
        row, = scan["items"]
        index = p.folder / "素材/索引/图片.md"
        self.assertIn("尚未授权", index.read_text())
        self.assertNotRegex(index.read_text(), r"[A-Za-z]")
        personal = index.read_bytes() + "待另行核对".encode()
        index.write_bytes(personal)
        revoked = assets.authorize(p, row["ref"], scan["catalog"], "generated", "revoked",
                                   "local-example", [], "image")
        self.assertEqual(revoked["items"][0]["grant"]["use"], "revoked")
        self.assertIn("素材/索引/图片.md", revoked["preserved_indexes"])
        self.assertEqual(index.read_bytes(), personal)
        with mock.patch.object(assets, "fingerprint", side_effect=AssertionError), self.assertRaises(ValueError):
            assets.resolve(p, row["ref"], "image")
