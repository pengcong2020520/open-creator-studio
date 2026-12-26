"""Small real media files for review and rendering integration tests."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from engines.video_director.src.director import build_plan, export_asset_copyboard


def attach_media(shotlist: dict, folder: Path, *, fx_only: bool = False) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    sample = folder / "sample.mp4"
    if not sample.exists():
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=32x32:rate=2",
                        "-t", "8", "-c:v", "mpeg4", str(sample)], check=True)
    cursor = 0
    paths = {}
    for idx, shot in enumerate(shotlist["shots"]):
        if fx_only:
            shot["t_start"] = cursor
            shot["visual_medium"] = ("real_screencast", "real_webpage_capture",
                                     "real_before_after_media", "real_camera_footage")[idx % 4]
            shot["bespoke_motion_brief"] = f"Follow the focus of shot {idx + 1}"
        shot.setdefault("t_start", cursor)
        if "t_end" not in shot:
            shot["t_end"] = cursor + shot["duration_sec"]
        cursor = shot["t_end"]
        if shot.get("visual_medium", "").startswith("real_") or shot.get("planned_real_media"):
            path = folder / f"media-{idx}.mp4"
            if shot.get("visual_medium") == "real_ai_image":
                path = path.with_suffix(".ppm")
                path.write_bytes(b"P6\n4 4\n255\n" + bytes((idx % 256, 128, 20)) * 16)
            else:
                shutil.copyfile(sample, path)
            paths[shot["shot_id"]] = shot["real_media_path"] = str(path)
    for gap in shotlist.get("asset_gap_list", []):
        if "resolved_path" in gap and gap.get("shot_id") in paths:
            gap["resolved_path"] = paths[gap["shot_id"]]
    if any(g.get("tool_name") for g in shotlist.get("asset_gap_list", [])):
        board = folder / "board.html"
        export_asset_copyboard(shotlist, board)
        shotlist["copyboard_path"] = str(board)
    return shotlist


def sample_shotlist(profile: Path, folder: Path) -> dict:
    script = folder / "narration.md"
    script.write_text("\n".join(f"实测第{i}个工具，先看生成的视频效果。" for i in range(1, 7)), encoding="utf-8")
    return attach_media(build_plan(profile, script)["shotlist"], folder)
