"""Public, local-only gallery tests. All sources are generated inside a temporary workspace."""
from __future__ import annotations

import argparse
import array
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from engines.workbench import assets, gallery, storage
from engines.workbench.gallery import media, store

MEDIA = unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "media tools required")


def card(kind, **extra):
    return {"id": "X1", "revision": 1, "name": "匿名习作", "summary": "停一拍", "kind": kind, **extra}


def still(path, red=20):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"P6\n32 24\n255\n" + bytes([red, 156, 60]) * 32 * 24)
    return path


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", *args], timeout=25)


class Timeline(unittest.TestCase):
    def test_cold_seek_waits_for_frames_and_keeps_the_last_request(self):
        """A metadata-only WebM can accept a seek and then silently paint frame zero."""
        script = (Path(gallery.__file__).parent / "gallery.js").read_text(encoding="utf-8")
        # Run the shipped controls against a small media event source, with no browser or downloads.
        controls = (script[script.index("  const length = clip"):script.index("  const visibility =")] +
                    script[script.index("  function playback("):script.index("  function video()")])
        harness = r"""
const assert = require('node:assert/strict');
function node(tag) {
  return {tagName:tag.toUpperCase(),children:[],setAttribute(){},closest(){},
    append(...items){this.children.push(...items)},events:{},
    addEventListener(name,cb){this.events[name]=cb},
    emit(type){(this.events[type]||this['on'+type])?.({type})}};
}
const button=()=>node('button'), marked=()=>{};
for (const [audio,blind] of [[false,true],[false,false],[true,false]]) {
  let at=0, writes=[], calls=0, loads=0;
  const player=Object.assign(node(audio?'audio':'video'),{
    isConnected:true,src:'',readyState:0,paused:true,muted:true,seeking:false,
    play(){calls++},pause(){this.paused=true},load(){loads++}
  });
  Object.defineProperty(player,'currentTime',{get(){return at},set(t){
    writes.push(t);
    if(this.readyState>=2)this.seeking=true;
  }});
  const source={range_ms:[0,6000],audio:'sound.wav',video:'example.webm',blind};
  const [,slider,clock]=playback(player,source,audio).children;
  const drag=t=>{slider.value=String(t);slider.oninput()};
  const finish=t=>{at=t;player.seeking=false;player.emit('seeked')};
  assert.equal(player.src,''); assert.equal(player.preload,'none');
  drag(1);drag(2);
  assert.equal(player.src,audio?source.audio:source.video);
  player.readyState=1;player.emit('loadedmetadata');player.emit('timeupdate');
  assert.deepEqual(writes,[]); assert.equal(Number(slider.value),2);
  player.readyState=4;player.emit('loadeddata');player.emit('progress');player.emit('canplay');
  assert.deepEqual(writes,[2]);
  drag(3);drag(4);player.emit('timeupdate');
  finish(2);player.emit('seeked');player.emit('timeupdate');assert.equal(Number(slider.value),4);
  assert.deepEqual(writes,[2,4]);finish(4);
  player.emit('canplay');player.emit('progress');
  assert.deepEqual(writes,[2,4]);assert.equal(Number(slider.value),4);
  drag(5);finish(0);finish(0);player.emit('canplay');player.emit('timeupdate');
  assert.deepEqual(writes,[2,4,5,5]);assert.equal(Number(slider.value),0);
  player.readyState=1;drag(3);player.isConnected=false;player.readyState=4;
  player.emit('loadeddata');player.emit('canplay');
  assert.deepEqual(writes,[2,4,5,5]);assert.equal(calls,0);assert(player.paused&&player.muted);
  // Container padding can extend past the clip. Reloading a blind poster may
  // suppress timeupdate, so neither the thumb nor the clock can depend on it.
  player.isConnected=true;active=player;player.paused=false;
  at=6.0135;player.emit('timeupdate');
  assert.equal(Number(slider.value),6);assert.equal(parseFloat(clock.textContent),6);
  player.emit('ended');
  assert.equal(Number(slider.value),0);assert.equal(parseFloat(clock.textContent),0);
  assert(player.paused);assert.equal(loads,Number(blind));assert.equal(writes.at(-1),0);
}
"""
        subprocess.run(["node", "-"], input=controls + harness, text=True, check=True, timeout=15)


class Gallery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name).resolve()
        self.root = self.parent / "画廊 演示"
        storage.initialize(self.root)
        self.pid = storage.create(self.root, "试片", "local", "单期", None)["id"]
        self.project = storage.Project(self.root, self.pid)

    def build(self, kind, rows, **kwargs):
        def provider(root, key):
            self.assertEqual((root, key), (self.root, kind))
            return rows
        return gallery.build(self.root, kinds=[kind], reader=provider, **kwargs)

    def data(self, kind):
        html = (self.root / store.PAGES[kind]).read_text()
        return json.loads(re.search(r'<script id="section" type="application/json">(.*?)</script>', html)[1])["items"]

    def export(self, kind, items):
        path = self.parent / "选择 集.json"
        path.write_bytes(storage.encode({"format": store.FORMAT, "kind": kind, "items": items}))
        return path

    def register(self, n=1):
        for i in range(n):
            still(self.project.folder / "素材" / "图片" / f"素材 {i}.ppm", i + 30)
        catalog = assets.scan(self.project, "image")
        for row in catalog["items"]:
            catalog = assets.authorize(self.project, row["ref"], catalog["catalog"], "diagram", "preview",
                                       "本期试读", [], "image")
        return catalog

    def test_scoped_pages_html_and_plain_text(self):
        title = '</script><img src=x onerror="window.injected=1">'
        row = card("technique", name=title, source="https://example.invalid/a?private=secret",
                   tags=["留白", str(self.root)], extension="secret", summary=str(self.root))
        with patch.object(assets, "scan", side_effect=AssertionError):
            result = self.build("technique", [row, {**row, "id": "X2"}])
        self.assertEqual(list(result["sections"]), ["technique"])
        self.assertEqual(len(result["pages"]), 7)
        home = (self.root / result["navigation"]).read_text()
        self.assertNotIn("<script", home)
        for page in result["pages"].values():
            self.assertIn(f'href="{page}"', home)
            raw = (self.root / page).read_text()
            for text in (title, str(self.root), "secret", "innerHTML", "fetch(", "localStorage"):
                self.assertNotIn(text, raw)
            self.assertIn("default-src 'none'", raw)
        rows = self.data("technique")
        self.assertEqual([r["ref"] for r in rows], ["X1@1", "X2@1"])
        self.assertEqual(rows[0]["name"], title)
        self.assertEqual(rows[0]["source"], "example.invalid")
        self.assertEqual(rows[0]["tags"], ["留白"])
        self.assertEqual(self.data("image"), [])
        with self.assertRaises(ValueError):
            self.build("technique", [row, row])
        for key, value in (("revision", False), ("revision", 0), ("id", "../temp"), ("kind", "video")):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.build("technique", [{**row, key: value}])
        self.assertEqual(self.data("technique"), rows)

    def test_no_overwrite_or_unrelated_cleanup(self):
        unrelated = still(self.root / "画廊" / "预览" / "手工.ppm")
        nav = self.root / store.HOME
        nav.write_text("自制导航")
        with self.assertRaises(ValueError):
            gallery.build(self.root)
        self.assertEqual(nav.read_text(), "自制导航")
        nav.unlink()
        row = card("history", project="P1", version="F02", revision="F02")
        self.build("history", [row])
        before = self.data("history")
        self.assertEqual(before[0]["ref"], "X1@F02")
        original = storage.save

        def fail(path, *args, **kwargs):
            if path == self.root / store.MANIFEST:
                raise OSError("simulated failure")
            return original(path, *args, **kwargs)

        with patch.object(storage, "save", side_effect=fail), self.assertRaises(OSError):
            self.build("history", [card("history", revision="F03")])
        self.assertEqual(self.data("history"), before)
        page = self.root / store.PAGES["history"]
        page.write_text("作者手改")
        with self.assertRaises(ValueError):
            self.build("history", [])
        self.assertEqual(page.read_text(), "作者手改")
        self.assertTrue(unrelated.is_file())

    def test_home_replaces_only_owned_guide_and_counts_partial_updates(self):
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            writer = store.Store(self.root, Path(temp))
            writer.put(store.HOME, "先从这里开始".encode())
            writer.publish()
        self.build("technique", [card("technique", id="X1"), card("technique", id="X2")])
        first = (self.root / store.PAGES["technique"]).read_bytes()
        self.build("history", [card("history")])
        nav = (self.root / store.HOME).read_text()
        self.assertIn("怎么开始", nav)
        self.assertIn(store.SHORTLIST, nav)
        self.assertIn(">2 条<", nav)
        self.assertIn(">1 条<", nav)
        self.assertEqual(first, (self.root / store.PAGES["technique"]).read_bytes())
        tray = self.root / store.SHORTLIST
        tray.write_text("个人资料")
        with self.assertRaises(ValueError):
            self.build("history", [])
        self.assertEqual(tray.read_text(), "个人资料")
        self.assertEqual(nav, (self.root / store.HOME).read_text())

    def test_copy_projection_preserves_titles_but_keeps_technical_values_out(self):
        rows = [card("history", id="W1", name="NASA 与 Spider-Man", revision="F02"),
                card("history", id="W2", name="NASA 与 Spider-Man", version="A" + "a"*12 + "@4"),
                card("history", id="W3", name="raw_cut-02", revision="a"*64, source="debug",
                     category="summary_only", summary="操作 T03@1", project="P" + "1"*12),
                card("history", id="W4", name="</script><img onerror=alert()>", summary="修订 L" + "7"*16)]
        self.build("history", rows)
        first, second, technical, injection = self.data("history")
        for c in (first, second):
            self.assertIn("NASA 与 Spider-Man", c["title"])
            self.assertIn("和我确认", c["message"])
        self.assertNotEqual(first["title"], second["title"])
        self.assertIn("第 2 版", first["message"])
        self.assertIn("第 4 版", second["message"])
        for c in (technical, injection):
            for k in ("title", "edition", "message", "origin", "category", "summary"):
                self.assertNotRegex(c.get(k, ""), r"[a-zA-Z@<>_]")
        self.assertNotIn("raw_cut", (self.root / store.SHORTLIST).read_text())

    def test_technique_vocabulary_not_used_as_a_description(self):
        row = card("technique", id="D77", revision=6, ref="D77@6", use="preview", evidence=False,
                   preview_status="text_only", intents=["辨认动作"], search_terms=["镜头跟不上", "早一点"],
                   aliases=["动作太快"], when="看不清动作时。", timing="动作开始前。", cost="丢失画幅。",
                   variation="改用 T99 的方法。", copy="D77@6", plan={"private": "不要展示"})
        self.build("technique", [row])
        item, = self.data("technique")
        self.assertTrue(set(row["intents"] + row["search_terms"] + row["aliases"]) <= set(item["search"]))
        self.assertEqual([item["when"], item["timing"], item["cost"]], [row["when"], row["timing"], row["cost"]])
        self.assertFalse(item["variation"])
        self.assertNotIn("copy", item)
        self.assertNotIn("plan", item)
        self.assertNotIn("D77", item["message"])
        self.assertNotIn("早一点", item["message"])

    def test_multi_selection_binds_desk_partition_revision_and_rechecks_each_register(self):
        rows = {"history": [card("history", name="首次记录")], "technique": [card("technique")]}
        reads = []

        def reader(_, kind):
            reads.append(kind)
            return rows[kind]

        gallery.build(self.root, reader=reader, kinds=rows)
        entries = [{k: self.data(kind)[0][k] for k in ("kind", "id", "revision", "token")} for kind in rows]
        self.assertNotEqual(entries[0]["token"], entries[1]["token"])
        path = self.parent / "工作台备选清单.json"

        def save(items):
            path.write_bytes(storage.encode({"format": store.BUNDLE, "items": items}))

        for bad in ({"revision": 3}, {"kind": "technique"}, {"token": "0"*64}, {"scope": "promote"}):
            save([entries[1], dict(entries[0], **bad)])
            with self.assertRaises(ValueError):
                gallery.build(self.root, reader=reader, import_file=path)
            self.assertFalse((self.root / store.FAVORITES).exists())
        save(entries + entries)
        other = self.parent / "独立工作台"
        storage.initialize(other)
        gallery.build(other, reader=reader, kinds=rows)
        with self.assertRaises(ValueError):
            gallery.build(other, reader=reader, import_file=path)
        reads.clear()
        first = gallery.build(self.root, reader=reader, import_file=path)
        self.assertEqual((first["added"], first["duplicates"], first["rejected"]), (2, 2, []))
        self.assertCountEqual(reads, rows)
        repeat = gallery.build(self.root, reader=reader, import_file=path)
        self.assertEqual((repeat["added"], repeat["duplicates"], repeat["changed"]), (0, 4, 0))
        self.assertEqual(gallery.build(self.root, reader=reader, kinds=["history"])["changed"], 0)
        saved = (self.root / store.FAVORITES).read_bytes()
        rows["history"] = []
        rows["technique"][0]["revision"] = 2
        revoked = gallery.build(self.root, reader=reader, import_file=path)
        self.assertEqual(len(revoked["rejected"]), 2)
        self.assertNotIn("首次记录", (self.root / store.SHORTLIST).read_text())
        self.assertFalse(self.data("technique")[0]["saved"])
        self.assertEqual((self.root / store.FAVORITES).read_bytes(), saved)

    def test_symlink_output_and_borrowed_root(self):
        user = self.parent / "个人目录"
        user.mkdir()
        (self.root / "画廊").symlink_to(user, target_is_directory=True)
        with self.assertRaises(ValueError):
            gallery.build(self.root)
        self.assertFalse(list(user.iterdir()))
        with self.assertRaises(ValueError):
            gallery.build(user)

    def test_strict_import_and_dedup_no_dna(self):
        original = (self.root / "档案/起点.json").read_bytes()
        row = card("technique", revision="V02")
        current = {"id": row["id"], "revision": row["revision"]}
        select = self.export("technique", [current, current, dict(current, revision="V01")])
        result = self.build("technique", [row], import_file=select)
        self.assertEqual((result["added"], result["rejected"]), (1, ["X1@V01"]))
        self.assertEqual(result["duplicates"], 1)
        self.assertTrue(self.data("technique")[0]["saved"])
        result = self.build("technique", [row], import_file=self.export("technique", [current]))
        self.assertEqual((result["added"], result["duplicates"], result["changed"]), (0, 1, 0))
        favorite = json.loads((self.root / store.FAVORITES).read_bytes())
        self.assertEqual(favorite["items"]["technique"], [current])
        self.assertEqual(favorite["revision"], 1)
        self.build("technique", [dict(row, revision="V03")])
        self.assertFalse(self.data("technique")[0]["saved"])
        self.assertEqual((self.root / "档案/起点.json").read_bytes(), original)
        self.assertEqual(self.project.path.read_bytes(), self.project.raw)
        for items in ([], [dict(current, use="final")], [{"revision": 1, "id": "../secret"}]):
            with self.assertRaises(ValueError):
                self.build("technique", [row], import_file=self.export("technique", items))
        link = self.parent / "link.json"
        link.symlink_to(select)
        with self.assertRaises(ValueError):
            store.selection(link)

    def test_permissionless_reference_is_citation_only(self):
        data = card("reference", source="虚构观察集", name="隐藏标题", focus="不应披露",
                    preview={"allowed": False, "file": str(self.root)})
        self.build("reference", [data], previews=True)
        row, = self.data("reference")
        self.assertEqual(row["source"], "虚构观察集")
        self.assertFalse(row.get("selectable"))
        self.assertNotIn("隐藏标题", str(row))
        self.assertNotIn("不应披露", str(row))
        self.assertNotIn("preview", row)

    def test_snapshot_is_not_a_path_or_a_delivery(self):
        digest = storage.digest(b"sample")
        row = card("work", id="I" + digest[:20], source="insights", scope="summary_only",
                   preview=None, work=self.pid, release=storage.digest(b"release"), ref="insights/" + digest)
        seen = []

        def reader(root, kind):
            with gallery.directory_lock(root):
                seen.append(kind)
                return [row]

        with patch.object(storage, "locate", side_effect=AssertionError), \
                patch.object(media, "resolve", side_effect=AssertionError):
            gallery.build(self.root, self.pid, ["history"], previews=True, reader=reader)
            item, = self.data("history")
            self.assertEqual(item["snapshot"], row["ref"])
            self.assertEqual(item["work"], self.pid)
            self.assertNotIn("preview", item)
            self.assertNotIn("version", item)
            self.assertIn("只读", item["state"])
            self.assertEqual(seen, ["history"])
            for change in ({"ref": "../secret"}, {"scope": "preview"}, {"preview": {"asset": "A1@1"}},
                           {"release": "unconfirmed"}):
                with self.assertRaises(ValueError):
                    self.build("history", [{**row, **change}], previews=True)
            self.build("history", [])
            self.assertEqual(self.data("history"), [])

    def test_reject_untrusted_paths_and_copies_before_access(self):
        folder = self.root / media.FOLDERS["image"]
        secret = still(self.parent / "私人.ppm")
        folder.mkdir(parents=True)
        link = folder / "软链.ppm"
        link.symlink_to(secret)
        hard = folder / "硬链.ppm"
        os.link(secret, hard)
        (folder / "软目录").symlink_to(self.parent, target_is_directory=True)
        names = [str(secret), "../私人.ppm", "档案/起点.json", "file:payload", "不存在.ppm",
                 *(media.FOLDERS["image"] + "/" + f for f in
                   ("../../私人.ppm", "软链.ppm", "硬链.ppm", "软目录/私人.ppm", ".隐藏.ppm", "假.svg"))]
        rows = [card("image", id=f"R{i}", preview={"allowed": True, "file": v, "sha256": storage.fingerprint(secret)})
                for i, v in enumerate(names)]
        with patch.object(media, "inspect", side_effect=AssertionError):
            result = self.build("image", rows, previews=True)
        self.assertEqual(result["generated"], 0)
        self.assertTrue(all("preview" not in row for row in self.data("image")))
        self.assertNotIn("私人", str(self.data("image")))

    @MEDIA
    def test_targeted_generation_reuse_rename_and_revocation(self):
        result = self.register(2)
        first, other = result["items"]
        ref = first["ref"]
        parser = argparse.ArgumentParser()
        gallery.configure(parser.add_subparsers().add_parser("gallery"))
        args = parser.parse_args(["gallery", "build", "--root", str(self.root), "--id", self.pid,
                                  "--kind", "image", "--previews", "--ref", ref])
        with patch.object(assets, "resolve", wraps=assets.resolve) as resolve:
            self.assertEqual(gallery.dispatch(args)["generated"], 1)
        self.assertEqual([call.args[1] for call in resolve.call_args_list], [ref])
        first_card = self.data("image")[0]
        self.assertEqual(first_card["preview"]["ratio"], "4∶3")
        still_path = self.root / "画廊" / first_card["preview"]["still"]
        stamp = still_path.stat().st_mtime_ns
        self.assertEqual(gallery.dispatch(args)["changed"], 0)
        folder = self.project.folder / "素材" / "图片"
        (folder / first["file"]).rename(folder / "改 名.ppm")
        latest = assets.scan(self.project, "image")
        self.assertEqual(gallery.dispatch(args)["reused"], 1)
        self.assertEqual(still_path.stat().st_mtime_ns, stamp)
        self.assertEqual(next(r for r in self.data("image") if r["ref"] == ref)["name"], "改 名")
        assets.authorize(self.project, ref, latest["catalog"], "diagram", "revoked", "已撤回", [], "image")
        selection = self.export("image", [{"id": first_card["id"], "revision": 1}])
        result = gallery.build(self.root, self.pid, import_file=selection)
        self.assertEqual(result["rejected"], [ref])
        self.assertFalse(still_path.exists())
        self.assertNotIn("preview", next(r for r in self.data("image") if r["ref"] == ref))
        self.assertFalse((self.root / store.FAVORITES).exists())
        self.assertTrue((folder / other["file"]).is_file())

    @MEDIA
    def test_identity_media_and_replaced_files(self):
        row = self.register()["items"][0]
        with patch.object(gallery.sources, "private_refs", return_value={row["ref"]}), \
             patch.object(assets, "resolve", side_effect=AssertionError):
            gallery.build(self.root, self.pid, ["image"], previews=True)
            self.assertEqual(self.data("image"), [])
        path = self.project.folder / "素材" / "图片" / row["file"]
        still(path, 228)
        gallery.build(self.root, self.pid, ["image"], previews=True)
        self.assertNotIn("preview", self.data("image")[0])
        path.unlink()
        path.symlink_to(still(self.parent / "不在本期.ppm"))
        gallery.build(self.root, self.pid, ["image"], previews=True)
        self.assertNotIn("preview", self.data("image")[0])

    @MEDIA
    def test_previews_cannot_replace_user_files_or_outlive_permissions(self):
        original = still(self.root / media.FOLDERS["image"] / "分区 样图.ppm")
        preview = {"file": str(original.relative_to(self.root)), "sha256": storage.fingerprint(original),
                   "allowed": True}
        row = card("image", preview=preview)
        self.build("image", [row], previews=True)
        clip = self.data("image")[0]["preview"]
        thumb, still_path = (self.root / "画廊" / clip[name] for name in ("thumb", "still"))
        self.assertTrue(thumb.exists() and still_path.exists())
        thumb.write_bytes(b"replacement")
        result = self.build("image", [dict(row, preview=dict(preview, allowed=False))])
        self.assertEqual(result["preserved"], 1)
        self.assertEqual(thumb.read_bytes(), b"replacement")
        self.assertFalse(still_path.exists())
        self.assertNotIn("preview", self.data("image")[0])
        with self.assertRaises(ValueError):
            self.build("image", [row], previews=True)
        self.assertEqual(thumb.read_bytes(), b"replacement")

    @MEDIA
    def test_interleaved_register_change_aborts_publication(self):
        self.register()
        before = [store.read(self.root / name) for name in (store.HOME, store.MANIFEST)]
        catalog, raw, _ = assets.records(self.project, "image")
        encode = media.Clip.encode

        def encode_with_change(clip, folder):
            files = encode(clip, folder)
            catalog.write_bytes(raw + b"\n")
            return files

        with patch.object(media.Clip, "encode", encode_with_change), self.assertRaises(ValueError):
            gallery.build(self.root, self.pid, ["image"], previews=True)
        self.assertEqual(catalog.read_bytes(), raw + b"\n")
        self.assertEqual(before, [store.read(self.root / name) for name in (store.HOME, store.MANIFEST)])
        self.assertFalse((self.root / "画廊/预览").exists())

    @MEDIA
    def test_verified_technique_roles_have_independent_clocks_and_sound(self):
        ref = "T90@2"
        directory = self.root / "技法" / "示例" / ref / "shape-short"
        directory.mkdir(parents=True)
        row = card("technique", id="T90", revision=2, ref=ref, preview_status="verified",
                   material="shape", variant="short", use="preview", evidence=False, sync="mapped",
                   intents=["看清变化", "缩短停顿"], avoid="需保留时长时不适用。")
        for role, length in (("original", 2), ("effect", 1)):
            path = directory / f"{role}.mp4"
            ffmpeg("-f", "lavfi", "-i", f"color=blue:s=64x48:r=10:d={length}",
                   "-f", "lavfi", "-i", f"anoisesrc=d={length}:amplitude=0.01:seed=3",
                   "-metadata", "comment=ocs-cut-v1:preview:technique", "-c:v", "mpeg4", "-c:a", "aac", path)
            row[role] = {"duration_ms": 1000 * length, "file": str(path.relative_to(self.root)),
                         "preview_ms": [0, length * 1000], "sha256": storage.fingerprint(path)}
        self.build("technique", [row], previews=True)
        pair, = self.data("technique")
        self.assertIn("缩短停顿", pair["intent"])
        self.assertIn("，核对 原画 0 秒 至 2 秒、效果 0 秒 至 1 秒", pair["message"])
        self.assertTrue(pair["mapped"])
        self.assertEqual([pair[k]["duration_ms"] for k in ("original", "preview")], [2000, 1000])
        for role in ("original", "preview"):
            self.assertTrue(pair[role]["sound"])
            stream = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0",
                                              "-show_entries", "stream=codec_name",
                                              self.root / "画廊" / pair[role]["video"]])
            self.assertIn(b"opus", stream)
        for change in ({"use": "final"}, {"evidence": True}, {"ref": "T90@1"},
                       {"preview_status": "unavailable"}, {"effect": row["original"]},
                       {"effect": dict(row["effect"], preview_ms=[0, 2000])}):
            with self.subTest(change=change), patch.object(media, "inspect", side_effect=AssertionError):
                self.build("technique", [{**row, **change}], previews=True)
                self.assertNotIn("preview", self.data("technique")[0])

    @MEDIA
    def test_blind_exercise_replaces_both_posters_before_either_event(self):
        ref = "Tiles@3"
        folder = self.root / "技法" / "示例" / ref / "tiles-pair"
        folder.mkdir(parents=True)
        row = card("technique", id="Tiles", revision=3, ref=ref, preview_status="verified",
                   material="tiles", variant="pair", use="preview", evidence=False, sync="mapped")
        # On both clocks the tile has already flipped a quarter of the way through.
        for role, duration, flip in (("original", 2000, 100), ("effect", 1600, 200)):
            path = folder / f"{role}.mp4"
            ffmpeg("-f", "lavfi", "-i", f"color=black:s=64x48:r=20:d={duration/1000},"
                   f"drawbox=c=white:t=fill:enable='gte(t,{flip/1000})'",
                   "-f", "lavfi", "-i", f"anullsrc=d={duration/1000}",
                   "-metadata", "comment=ocs-cut-v1:preview:technique", "-c:v", "mpeg4", "-c:a", "aac", path)
            row[role] = {"duration_ms": duration, "file": str(path.relative_to(self.root)),
                         "preview_ms": [0, duration], "sha256": storage.fingerprint(path)}

        def posters(item):
            self.build("technique", [item], previews=True)
            pair, = self.data("technique")
            return [self.root / "画廊" / pair[k]["thumb"] for k in ("original", "preview")]

        def brightness(path):
            return ffmpeg("-i", path, "-vf", "scale=1:1", "-pix_fmt", "gray", "-f", "rawvideo", "-")[0]

        previous = posters(dict(row, method="guide"))
        self.assertTrue(all(brightness(p) > 220 for p in previous))
        self.assertEqual(posters(dict(row, method="reveal", plan={"decision": "explain_first"})), previous)
        event = {"source_ms": 100, "effect_ms": 200}
        for hint in ({"opening": "先看两边"}, {"events": [event]}):
            with self.subTest(hint=hint):
                first = posters(dict(row, method="guide", **hint))
                self.assertTrue(all(brightness(p) < 30 for p in first))
                self.assertTrue(all(not p.exists() for p in previous))
        blind = dict(row, plan={"decision": "delay_reveal"}, events=[event])
        current = posters(blind)
        self.assertTrue(all(brightness(p) < 30 for p in current))
        self.assertTrue(all(not p.exists() for p in previous))
        self.assertEqual(self.build("technique", [blind], previews=True)["reused"], 2)
        self.assertEqual(posters(dict(row, method="reveal", events=[event])), current)
        for events in ([], [dict(event, source_ms=0)], [dict(event, effect_ms=True)],
                       [dict(event, effect_ms=1600)], [event, {}]):
            with self.subTest(events=events), patch.object(media, "inspect", side_effect=AssertionError):
                self.build("technique", [dict(blind, events=events)], previews=True)
                item, = self.data("technique")
                self.assertNotIn("preview", item)
                self.assertNotIn("original", item)
                self.assertIn("待核对", item["state"])
                self.assertTrue(all(not p.exists() for p in current))

    @MEDIA
    def test_listening_and_retained_hints_require_a_verified_pair(self):
        ref = "T91@1"
        folder = self.root / "技法" / "示例" / ref / "shape-test"
        folder.mkdir(parents=True)
        row = card("technique", id="T91", ref=ref, preview_status="verified", method="duck",
                   material="shape", variant="test", use="preview", evidence=False, component_status="tested_example")
        # A short foreground pulse over two different, nonzero noise levels.
        for role, amplitude in (("original", 0.06), ("effect", 0.035)):
            path = folder / f"{role}.mp4"
            signal = (f"anoisesrc=d=1:r=48000:amplitude={amplitude}:seed=3[bed];"
                      "sine=f=990:r=48000:d=0.12,adelay=450[cue];"
                      "[bed][cue]amix=inputs=2:duration=first:normalize=0")
            ffmpeg("-f", "lavfi", "-i", "color=blue:s=64x48:r=10:d=1", "-f", "lavfi", "-i", signal,
                   "-metadata", "comment=ocs-cut-v1:preview:technique", "-c:v", "mpeg4", "-c:a", "aac", path)
            row[role] = {"duration_ms": 1000, "file": str(path.relative_to(self.root)),
                         "preview_ms": [0, 1000], "sha256": storage.fingerprint(path)}
        self.build("technique", [row], previews=True)
        pair, = self.data("technique")
        self.assertIn("比较背景声", pair["listenHint"])
        self.assertIn("分轨", pair["listenHint"])
        self.assertNotIn("retainedReason", pair)
        levels = []
        for slot in ("original", "preview"):
            path = self.root / "画廊" / pair[slot]["video"]
            samples = array.array("h", ffmpeg("-i", path, "-vn", "-ar", "48000", "-ac", "1", "-f", "s16le", "-"))
            levels.append([sum(n*n for n in samples[a*48:b*48]) ** 0.5 for a, b in ((200, 280), (470, 550))])
        original, effect = levels
        self.assertLess(effect[0], original[0])
        self.assertGreater(effect[1], 0.7 * original[1])
        self.assertGreater(effect[1], effect[0])

        row.update(method="focus", component_status="retained", plan={
            "decision": "keep_original", "framing": {"status": "cropped"}, "reason": str(self.root / "私人文件")})
        shutil.copyfile(folder / "original.mp4", folder / "effect.mp4")
        row["effect"]["sha256"] = row["original"]["sha256"]
        self.build("technique", [row], previews=True)
        kept, = self.data("technique")
        self.assertIn("另一路", kept["retainedReason"])
        self.assertNotIn("私人文件", str(kept))
        self.assertNotIn("listenHint", kept)
        for change in ({"use": "revoked"}, {"component_status": "not_run"}, {"preview_status": "unavailable"},
                       {"original": None}, {"original": dict(row["original"], allowed=False)}):
            with self.subTest(change=change), patch.object(media, "inspect", side_effect=AssertionError):
                self.build("technique", [{**row, **change}], previews=True)
                item, = self.data("technique")
                self.assertNotIn("retainedReason", item)
                self.assertNotIn("preview", item)

    @MEDIA
    def test_bounded_silent_video_and_audio(self):
        directory = self.root / media.FOLDERS["reference"]
        directory.mkdir(parents=True)
        path = directory / "对照 样片.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=red:s=64x48:r=10:d=2,drawbox=c=blue:t=fill:enable='gte(t,1)'",
               "-f", "lavfi", "-i", "anullsrc=d=2", "-metadata", "title=private-tag",
               "-metadata:s:v", "title=hidden-tag", "-c:v", "mpeg4", "-c:a", "aac", path)
        desc = {"file": str(path.relative_to(self.root)), "sha256": storage.fingerprint(path),
                "range_ms": [1000, 1500], "allowed": True}
        row = card("reference", preview=desc, source="自制", focus="构图")
        self.build("reference", [row], previews=True)
        clip = self.data("reference")[0]["preview"]
        video = self.root / "画廊" / clip["video"]
        self.assertNotIn(b"private-tag", video.read_bytes())
        self.assertNotIn(b"hidden-tag", video.read_bytes())
        streams = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-of", "json",
                                                     "-show_entries", "stream=codec_name", video]))["streams"]
        self.assertEqual(streams, [{"codec_name": "vp9"}])
        for value in ("thumb", "video"):
            pixel = ffmpeg("-i", self.root / "画廊" / clip[value], "-vf", "scale=1:1",
                           "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
            self.assertGreater(pixel[2], 200)
            self.assertLess(pixel[0], 50)
        for bounds in ([-1, 2], [100, 50], [False, 500], [0, 2001], [0, 0], None):
            self.build("reference", [dict(row, preview=dict(desc, range_ms=bounds))], previews=True)
            self.assertNotIn("preview", self.data("reference")[0])
            self.assertFalse(video.exists())
        path = self.root / media.FOLDERS["sfx"] / "试听.wav"
        path.parent.mkdir(parents=True)
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1, 2, 24000, 0, "NONE", ""))
            audio.writeframes(b"\x10\x01" * 24000 + b"\x00\x00" * 24000 * 7)
        audio_desc = dict(desc, file=str(path.relative_to(self.root)), sha256=storage.fingerprint(path),
                          range_ms=[1000, 8000])
        self.build("sfx", [card("sfx", preview=audio_desc)], previews=True)
        clip = self.data("sfx")[0]["preview"]
        self.assertEqual(clip["range_ms"], [1000, 7000])
        with wave.open(str(self.root / "画廊" / clip["audio"]), "rb") as audio:
            self.assertEqual(audio.getnframes(), 6 * 24000)
            self.assertFalse(any(audio.readframes(audio.getnframes())))
