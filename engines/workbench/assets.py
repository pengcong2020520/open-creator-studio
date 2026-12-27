"""Project-local source records and per-category incremental indexes."""
from __future__ import annotations

import html
import json
import re
import subprocess
import uuid
from collections import Counter
from pathlib import Path

from .storage import MEDIA, Project, digest, encode, fingerprint, local, name, save

SUFFIXES = {
    "video": {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"},
    "audio": {".wav", ".aac", ".m4a", ".flac", ".mp3", ".ogg"},
    "image": {".jpg", ".jpeg", ".png", ".webp", ".ppm"},
}
KINDS = ("capture", "edited", "diagram", "replay", "generated")
FORMATS = {
    "video": "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi",
    "audio": "wav,aac,mov,mp4,m4a,3gp,3g2,mj2,flac,mp3,ogg",
    "image": "image2,png_pipe,jpeg_pipe,webp_pipe,ppm_pipe",
}


def inspect_media(path: Path, category: str) -> dict:
    probe = subprocess.run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-format_whitelist", FORMATS[category],
        "-show_entries",
        "format=duration,format_name:format_tags=comment:stream=codec_type,width,height,duration,avg_frame_rate,r_frame_rate",
        "-of", "json", path], capture_output=True, check=True, timeout=30)
    data = json.loads(probe.stdout)
    streams = data["streams"]
    video = next((s for s in streams if s["codec_type"] == "video"), {})
    seconds = video.get("duration", data.get("format", {}).get("duration"))
    info = {"duration_ms": round(float(seconds) * 1000) if seconds else None,
            "size": [video["width"], video["height"]] if video else None,
            "audio": any(s["codec_type"] == "audio" for s in streams),
            "rate": video.get("avg_frame_rate"), "nominal_rate": video.get("r_frame_rate")}
    info["container"] = data["format"]["format_name"]
    if category == "video":
        info["audio_tracks"] = sum(s["codec_type"] == "audio" for s in streams)
        tag = data["format"].get("tags", {}).get("comment", "")
        info["proxy"] = tag.startswith("ocs-cut-v1:preview:")
        # A VFR stream duration can omit the last frame. Share the cutter's display clock.
        if video and info["audio_tracks"] == 1 and not info["proxy"]:
            try:
                from engines.video_editing.src.workbench_media import inspect_media as inspect_recording
            except ModuleNotFoundError:
                return info
            clock, _, _ = inspect_recording(path)
            info.update(duration_ms=clock["duration_ms"], clock=clock)
    return info


def intervals(values, duration: int) -> list:
    if not isinstance(values, list) or not values or type(duration) is not int:
        raise ValueError("需要有时长的素材和非空片段")
    last = 0
    for pair in values:
        if (not isinstance(pair, list) or len(pair) != 2 or not all(type(n) is int for n in pair)
                or not last <= pair[0] < pair[1] <= duration):
            raise ValueError("区间须按源时间先后排列，使用整数毫秒且不重叠、不越界")
        last = pair[1]
    return values


def stamp(path: Path) -> list:
    st = path.stat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def records(project: Project, category: str):
    path = local(project.folder, f"素材/登记/{MEDIA[category]}.json")
    raw = path.read_bytes() if path.exists() else None
    data = json.loads(raw) if raw else {}
    if raw is not None and (data.get("format") != 1 or data.get("project") != project.data["id"]
                            or data.get("category", category) != category):
        raise ValueError("素材登记不属于本期、本分区或版本不支持")
    return path, raw, data.get("items", [])


def _listing(category, items, *, legacy=False):
    rows = [f"# {MEDIA[category]}素材", ""]
    if not legacy:
        rows += ["以下是上次整理的结果。使用前请让助手重新核对文件和许可。", ""]
    origins = {"capture": "操作实录", "edited": "剪辑片段", "diagram": "示意素材",
               "replay": "结果回放", "generated": "生成素材"}
    scope = {"revoked": "已撤销", "preview": "只供预览", "final": "允许用于本期成片"}
    for n, item in enumerate(items, 1):
        permission = item.get("grant") or {}
        if legacy:
            rows.append(f"- {item['ref']} · {item['status']} · {item['file']} · "
                        f"{permission.get('kind', '未声明')} · {permission.get('use', '未授权')}")
            continue
        title = Path(item["file"]).stem
        if not re.search(r"[一-鿿]", title) or re.search(r"[0-9a-fA-F]{12,}", title):
            title = f"第 {n} 份{MEDIA[category]}"
        title = html.escape(title).replace("[", "［").replace("`", "′")
        source = origins.get(permission.get("kind"), "待核对来源")
        usage = scope.get(permission.get("use"), "尚未授权")
        state = "可找到" if item["status"] == "online" else "文件缺失"
        rows.append(f"- {title} · {state} · {source} · {usage}")
    return ("\n".join(rows) + "\n").encode()


def directory(indexed):
    lines = ["# 素材目录", ""]
    for key, label in MEDIA.items():
        target = f"索引/{label}.md" if key in indexed else f"{label}/"
        lines.append(f"- [{label}]({target})")
    return ("\n".join(lines) + "\n").encode()


def publish(project, category, path, previous, items):
    raw = encode({"format": 1, "project": project.data["id"], "category": category, "items": items})
    prior = json.loads(previous)["items"] if previous is not None else []
    # A personal annotation never blocks revocation, nor grants permission.
    listing = local(project.folder, f"素材/索引/{MEDIA[category]}.md")
    menu = local(project.folder, "素材/目录.md")
    indexed = {k for k, v in MEDIA.items() if local(project.folder, f"素材/索引/{v}.md").exists()}
    project.unchanged()
    if previous != raw:
        save(path, raw, previous=previous)
    kept = []
    for index, expected, rendered in (
        (listing, (_listing(category, prior), _listing(category, prior, legacy=True)), _listing(category, items)),
        (menu, (directory(indexed), directory(indexed | {category})), directory(indexed | {category})),
    ):
        old = index.read_bytes() if index.exists() else None
        if old is not None and old != rendered and old not in expected:
            kept.append(str(index.relative_to(project.folder)))
        elif old != rendered:
            save(index, rendered, previous=old)
    return {"catalog": digest(raw), "items": items, "category": category, "preserved_indexes": kept}


def scan(project: Project, category: str) -> dict:
    folder = local(project.folder, f"素材/{MEDIA[category]}")
    path, previous, items = records(project, category)
    known = {r["file"]: r for r in items if r["status"] == "online"}
    fresh, hashed = {}, 0
    for p in sorted(folder.iterdir() if folder.exists() else []):
        if p.name.startswith(".") or p.suffix.lower() not in SUFFIXES[category]:
            continue
        local(folder, name(p.name))
        if not p.is_file():
            continue
        before = stamp(p)
        old = known.get(p.name)
        if (old and old["stamp"] == before and "container" in (old["probe"] or {})
                and (category != "video" or "audio_tracks" in old["probe"])):
            fresh[p.name] = old
            continue
        hashed += 1
        sha = fingerprint(p)
        try:
            probe = inspect_media(p, category)
        except (OSError, ValueError, subprocess.SubprocessError):
            probe = None
        if stamp(p) != before:
            raise ValueError("扫描期间素材发生变化")
        fresh[p.name] = dict(file=p.name, stamp=before, sha256=sha, probe=probe, status="online")
    old_counts = Counter(r["sha256"] for r in items)
    new_counts = Counter(r["sha256"] for r in fresh.values())
    by_hash = {r["sha256"]: r for r in items if old_counts[r["sha256"]] == 1}
    seen, ambiguous = set(), []
    for filename, info in fresh.items():
        sha = info["sha256"]
        old = known.get(filename)
        if old and old["sha256"] == sha:
            old.update(info)
            seen.add(old["ref"])
            continue
        match = by_hash.get(sha)
        if match and new_counts[sha] == 1:
            match.update(info)
            seen.add(match["ref"])
            continue
        if old_counts[sha]:
            ambiguous.append(filename)
        # A unique relocation keeps its own ID. Replacing one of several
        # identical files advances that file's version without copying rights.
        if old and not (old_counts[old["sha256"]] == 1 and new_counts[old["sha256"]] == 1):
            key = old["ref"].split("@")[0]
            revision = 1 + max(int(r["ref"].split("@")[1]) for r in items if r["ref"].startswith(key + "@"))
        else:
            key, revision = "A" + uuid.uuid4().hex[:12], 1
        item = dict(info, ref=f"{key}@{revision}", grant=None)
        items.append(item)
        seen.add(item["ref"])
    for item in items:
        if item["ref"] not in seen:
            item["status"] = "missing"
    return {**publish(project, category, path, previous, items), "hashed": hashed, "ambiguous": ambiguous}


class Ineligible(ValueError):
    """A known access decision, distinct from a broken or unreadable register."""


def online(items, ref):
    matches = [r for r in items if r["ref"] == ref]
    if len(matches) != 1 or matches[0]["status"] != "online":
        raise Ineligible("本期分区内没有可用的素材引用，请核对分区并刷新目录")
    return matches[0]


def cleared(project: Project, ref: str, category: str = "video", *, use="preview", grant_sha256=None,
            identity_use=False):
    """Check the project register before opening even one byte of a referenced source."""
    path, previous, items = records(project, category)
    row = online(items, ref)
    grant = row.get("grant") or {}
    if (use not in ("preview", "final") or grant.get("use") not in (use, "final")
            or grant.get("project") != project.data["id"] or grant.get("ref") != ref
            or grant.get("category") != category or grant.get("sha256") != row["sha256"]
            or grant.get("kind") not in KINDS or not grant.get("permit")
            or type(grant.get("revision")) is not int or grant["revision"] < 1
            or (grant_sha256 is not None and digest(encode(grant)) != grant_sha256)):
        raise Ineligible("本期素材许可缺失、版本变化或用途不符")
    if project.data.get("arrangement") and not identity_use:
        from . import story

        board = story.parse(project.script_bytes(), document=True)
        if any(r.get(k, {}).get("asset") == ref for r in board["lines"] for k in ("voice", "portrait")):
            raise Ineligible("专用声像需单独核准本句用途")
    return None, row, path, previous, items


def resolve(project: Project, ref: str, category: str = "video", *, use="preview", grant_sha256=None,
            identity_use=False):
    _, row, path, previous, items = cleared(project, ref, category, use=use,
                                            grant_sha256=grant_sha256, identity_use=identity_use)
    return _check_source(project, row, category), row, path, previous, items


def _check_source(project, row, category):
    src = local(project.folder, f"素材/{MEDIA[category]}/{name(row['file'])}")
    if not src.is_file() or src.suffix.lower() not in SUFFIXES[category] or fingerprint(src) != row["sha256"]:
        raise ValueError("素材已离线或内容变化，请刷新并重新核对授权")
    info = row["probe"] or {}
    if (not info or (category == "video" and not (info["size"] and info["duration_ms"]))
            or (category == "audio" and not (info["audio"] and info["duration_ms"] and not info["size"]))
            or (category == "image" and (not info["size"] or info["audio"]))):
        raise ValueError("素材流与分区不符或无法检查，请核对 ffprobe 及文件后重新扫描")
    if info.get("proxy"):
        raise ValueError("不能把预览代理登记为原件")
    return src


def authorize(project: Project, ref: str, catalog: str, kind: str, use: str, permit: str, proof: list,
              category: str = "video", conditions=None):
    path, previous, items = records(project, category)
    if not previous or digest(previous) != catalog:
        raise ValueError("素材登记已变化，请重新核对")
    if conditions is not None:
        if (category != "video" or use == "revoked" or not isinstance(conditions, dict)
                or set(conditions) != {"input", "setup", "sound", "mask"}):
            raise ValueError("需登记同一输入、实验条件、声音及遮蔽方式")
        conditions = {key: name(value) for key, value in conditions.items()}
    if use == "revoked":
        matches = [r for r in items if r["ref"] == ref]
        if len(matches) != 1:
            raise ValueError("未找到指定版本")
        row = matches[0]
    else:
        row = online(items, ref)
        _check_source(project, row, category)
    if not isinstance(proof, list):
        raise ValueError("需要操作区间列表")
    if proof and (kind != "capture" or category != "video" or use == "revoked"):
        raise ValueError("仅可为原始操作录像登记操作区间")
    if proof:
        intervals(proof, row["probe"]["duration_ms"])
    row["grant"] = {"kind": kind, "use": use, "permit": name(permit), "proof": proof,
                    "sha256": row["sha256"], "project": project.data["id"], "ref": ref, "category": category,
                    "revision": (row.get("grant") or {}).get("revision", 0) + 1}
    if conditions:
        row["grant"]["conditions"] = conditions
    return publish(project, category, path, previous, items)
