"""Checkpoint receipts for the external trainers used in a Colab run."""


def run_training_stage(command, stage, output, run_id, dataset_sha256, settings, initial=None):
    import hashlib
    import json
    import subprocess
    from pathlib import Path

    def digest(path):
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    if output.is_symlink() or any(output.iterdir()):
        raise ValueError("Training stage requires a fresh output directory")
    recipe = output / "effective_recipe.json"
    recipe.write_text(json.dumps(settings, sort_keys=True, allow_nan=False), encoding="utf-8")
    receipt = output / "stage_result.json"
    identity = dict(run_id=run_id, dataset_sha256=dataset_sha256, stage=stage, recipe_sha256=digest(recipe))
    flags = ["--run_id", run_id, "--stage", stage, "--dataset_sha256", dataset_sha256,
             "--recipe_json", str(recipe), "--result_json", str(receipt)]
    if initial is not None:
        identity["initial_sha256"] = digest(initial)
        flags += ["--init_checkpoint", str(initial)]
    try:
        subprocess.run([*command, *flags], check=True)
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"Training stage {stage} failed. Check the adapter's supported recipe and receipt flags.") from exc
    if receipt.is_symlink() or not receipt.is_file():
        raise RuntimeError(f"No checkpoint receipt for {stage}")
    data = json.loads(receipt.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or any(data.get(k) != v for k, v in identity.items()):
        raise ValueError(f"Wrong run, dataset, recipe or input checkpoint for {stage}")
    if type(data.get("step")) is not int or data["step"] < 1:
        raise ValueError(f"Invalid training step for {stage}")
    name = data.get("checkpoint")
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError(f"Expected a local checkpoint filename for {stage}")
    path = output / name
    if (path.suffix not in {".safetensors", ".pth"} or path.is_symlink() or not path.is_file()
            or path.stat().st_nlink != 1 or path.stat().st_size <= 0 or digest(path) != data.get("checkpoint_sha256")):
        raise ValueError(f"Missing or changed checkpoint for {stage}")
    if digest(recipe) != identity["recipe_sha256"] or (initial is not None and digest(initial) != identity["initial_sha256"]):
        raise ValueError("Trainer changed the effective recipe or starting checkpoint")
    return path, {**identity, "step": data["step"], "checkpoint": name, "checkpoint_sha256": data["checkpoint_sha256"]}
