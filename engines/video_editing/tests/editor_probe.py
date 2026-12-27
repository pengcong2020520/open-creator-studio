"""Run with python3 -B -m engines.video_editing.tests.editor_probe.

Only discover public entry points. All writes use fictitious snapshots in a
fresh temporary directory. No editor, project path or server is accepted.
"""
from __future__ import annotations

import json
import platform
import shutil
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

from engines.video_editing.src.editing import subtitle_lint_and_emit
from engines.video_editing.src.editor_guard import CHECKS, PictureEdit, Snapshot, replace_picture


def native_inventory() -> dict:
    """An executable name is a hint, never evidence of an editor operation."""
    applications = Path("/Applications")
    candidates = {
        "jianying": (("JianyingPro.app", "剪映专业版.app", "CapCut.app"),
                     ("jianying-mcp", "mcp-jianying", "capcut-mcp", "mcp-capcut")),
        "resolve": (("DaVinci Resolve/DaVinci Resolve.app", "DaVinci Resolve.app"),
                    ("davinci-resolve-mcp", "resolve-mcp", "fuscript")),
        "after_effects": (("Adobe After Effects */Adobe After Effects *.app",),
                          ("after-effects-mcp", "ae-mcp", "aerender")),
    }
    editors = {}
    for name, (bundles, commands) in candidates.items():
        editors[name] = {
            "bundle_hint": any(any(applications.glob(pattern)) for pattern in bundles),
            "commands_on_path": [cmd for cmd in commands if shutil.which(cmd)],
            "checks": dict.fromkeys(CHECKS, "untested"),
        }
    return {"system": platform.system(), "macos": platform.mac_ver()[0] or None,
            "connected_by_probe": False, "mode": "plan_only", "editors": editors}


def sample() -> tuple[Snapshot, Snapshot, PictureEdit]:
    """Two saved states of a 30s shotlist, including a changed cut and music level."""
    captions = subtitle_lint_and_emit([
        {"start_s": 4, "end_s": 7, "text": "观察刻度变化"},
        {"start_s": 14, "end_s": 18, "text": "确认最后读数"},
    ])
    if not captions["ok"]:
        raise ValueError("Invalid fixture subtitles")

    def snapshot(revision, cut, gain):
        edges = [0, cut, 13500, 19000, 30000]
        shots = [
            dict(shot_id=f"S{i}", track_id="video", t_start=start / 1000, t_end=end / 1000,
                 duration_sec=(end - start) / 1000, source_id=f"chart-{i}",
                 source_in_ms=0, source_out_ms=end - start, independent=True, replaceable=True)
            for i, (start, end) in enumerate(zip(edges, edges[1:]), 1)
        ]
        shots[1]["transform"] = {"scale_pct": 125, "center": [420, 240]}
        return Snapshot("demo", "sequence", revision, saved=True, complete=True, content={
            "shots": shots, "total_duration_sec": 30, "captions": captions["srt_text"],
            "music": {"source_id": "cue", "gain_db": gain, "fade_in_ms": 700},
            "original_audio": {"source_id": "room", "range_ms": [0, 30000]},
        })

    return (snapshot("rough", 6000, -16), snapshot("manual", 6250, -21),
            PictureEdit("video", "S3", "alternate", 1000, 6500, 13500, 19000))


class FixtureEditor:
    """File-backed adapter double. Each reservation and result is created once."""

    runtime = ("fixture", "1", "json-1", "offline")

    def __init__(self, root: Path):
        self.root = root
        self.writes = 0

    def save(self, name: str, snapshot: Snapshot):
        with (self.root / name).open("x", encoding="utf-8") as handle:
            json.dump(asdict(snapshot), handle, allow_nan=False)

    def read_original(self):
        return Snapshot(**json.loads((self.root / "original").read_text(encoding="utf-8")))

    def fork_once(self, key, base):
        if self.read_original() != base:
            raise ValueError("revision_changed")
        try:
            self.save(key, replace(base, project_id=key, isolated=True))
        except FileExistsError:
            return False
        return True

    def reopen_copy(self, key):
        result = self.root / (key + ".result")
        path = result if result.exists() else self.root / key
        return Snapshot(**json.loads(path.read_text(encoding="utf-8")))

    def replace_on_copy(self, key, before, edit):
        copy = self.reopen_copy(key)
        if copy != before or not copy.isolated or copy.project_id != key:
            raise ValueError("copy_changed")
        target = next(s for s in copy.content["shots"] if s["shot_id"] == edit.shot_id)
        target.update(source_id=edit.source_id, source_in_ms=edit.source_in_ms,
                      source_out_ms=edit.source_out_ms)
        self.save(key + ".result", replace(copy, revision="candidate"))
        self.writes += 1


# These assertions apply exclusively to the software fixture.
FIXTURE_CHECKS = {name: "verified" for name in (
    "save_reopen", "read_latest", "copy", "rollback", "replace_picture", "duration_conflict", "resume",
)}


def run_fixture() -> dict:
    rough, base, edit = sample()
    with tempfile.TemporaryDirectory() as tmp:
        editor = FixtureEditor(Path(tmp))
        editor.save("original", base)

        def attempt(snapshot, change):
            return replace_picture(snapshot, change, editor, tested=FixtureEditor.runtime, checks=FIXTURE_CHECKS)

        applied = attempt(base, edit)
        if applied["status"] != "verified_copy":
            raise RuntimeError("Unexpected fixture rejection")
        copy = editor.reopen_copy(applied["copy_id"])
        old_shots, new_shots = base.content["shots"], copy.content["shots"]
        return {
            "no_editor": replace_picture(base, edit),
            "stale": attempt(rough, edit)["reason"],
            "different_length": attempt(base, replace(edit, source_out_ms=6600))["reason"],
            "equal_length": applied["status"],
            "replay": attempt(base, edit)["status"],
            "picture_writes": editor.writes,
            "rollback_reopened": editor.read_original() == base,
            "cut_s": [s.content["shots"][0]["t_end"] for s in (rough, base, copy)],
            "music_db": [s.content["music"]["gain_db"] for s in (rough, base, copy)],
            "changed_shots": [s["shot_id"] for s, t in zip(old_shots, new_shots, strict=True) if s != t],
            "unchanged": {
                "captions": base.content["captions"] == copy.content["captions"],
                "zoom": old_shots[1]["transform"] == new_shots[1]["transform"],
                "music": base.content["music"] == copy.content["music"],
                "original_audio": base.content["original_audio"] == copy.content["original_audio"],
            },
        }


if __name__ == "__main__":
    print(json.dumps({"native": native_inventory(), "offline_fixture": run_fixture()}, indent=2))
