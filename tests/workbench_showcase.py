"""A new offline seven-section practice workspace through the public launcher only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile

from engines.workbench.storage import encode, fingerprint, root_for
from tests.workbench_gallery import ffmpeg, landscape
from tests.workbench_insights import example
from tests.workbench_learning import Lab, stamp


def art(folder):
    for i in range(5):
        landscape(folder / "图片" / f"湾区{i}.ppm", i)
    for i, motion in enumerate(("1.04+on/200", "1.35-on/180")):
        ffmpeg("-i", folder / "图片" / f"湾区{i}.ppm", "-vf",
               f"zoompan=z='{motion}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=75:s=640x360:fps=25",
               "-an", "-pix_fmt", "yuv420p", "-c:v", "mpeg4", "-q:v", "3",
               folder / "视频" / f"镜头{i}.mp4")
    # Unpitched test signals, including the item used to exercise the music shelf.
    for name, color, seconds in (("底噪", "brown", 3), ("擦声", "white", 1)):
        ffmpeg("-f", "lavfi", "-i", f"anoisesrc=color={color}:amplitude=0.05:d={seconds}:seed=9",
               "-af", f"afade=in:d=0.1,afade=out:st={seconds-0.4}:d=0.4", folder / "声音" / f"{name}.wav")


def prepare(lab):
    art(lab.folder / "素材")
    pid = lab.project[1]
    source = {}
    for category in ("image", "video", "audio"):
        catalog = lab.call("scan", "--category", category, "--id", pid)
        for item in catalog["items"]:
            asset = item["ref"]
            catalog = lab.call("grant", "--category", category, "--id", pid, "--catalog", catalog["catalog"],
                               "--asset", asset, "--kind", "generated", "--use", "preview",
                               "--permit", "local-practice-only")
            source[Path(item["file"]).stem] = asset

    def add(kind, stem, title, note, window=None, *flags):
        return lab.link(kind, title, window, *lab.project, "--asset", source[stem], *flags, summary=note)
    for n, label in enumerate(("晨雾", "落日", "桥影", "夜航", "晴空")):
        add("image", f"湾区{n}", "渡口 · " + label, "自制几何画，观察近岸与远山的层次。")
    add("video", "镜头0", "从海湾靠近白帆", "缓慢推近，保持地平线可见。", [240, 2720])
    add("reference", "湾区1", "夕阳与桅杆", "只借鉴日轮与桅杆之间的留白。", None, "--category", "image")
    lab.link("reference", "外部出处格式练习", [500, 1800], "--url", "https://example.org/coast")
    add("music", "底噪", "低沉的底噪", "合成低频噪声，仅供试听，不含音乐。", [0, 3000])
    add("sfx", "擦声", "短促的擦声", "合成白噪声，轻轻响起后迅速消散。", [0, 1000])
    add("work", "镜头1", "向远岸拉开", "自制运镜习作，未发布。与独立的发布观察分开看。", [400, 2640])

    paper = lab.root / "数据与复盘/待核/折角.json"
    paper.parent.mkdir(parents=True, exist_ok=True)
    paper.write_bytes(encode(example("a")))
    receipt = lab.call("insights", "import", "--permit", "example", "--input", paper.name,
                       "--sha256", fingerprint(paper))
    return receipt["snapshot"]


def create(temp):
    lab = Lab(temp, title="风从渡口来")
    snapshot = prepare(lab)
    before = stamp(lab.folder)
    checks = lab.call("techniques", "demo", "--all")
    # A catalogue can choose different scenes per technique. Prepare every requested scene.
    missing = {row["preferred_material"] for row in checks["items"]
               if row.get("preferred_material") and row["preferred_material"] != row.get("material")}
    for material in sorted(missing):
        lab.call("techniques", "demo", "--all", "--material", material)
    search = lab.call("techniques", "list")
    request = ("gallery", "build", "--previews", "--snapshot", snapshot, "--permit", "example")
    view = lab.call(*request)
    assert set(view["sections"]) == {"technique", "reference", "video", "image", "music", "sfx", "history"}
    assert all(section["ready"] > 0 for section in view["sections"].values())
    assert all((lab.root / name).is_file() for name in
               (view["navigation"], view["shortlist"], *view["pages"].values()))
    assert view["sections"]["technique"]["ready"] == len(checks["items"]) == search["count"]
    assert all(not row["evidence"] and row["use"] == "preview" for row in checks["items"])
    repeat = lab.call(*request)
    assert repeat["changed"] == 0 and repeat["reused"] == view["generated"]
    assert stamp(lab.folder) == before and not (lab.root / "实验/开关").exists()
    result = {"root": str(lab.root), "id": lab.project[1], "snapshot": snapshot, "calls": len(lab.events),
              "reused_on_repeat": repeat["reused"], **view}
    (temp / "events.json").write_bytes(encode(lab.events))
    return result


def destination(folder):
    if folder is None:
        return Path(tempfile.mkdtemp(prefix="ocs-showcase-")).resolve()
    target = root_for(folder, init=True)
    # The example owns the entire new directory, including its test log.
    target.mkdir(parents=True, exist_ok=False)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="用无身份练习生成一份独立的离线画廊")
    parser.add_argument("--output-dir", type=Path, help="仓库外的新目录，省略时使用临时目录")
    try:
        target = destination(parser.parse_args().output_dir)
    except (ValueError, OSError) as error:
        parser.error(str(error) if isinstance(error, ValueError) else "请指定尚不存在的可写目录")
    print(json.dumps(create(target), ensure_ascii=False))
