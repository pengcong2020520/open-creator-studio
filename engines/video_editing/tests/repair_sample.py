"""An isolated signal monitor for testing local repairs. All audio is engineering test data."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from engines.video_editing.src import repair_media as media
from engines.video_editing.tests.workbench_media_sample import make_recording
from engines.workbench.storage import REPO, encode, fingerprint


def signals(folder, scratch):
    def ff(*args):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", *args], check=True, timeout=60)

    video, audio = folder / "素材/视频", folder / "素材/声音"
    raw = scratch / "clock.mp4"
    make_recording(raw, 12)
    # Keep the on-screen sync pulses. Add a separate, bounded test utterance and a later cue.
    ff("-i", raw, "-f", "lavfi", "-i",
       "aevalsrc='0.22*sin(2*PI*460*t)*between(t,0.95,1.85)+0.25*sin(2*PI*920*t)*between(t,2.05,2.2)':s=48000:d=12",
       "-filter_complex", "[0:a]volume=0:enable='between(t,0.8,2.25)'[a];[a][1:a]amix=normalize=0[m]",
       "-map", "0:v", "-map", "[m]", "-c:v", "copy", "-c:a", "aac", video / "clock.mp4")
    ff("-i", raw, "-an", "-vf", "hue=h=70,drawbox=x=72:y=256:w=880:h=24:t=3:color=white",
       "-fps_mode", "passthrough", "-c:v", "libx264", "-bf", "0", video / "highlight.mp4")
    for file, length in (("line.wav", 1), ("breath.wav", 1.1), ("extended.wav", 1.4)):
        ff("-f", "lavfi", "-i", f"aevalsrc='0.22*sin(2*PI*760*t)*between(t,0.05,{length-0.05})':s=48000:d={length}",
           audio / file)
    ff("-f", "lavfi", "-i", "anoisesrc=color=pink:r=48000:d=12:amplitude=0.28:seed=77", audio / "bed.wav")


def invoke(*args, repair=False, success=True):
    cli = ([sys.executable, "-B", "-m", "engines.workbench.repairs"] if repair
           else [str(REPO / "scripts/ocs"), "workbench"])
    proc = subprocess.run([*cli, *args], capture_output=True, text=True, timeout=90, cwd=REPO)
    if proc.returncode != int(not success):
        raise RuntimeError(proc.stdout or proc.stderr)
    return json.loads(proc.stdout)


def setup(folder):
    folder.mkdir(parents=True, exist_ok=False)
    root = folder / "studio"
    invoke("init", "--root", root)
    state = invoke("create", "--root", root, "--title", "信号检查", "--platform", "sample")
    common = ["--root", root, "--id", state["id"]]
    project = root / state["directory"]
    signals(project, folder)
    refs = {}
    for category in ("video", "audio"):
        data = invoke("scan", *common, "--category", category)
        for row in data["items"]:
            refs[row["file"]] = row["ref"]
            data = invoke("grant", *common, "--category", category, "--asset", row["ref"], "--use", "final",
                          "--kind", "diagram" if category == "video" else "generated",
                          "--permit", "local-test-signal", "--catalog", data["catalog"])
    # Simulate a manual cut adjustment via the real plan command. Do not claim native editor access.
    for cut in (3000, 3250):
        spans = [[0, cut], [cut, 8750], [8750, 12000]]
        state = invoke("plan", *common, "--base", state["base"], "--asset", refs["clock.mp4"],
                       "--segments", json.dumps(spans), "--action-points-ms", "[2050,6500]")
    state = invoke("preview", *common, "--base", state["base"])
    shots = json.loads((project / state["plan"]["file"]).read_bytes())["shots"]
    return common, project, state, refs, [s["shot_id"] for s in shots]


def prepare(refs, shots, *, bed=True):
    lines = [
        {"line_id": "L01", "shot_id": shots[0], "output_ms": [900, 1900], "text": "先核对读数",
         "caption": "先核对读数", "pause_ms": 150, "on_camera": False},
        {"line_id": "L02", "shot_id": shots[1], "output_ms": [5600, 6950], "text": "对照灯光与脉冲",
         "caption": "对照灯光与脉冲", "pause_ms": 0, "on_camera": False},
    ]
    request = dict(op="prepare", lines=lines, locks_ms=[2050])
    if bed:
        request["bed"] = {"asset": refs["bed.wav"], "gain_db": -10}
    return request


def listening_copies(folder):
    """Portable playback copies are separate from the lossless comparison masters."""
    portable = folder / "portable"
    portable.mkdir()
    for label in ("before", "voice", "caption", "picture", "original", "focus", "duck", "dry"):
        source = folder / (label + ".mp4")
        media.run([*media.FF, *media.LOCAL, "-i", str(source), "-map", "0:v:0", "-map", "0:a:0",
                   "-map", "0:s:0", "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p",
                   "-fps_mode", "passthrough", "-c:a", "aac", "-b:a", "160k", "-c:s", "copy",
                   "-disposition:s:0", "default", "-movflags", "+faststart", str(portable / source.name)])
    for label, start, end in (("before", 650, 2280), ("voice", 650, 2280),
                              ("focus", 5900, 7300), ("duck", 5900, 7300), ("dry", 5900, 7300)):
        samples = media.pcm(folder / (label + ".mp4"), 1)
        media.wav(folder / (label + ".wav"), samples[start * 48:end * 48], 1)


def foreground_control(folder, project, candidate):
    """Fixture only. Copy the current video and embedded subtitles, replacing just the mix."""
    item = candidate["repairs"]
    files = item["files"]
    source, stem, captions = (project / files[k]["file"] for k in ("preview", "stem", "captions"))
    target = folder / "dry.mp4"
    media.run([*media.FF, *media.LOCAL, "-i", str(source), "-f", "wav", "-i", str(stem),
               "-map", "0:v:0", "-map", "1:a:0", "-map", "0:s:0", "-c", "copy", "-c:a", "alac",
               "-movflags", "+faststart", str(target)])
    info, times, _ = media.inspect_media(source)
    channels, duration = info["channels"], info["duration_ms"]
    samples = media.pcm(stem, channels, formats="wav")
    checks = media.verify(source, target, duration, channels, samples, captions.read_bytes(),
                          [0, 0], [0, duration], times, None)
    return dict(role="test_only", source="duck", base=candidate["base"], plan=item["plan"],
                timeline_digest=item["timeline_digest"], source_sha256=files["preview"]["sha256"],
                stem_sha256=files["stem"]["sha256"], sha256=fingerprint(target), checks=checks)


def demo(folder, *, portable=True):
    common, project, state, refs, shots = setup(folder)
    second = shots[1]
    lamp = dict(label="指示灯", output_ms=[6500, 6650], box=[820, 34, 100, 52])
    pulse = dict(label="波形与游标", output_ms=[6500, 6650], box=[230, 134, 70, 240])
    clock = dict(label="时间和事件读数", output_ms=[6000, 7250], box=[40, 402, 886, 110])
    zoom = dict(op="focus", shot_id=second, output_ms=[6000, 7250], box=[480, 0, 480, 270])
    changes = {
        "before": prepare(refs, shots),
        "conflict": dict(op="audio", line_id="L01", asset=refs["extended.wav"]),
        "voice": dict(op="audio", line_id="L01", asset=refs["line.wav"]),
        "caption": dict(op="caption", line_id="L02", caption="灯光与脉冲"),
        "picture": dict(op="picture", shot_id=second, asset=refs["highlight.mp4"], source_ms=[3250, 8750],
                        reason="标出基线供对照"),
        "cover": dict(op="cover", shot_id=second, at_ms=6500),
        "original": dict(op="original", shot_id=second, reason="同时核对灯光、波形与读数，保留全景"),
        "compare": dict(zoom, keep_visible=[lamp, pulse, clock], reason="检查放大后能否同时看到三个参照物"),
        "focus": dict(zoom, keep_visible=[lamp], reason="只看指示灯随短音亮起，暂时裁去波形、游标和读数"),
        "duck": dict(op="mix", duck_ms=[6200, 6900]),
    }
    originals = [project / "素材/视频/clock.mp4", project / state["preview"]["file"], project / state["plan"]["file"]]
    untouched = {str(p.relative_to(project)): fingerprint(p) for p in originals}
    report = {"originals": untouched}
    for label, request in changes.items():
        result = invoke(*common, "--base", state["base"], "--request", json.dumps(request), repair=True,
                        success=label not in ("conflict", "compare"))
        report[label] = {"request": request, "result": result}
        if label == "compare":
            if result.get("error") != "FOCUS_CROPS_REFERENCE" or result["base"] != state["base"]:
                raise RuntimeError("The full frame must remain available for comparison")
            report[label]["retained"] = "original.mp4"
            continue
        state = result
        item = result.get("repairs", result)
        key = {"cover": "cover", "conflict": "replacement"}.get(label, "preview")
        path = project / item["files"][key]["file"]
        shutil.copyfile(path, folder / (label + path.suffix))
    report["retry"] = invoke(*common, "--base", state["base"], "--request", json.dumps(changes["duck"]), repair=True)
    report["dry"] = foreground_control(folder, project, state)
    restored = invoke("restore", *common, "--base", state["base"], "--snapshot", state["snapshot"])
    if restored["repairs"] != report["focus"]["result"]["repairs"]:
        raise RuntimeError("Unexpected candidate after restore")
    if any(fingerprint(project / k) != sha for k, sha in untouched.items()):
        raise RuntimeError("The recording, plan or initial preview changed")
    report["rollback"] = restored["base"]
    (folder / "review.json").write_bytes(encode(report))
    if portable:
        listening_copies(folder)
    return {**{k: v["result"]["status"] for k, v in report.items() if isinstance(v, dict) and "result" in v},
            "dry": report["dry"]["role"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    print(json.dumps(demo(parser.parse_args().output_dir.resolve())))
