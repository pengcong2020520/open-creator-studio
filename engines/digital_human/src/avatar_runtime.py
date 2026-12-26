"""Self-contained avatar runner embedded in the generated Colab notebook."""


def render_avatar_run(config):
    import hashlib
    import json
    import math
    import os
    import shutil
    import subprocess
    import sys
    import tarfile
    import tempfile
    import uuid
    from pathlib import Path
    from google.colab import drive

    def sha256_file(path):
        digest = hashlib.sha256()
        with path.open("rb") as fp:
            for chunk in iter(lambda: fp.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def safe_extract_tar(archive, root):
        expected = set(config["members"]) | {"manifest.json"}
        seen = set()
        consumed = 0
        with tarfile.open(archive, "r:") as tf:
            for member in tf:
                name = member.name
                consumed += member.size
                if (not member.isfile() or name not in expected or name in seen
                        or member.size <= 0 or consumed > config["max_bytes"]):
                    raise ValueError(f"Unexpected, duplicated or unsafe archive member: {name}")
                seen.add(name)
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with tf.extractfile(member) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
        if expected != seen:
            raise ValueError(f"Missing archive members: {expected - seen}")
        data = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        files = {entry["arcname"]: entry for entry in data["files"]}
        if len(files) != len(data["files"]) or set(files) != expected - {"manifest.json"}:
            raise ValueError("Archive inventory mismatch")
        for name, item in files.items():
            path = root / name
            digest = sha256_file(path)
            if path.stat().st_size != item["bytes"] or digest != item["sha256"]:
                raise ValueError(f"Input checksum mismatch: {name}")
            if digest != config["pinned_files"].get(name, digest):
                raise ValueError(f"Archive does not match the planned script or segment list: {name}")

    def verify_video(path, duration, fps):
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"Missing rendered video for {path.name}")
        probe = subprocess.run([
            "ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
            "-show_entries", "stream=duration,nb_read_frames", "-of", "json", str(path),
        ], capture_output=True, text=True, check=True)
        stream = json.loads(probe.stdout)["streams"]
        if (not stream or not math.isclose(float(stream[0]["duration"]), duration, abs_tol=1.1 / fps)
                or abs(int(stream[0]["nb_read_frames"]) - round(duration * fps)) > 1):
            raise RuntimeError(f"Missing frames or incorrect duration for {path.name}")

    os.environ["TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD"] = "1"
    drive.mount("/content/drive")
    mount = Path(os.environ.get("OCS_MYDRIVE_ROOT", "/content/drive/MyDrive"))
    drive_root = Path(os.environ.get("OCS_DRIVE_ROOT", config["drive_root"]))
    output_root = mount / config["drive_out_subdir"]
    OUT_DRIVE = output_root / "runs" / uuid.uuid4().hex
    candidates = [output_root / "inputs.tar", drive_root / (config["profile"] + "_inputs.tar"), mount / "inputs.tar"]
    expected = config["tar_sha256"] or os.environ.get("EXPECTED_TAR_SHA256", "").strip()
    if not expected:
        raise ValueError("A template requires the trusted EXPECTED_TAR_SHA256 of a matching prebuilt inputs.tar")
    archive = next((p for p in candidates if p.is_file() and not p.is_symlink()
                    and p.stat().st_size <= config["max_bytes"] and sha256_file(p) == expected), None)
    if archive is None:
        raise FileNotFoundError("Missing or mismatched inputs.tar on Drive")
    work_root = Path(os.environ.get("OCS_AVATAR_WORK_ROOT", "/content/ocs_avatar_work"))
    work_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run-", dir=work_root))
    safe_extract_tar(archive, work)
    plan = json.loads((work / "avatar_plan.json").read_text(encoding="utf-8"))
    segments = plan["segments"]
    if not segments:
        raise ValueError("No avatar segments requested. Skip the render notebook.")
    NEED_IT720 = config["need_it720"]
    NEED_MT15 = config["need_mt15"]
    commands = {"full_open": os.environ.get("IT720_GENERATOR_CMD", "").strip(),
                "round_corner": os.environ.get("MT15_GENERATOR_CMD", "").strip()}
    if any(not commands.get(s["role"]) for s in segments):
        raise RuntimeError("Configure the required IT720_GENERATOR_CMD and/or MT15_GENERATOR_CMD before setup")
    remote = work / "remote"
    weight = None
    weight_sha = ""
    if NEED_MT15:
        expected_weight = config["weight_sha256"] or os.environ.get("CREATOR_UNET_SHA256", "")
        expected_weight = expected_weight.strip().lower()
        if len(expected_weight) != 64 or any(c not in "0123456789abcdef" for c in expected_weight):
            raise ValueError("Supply a trusted UNet SHA-256 before rendering circle segments")
        options = config["weight_candidates"] or [os.environ.get("CREATOR_UNET_PATH", "")]
        for candidate in options:
            path = Path(candidate)
            if path.is_file() and not path.is_symlink() and path.stat().st_size:
                actual = sha256_file(path)
                if expected_weight == actual:
                    weight, weight_sha = path, actual
                    break
        if weight is None:
            raise ValueError("Missing or mismatched UNet weight. Supply a verified model on Drive.")
    if NEED_IT720:
        subprocess.run([sys.executable, str(remote / "remote_setup_it720.py")], check=True)
    if NEED_MT15:
        subprocess.run([sys.executable, str(remote / "remote_setup_mt15_base.py"), "--download-weights"], check=True)
    fps = config["v23"]["fps"]
    render = work / "render"
    render.mkdir()
    OUT_DRIVE.mkdir(parents=True, exist_ok=False)
    artifacts = {}
    timeline = []

    def atomic_copy_to_drive(src):
        digest = sha256_file(src)
        dst = OUT_DRIVE / src.name
        tmp = dst.with_suffix(dst.suffix + ".tmp")
        shutil.copyfile(src, tmp)
        if sha256_file(tmp) != digest:
            raise RuntimeError(f"Incomplete Drive copy: {src.name}")
        os.replace(tmp, dst)
        artifacts[src.name] = dict(path=str(dst), size=dst.stat().st_size, sha256=digest)

    for seg in segments:
        sid = seg["id"]
        audio = work / "audio" / f"{sid}.wav"
        image = work / "images" / f"{sid}_ref.png"
        clip, meta = render / f"{sid}.mp4", render / f"{sid}.json"
        if seg["role"] == "full_open":
            entry = remote / "remote_run_it720_single.py"
            flags = ["--meta-json", str(meta), "--pad-frames", str(config["v23"]["it720_pad_frames"])]
        elif seg["role"] == "round_corner":
            entry = remote / "remote_run_mt15_v23.py"
            flags = ["--meta-out", str(meta), "--unet", str(weight), "--unet-sha256", weight_sha,
                     "--silence-gate-dbfs", str(config["v23"]["silence_gate_dbfs"]),
                     "--audio-shift-frames", str(config["v23"]["audio_shift_frames"])]
        else:
            raise ValueError(f"Unsupported rendering role: {seg['role']}")
        subprocess.run([sys.executable, str(entry), "--audio", str(audio), "--image", str(image),
                        "--fps", str(fps), "--out-mp4", str(clip), "--generator-cmd", commands[seg["role"]],
                        *flags], check=True)
        verify_video(clip, seg["duration_sec"], fps)
        proof = json.loads(meta.read_text(encoding="utf-8"))
        if (proof["audio_sha256"] != sha256_file(audio) or proof["image_sha256"] != sha256_file(image)
                or proof["output_sha256"] != sha256_file(clip)
                or (seg["role"] == "round_corner" and proof.get("unet_sha256") != weight_sha)):
            raise RuntimeError(f"Render evidence mismatch for {sid}")
        proof.update(segment_id=sid, plan_sha256=sha256_file(work / "avatar_plan.json"),
                     video_sha256=proof["output_sha256"], output_mp4=clip.name)
        meta.write_text(json.dumps(proof, indent=2), encoding="utf-8")
        atomic_copy_to_drive(clip)
        atomic_copy_to_drive(meta)
        timeline.append(dict(seg, clip_path=clip.name, meta_path=meta.name))

    required = {s["id"] + suffix for s in segments for suffix in (".mp4", ".json")}
    if not required or set(artifacts) != required:
        raise RuntimeError("Missing planned avatar artifacts")
    for name, info in artifacts.items():
        path = Path(info["path"])
        if not info["size"] or path.stat().st_size != info["size"] or sha256_file(path) != info["sha256"]:
            raise RuntimeError(f"Drive artifact mismatch: {name}")
    report = dict(profile=plan["profile_id"], segments=timeline, artifacts=artifacts,
                  v23_config=config["v23"], plan_sha256=sha256_file(work / "avatar_plan.json"))
    destination = OUT_DRIVE / "artifacts_sha256.json"
    temp = destination.with_suffix(".json.tmp")
    temp.write_text(json.dumps(report, indent=2), encoding="utf-8")
    os.replace(temp, destination)
    print(json.dumps(dict(ok=True, manifest=str(destination), verified_videos=len(segments))))
