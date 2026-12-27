"""Build a full-size, unreviewed master twice with a controlled local cut. No user inputs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from engines.video_editing.src import repair_media as media
from engines.workbench import storage
from tests.workbench_casting import Practice


class Revision(Practice):
    def __init__(self, temp):
        self.initialize(temp, "两次提示")
        self.ff("-f", "lavfi", "-i", "color=white:s=1024x576:r=25:d=8,drawbox=x=60:y=88:w=80:h=80:"
                "c=blue:t=fill:enable='between(t,2.1,2.8)'", "-f", "lavfi", "-i",
                "aevalsrc='0.2*sin(2*PI*360*t)*between(t,0.95,1.85)+0.2*sin(2*PI*710*t)*between(t,2.1,2.8)"
                "+0.15*sin(2*PI*620*t)*between(t,6.1,6.4)':s=48000:d=8", "-c:v", "libx264", "-bf", "0",
                "-c:a", "pcm_s16le", self.folder / "素材/视频/base.mov")
        for stem, length, hz in [("first", 1, 460), ("new", 1.4, 760)]:
            self.ff("-f", "lavfi", "-i",
                    f"aevalsrc='0.2*sin(2*PI*{hz}*t)*between(t,0.05,{length-0.05})':s=48000:d={length}",
                    self.folder / f"素材/声音/{stem}.wav")
        self.picture()
        self.register()
        rule = json.dumps({"topic": "呈现", "scope": ["演示"], "value": "整屏呈现"})
        proposal = self.cli("choice", "decide", "--rule", rule)
        self.cli("selected", "decide", "--rule", rule, "--confirm", proposal["confirm"])
        self.board = {"format": 1, "goal": "检查提示音和指示灯", "audience": "第一次校准播放设备的人",
                      "opening": "先听，再看", "stance": "分开比较信号", "tone": "自然", "style": "全屏连续播放",
                      "suspense": None, "reveal": None, "recommendation": "缩短说明", "tradeoff": "需重听连接处",
                      "lines": [
                          {"id": "S1-L1", "output_ms": [900, 1900], "on_camera": False, "pause_ms": 150,
                           "origin": "trial", "audio": "voice", "text": "先听这一声", "visual": "保留白底",
                           "sound": "句尾留空", "evidence": [], "voice": {"backend": "wav", "identity": "signal",
                           "permit": "signal@1", "asset": self.refs["first"]}},
                          {"id": "S1-L2", "output_ms": [2050, 2850], "on_camera": False, "movable": True,
                           "origin": "trial", "audio": "original", "text": "再听后一声", "visual": "提示亮起",
                           "sound": "保留提示音", "evidence": []},
                          {"id": "S2-L1", "output_ms": [5800, 6800], "on_camera": False, "origin": "trial",
                           "audio": "original", "text": "留意画面细节", "visual": "换整屏插图",
                           "sound": "保留原有声音", "evidence": []}]}
        self.cli("draft", "compose", "--scene", "演示", "--topic", "呈现", payload=self.board)
        self.cli("approve", "approve", "--scope", "both", "--lines", "S1-L1")
        self.cli("approve_edit", "approve", "--scope", "edit", "--lines", "S1-L2", "S2-L1")
        self.permit("S1-L1")
        self.take("old_audio", key="S1-L1")
        self.repair("no_timeline", "take", line_id="S1-L1", ok=False)
        for index, cut in enumerate((4200, 4000)):
            self.cli(f"cut{index}", "plan", "--asset", self.refs["base"], "--repair-base",
                     "--segments", json.dumps([[0, cut], [cut, 8000]]), "--action-points-ms", "[6100]")
        opened = self.cli("preview", "preview")
        self.cli("no_candidate", "confirm", ok=False)
        self.shots = json.loads((self.folder / opened["plan"]["file"]).read_bytes())["shots"]
        self.repair("prepared", "prepare")
        self.cli("not_installed", "confirm", ok=False)

    def ff(self, *args):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", *args], env=self.env,
                       check=True, timeout=60)

    def picture(self):
        self.ff("-f", "lavfi", "-i", "color=teal:s=1024x576:r=25:d=8", "-an", "-c:v", "libx264",
                "-bf", "0", self.folder / "素材/视频/insert.mp4")

    def repair(self, event, op, *, accept=None, ok=True, **request):
        extra = ["--accept", accept] if accept else []
        return self.cli(event, "repair", "--request", json.dumps({"op": op, **request}), *extra, ok=ok)

    def install(self, event):
        args = dict(line_id="S1-L1")
        proposal = self.repair(event + "_proposed", "take", **args)
        return self.repair(event, "take", accept=proposal["accept"], **args)

    def first_version(self):
        self.install("first_take")
        self.repair("caption", "caption", line_id="S2-L1", caption="看细节")
        script = (self.folder / storage.SCRIPT).read_bytes()
        self.repair("picture", "picture", shot_id=self.shots[1]["shot_id"], asset=self.refs["insert"],
                    source_ms=[4000, 8000], reason="用同长插入画面，保留已核对的声音")
        if (self.folder / storage.SCRIPT).read_bytes() != script:
            raise AssertionError("换画改变了编排")
        self.cli("confirm1", "confirm")
        return self.cli("first_master", "final")

    def replace(self):
        self.board["lines"][0].update(text="听第一声的尾音", voice={"backend": "wav", "identity": "signal",
                                                          "asset": self.refs["new"], "permit": "signal@2"})
        choice = self.cli("revise", "compose", "--check", payload=self.board)
        self.cli("rewrite", "compose", "--accept", choice["decision"]["accept"], payload=self.board)
        self.cli("changed", "approve", "--scope", "both", "--lines", "S1-L1")
        self.permit("S1-L1")
        return self.take("longer", key="S1-L1")


def exercise(p):
    first = p.first_version()
    old = p.folder / first["delivery"]["file"]
    p.replace()
    p.cli("stale", "final", ok=False)
    applied = p.install("second_take")
    again = p.repair("repeat", "take", line_id="S1-L1")
    p.cli("confirm2", "confirm")
    final = p.cli("second_master", "final")
    latest = p.cli("retry", "final")
    state = p.cli("reopen", "status", "--line", "S1-L1")
    if (again["status"] != "reused" or again["moves"] or again["base"] != applied["base"]
            or latest["status"] != "reused" or latest["base"] != final["base"]
            or state["delivery"]["review"]["state"] != "pending" or state["ready_for_delivery"]):
        raise AssertionError("重复应用或审片状态异常")
    new = p.folder / state["delivery"]["file"]
    if new == old or storage.fingerprint(old) != first["delivery"]["sha256"]:
        raise AssertionError("原版发生变化")
    before = media.pcm(old, 1)
    after = media.pcm(new, 1)
    if (before[:900*48] != after[:900*48] or before[3100*48:] != after[3100*48:]
            or before[2050*48:2850*48] != after[2300*48:3100*48] or before == after
            or media.frame_hashes(old) != media.frame_hashes(new)):
        raise AssertionError("局改范围不符")
    storage.save(p.temp / "events.json", storage.encode(p.events))
    return {"ok": True, "project": p.key, "folder": str(p.folder.relative_to(p.temp)), "base": p.base,
            "first": first["delivery"]["file"], "second": state["delivery"]["file"],
            "moves": applied["repairs"]["change"]["moves"], "state": state["delivery"]["review"]["state"],
            "calls": len(p.events), "frames": len(media.frame_hashes(new)), "samples": len(after)}


def main():
    parser = argparse.ArgumentParser(description="在全新练习目录中从受控信号生成两个独立的待审版本")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    temp = Path(tempfile.mkdtemp(prefix="ocs-revision-")).resolve()
    try:
        report = exercise(Revision(temp))
        if args.keep:
            report["directory"] = str(temp)
        print(json.dumps(report, ensure_ascii=False))
    finally:
        if not args.keep:
            shutil.rmtree(temp)


if __name__ == "__main__":
    main()
