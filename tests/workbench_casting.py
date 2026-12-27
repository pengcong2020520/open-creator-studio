"""Exercise the installed-style launcher with a new episode, anonymous WAVs and a test grid."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from engines.profile_coach.src.transactions import directory_lock
from engines.workbench import casting, storage, voice
from tests.workbench_voice import signal


class Practice:
    """Only owner permissions for this fresh synthetic workspace are written outside the CLI."""

    def __init__(self, temp, *, say=False):
        self.initialize(temp, "读音对照")
        for stem, length, hz in [("one", 1000, 340), ("two", 1200, 450), ("three", 1000, 560),
                                 ("longer", 1600, 670)]:
            signal(self.folder / f"素材/声音/{stem}.wav", length, hz)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=160x96:rate=25:duration=4", "-c:v", "libx264",
                        self.folder / "素材/视频/pattern.mp4"], env=self.env, timeout=30, check=True)
        self.register()
        self.draft(say)

    def initialize(self, temp, title):
        self.temp = temp.resolve()
        self.root = self.temp / "工作台"
        if self.root.exists():
            raise ValueError("练习需要新的临时目录")
        self.env = {"HOME": str(self.temp), "TMPDIR": str(self.temp), "PATH": os.environ["PATH"],
                    "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
        self.key = self.base = None
        self.events = {}
        self.cli("init", "init")
        first = self.cli("new", "create", "--title", title, "--platform", "youtube")
        self.key, self.folder = first["id"], self.root / first["directory"]
        self.refs = {}

    def register(self):
        for category in ("audio", "video"):
            index = self.cli(category, "scan", "--category", category)
            for row in index["items"]:
                stem = Path(row["file"]).stem
                self.refs[stem] = row["ref"]
                index = self.cli("grant-" + stem, "grant", "--category", category, "--catalog", index["catalog"],
                                 "--asset", row["ref"], "--kind", "generated", "--use", "final",
                                 "--permit", "practice-local")

    def draft(self, say):
        self.board = {"format": 1, "goal": "对照词语在不同句子的发音", "audience": "试音者", "stance": "依语义判断",
                      "opening": "从短句开始", "tone": "自然", "style": "保留停顿", "suspense": None,
                      "reveal": None, "recommendation": "只比较有歧义的一句", "tradeoff": "相邻句需连听",
                      "lines": []}
        for n, (stem, text, span) in enumerate([("one", "行云流水。", [0, 1000]),
                                                ("two", "这个项目叫行云。", [1100, 2300]),
                                                ("three", "现在听听区别。", [2450, 3450])], 1):
            spec = ({"backend": "say", "identity": "Tingting", "rate": 175} if say else
                    {"backend": "wav", "identity": "signal", "asset": self.refs[stem]})
            self.board["lines"].append({"id": f"S{n}-L1", "origin": "trial", "text": text, "audio": "voice",
                                        "sound": "保留尾音", "visual": "使用测试图", "evidence": [],
                                        "output_ms": span, "voice": {**spec, "permit": f"take-{n}@1"}})
        self.mid = self.board["lines"][1]
        self.mid["consumers"] = ["captions@1", "action@1"]
        if not say:
            self.mid["portrait"] = {"backend": "clip", "asset": self.refs["pattern"], "identity": "grid",
                                    "permit": "pattern@1", "intent": "方形构图", "layout": "square",
                                    "source_ms": [400, 1600]}
        self.cli("draft", "compose", payload=self.board)

    def cli(self, event, action, *args, ok=True, payload=None, base=None):
        cmd = [storage.REPO / "scripts/ocs", "workbench", action, "--root", self.root, *args]
        if self.key:
            cmd.extend(["--id", self.key])
            if action not in ("status", "scan", "grant", "brief"):
                cmd.extend(["--base", base or self.base])
        proc = subprocess.run(cmd, input=storage.encode(payload) if payload else b"", env=self.env,
                              cwd=self.temp, capture_output=True, timeout=300 if action in ("final", "repair") else 90)
        row = json.loads(proc.stdout)
        if (row["ok"] is not ok or proc.returncode != (0 if ok else 1)
                or str(self.temp) in proc.stdout.decode()):
            raise AssertionError((event, row, proc.stderr))
        if ok and row.get("base"):
            self.base = row["base"]
        self.events[event] = row
        return row

    def take(self, event, op="sentence", key="S2-L1", audio=None, **kwargs):
        return self.cli(event, "voice", op, "--line", key, *(["--audio", audio] if audio else []), **kwargs)

    def project(self):
        return storage.Project(self.root, self.key, self.base)

    def permit(self, key="S2-L1", purpose="voice", **changes):
        with directory_lock(self.folder):
            project = self.project()
            view = casting.confirmed_view(project, key, appearance=purpose == "portrait")
            line = next(r for r in view["sentences"] if r["sentence_id"] == key)
            ref = line[purpose]["permit"]
            audio = project.data.get("voice", {}).get(key)
            scope = voice.scope(project, line, purpose, audio)
            if scope["identity"] not in ("signal", "grid", "Tingting"):
                raise ValueError("仅限无身份练习")
            now = int(time.time())
            raw = storage.encode({"format": 1, "ref": ref, "scope": scope, "state": "active",
                                  "valid_from": now - 1, "expires": now + 3600, **changes})
            path = storage.local(self.root, f"档案/许可/{ref}.json")
            storage.save(path, raw, previous=path.read_bytes() if path.exists() else None)
            return path


def exercise(temp, *, say=False):
    p = Practice(temp, say=say)
    p.take("unconfirmed", ok=False)
    keys = [line["id"] for line in p.board["lines"]]
    p.cli("approval", "approve", "--scope", "both", "--lines", *keys)
    p.take("missing", ok=False)
    p.permit(expires=int(time.time()))
    p.take("expired", ok=False)
    before = {}
    for key in keys:
        p.permit(key)
        before[key] = p.take(key, key=key)["artifact"]
    old = before["S2-L1"]["ref"]
    p.take("retry", audio=old)
    if not say:
        p.take("no_clip_permit", "portrait", audio=old, ok=False)
        p.permit(purpose="portrait")
        p.take("clip", "portrait", audio=old)
        p.take("checked_clip", "check-portrait", audio=old)
        p.cli("edit", "handoff", "--use", "edit", "--lines", "S2-L1")
        p.permit(purpose="portrait", state="revoked")
        p.take("revoked", "check-portrait", audio=old, ok=False)
    p.mid["lexicon"] = {"ref": "reading@1", "polyphones": [{"phrase": "行云", "tts_replace": "航云"}]}
    p.mid["voice"]["permit"] = "take-2@2"
    if not say:
        p.mid["voice"]["asset"] = p.refs["longer"]
    change = p.cli("proposal", "compose", "--check", payload=p.board)
    p.cli("replacement", "compose", "--accept", change["decision"]["accept"], payload=p.board)
    p.take("prior_choice", "check", audio=old, ok=False)
    p.cli("one_line", "approve", "--scope", "both", "--lines", "S2-L1")
    p.permit()
    p.take("stale", "check", audio=old, ok=False)
    take = p.take("new_take")
    ref = take["artifact"]["ref"]
    p.take("old_ref", "check", audio=old, ok=False)
    checked = p.take("checked", "check", audio=ref)
    if not say:
        p.take("wrong_audio", "check-portrait", audio=ref, ok=False)
    p.cli("reopen", "status", "--line", "S2-L1")
    p.cli("handoff", "handoff", "--use", "edit", "--lines", "S2-L1")
    p.cli("cannot_package", "package", ok=False)
    neighbours = []
    for key in (keys[0], keys[2]):
        same = p.take("neighbour_" + key, "check", key=key, audio=before[key]["ref"])["artifact"]
        if same != before[key] or storage.fingerprint(p.folder / same["file"]) != before[key]["sha256"]:
            raise AssertionError("相邻句发生变化")
        neighbours.append(key)
    if (take["artifact"]["sha256"] == before["S2-L1"]["sha256"] or checked["artifact"] != take["artifact"]
            or take["review"]["state"] != "pending" or take["alignment"]["words"]
            or any((p.folder / name).exists() for name in ("预览", "交付"))):
        raise AssertionError("补音结果或停止边界不符")
    storage.save(p.temp / "events.json", storage.encode(p.events))
    storage.save(p.temp / "to-repairs.json", storage.encode(checked))
    return {"ok": True, "project": p.key, "base": p.base, "folder": str(p.folder.relative_to(temp)),
            "audio": ref, "neighbours": neighbours, "delta_ms": checked["repair"]["delta_ms"],
            "stop": take["stop"], "review": take["review"]["state"], "calls": len(p.events)}


def main():
    parser = argparse.ArgumentParser(description="用新工作台、独立练习许可和合成信号核对补音路径")
    parser.add_argument("--keep", action="store_true", help="保留练习工作台和 events.json")
    parser.add_argument("--say", action="store_true", help="使用本机已安装的通用中文声线")
    args = parser.parse_args()
    temp = Path(tempfile.mkdtemp(prefix="ocs-casting-")).resolve()
    try:
        report = exercise(temp, say=args.say)
        if args.keep:
            report["directory"] = str(temp)
        print(json.dumps(report, ensure_ascii=False))
    finally:
        if not args.keep:
            shutil.rmtree(temp)


if __name__ == "__main__":
    main()
