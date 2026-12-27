"""Disposable, CLI-only experiment. Uses test pulses, no hosted model, work history or network."""
from __future__ import annotations

import argparse
from array import array
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile

from engines.workbench import techniques
from engines.workbench.storage import encode, fingerprint
from tests.workbench_fixture import ROOT
from tests.workbench_story import make_pair, measure


def signal_clips(folder):
    # Two equal outlines. On one holdout only the second pulse has a gap.
    grid = ("color=white:s=320x180:r=25:d=3,"
            "drawbox=x=24:y=60:w=90:h=60:c=gray:t=3,drawbox=x=206:y=60:w=90:h=60:c=gray:t=3")
    for file, image, sound in [
        ("pulses", grid, "between(t,0.5,0.8)+between(t,1.5,1.6)+between(t,1.7,1.8)"),
        ("button", grid + ",drawbox=x=210:y=64:w=82:h=52:c=blue:t=fill:enable='gte(t,1.16)'",
         "between(t,1.16,1.22)"),
    ]:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", image,
                        "-f", "lavfi", "-i", "sine=f=610:r=48000:d=3", "-af", f"volume=0:enable='not({sound})'",
                        "-c:v", "mpeg4", "-c:a", "pcm_s16le", folder / (file + ".mov")], check=True, timeout=30)


def decode(path, *args):
    return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", path, *args, "pipe:1"], timeout=30)


def pulse_windows(path):
    pcm = array("h", decode(path, "-vn", "-ac", "1", "-ar", "48000", "-f", "s16le"))
    # Independent 10 ms blocks. Recover the two visible edges of the dropout from decoded samples.
    loud = [max(map(abs, pcm[i:i+480])) > 100 for i in range(0, len(pcm), 480)]
    assert len(loud) == 300
    starts = [i*10 for i, v in enumerate(loud) if v and (not i or not loud[i-1])]
    ends = [i*10 for i, v in enumerate(loud) if not v and i and loud[i-1]]
    return list(map(list, zip(starts, ends, strict=True)))


def button_action(path):
    raw = decode(path, "-an", "-pix_fmt", "gray", "-f", "rawvideo")
    return 40*next(i for i, v in enumerate(raw[90*320 + 250::320*180]) if v < 150)


def stamp(folder):
    return {str(p.relative_to(folder)): (p.stat().st_mtime_ns, fingerprint(p))
            for p in folder.rglob("*") if p.is_file()}


def before_expiry():
    return (datetime.now(timezone.utc)+timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Lab:
    def __init__(self, temp, *, title="提示时点练习"):
        self.temp = temp
        self.root = temp / "实验工作台"
        self.events = []
        self.env = {"PATH": os.environ["PATH"], "HOME": str(temp), "TMPDIR": str(temp), "PYTHONUTF8": "1"}
        self.call("init")
        data = self.call("create", "--title", title, "--platform", "youtube")
        self.project = ("--id", data["id"], "--base", data["base"])
        self.folder = self.root / data["directory"]
        self.until = before_expiry()

    def call(self, *args, ok=True):
        prefix = 2 if args[0] in ("learn", "library", "profile", "insights", "gallery", "techniques") else 1
        proc = subprocess.run([ROOT / "scripts/ocs", "workbench", *args[:prefix],
                               "--root", self.root, *args[prefix:]], cwd=self.temp, env=self.env,
                              text=True, capture_output=True, timeout=240 if args[0] in ("techniques", "gallery") else 45)
        result = json.loads(proc.stdout)
        if result.get("ok") is not ok or proc.returncode != int(not ok):
            raise AssertionError((args[:2], result, proc.stderr))
        assert str(self.temp) not in proc.stdout
        self.events.append({"call": args, "result": result})
        return result

    def link(self, kind, label, window, *args, summary="本地练习"):
        current = self.call("library", "list", "--kind", kind)
        span = ("--source-ms", json.dumps(window)) if window is not None else ()
        return self.call("library", "link", "--kind", kind, "--name", label, "--summary", summary,
                         "--catalog", current["catalog"], *span, *args)["card"]

    def prepare(self):
        path = self.folder / "素材/视频"
        history = make_pair(path)[1]
        signal_clips(path)
        index = self.call("scan", "--id", self.project[1])
        self.cards = {}
        for key, label, kind, section in (("signal-2", "双灯", "work", [1000, 3500]),
                                          ("pulses", "检测信号", "video", [0, 3000]),
                                          ("button", "状态操作示意", "video", [0, 3000])):
            ref = next(item["ref"] for item in index["items"] if item["file"] == key + ".mov")
            index = self.call("grant", "--id", self.project[1], "--asset", ref, "--catalog", index["catalog"],
                              "--kind", "generated", "--use", "preview", "--permit", "local-signal-only")
            self.cards[key] = self.link(kind, label, section, *self.project, "--asset", ref)
        self.cards["reference"] = self.link("reference", "外部出处格式练习", [600, 1200],
                                            "--url", "https://example.org/notes")
        self.measured = {"video_ms": measure(history)[0]["onsets_ms"],
                         "pulses": pulse_windows(path / "pulses.mov"), "action_ms": button_action(path / "button.mov")}

    def request(self, keys, access, **options):
        sources = [dict(kind=c["kind"], ref=c["ref"], source_ms=c["source_ms"], access=access)
                   for c in (self.cards[k] for k in keys)]
        return {"permit": "local-test", "roles": ["director", "editor"], "sources": sources,
                "until": self.until, "budget_ms": 45000, **options}

    def grant(self, mode, request):
        args = ("learn", "enable", "--mode", mode, "--request", json.dumps(request))
        preview = self.call(*args)
        assert preview["writes"] == [] and preview["status"] == "needs_confirmation"
        return self.call(*args, "--confirm", preview["confirm"])

    def decide(self, ref, choice, reason):
        cmd = ("learn", "decide", "--ref", ref, "--choice", choice, "--reason", reason)
        preview = self.call(*cmd)
        return self.call(*cmd, "--confirm", preview["confirm"])

    def run(self, mode, key, role, **values):
        card = self.cards[key]
        request = dict(kind=card["kind"], ref=card["ref"], role=role, **values)
        return ("learn", "run", "--mode", mode, "--idle", "--request", json.dumps(request, ensure_ascii=False))


def exercise(lab):
    switches = lab.call("learn", "status")
    assert all(v["status"] == "disabled" for v in switches["modes"].values())
    lab.prepare()
    before = stamp(lab.folder)
    facts = lab.measured
    assert facts["video_ms"] == [2000, 2500] and facts["action_ms"] == 1160 and len(facts["pulses"]) == 3
    lab.grant("history", lab.request(["signal-2"], "video"))
    story = lab.call(*lab.run("history", "signal-2", "director", observation="两个方块先后变色，相隔半秒",
                              point="先请观众判断哪一侧滞后，再说明如何定位差异",
                              variable="解释出现的顺序", counterexample="初次接触操作的人需要先知道入口"))
    cut = lab.run("history", "signal-2", "editor", observation="第二个方块变色前画面还不能证明差距",
                  point="完整保留两次事件，答案标记等第二次结束再出现",
                  variable="答案标记起点", counterexample="若标记用于指路，事后才标会错过操作")
    idea = lab.call(*cut)
    assert lab.call(*cut)["status"] == "reused" and story["ref"] != idea["ref"]
    assert "audio" not in idea["evidence"]
    lab.grant("external", lab.request(["reference"], "notes"))
    citation = lab.call(*lab.run("external", "reference", "director", observation="只核对出处登记，未观看",
                                 point="把对照前提放在问题旁", variable="前提位置",
                                 counterexample="已经说明且没有歧义时省去"))
    assert citation["evidence"] == {"access": "notes"}
    permission = lab.request(["pulses", "button"], "both")
    method, = techniques.list_cards(query="T04")
    for source, check in zip(permission["sources"], ("两串信号都能完整听到，测试能否先听出中断",
                                                     "操作前需要指向按钮，验证延后标记会否错过动作"), strict=True):
        source.update(technique=method["ref"], conditions=check)
    lab.grant("experiment", permission)
    trials = {}
    for key, later, observation, issue in [
        ("pulses", 2000, "第二串信号中间有一次中断", "原版在播放前就标出了右侧"),
        ("button", 1680, "右侧控件在一秒一六时改变状态", "试版提示晚于状态变化，失去指引作用"),
    ]:
        command = lab.run("experiment", key, "editor", parent=idea["ref"], observation=observation,
                          counterexample=issue, variable="同一标记开始的时点",
                          cue={"original_ms": 240, "variant_ms": later, "end_ms": 2520, "box": [210, 40, 82, 10]})
        result = lab.call(*command)
        assert result["status"] == "candidate" and result["evidence"]["same_audio"] is True
        assert lab.call(*command)["status"] == "reused"
        for obj in result["evidence"]["clips"].values():
            path = lab.root / "实验/候选" / result["ref"] / obj["file"]
            assert fingerprint(path) == obj["sha256"]
            if key == "pulses":
                assert pulse_windows(path) == facts["pulses"]
            else:
                assert button_action(path) == facts["action_ms"]
        trials[key] = result
    # Decisions in this disposable fixture simulate the creator choosing a scope. No real preference.
    selected = trials["pulses"]["ref"]
    lab.call("status", "--id", lab.project[1], "--reference", selected, ok=False)
    lab.decide(selected, "variant", "仅在能先比较两段完整测试信号时参考")
    lab.decide(trials["button"]["ref"], "original", "标记要赶在操作前出现，保留原版")
    reference = lab.call("status", "--id", lab.project[1], "--reference", selected)["reference"]
    profile = lab.call("profile", "read", *lab.project, "--scene", "练习", "--reference", selected)
    assert profile["reference"] == reference and not profile["effective"]
    assert before == stamp(lab.folder) and not (lab.root / "档案/个人DNA.json").exists()
    return {"decisions": "simulation_only", "facts": facts, "trials": trials, "until": lab.until,
            "project_unchanged": True, "calls": len(lab.events)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="留在本机临时目录供复核")
    if parser.parse_args().keep:
        temp = Path(tempfile.mkdtemp(prefix="ocs-learning-"))
        example = Lab(temp)
        report = exercise(example)
        (temp / "events.json").write_bytes(encode(example.events))
        (temp / "report.json").write_bytes(encode(report))
        print(temp)
    else:
        with tempfile.TemporaryDirectory() as folder:
            report = exercise(Lab(Path(folder)))
    print(json.dumps(report, ensure_ascii=False))
