"""Short local clips. Only verified teaching pairs can include a video soundtrack."""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from math import gcd
from pathlib import Path

from .. import assets, storage
from .sources import AUDIO

# Only the trusted index adapter can supply these scoped, pre-authorized copies.
# Project assets always take the grant-checked path instead.
FOLDERS = {
    "technique": "04-审美参考/技法样例",
    "reference": "04-审美参考/获准预览",
    "video": "02-素材库/视频素材",
    "image": "02-素材库/图片素材",
    "music": "02-素材库/声音素材/配乐",
    "sfx": "02-素材库/声音素材/音效",
    "history": "05-数据与复盘/作品预览",
}
MAX_MS = 6000


class Unavailable(Exception):
    """A safe UI status. Never pass OS errors or subprocess output to a page."""


def command(args):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=60, check=True,
                          env={"PATH": os.environ["PATH"]}).stdout


def input_options(category):
    options = ["-protocol_whitelist", "file", "-format_whitelist", assets.FORMATS[category]]
    if category == "image":
        options += ["-f", "image2", "-pattern_type", "none"]
    return options


def inspect(path, category):
    raw = command(["ffprobe", "-v", "error", *input_options(category),
                   "-show_entries", "format=duration:format_tags=comment:stream=codec_type,width,height,duration",
                   "-of", "json", path])
    data = json.loads(raw)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    if category == "audio":
        if video or not any(s["codec_type"] == "audio" for s in data["streams"]):
            raise Unavailable("无法预览")
        return {"duration_ms": round(1000 * float(data["format"]["duration"]))}
    if not video:
        raise Unavailable("无法预览")
    info = {"size": [video["width"], video["height"]]}
    if category == "video":
        seconds = video.get("duration") or data["format"]["duration"]
        info["duration_ms"] = round(1000 * float(seconds))
        info["exercise"] = data["format"].get("tags", {}).get("comment") == "ocs-cut-v1:preview:technique"
        info["audio"] = sum(s["codec_type"] == "audio" for s in data["streams"]) == 1
    return info


def bounds(pair, duration):
    try:
        return assets.intervals([pair], duration)[0]
    except ValueError:
        raise Unavailable("时段待核对") from None


def blind_exercise(item):
    """Both verified exercise ranges start at zero. Require a lead-in on each clock."""
    plan = item.get("plan") if isinstance(item.get("plan"), dict) else {}
    decision = plan.get("decision")
    reveal = "reveal" in (item.get("method"), plan.get("method"))
    if not (item.get("variant") == "blind" or decision == "delay_reveal"
            or (reveal and decision not in ("explain_first", "keep_original"))):
        return False
    events = item.get("events")
    clocks = (("source_ms", item["original"]["duration_ms"]), ("effect_ms", item["preview"]["duration_ms"]))
    if (decision == "explain_first" or not isinstance(events, list) or not events
            or any(not isinstance(e, dict) or type(e.get(field)) is not int or not 0 < e[field] < end
                   for e in events for field, end in clocks)):
        raise Unavailable("盲测起帧待核对")
    return True


@dataclass(frozen=True)
class Clip:
    path: Path
    sha256: str
    category: str
    details: dict

    def names(self, kind, ref, role):
        token = storage.digest(storage.encode([2, kind, ref, role, self.sha256, self.details]))
        prefix = f"预览/{kind}-{token}"
        if self.category == "audio":
            return {"audio": prefix + ".wav"}
        return {"thumb": prefix + ".jpg", "still": prefix + "-large.jpg"} if self.category == "image" else {
            "thumb": prefix + ".jpg", "video": prefix + ".webm"}

    def encode(self, folder):
        """Trim on the decoded timeline before selecting any poster or audio sample."""
        output = Path(folder) / "clip"
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", *input_options(self.category),
               "-i", self.path, "-map_metadata", "-1", "-map_metadata:s", "-1",
               "-map_chapters", "-1", "-sn", "-dn", "-threads", "1"]
        if self.category == "image":
            self.jpeg(cmd, output.with_suffix(".jpg"), 480)
            self.jpeg(cmd, output.with_suffix(".big.jpg"), 1280)
            return {"thumb": output.with_suffix(".jpg"), "still": output.with_suffix(".big.jpg")}
        start, end = self.details["range_ms"]
        trim = f"trim=start={start/1000:.3f}:end={end/1000:.3f}"
        if self.category == "audio":
            audio = output.with_suffix(".wav")
            command([*cmd, "-map", "0:a:0", "-vn", "-af", f"a{trim},asetpts=PTS-STARTPTS",
                     "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", audio])
            if audio.stat().st_size <= 80:
                raise Unavailable("无可听片段")
            return {"audio": audio}
        video, thumb = output.with_suffix(".webm"), output.with_suffix(".jpg")
        sound = ["-an"]
        if self.details.get("sound"):
            sound = ["-map", "0:a:0", "-af", f"a{trim},asetpts=PTS-STARTPTS",
                     "-c:a", "libopus", "-b:a", "96k", "-ar", "48000"]
        command([*cmd, "-map", "0:v:0", *sound, "-vf",
                 f"{trim},setpts=PTS-STARTPTS,{scale(720)},setsar=1",
                 "-fps_mode", "vfr", "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "33",
                 "-deadline", "realtime", "-cpu-used", "6", "-pix_fmt", "yuv420p", video])
        poster = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                  "-i", video, "-map_metadata", "-1"]
        if self.details.get("sound") and not (self.details.get("blind") or self.details.get("opening")):
            poster += ["-ss", f"{(end - start) / 4000:.3f}"]
        self.jpeg(poster, thumb, 480)
        return {"video": video, "thumb": thumb}

    @staticmethod
    def jpeg(cmd, path, width):
        command([*cmd, "-an", "-frames:v", "1", "-vf", scale(width), "-q:v", "3", path])
        if not path.is_file() or not path.stat().st_size:
            raise Unavailable("无可看画面")


def scale(width):
    return (f"scale=w='min(iw,{width})':h='min(ih,{width})':"
            "force_original_aspect_ratio=decrease:force_divisible_by=2")


def approved_copy(root, kind, desc, category, exercise):
    filename, sha = desc.get("file"), desc.get("sha256")
    if (desc.get("allowed") is not True or not isinstance(filename, str)
            or not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha)
            or not filename.startswith("技法/示例/" if exercise else FOLDERS[kind] + "/")
            or any(not part or part.startswith(".") or ":" in part for part in filename.split("/"))
            or Path(filename).suffix.lower() not in assets.SUFFIXES[category]):
        raise Unavailable("未获预览许可")
    try:
        path = storage.local(root, filename)
    except ValueError:
        raise Unavailable("引用不可用") from None
    if not path.is_file() or storage.fingerprint(path) != sha:
        raise Unavailable("离线或已变更")
    try:
        return path, sha, inspect(path, category)
    except (KeyError, ValueError, TypeError, OverflowError):
        raise Unavailable("媒体信息不完整") from None


def resolve(root, project, item, role, watch):
    desc, kind = item.get(role), item["kind"]
    exercise = kind == "technique" and item.get("preview_status") == "verified"
    if item.get("status", "online") != "online":
        raise Unavailable("已离线")
    if not isinstance(desc, dict) or desc.get("allowed", True) is not True:
        raise Unavailable("未获预览许可")
    details = {}
    if exercise and blind_exercise(item):
        details["blind"] = True  # Part of the managed cache key for both roles.
    elif exercise and (item.get("opening") or item.get("events")):
        # Other cards can share the blind trial's action. Keep the whole shelf before it.
        details["opening"] = True
    category = "audio" if kind in AUDIO else "video"
    if kind == "image" or (kind in ("reference", "history", "technique") and desc.get("type") == "image"):
        category = "image"
    if "asset" in desc:
        if (project is None or desc.get("project") != project.data["id"] or "file" in desc
                or not isinstance(desc["asset"], str) or not re.fullmatch(r"A[0-9a-f]{12}@[1-9]\d*", desc["asset"])):
            raise Unavailable("未获预览许可")
        watch(project.folder / "素材" / "登记" / f"{storage.MEDIA[category]}.json")
        try:
            path, source, *_ = assets.resolve(project, desc["asset"], category, grant_sha256=desc.get("grant_sha256"))
        except ValueError:
            raise Unavailable("未获许可或原件离线") from None
        info, sha = source["probe"], source["sha256"]
        grant = source["grant"]
    else:
        path, sha, info = approved_copy(root, kind, desc, category, exercise)
        grant = {}
    if exercise:
        if not info.get("exercise") or not info.get("audio") or info["duration_ms"] != desc["duration_ms"]:
            raise Unavailable("练习样片待核对")
        details["sound"] = True
    if category != "audio":
        width, height = info["size"]
        if not all(type(n) is int and 0 < n <= 100000 for n in (width, height)):
            raise Unavailable("画幅待核对")
        div = gcd(width, height)
        details.update(size=[width, height], ratio=f"{width//div}∶{height//div}")
    if category == "image":
        if "range_ms" in desc or "preview_range_ms" in grant:
            raise Unavailable("时段待核对")
    else:
        duration = info["duration_ms"]
        start, end = bounds(desc.get("range_ms"), duration)
        low, high = bounds(grant.get("preview_range_ms", [0, duration]), duration)
        if start < low or end > high:
            raise Unavailable("时段待核对")
        details.update(duration_ms=duration, range_ms=[start, min(end, start + MAX_MS)])
    return Clip(path, sha, category, details)
