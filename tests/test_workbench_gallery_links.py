"""Public gallery integration against actual index revisions and authorization changes."""
from __future__ import annotations

import json
import re
from unittest import mock

from engines.workbench import assets, gallery, gallery_links, insights, library, storage, techniques
from engines.workbench.__main__ import dispatch, parser
from engines.workbench.gallery import store
from tests.test_workbench_gallery import MEDIA
from tests.workbench_fixture import WorkbenchCase
from tests.workbench_gallery import landscape
from tests.workbench_insights import example
from tests.workbench_learning import Lab, stamp
from tests.workbench_showcase import create


def items(root, kind):
    page = (root / store.PAGES[kind]).read_text()
    return json.loads(re.search(r'<script id="section" type="application/json">(.*?)</script>', page)[1])["items"]


class LinkedCards(WorkbenchCase):
    def setUp(self):
        super().setUp()
        self.lab = Lab(self.root)
        self.desk = self.lab.root
        self.pid = self.lab.project[1]

    def arguments(self, *args):
        return parser().parse_args(["gallery", "build", "--root", str(self.desk), *args])

    def observe(self):
        path = self.desk / "数据与复盘/待核/a.json"
        path.parent.mkdir(parents=True)
        path.write_bytes(storage.encode(example("a")))
        snap = storage.fingerprint(path)
        self.lab.call("insights", "import", "--permit", "example", "--input", path.name, "--sha256", snap)
        return snap

    def test_unselected_registers_stay_closed_and_no_demo_is_launched(self):
        with (mock.patch.object(insights, "cards", side_effect=AssertionError),
              mock.patch.object(storage, "locate", side_effect=AssertionError),
              mock.patch.object(assets, "scan", side_effect=AssertionError),
              mock.patch.object(techniques, "demo", side_effect=AssertionError),
              mock.patch.object(library, "records", wraps=library.records) as records):
            result = dispatch(self.arguments("--kind", "technique"))
            self.assertEqual([c.args[1] for c in records.call_args_list], ["technique"])
            self.assertEqual(result["sections"]["technique"]["ready"], 0)
            self.assertEqual([r["ref"] for r in items(self.desk, "technique")],
                             [r["ref"] for r in techniques.list_cards()])
            self.assertEqual(dispatch(self.arguments("--kind", "history"))["sections"]["history"]["count"], 0)
        self.assertFalse((self.desk / "技法/示例").exists())

    def test_snapshot_is_explicit_and_media_free_and_a_failed_read_is_not_revocation(self):
        key = self.observe()
        select = ("--kind", "history", "--snapshot", key, "--permit", "example", "--previews")
        args = self.arguments(*select)
        verified = insights.cards(self.desk, key, "example")
        with (mock.patch.object(storage, "locate", side_effect=AssertionError),
              mock.patch.object(gallery.media, "resolve", side_effect=AssertionError)):
            result = dispatch(args)
            row, = items(self.desk, "history")
            self.assertEqual(result["generated"], 0)
            self.assertEqual(row["release"], verified["cards"][0]["release"])
            self.assertEqual(row["snapshot"], "insights/" + key)
            self.assertNotIn("preview", row)
            self.assertNotIn("version", row)
        before = stamp(self.desk)
        with mock.patch.object(insights, "cards", side_effect=OSError):
            with self.assertRaises(ValueError):
                dispatch(args)
        with mock.patch.object(insights, "cards", return_value={
                "cards": [dict(verified["cards"][0], preview={"file": row["snapshot"]})]}):
            with self.assertRaises(ValueError):
                dispatch(args)
        self.assertEqual(before, stamp(self.desk))
        self.lab.call("gallery", "build", "--kind", "history", "--snapshot", key, ok=False)
        rejected = self.lab.call("gallery", "build", "--kind", "history", "--snapshot", key, "--permit", "wrong")
        self.assertEqual(rejected["withheld"], {"history": 1})
        self.assertEqual(items(self.desk, "history"), [])
        self.lab.call("gallery", "build", *select)
        self.lab.call("insights", "revoke", "--permit", "example", "--snapshot", key)
        with mock.patch.object(insights, "cards", side_effect=AssertionError):
            revoked = dispatch(args)
        self.assertEqual(revoked["withheld"], {"history": 1})
        self.assertEqual(items(self.desk, "history"), [])

    def test_revocation_in_the_read_to_lock_gap_cannot_publish_a_stale_snapshot(self):
        key = self.observe()
        before = {name: (self.desk / name).read_bytes() for name in (store.HOME, store.MANIFEST)}
        args = self.arguments("--kind", "history", "--snapshot", key, "--permit", "example")
        lab = self.lab

        class Interleaved(gallery_links.Reader):
            def __call__(self, root, kind):
                rows = super().__call__(root, kind)
                lab.call("insights", "revoke", "--permit", "example", "--snapshot", key)
                return rows

        self.assertFalse((self.desk / "画廊").exists())
        with self.assertRaisesRegex(ValueError, "许可"):
            gallery.build(self.desk, kinds=["history"], reader=Interleaved(args))
        for name, contents in before.items():
            self.assertEqual((self.desk / name).read_bytes(), contents)
        self.assertFalse((self.desk / "画廊").exists())
        self.assertEqual(dispatch(args)["sections"]["history"]["count"], 0)

    @MEDIA
    def test_project_fallback_explicit_empty_and_drop_of_stale_previews_and_selections(self):
        lab = self.lab
        landscape(lab.folder / "素材/图片/色块.ppm", 1)
        catalog = lab.call("scan", "--category", "image", "--id", self.pid)
        asset = catalog["items"][0]["ref"]
        grant = ("grant", "--category", "image", "--id", self.pid, "--kind", "diagram",
                 "--asset", asset, "--use", "preview", "--catalog")
        initial = lab.call(*grant, catalog["catalog"], "--permit", "first")
        build = ("gallery", "build", "--kind", "image", "--id", self.pid, "--previews")
        lab.call(*build)
        self.assertEqual(items(self.desk, "image")[0]["ref"], asset)
        link = lab.link("image", "本期画面", None, *lab.project, "--asset", asset, summary="只在当前授权内可见")
        lab.call("gallery", "build", "--kind", "image", "--previews")
        row, = items(self.desk, "image")
        self.assertEqual(row["ref"], link["ref"])
        thumb = self.desk / "画廊" / row["preview"]["thumb"]
        self.assertTrue(thumb.is_file())
        selection = self.root / "choice.json"
        selection.write_bytes(storage.encode({"format": store.FORMAT, "kind": "image",
                                             "items": [{k: link[k] for k in ("id", "revision")}]}))
        action = ("gallery", "import", "--file", selection.name)
        before = stamp(lab.folder)
        self.assertEqual(lab.call(*action)["added"], 1)
        again = lab.call(*action)
        self.assertEqual((again["added"], again["duplicates"], again["changed"]), (0, 1, 0))
        self.assertEqual(before, stamp(lab.folder))
        saved = (self.desk / store.FAVORITES).read_bytes()
        lab.call(*grant, initial["catalog"], "--permit", "different")
        with mock.patch.object(assets, "resolve", side_effect=AssertionError):
            failed = dispatch(self.arguments(*build[2:], "--ref", link["ref"]))
            self.assertFalse(failed["ok"])
            self.assertEqual(failed["missing"], [link["ref"]])
            self.assertEqual(failed["withheld"], {"image": 1})
        self.assertFalse(thumb.exists())
        self.assertNotIn(link["summary"], (self.desk / store.PAGES["image"]).read_text())
        self.assertEqual(lab.call(*action, ok=False)["rejected"], [link["ref"]])
        current = lab.call("library", "list", "--kind", "image")
        lab.call("library", "drop", "--kind", "image", "--catalog", current["catalog"], "--ref", link["ref"])
        self.assertEqual(lab.call(*build)["sections"]["image"]["count"], 0)
        self.assertEqual((self.desk / store.FAVORITES).read_bytes(), saved)
        self.assertFalse((self.desk / "实验/开关").exists())
        self.assertFalse((self.desk / "档案/个人DNA.json").exists())


@MEDIA
class Showcase(WorkbenchCase):
    def test_seven_sections_with_verified_examples_and_one_explicit_observation(self):
        result = create(self.root)
        root = self.root / "实验工作台"
        history = items(root, "history")
        self.assertEqual(len(history), 2)
        self.assertIn("preview", history[0])
        self.assertIn("snapshot", history[1])
        self.assertNotIn("preview", history[1])
        self.assertEqual(result["withheld"], {})
        methods = items(root, "technique")
        self.assertEqual({r["ref"] for r in methods}, {r["ref"] for r in techniques.list_cards()})
        for item in methods:
            self.assertTrue(item["preview"]["sound"])
            self.assertTrue(item["original"]["sound"])
            self.assertIn("练习", item["scope"])
        by_id = {item["id"]: item for item in methods}
        self.assertTrue(by_id["T03"]["mapped"])
        self.assertIn("分轨", by_id["T07"]["listenHint"])
        self.assertIn("点按试听", by_id["T07"]["listenHint"])
        refs = items(root, "reference")
        self.assertEqual(refs[1]["source"], "example.org")
        self.assertNotIn("preview", refs[1])
        for kind in gallery.KINDS:
            page = (root / store.PAGES[kind]).read_text()
            for secret in ("local-practice-only", str(root), "折角.json", "源文件路径"):
                self.assertNotIn(secret, page)

        # Use the approved practice renderer for two explicit decisions to leave the original intact.
        retained = []
        for key, variant in (("T01", "compare"), ("T04", "unmatched")):
            options = parser().parse_args(["techniques", "demo", "--root", str(root),
                                           "--id", key, "--variant", variant])
            item, = dispatch(options)["items"]
            self.assertEqual(item["component_status"], "retained")
            retained.append(item)
        gallery.build(root, kinds=["technique"], previews=True, reader=lambda _root, _kind: retained)
        first, second = items(root, "technique")
        self.assertIn("裁掉", first["retainedReason"])
        self.assertIn("条件", second["retainedReason"])
        self.assertNotIn("plan", first)
        self.assertNotIn("plan", second)
