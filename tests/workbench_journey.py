"""Clean, real CLI journey with independently measured video and audio test events."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from engines.video_editing.tests.workbench_media_sample import PULSES, make_recording, measure_events
from engines.workbench.storage import encode, fingerprint
from tests.workbench_fixture import ROOT, read

OCS = ROOT / "scripts/ocs"


def journey(temp: Path, seconds: int):
    root = temp / "测试台"
    env = {"HOME": str(temp), "TMPDIR": str(temp), "PATH": os.environ["PATH"], "PYTHONUTF8": "1"}
    missing = [tool for tool in ("ffmpeg", "ffprobe") if not shutil.which(tool)]
    if missing:
        return {"ok": False, "status": "dependencies_missing", "exported": False,
                "error": "生成和测量测试信号需要 " + ", ".join(missing)}

    def cli(action, *args, required=True):
        proc = subprocess.run([OCS, "workbench", action, "--root", root, *args], cwd=temp,
                              text=True, capture_output=True, env=env, timeout=3600)
        data = json.loads(proc.stdout)
        if data.get("ok") is not (proc.returncode == 0) or required and not data["ok"]:
            raise RuntimeError(f"{action} failed: {data.get('error')}")
        return data

    cli("init")
    project = cli("create", "--title", "同步信号练习", "--platform", "youtube")
    folder = root / project["directory"]
    source = folder / "素材/视频/example.mp4"
    make_recording(source, seconds)
    original = fingerprint(source)
    key = ["--id", project["id"]]
    index = cli("scan", *key)
    row, = index["items"]
    if row["probe"]["duration_ms"] != seconds * 1000 or not row["probe"]["clock"]["variable_frame_intervals"]:
        raise RuntimeError("Incorrect VFR source duration")
    # Generated pulses are timing references, never evidence of product operation.
    permit = "synthetic-local-check"
    cli("grant", *key, "--catalog", index["catalog"], "--asset", row["ref"], "--kind", "generated",
        "--use", "final", "--permit", permit)
    points = [base + p for base in range(0, seconds * 1000, 30000) for p in PULSES if base + p < seconds * 1000]
    targets = [p if p < 2000 else p - 1000 for p in points]
    segments = [[0, 2000], [3000, seconds * 1000]]
    expected_ms = (seconds - 1) * 1000
    mapping = [{"source_ms": segments[0], "output_ms": [0, 2000]},
               {"source_ms": segments[1], "output_ms": [2000, expected_ms]}]
    plan = cli("plan", *key, "--asset", row["ref"], "--base", project["base"],
               "--action-points-ms", json.dumps(points), "--segments", json.dumps(segments))
    note = read(folder / plan["plan"]["file"])
    if (plan["gaps"] or note["mapping"] != mapping or note["removed_ms"] != 1000
            or not set(targets).issubset(plan["review_ms"])):
        raise RuntimeError("Incorrect edit list or unresolved source claim")
    summary = {"source_seconds": seconds, "expected_ms": expected_ms, "review_ms": plan["review_ms"],
               "platform": project["platform"], "project": str(folder.relative_to(temp)), "id": project["id"],
               "source": str(source.relative_to(folder)), "permit": permit, "plan": plan["plan"]["file"],
               "source_sha256": original, "cut_notice": note["cut_notice"]}
    events = {"source": measure_events(source, points)}
    preview = cli("preview", *key, "--base", plan["base"], required=False)
    if not preview["ok"]:
        status = cli("status", *key)
        if status["base"] != plan["base"] or status["delivery"] or status["preview"] or fingerprint(source) != original:
            raise RuntimeError("Failed preview changed the project or source")
        return {**summary, "ok": False, "status": preview.get("status"), "error": preview["error"],
                "original_unchanged": True, "exported": False}
    if preview["delivery"] or (folder / "交付").exists():
        raise RuntimeError("Unexpected preview outputs")
    confirmed = cli("confirm", *key, "--base", preview["base"])
    result = cli("final", *key, "--base", confirmed["base"])
    for mode, item in (("preview", preview["preview"]), ("final", result["delivery"])):
        path = folder / item["file"]
        report = read(folder / item["report"])
        checks = report["checks"]
        if (item["reused"] or item["source_sha256"] != original or item["sha256"] != fingerprint(path)
                or item["plan"] != plan["plan"]["digest"] or item["action_points_ms"] != points
                or report["mapping"] != mapping or report["duration_ms"] != expected_ms
                or report["removed"] != [{"source_ms": [2000, 3000], "at_ms": 2000}]
                or report["removed_ms"] != 1000 or report["downscaled"] != (mode == "preview")
                or checks["independent_review"] != "pending" or not checks["ok"]
                or [a["output_ms"] for a in checks["anchors"]] != [0, *targets, expected_ms - 1]):
            raise RuntimeError(f"Unverified {mode} or inconsistent mapping")
        events[mode] = measure_events(path, targets)
        summary[mode] = {k: item[k] for k in ("file", "report", "sha256", "technical", "elapsed_ms")}
    item = result["delivery"]
    output = folder / item["file"]
    stamp = output.stat().st_mtime_ns
    subprocess.run(["ffmpeg", "-nostdin", "-xerror", "-v", "error", "-i", output, "-map", "0:v:0",
                    "-map", "0:a:0", "-f", "null", "-"], env=env, check=True, timeout=300)
    reopened = cli("status", *key)
    again = cli("final", *key, "--base", reopened["base"])
    blocked = cli("package", *key, "--base", reopened["base"], required=False)
    if (again["status"] != "reused" or not again["reused"] or again["render_ms"] != 0
            or reopened["base"] != again["base"] or stamp != output.stat().st_mtime_ns
            or reopened["delivery"] != item or reopened["published"] is not None
            or item["review"]["state"] != "pending" or fingerprint(output) != item["sha256"]
            or item["platform"] != project["platform"] or fingerprint(source) != original
            or len(list((folder / "交付").rglob("*.mp4"))) != 1
            or blocked["ok"] or reopened["ready_for_delivery"] or reopened["package"]):
        raise RuntimeError("Unexpected delivery, review or source state")
    for file in folder.rglob("*"):
        if file.suffix in {".md", ".json"} and str(temp) in file.read_text():
            raise RuntimeError("Persisted absolute project path")
    (temp / "events.json").write_bytes(encode(events))
    return {**summary, "ok": True, "exported": True, "status": "pending_review", "original_unchanged": True,
            "reopened": True, "reused": True, "ready_for_delivery": False, "events": len(points),
            "max_error_ms": max(e["max_error_ms"] for e in events.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, choices=(8, 270), default=8)
    parser.add_argument("--keep", action="store_true", help="留存临时工作台、测量结果和媒体供复检")
    args = parser.parse_args()
    if args.keep:
        directory = Path(tempfile.mkdtemp(prefix="ocs-journey-")).resolve()
        run = journey(directory, args.seconds)
        (directory / "summary.json").write_bytes(encode(run))
        run["directory"] = str(directory)
    else:
        with tempfile.TemporaryDirectory() as d:
            run = journey(Path(d).resolve(), args.seconds)
    print(json.dumps(run, ensure_ascii=False, indent=2))
    raise SystemExit(0 if run["ok"] else 1)
