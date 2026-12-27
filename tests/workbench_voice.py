"""Reproducible anonymous fixtures. No project, permit or media paths accepted from outside."""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from engines.profile_coach.src.transactions import directory_lock
from engines.voice_tts.src import audio_ops
from engines.workbench import assets, edit, storage, voice


def signal(path, duration_ms, frequency):
    # A test pulse with an audible release, not an attempt to imitate a person's voice.
    hz = 24000
    length = hz * duration_ms // 1000
    samples = [0.22 * math.sin(2 * math.pi * frequency * i / hz)
               * max(0, min(1, i / 240, (length - 2400 - i) / 2400)) for i in range(length)]
    audio_ops.write_wav_mono(path, audio_ops.repair_tail_with_room_tone(samples, hz), hz)


class Example:
    def __init__(self, temp):
        self.root = temp.resolve() / "练习台"
        if self.root.exists():
            raise ValueError("练习只在全新的工作台中创建许可")
        self.env = {"HOME": str(temp), "TMPDIR": str(temp), "PATH": os.environ["PATH"], "PYTHONUTF8": "1"}
        storage.initialize(self.root)
        info = storage.create(self.root, "匿名信号", "sample", "本地练习", None)
        self.key, self.folder = info["id"], self.root / info["directory"]
        for stem, ms, frequency in [("first", 1000, 300), ("middle", 1200, 400), ("last", 1000, 500),
                                    ("changed", 1200, 600), ("longer", 1600, 700)]:
            signal(self.folder / f"素材/声音/{stem}.wav", ms, frequency)
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                        "testsrc2=size=160x96:rate=25:duration=5", "-f", "lavfi", "-i", "sine=d=5",
                        "-map", "0:v", "-c:v", "libx264", self.folder / "素材/视频/grid.mp4",
                        "-map", "0:v", "-map", "1:a", "-c:v", "mpeg4", "-c:a", "pcm_s16le",
                        self.folder / "素材/视频/main.mov"], env=self.env, check=True, timeout=30)
        self.refs = {}
        with directory_lock(self.folder):
            p = self.project()
            for category in ("video", "audio"):
                index = assets.scan(p, category)
                for row in index["items"]:
                    self.refs[Path(row["file"]).stem] = row["ref"]
                    index = assets.authorize(p, row["ref"], index["catalog"], "generated", "final",
                                             "anonymous-signal", [], category)
            # The P1 document adapter needs an actual original soundtrack. The portrait grid stays silent.
            edit.plan(p, self.refs["main"], [[0, 5000]], [], [])
        self.lines = []
        for i, (stem, text, span) in enumerate([("first", "先打开行云。", [0, 1000]),
                                                ("middle", "再看行云的结果。", [1100, 2300]),
                                                ("last", "最后核对。", [2450, 3450])], 1):
            self.lines.append({"segment_id": f"S{i}", "sentence_id": f"S{i}-L1", "output_ms": span,
                               "display_text": text, "spoken_text": text,
                               "voice": {"backend": "wav", "asset": self.refs[stem],
                                         "identity": "pulse", "permit": f"speech-{i}@1"},
                               "portrait": {"backend": "clip", "asset": self.refs["grid"],
                                            "source_ms": [400, 400 + span[1] - span[0]], "layout": "square",
                                            "intent": "核对构图与连续性", "identity": "grid",
                                            "permit": f"visual-{i}@1"}})
        self.middle = self.lines[1]
        self.middle["consumers"] = ["caption@1", "click@1"]
        self.revision = 0
        self.confirm()

    def project(self):
        return storage.Project(self.root, self.key)

    def confirm(self):
        self.revision += 1
        self.view = {"project": self.key, "ref": f"B@{self.revision}", "sentences": self.lines}
        with directory_lock(self.folder):
            p = self.project()
            p.body = "\n## 编排\n~~~json\n" + storage.encode(self.view).decode() + "~~~\n"
            p.commit(reason="test-script", confirmed=None)
            edit.confirm(self.project())

    def permit(self, line, purpose="voice", **changes):
        """Test-only owner records for this freshly created workbench and its generated signals."""
        project = self.project()
        ref = line[purpose]["permit"]
        path = storage.local(self.root, f"档案/许可/{storage.name(ref)}.json")
        audio = project.data.get("voice", {}).get(line["sentence_id"])
        record = {"format": 1, "ref": ref, "scope": voice.scope(project, line, purpose, audio),
                  "state": "active", "valid_from": int(time.time()) - 1, "expires": int(time.time()) + 3600}
        raw = storage.encode({**record, **changes})
        storage.save(path, raw, previous=path.read_bytes() if path.exists() else None)
        return path

    def cli(self, action, line, audio=None, *, ok=True, base=None):
        cmd = [sys.executable, "-B", "-m", "engines.workbench.voice", action, "--root", self.root,
               "--id", self.key, "--base", base or self.project().base, "--line", line["sentence_id"]]
        if audio:
            cmd += ["--audio", audio]
        proc = subprocess.run(cmd, cwd=storage.REPO, env=self.env, capture_output=True, timeout=120, text=True)
        result = json.loads(proc.stdout)
        if result["ok"] is not ok or proc.returncode != (0 if ok else 1) or str(self.root) in proc.stdout:
            raise AssertionError((action, proc.stdout, proc.stderr))
        return result

    def hashes(self):
        paths = {key: self.folder / row["file"] for key, row in self.project().data["voice"].items()}
        return audio_ops.sha256_file_map(paths)


def exercise(temp, *, say=False):
    sample = Example(temp)
    line, key = sample.middle, sample.middle["sentence_id"]
    events = {"no_permit": sample.cli("sentence", line, ok=False)}
    for row in sample.lines:
        sample.permit(row)
        events[row["sentence_id"]] = sample.cli("sentence", row)
    before = sample.hashes()
    audio = events[key]["artifact"]["ref"]
    events["cached"] = sample.cli("sentence", line)
    events["voice_only"] = sample.cli("portrait", line, audio, ok=False)
    sample.permit(line, "portrait")
    events["clip"] = sample.cli("portrait", line, audio)
    other = sample.lines[0]
    events["other_segment"] = sample.cli("portrait", other, events[other["sentence_id"]]["artifact"]["ref"], ok=False)
    sample.permit(line, "portrait", state="revoked")
    events["revoked"] = sample.cli("check-portrait", line, audio, ok=False)
    sample.permit(line, "portrait", expires=int(time.time()))
    events["expired"] = sample.cli("portrait", line, audio, ok=False)
    line["lexicon"] = {"ref": "reading@1", "polyphones": [{"phrase": "行云", "tts_replace": "航云"}]}
    for revision, stem in enumerate(("changed", "longer"), 2):
        line["voice"].update(asset=sample.refs[stem], permit=f"speech-2@{revision}")
        sample.confirm()
        sample.permit(line)
        events[stem] = sample.cli("sentence", line)
        hashes = sample.hashes()
        check = audio_ops.verify_untouched_beats_sha256(before, hashes, [key])
        if not check["ok"] or hashes[key] == before[key]:
            raise AssertionError("Unexpected sentence drift")
        events[stem + "_hashes"] = {"before": before, "after": hashes, "check": check}
    if say:
        reading = line.pop("lexicon")
        for n, row in enumerate(sample.lines, 1):
            row["voice"] = {"backend": "say", "identity": "Tingting", "rate": 170, "permit": f"generic-{n}@1"}
        sample.confirm()
        for row in sample.lines:
            sample.permit(row)
            label = "spoken" if row is line else "spoken-" + row["sentence_id"]
            events[label] = sample.cli("sentence", row)
        spoken = sample.hashes()
        line["lexicon"] = reading
        line["voice"]["permit"] = "generic-2@2"
        sample.confirm()
        sample.permit(line)
        events["corrected"] = sample.cli("sentence", line)
        updated = sample.hashes()
        check = audio_ops.verify_untouched_beats_sha256(spoken, updated, [key])
        if not check["ok"] or spoken[key] == updated[key]:
            raise AssertionError("Unexpected generic voice drift")
        events["generic_hashes"] = {"before": spoken, "after": updated, "check": check}
    storage.save(temp / "events.json", storage.encode(events))
    return {"ok": True, "project": sample.key, "base": sample.project().base,
            "folder": str(sample.folder.relative_to(temp)), "signals": "pulses", "generic_voice": say,
            "neighbours": events["longer_hashes"]["check"]["checked_untouched_count"],
            "delta_ms": events["longer"]["repair"]["delta_ms"], "clip": events["clip"]["artifact"]["file"],
            "review": "pending"}


def main():
    parser = argparse.ArgumentParser(description="临时工作台练习，短音与测试图。")
    parser.add_argument("--say", action="store_true", help="附加本机通用中文语音实测")
    parser.add_argument("--keep", action="store_true", help="保留临时目录与 events.json")
    args = parser.parse_args()
    temp = Path(tempfile.mkdtemp(prefix="ocs-voice-")).resolve()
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
