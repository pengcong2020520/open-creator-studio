"""Offline execution of the exact generated code, with local adapter and Drive substitutes."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from engines.clone_mentor.src.eval_report import build_eval_report
from engines.clone_mentor.src.train_packer import build_training_notebook, load_train_recipes
from engines.digital_human.src.digital_human import (
    build_compose_overlay_command, pack_avatar_bundle, plan_avatar, verify_avatar_outputs,
)
from tests.avatar_fixtures import digest, make_inputs, measured_segment

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "community-profiles" / "tech-warm-paper"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


RENDER_ADAPTER = """
import json, sys, subprocess, wave
from pathlib import Path
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
if "--unet" in args:
    assert Path(args["--unet"]).read_bytes() == b"test weight"
    assert json.loads(Path(args["--gate-json"]).read_text())["gate_weights"]
else:
    assert args["--frame_num"] == args["--max_frames_num"]
with wave.open(args["--audio"]) as src:
    duration = src.getnframes() / src.getframerate()
subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                f"color=teal:s=128x128:r=25:d={duration}", "-c:v", "mpeg4", args["--output"]], check=True)
"""

TRAIN_ADAPTER = """
import hashlib, json, os, sys
from pathlib import Path
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
out = Path(args["--result_json"])
stage = args["--stage"]
settings = json.loads(Path(args["--recipe_json"]).read_text())
if stage == "tts":
    assert args["--lr"] == str(settings["lr_talker"])
    for name in ("stop_epoch", "lr_speaker_embedding", "tokenizer"):
        assert args["--" + name] == str(settings[name])
    for name in ("freeze_text_embedding", "freeze_text_projection"):
        assert args["--" + name] == str(int(settings[name]))
elif stage == "phase2_polish":
    assert Path(args["--init_checkpoint"]).read_bytes() == b"phase1_base"
assert args["--use_grad_ckpt"] in ("0", "1")
(out.parent / "epoch_9.safetensors").write_bytes(b"wrong")
(out.parent / "epoch_9.pth").write_bytes(b"wrong")
ckpt = out.parent / ("epoch_10.safetensors" if stage == "tts" else "epoch_10.pth")
ckpt.write_bytes(stage.encode())
data = dict(run_id=args["--run_id"], dataset_sha256=args["--dataset_sha256"], stage=stage,
            recipe_sha256=sha(args["--recipe_json"]), step=10, checkpoint=ckpt.name, checkpoint_sha256=sha(ckpt))
if "--init_checkpoint" in args:
    data["initial_sha256"] = sha(args["--init_checkpoint"])
fault = os.environ.get("TEST_RECEIPT_FAULT")
if fault:
    data[fault] = "wrong"
out.write_text(json.dumps(data))
"""


class NotebookTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = self.root / "plan.json"
        self.weight = self.root / "demo.pth"
        self.weight.write_bytes(b"test weight")
        self.inputs = self.root / "inputs"
        self.bundle = self.root / "bundle"
        self.events = []
        self.archive = self.root / "train" / "data.tar"
        self.archive.parent.mkdir()
        self.recipe = load_train_recipes()
        self.recipe["work_dir"] = str(self.root / "work")
        self.tts_stats = dict(tilt_span_db=3, total_speech_sec=240, single_mic_session=True,
                              bandwidth_hz=10000, valley_silence_ms=180)

    def execute(self, nb, *, fail="", unmount_error=False, **env):
        cells = ["".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "code"]
        self.assertEqual(len(cells), 1)
        self.events.clear()
        real_run = subprocess.run

        def dispatch(args, **kwargs):
            if "pip" in args or args[0] == "apt-get" or any(Path(arg).name.startswith("remote_setup_") for arg in args):
                self.events.append("setup")
                if fail == "setup":
                    raise RuntimeError("injected setup failure")
                return subprocess.CompletedProcess(args, 0)
            if args[0] == sys.executable:
                self.events.append(Path(args[1]).name)
                kwargs["capture_output"] = True
            else:
                self.assertEqual(args[0], "ffprobe")
            return real_run(args, **kwargs)

        def unmount():
            self.events.append("unmount")
            if unmount_error:
                raise OSError("injected unmount failure")

        drive = SimpleNamespace(mount=lambda _: self.events.append("mount"), flush_and_unmount=unmount)
        runtime = SimpleNamespace(unassign=lambda: self.events.append("unassign"))
        torch = SimpleNamespace(load=mock.Mock(), cuda=SimpleNamespace(is_available=lambda: False))
        colab = SimpleNamespace(drive=drive, runtime=runtime)
        modules = {"google": SimpleNamespace(colab=colab), "google.colab": colab, "torch": torch}
        adapter = self.root / "local render.py"
        adapter.write_text(RENDER_ADAPTER, encoding="utf-8")
        cmd = shlex.join([sys.executable, str(adapter)])
        defaults = dict(OCS_MYDRIVE_ROOT=str(self.root), OCS_AVATAR_WORK_ROOT=str(self.root / "work"),
                        OCS_DRIVE_ROOT=str(self.root), MT15_GENERATOR_CMD=cmd, IT720_GENERATOR_CMD=cmd,
                        CREATOR_UNET_PATH=str(self.weight), CREATOR_UNET_SHA256=digest(self.weight),
                        TEST_RECEIPT_FAULT="")
        with (mock.patch.dict(os.environ, {**defaults, **env}), mock.patch.dict(sys.modules, modules),
              mock.patch.object(os, "sync", side_effect=lambda: self.events.append("sync")),
              mock.patch.object(subprocess, "run", side_effect=dispatch), contextlib.redirect_stdout(io.StringIO())):
            exec(compile(cells[0], "<offline notebook>", "exec"), {})

    def make_plan(self, opening=False, circle=True):
        shots = []
        if opening:
            shots.append(dict(shot_id="A", t_start=0, t_end=0.8, avatar_role="full_open"))
        if circle:
            shots.append(dict(shot_id="B", t_start=5, t_end=6, avatar_role="round_corner"))
        return plan_avatar(PROFILE, 40, shotlist_path=write(self.root / "shots.json", {"shots": shots}),
                           out_path=self.plan)

    def avatar(self, opening=False, circle=True, **kwargs):
        self.make_plan(opening, circle)
        make_inputs(self.plan, self.inputs)
        meta = pack_avatar_bundle(self.plan, self.bundle, self.inputs, drive_out_subdir="bundle", **kwargs)
        return read(Path(meta["notebook_path"]))

    def dataset(self, adapter=TRAIN_ADAPTER):
        data = self.root / "data"
        (data / "scripts").mkdir(exist_ok=True, parents=True)
        write(data / "tts_manifest_stats.json", self.tts_stats)
        write(data / "avatar_manifest_stats.json", dict(silent_closed_ratio=0.2, av_lag_frames=0, mouth_lap_med=8))
        write(data / "tts_manifest.jsonl", {"audio": "fixture"})
        for file in ("sft_12hz.py", "train_musetalk15.py"):
            (data / "scripts" / file).write_text(adapter, encoding="utf-8")
        with tarfile.open(self.archive, "w") as tar:
            for item in data.iterdir():
                tar.add(item, arcname=item.name)

    def train(self, mode="both", **kwargs):
        path = write(self.root / "recipes.json", self.recipe)
        return build_training_notebook(mode=mode, drive_mount_root=str(self.root), drive_subdir="train",
                                       archive_name="data.tar", recipe=str(path), **kwargs)

    def test_h01_execute_boolean_combinations(self):
        for opening, circle in ((True, False), (False, True), (True, True)):
            with self.subTest(opening=opening, circle=circle):
                self.execute(self.avatar(opening, circle))
                self.assertEqual("remote_run_it720_single.py" in self.events, opening)
                self.assertEqual("remote_run_mt15_v23.py" in self.events, circle)
                self.assertEqual(self.events[-3:], ["sync", "unmount", "unassign"])
        inventories = list(self.bundle.glob("runs/*/artifacts_sha256.json"))
        self.assertEqual(len(inventories), 3)
        for path in inventories:
            data = read(path)
            self.assertEqual(len(data["artifacts"]), 2 * len(data["segments"]))
            for seg in data["segments"]:
                self.assertEqual(read(path.parent / seg["meta_path"])["video_sha256"],
                                 digest(path.parent / seg["clip_path"]))

    def test_h02_backend_weight_and_output_required(self):
        with self.assertRaisesRegex(ValueError, "UNet SHA-256"):
            self.execute(self.avatar(), CREATOR_UNET_SHA256="")
        nb = self.avatar(expected_unet_sha256=digest(self.weight))
        with self.assertRaisesRegex(RuntimeError, "GENERATOR_CMD"):
            self.execute(nb, MT15_GENERATOR_CMD="")
        for weight in (self.root / "missing", self.plan):
            with self.assertRaisesRegex(ValueError, "UNet"):
                self.execute(nb, CREATOR_UNET_PATH=str(weight))
            self.assertNotIn("setup", self.events)
        with self.assertRaises(subprocess.CalledProcessError) as error:
            self.execute(nb, MT15_GENERATOR_CMD=shlex.join([sys.executable, "-c", "pass"]))
        self.assertIn(b"produced no video", error.exception.stderr)
        self.assertFalse(list(self.bundle.glob("runs/*/artifacts_sha256.json")))
        self.execute(nb)
        path, = self.bundle.glob("runs/*/artifacts_sha256.json")
        meta = read(path.parent / read(path)["segments"][0]["meta_path"])
        self.assertEqual(meta["unet_sha256"], digest(self.weight))

    def test_h03_tar_inventory_and_preflight(self):
        self.make_plan()
        template = pack_avatar_bundle(self.plan, self.bundle)
        self.assertEqual(template["bundle_status"], "template_only")
        make_inputs(self.plan, self.inputs)
        (self.inputs / "extra.txt").write_text("exclude")
        pack = lambda: pack_avatar_bundle(self.plan, self.bundle, self.inputs)
        self.assertEqual(pack()["bundle_status"], "inputs_verified")
        tar = self.bundle / "inputs.tar"
        with tarfile.open(tar) as archive:
            members = set(archive.getnames())
            self.assertEqual(members, set(template["required_inputs"]) | {"manifest.json", "avatar_plan.json"}
                             | {"remote/" + name for name in template["remote_scripts"]})
        before = digest(tar)
        for name in ("manifest.json", "weights.pth", "remote/remote_run_mt15_v23.py"):
            blocked = self.inputs / name
            blocked.parent.mkdir(exist_ok=True)
            blocked.write_bytes(b"extra")
            with self.assertRaises(ValueError):
                pack()
            blocked.unlink()
        with self.assertRaises(ValueError):
            pack_avatar_bundle(self.plan, self.inputs / "nested", self.inputs)
        ref = next(self.inputs.glob("images/*"))
        ref.unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            pack()
        ref.symlink_to(self.plan)
        with self.assertRaisesRegex(ValueError, "Linked"):
            pack()
        ref.unlink()
        with ref.open("wb") as fp:
            fp.truncate(26 * 1024 * 1024)
        with self.assertRaisesRegex(ValueError, "TOO_LARGE"):
            pack()
        self.assertEqual(digest(tar), before)

    def test_h04_segment_evidence_and_strict_measurements(self):
        self.make_plan()
        audio, video, metrics = measured_segment(self.plan, self.inputs)

        def verify(m):
            return verify_avatar_outputs(m, profile_dir=PROFILE, plan_path=self.plan,
                                         audio_path=audio, video_path=video)

        self.assertTrue(verify(metrics)["ok"])
        self.assertFalse(verify_avatar_outputs(metrics)["ok"])
        for field, value in (("audio_sha256", "x"), ("plan_sha256", "0" * 64), ("video_sha256", ""),
                             ("pause_mar_p95", -1), ("silence_leaks", False), ("av_lag_frames", 0.1),
                             ("height_px", 1080), ("fps", "25"), ("loudnorm_before_silence_gate", "false"),
                             ("duration_delta_sec", 0.1), ("iod_ratio", float("nan"))):
            with self.subTest(field=field):
                self.assertFalse(verify({**metrics, field: value})["ok"])
        for field in ("aspect_distortion", "alphamerge_at_t0_before_setpts"):
            self.assertFalse(verify({k: v for k, v in metrics.items() if k != field})["ok"])
        self.assertFalse(verify(dict(metrics, aspect_distortion=0.5, max_aspect_distortion=1))["ok"])
        metric_path = write(self.root / "verify.json", metrics)
        args = [str(ROOT / "engines/digital_human/avatar.sh"), "verify", "--plan", str(self.plan),
                "--audio", str(audio), "--video", str(video), "--metrics", str(metric_path), "--profile", str(PROFILE)]
        before = digest(audio)
        self.assertEqual(subprocess.run(args, capture_output=True).returncode, 0)
        self.assertNotEqual(subprocess.run(args + ["--out-feedback", str(audio)], capture_output=True).returncode, 0)
        self.assertEqual(digest(audio), before)
        audio.write_bytes(audio.read_bytes() + b"changed")
        self.assertFalse(verify(metrics)["ok"])

    def test_h05_overlay_at_distinct_timestamps(self):
        for name, duration in (("red", 1), ("blue", 1), ("black", 5)):
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            f"color={name}:s=320x180:r=25:d={duration}", "-c:v", "mpeg4",
                            str(self.root / f"{name}.mp4")], check=True)
        entries = [dict(clip_path="red.mp4", duration_sec=1, t_start=1.5),
                   dict(clip_path="blue.mp4", duration_sec=1, t_start=3.5)]
        manifest = write(self.root / "manifest.json", {"segments": entries})
        output = self.root / "out.mp4"

        def command(**kwargs):
            return build_compose_overlay_command(self.root / "black.mp4", manifest, output,
                                                 canvas_w=320, canvas_h=180, dry_run=False, **kwargs)

        ov = command()
        subprocess.run(ov["command"], check=True, capture_output=True)
        x, y = ov["circle_center"]
        for ts, expected in ((0.2, "black"), (1.9, "red"), (3.0, "black"), (3.9, "blue"), (4.7, "black")):
            rgb = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(ts), "-i", str(output),
                                          "-vf", f"crop=2:2:{x}:{y}", "-frames:v", "1",
                                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])[:3]
            self.assertEqual(len(rgb), 3)
            self.assertEqual([v > 150 for v in rgb], [expected == "red", False, expected == "blue"])
        with self.assertRaisesRegex(ValueError, "override"):
            command(start_sec=0)
        entries[1]["t_start"] = 2
        write(manifest, {"segments": entries})
        with self.assertRaisesRegex(ValueError, "overlapping"):
            command()
        write(manifest, {"segments": [dict(entries[0], role="full_open"), entries[1]]})
        self.assertNotIn(str(self.root / "red.mp4"), command()["command"])

    def test_h06_plan_and_pack_reject_invalid_intervals(self):
        plan = self.make_plan(True, True)
        self.assertEqual(plan["avatar_duration_sec"], 1.8)
        for value in (-1, 0, False, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                plan_avatar(PROFILE, value)
            with self.assertRaises(ValueError):
                plan_avatar(PROFILE, 40, requested_full_open_sec=value)
        shot = dict(shot_id="A", t_start=2, t_end=3, avatar_role="round_corner")
        for overrides in (dict(avatar_sec=0), dict(avatar_sec=2), dict(t_start=-1), dict(t_end=55)):
            with self.assertRaises(ValueError):
                plan_avatar(PROFILE, 40, write(self.root / "bad.json", {"shots": [dict(shot, **overrides)]}))
        for changes in (dict(t_start=0.2, t_end=1.2), dict(id="AV_01"), dict(id="../other"),
                        dict(t_start=40, t_end=41), dict(duration_sec=-1), dict(role="unknown")):
            invalid = copy.deepcopy(plan)
            invalid["segments"][1].update(changes)
            with self.assertRaises(ValueError):
                pack_avatar_bundle(write(self.plan, invalid), self.bundle)
        for changes in (dict(avatar_ratio=2), dict(avatar_duration_sec=0), dict(total_duration_sec=0)):
            with self.assertRaises(ValueError):
                pack_avatar_bundle(write(self.plan, dict(plan, **changes)), self.bundle)
        self.assertFalse(self.bundle.exists())

    def mentor(self, command, metrics, *args):
        path = write(self.root / "metrics.json", metrics)
        result = subprocess.run([str(ROOT / "engines/clone_mentor/mentor.sh"), command,
                                 "--input", str(path), *args], capture_output=True, text=True)
        return result.returncode, json.loads(result.stdout)

    def test_c01_listening_overrides_json(self):
        dh = dict(is_listening_clip=False, listen_mar_in_max=0.2, height_px=1080)
        self.assertEqual(self.mentor("audit", {"digital_human": dh})[0], 0)
        code, data = self.mentor("audit", {"digital_human": dh}, "--listening")
        self.assertEqual(code, 1)
        self.assertEqual(data["verdict"], "FAIL")
        dh["listen_mar_in_max"] = 0.04
        self.assertEqual(self.mentor("audit", {"digital_human": dh}, "--listening")[1]["verdict"], "PASS")
        for missing in ({}, dict(height_px=1080)):
            _, info = self.mentor("audit", {"digital_human": missing}, "--listening")
            self.assertEqual(info["verdict"], "PARTIAL_LISTENING_AUDIT")
            self.assertIn("dh.listen_mar_in_max", info["unmeasured_checks"])

    def test_c02_group_completeness_and_physical_values(self):
        tts = dict(cer_pct=1, speaker_cosine=0.91, br_spread_db=1, rate_ratio=1.1, f0_span_hz=18)
        avatar = dict(holdout_mouth_psnr_raw_db=26, holdout_mouth_psnr_aligned_db=27,
                      zero_audio_mar_p95=0.06, av_lag_frames=0, p0_defects=0)
        self.assertTrue(build_eval_report({"tts": tts})["ok"])
        self.assertTrue(build_eval_report({"tts": tts, "digital_human": avatar}, mode="both")["ok"])
        self.assertEqual(self.mentor("eval-report", {"tts": tts}, "--mode", "both")[0], 1)
        for group in (None, {}, [], "wrong"):
            self.assertFalse(build_eval_report(dict(tts=tts, digital_human=group))["ok"])
        for key, value in (("cer_pct", -1), ("speaker_cosine", 2), ("rate_ratio", 0.5),
                           ("br_spread_db", float("nan")), ("f0_span_hz", float("inf"))):
            self.assertFalse(build_eval_report(dict(tts=dict(tts, **{key: value})))["ok"])
        for key, value in (("av_lag_frames", False), ("p0_defects", -1), ("zero_audio_mar_p95", -0.1)):
            self.assertFalse(build_eval_report({"digital_human": dict(avatar, **{key: value})})["ok"])

    def test_c03_only_this_run_and_receipted_checkpoint(self):
        self.dataset()
        nb = self.train("tts")
        self.execute(nb)
        self.execute(nb)
        runs = self.archive.parent / "runs"
        self.assertEqual(len(list(runs.iterdir())), 2)
        for run in runs.iterdir():
            report, = run.glob("*/tts_eval_summary.json")
            summary = read(report)
            self.assertEqual(summary["receipt"]["run_id"], run.name)
            self.assertEqual(summary["receipt"]["dataset_sha256"], digest(self.archive))
            self.assertEqual(summary["receipt"]["step"], 10)
            self.assertEqual(summary["checkpoint_file"], "epoch_10.safetensors")
            self.assertEqual((report.parent / summary["checkpoint_file"]).read_bytes(), b"tts")
        for field in ("run_id", "dataset_sha256", "recipe_sha256", "checkpoint_sha256", "step", "checkpoint"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.execute(nb, TEST_RECEIPT_FAULT=field)
        self.dataset(adapter="pass")
        with self.assertRaisesRegex(RuntimeError, "No checkpoint receipt"):
            self.execute(nb)
        self.assertEqual(len(list(runs.glob("*/artifacts_sha256.json"))), 2)

    def test_c04_effective_recipe_gates_and_phase_dependency(self):
        cfg = self.recipe["recipes"][self.recipe["default_recipe"]]
        cfg["tts"].update(lr_speaker_embedding=0.0003, stop_epoch=1, freeze_text_embedding=False)
        self.dataset()
        self.execute(self.train())
        run, = (self.archive.parent / "runs").iterdir()
        tts = read(next(run.glob("*/tts_eval_summary.json")))
        self.assertEqual(tts["effective_recipe"]["lr_speaker_embedding"], 0.0003)
        avatar = read(next(run.glob("*/avatar_eval_report.json")))
        first, second = avatar["stage_receipts"]
        self.assertEqual(second["initial_sha256"], first["checkpoint_sha256"])
        self.assertEqual(avatar["checkpoint_sha256"], second["checkpoint_sha256"])
        for field in ("valley_silence_ms", "bandwidth_hz"):
            original = self.tts_stats[field]
            self.tts_stats[field] = 1
            self.dataset()
            with self.assertRaisesRegex(ValueError, field):
                self.execute(self.train("tts"))
            self.assertNotIn("sft_12hz.py", self.events)
            self.tts_stats[field] = original
        cfg["tts"]["stop_epoch"] = cfg["tts"]["epochs"] + 1
        with self.assertRaisesRegex(ValueError, "epoch"):
            self.train()

    def test_c05_independent_cleanup_on_failures(self):
        cleanup = ["sync", "unmount", "unassign"]
        with self.assertRaises(FileNotFoundError):
            self.execute(self.train(), unmount_error=True)
        self.assertEqual(self.events[-3:], cleanup)
        self.dataset()
        for nb in (self.train(), self.avatar()):
            with self.assertRaisesRegex(RuntimeError, "injected setup"):
                self.execute(nb, fail="setup", unmount_error=True)
            self.assertEqual(self.events[-3:], cleanup)
        self.dataset(adapter="raise SystemExit(1)")
        with self.assertRaisesRegex(RuntimeError, "Training stage"):
            self.execute(self.train())
        self.assertEqual(self.events[-3:], cleanup)
        self.dataset()
        with self.assertRaisesRegex(RuntimeError, "cleanup incomplete"):
            self.execute(self.train("tts"), unmount_error=True)
        self.assertEqual(self.events[-3:], cleanup)
        self.execute(self.train("tts", auto_unassign_after_done=False))
        self.assertEqual(self.events[-2:], cleanup[:2])
        self.assertNotIn("unassign", self.events)


if __name__ == "__main__":
    unittest.main()
