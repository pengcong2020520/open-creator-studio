"""Build a temporary, identity-free offline gallery. No media travels with the code."""
from __future__ import annotations

import argparse
import json
import math
import random
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path

from engines.workbench import assets, gallery, storage
from engines.workbench.gallery import store, view

PALETTES = (
    ("aacfea", "ffe2ac", "6572a5", "304475", "1c2b54", "4773a8", "ff7547"),
    ("f4aa86", "fff1cd", "cd6460", "863e55", "472d52", "d47568", "ffd472"),
    ("619ea2", "ffe8a4", "449089", "16596a", "103c48", "22777e", "ff9569"),
    ("2a3357", "f48775", "925574", "423363", "191c40", "5c4580", "ffca69"),
    ("67b1d9", "dcece0", "739c99", "125c6d", "123856", "329eab", "fb6942"),
)


def landscape(path, index):
    """Small deterministic cut-paper illustrations, drawn scanline by scanline."""
    width, height = 800, 450
    rng = random.Random(index)
    sky, glow, far, mid, ink, water, sail = [bytes.fromhex(c) for c in PALETTES[index % len(PALETTES)]]
    white = bytes.fromhex("fff6dc")
    sun = (565, 228, 487, 295, 650)[index % 5]
    boat = (274, 491, 300, 552, 388)[index % 5]
    horizon = 280
    canvas = bytearray()
    for y in range(height):
        def span(a, b, color):
            a, b = max(0, int(a)), min(width, int(b))
            if a < b:
                line[a * 3:b * 3] = color * (b - a)

        def blend(left, right, t):
            return bytes(round(a + (b - a) * t) for a, b in zip(left, right))

        if y < horizon:
            line = bytearray(blend(sky, glow, y / horizon) * width)
            if (d := 64 ** 2 - (y - 127) ** 2) > 0:
                span(sun - math.sqrt(d), sun + math.sqrt(d), white)
            for x, h, w in ((108, 80, 74), (590, 129, 100), (387, 57, 34), (271, 120, 65)):
                x = (x + index * 88) % width
                if h <= y < h + 5:
                    span(x + (h - y) * 5, x + w, glow)
            for i, color in enumerate((far, mid, ink)):
                for x in range(-100, width + 100, 110):
                    ridge = horizon - 92 + 32 * i + 31 * math.sin(4 * x + index + i)
                    slope = (y - ridge) * (1.4 + 0.28 * i)
                    if slope > 0 and (i < 2 or x < 120 or x > 710):
                        span(x - slope, x + slope * 1.45, color)
        else:
            line = bytearray(blend(water, ink, (y - horizon) / 230) * width)
            for _ in range(4):
                x = rng.randrange(width)
                span(x, x + rng.randrange(10, 83), blend(water, glow, rng.random() * .45))
            if rng.random() > .5:
                span(sun - rng.randrange(0, 80), sun + rng.randrange(0, 80), glow)
        if index % 3 == 2:
            # A bridge with regularly spaced piers.
            if 194 < y < 203:
                span(0, width, ink)
            if 203 <= y < 312:
                for x in range(34, width, 165):
                    span(x, x + 9, ink)
        if 202 <= y <= 337:
            span(boat - 2, boat + 2, ink)
            if y < 323:
                span(boat + 6, boat + (y - 202) * .6, sail)
                span(boat - (y - 232) * .66, boat - 6, white)
        if 332 <= y <= 350:
            span(boat - 89 + y - 332, boat + 99 - 1.4 * (y - 332), ink)
        if 352 < y < 395 and y % 6 == 0:
            span(boat - rng.randrange(20, 81), boat + rng.randrange(10, 82), water)
        canvas.extend(line)
    path.write_bytes(f"P6\n{width} {height}\n255\n".encode() + canvas)


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args], check=True, timeout=30)


def register(project, category):
    result = assets.scan(project, category)
    for row in result["items"]:
        result = assets.authorize(project, row["ref"], result["catalog"], "generated", "preview",
                                  "自制几何及测试信号", [], category=category)
    return result["items"]


def demo(root):
    storage.initialize(root)
    pid = storage.create(root, "风从渡口来", "local", "沿海日记", None)["id"]
    project = storage.Project(root, pid)
    media = project.folder / "素材"
    stills = []
    for i in range(16):
        still = media / "图片" / f"海面 {i + 1:02d}.ppm"
        landscape(still, i)
        stills.append(still)
    effects = ("1+0.45*on/47", "1.35-0.35*on/47", "1+0.36*gt(on,23)")
    for i, zoom in enumerate(effects):
        for name, motion in (("原画", "1.08"), ("效果", zoom)):
            target = media / "视频" / f"{i+1} {name}.mp4"
            ffmpeg("-i", stills[i], "-vf",
                   f"zoompan=z='{motion}':x='iw/2-iw/zoom/2+on':y='ih/2-ih/zoom/2':d=48:s=640x360:fps=16",
                   "-an", "-pix_fmt", "yuv420p", "-c:v", "mpeg4", "-q:v", "3", target)
    for name, noise in (("细雨", "pink"), ("潮声", "brown"), ("风声", "white")):
        ffmpeg("-f", "lavfi", "-i", f"anoisesrc=color={noise}:amplitude=0.06:d=3:seed=4",
               "-af", "afade=in:d=0.25,afade=out:st=2.5:d=0.5", media / "声音" / f"{name}.wav")
    register(project, "video")
    register(project, "audio")
    register(project, "image")

    def decorate(category, edit):
        path, previous, rows = assets.records(project, category)
        for i, row in enumerate(rows):
            edit(i, row)
        assets.publish(project, category, path, previous, rows)
        return rows

    def picture(i, row):
        subject = ("海风", "晚霞", "桥下", "暮色", "晴日", "海风", "薄云", "晨雾",
                   "夜航", "远山", "归帆", "长桥", "海湾", "余晖", "浪花", "清晨")[i]
        row.update(name=f"渡口 · {subject}", summary="观察风帆与水面倒影的距离。",
                   category_label="海岸" if i % 3 != 2 else "桥梁", tags=["自制", "插画"])
        if i == 14:
            row["grant"] = None
        if i == 15:
            row["status"] = "missing"

    def audio(i, row):
        row.update(name=Path(row["file"]).stem, category_label="合成噪声",
                   mood="舒缓", tempo="无节拍", summary="仅供试听练习，不含音乐。")
        if i == 2:
            row["kind"] = "music"

    def footage(i, row):
        row.update(name=("蓝湾", "落日", "过桥")[i // 2] + " · " + Path(row["file"]).stem[2:],
                   category_label="无声动画", summary="自制几何样片，检查镜头运动。")
        row["grant"]["preview_range_ms"] = [250, 2750]

    decorate("image", picture)
    decorate("audio", audio)
    videos = decorate("video", footage)

    def clip(i, original=False):
        row = videos[2 * i + (0 if original else 1)]
        return {"project": pid, "asset": row["ref"], "range_ms": [250, 2750]}

    def reader(_, kind):
        if kind == "technique":
            return [dict(kind=kind, id=f"T{i+1:02d}", revision=2, name=name, category=category,
                         summary=summary, intent=intent, aliases=aliases, counterexample=counter, original=clip(i, True),
                         preview=clip(i), source="自制几何演示", scope="仅供方法对照")
                    for i, (name, category, summary, intent, aliases, counter) in enumerate((
                        ("缓慢推近", "镜头语言", "把视线从整片海面带到船帆。", "让人看清局部",
                         ["看不清", "局部放大"], "需要同时看两端时保留全景。"),
                        ("拉远交代环境", "镜头语言", "先看帆的方向，再看它所在的海湾。", "交代空间",
                         ["看全景", "扩大视野"], "背景杂乱时容易分心。"),
                        ("停顿后切近", "节奏", "先留出判断时间，再切到动作细节。", "先别揭晓答案",
                         ["先猜", "留悬念"], "操作教学要先指出位置。")))]
        if kind == "reference":
            return [dict(kind=kind, id="R01", revision=3, name="落日与侧帆", summary="构图对照",
                         focus="用大片留白交代行进方向", source="自制海湾样片", category="构图", preview=clip(1)),
                    dict(kind=kind, id="R02", revision=1, name="不应显示", summary="不应显示",
                         source="虚构短片《远岸》", preview={"allowed": False})]
        if kind == "history":
            snapshot = storage.digest(b"fictional-view")
            return [dict(kind=kind, id="W03", revision="F02", project=pid, version="F02",
                         name="风从渡口来", summary="回看第二版的空间关系。", category="短片",
                         observation="虚构观察 · 第二段停留更久，原因未核实。", preview=clip(0),
                         source="自制短片 · 虚构版本记录"),
                    dict(kind="work", id="I" + snapshot[:20], revision=1, work=pid,
                         release=storage.digest(b"fictional-release"), ref="insights/" + snapshot,
                         source="insights", scope="summary_only", preview=None,
                         name="片尾回看 · 发布观察", summary="虚构观察，仅核对样本，不推断因果。")]
        return None

    result = gallery.build(root, pid, previews=True, reader=reader)
    return {"root": str(root), "id": pid, **result}


def sample(package=False):
    """Package only this freshly generated fictional desk, never a caller-supplied directory."""
    folder = Path(tempfile.mkdtemp(prefix="离线画廊 ")).resolve()
    root = folder / "帆船试用"
    result = demo(root)
    if package:
        manifest = json.loads(storage.local(root, store.MANIFEST).read_bytes())
        intro = "帆船试用版 · 仅演示浏览与对照，独立于工作台技法库。画面和记录均属虚构，试听只有测试噪声。"
        target = folder / "创作工作台七库试用（虚构帆船版）.zip"
        with zipfile.ZipFile(target, "x") as archive:
            def write(name, payload):
                entry = zipfile.ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(entry, payload, compress_type=zipfile.ZIP_DEFLATED)

            write(store.HOME, view.home(manifest["sections"], note=intro))
            for name, digest in manifest["files"].items():
                if name == store.HOME:
                    continue
                if name not in (*store.PAGES.values(), store.SHORTLIST) and not store.PREVIEW.fullmatch(name):
                    raise ValueError("试用包包含未登记的页面或预览")
                payload = storage.local(root, name).read_bytes()
                if storage.digest(payload) != digest:
                    raise ValueError("打包时演示文件已变化")
                write(name, payload)
        result["zip"] = str(target)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="生成临时的虚构帆船画廊")
    parser.add_argument("--zip", action="store_true", help="额外打包仅含页面和预览的本地试用版")
    print(json.dumps(sample(parser.parse_args().zip), ensure_ascii=False))
