#!/usr/bin/env python3
"""Standalone Colab environment bootstrap for MuseTalk 1.5 (supports circle_only_l4)."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

MIN_VRAM_GIB = 14.0
PIPELINE_VERSION = "v2.3_silence_gated"


def ensure_hf_transfer_flag() -> bool:
    try:
        importlib.import_module("hf_transfer")
        os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "1"
        return True
    except Exception:
        os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "0"
        return False


def setup_mt15_base(
    install_packages: bool = True,
    models_dir: Path | None = None,
    download_weights: bool = False,
    repo_id: str = "TMElyralab/MuseTalk",
    min_vram_gib: float = MIN_VRAM_GIB,
) -> Dict[str, Any]:
    os.environ["TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD"] = "1"
    if install_packages:
        pkgs = [
            "diffusers>=0.31.0",
            "transformers>=4.46.0",
            "einops>=0.8.0",
            "librosa>=0.10.2",
            "soundfile>=0.12.1",
            "omegaconf>=2.3.0",
            "opencv-python-headless>=4.9.0",
            "hf_transfer>=0.1.8",
        ]
        subprocess.run([sys.executable, "-m", "pip", "install", "-q"] + pkgs, check=True)
        if shutil.which("ffmpeg") is None:
            subprocess.run(["apt-get", "-qq", "update"], check=True)
            subprocess.run(["apt-get", "-qq", "install", "-y", "ffmpeg"], check=True)

    hf_fast = ensure_hf_transfer_flag()

    weights_status = "skipped"
    if download_weights and models_dir is not None:
        models_dir.mkdir(parents=True, exist_ok=True)
        hf_hub = importlib.import_module("huggingface_hub")
        hf_hub.snapshot_download(
            repo_id=repo_id,
            local_dir=str(models_dir / "musetalk_base"),
            ignore_patterns=["*.md", "*.gif"],
        )
        weights_status = "downloaded"

    return {
        "pipeline_version": PIPELINE_VERSION,
        "engine": "MuseTalk 1.5",
        "repo_id": repo_id,
        "min_vram_gib": min_vram_gib,
        "hf_transfer_enabled": hf_fast,
        "weights_status": weights_status,
    }


def main() -> int:
    p = argparse.ArgumentParser(description="Colab environment bootstrap for MuseTalk 1.5")
    p.add_argument("--check-only", action="store_true")
    p.add_argument("--download-weights", action="store_true")
    p.add_argument("--models-dir", default=os.environ.get("OCS_MODELS_DIR", "/content/ocs_work/models"))
    p.add_argument("--repo-id", default=os.environ.get("OCS_MT15_REPO_ID", "TMElyralab/MuseTalk"))
    p.add_argument("--min-vram-gib", type=float, default=float(os.environ.get("OCS_MT15_MIN_VRAM_GIB", str(MIN_VRAM_GIB))))
    args = p.parse_args()
    report = setup_mt15_base(
        install_packages=not args.check_only,
        models_dir=Path(args.models_dir),
        download_weights=args.download_weights,
        repo_id=args.repo_id,
        min_vram_gib=args.min_vram_gib,
    )
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
