#!/usr/bin/env python3
"""Colab environment bootstrap for InfiniteTalk 14B 720P + FusionX 8-step LoRA."""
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

MIN_VRAM_GIB = 70.0
PIPELINE_VERSION = "v2.3_silence_gated"


def apply_torch_weights_only_compat() -> bool:
    os.environ["TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD"] = "1"
    try:
        torch = importlib.import_module("torch")
        orig_load = torch.load

        def _compat_load(*args: Any, **kwargs: Any) -> Any:
            kwargs.setdefault("weights_only", False)
            return orig_load(*args, **kwargs)

        torch.load = _compat_load
        return True
    except Exception:
        return False


def check_vram_gib(min_gib: float = MIN_VRAM_GIB) -> Dict[str, Any]:
    try:
        torch = importlib.import_module("torch")
        if not torch.cuda.is_available():
            return {"ok": False, "vram_gib": 0.0, "reason": "cuda_unavailable"}
        props = torch.cuda.get_device_properties(0)
        gib = props.total_memory / float(1024 ** 3)
        return {"ok": gib >= min_gib, "vram_gib": round(gib, 2), "min_required_gib": min_gib}
    except Exception as exc:
        return {"ok": False, "vram_gib": 0.0, "reason": str(exc)}


def install_it720_dependencies(
    install_packages: bool = True,
    min_vram_gib: float = MIN_VRAM_GIB,
) -> Dict[str, Any]:
    if install_packages:
        pkgs = [
            "transformers>=4.46.0",
            "diffusers>=0.31.0",
            "accelerate>=0.34.0",
            "einops>=0.8.0",
            "soundfile>=0.12.1",
            "librosa>=0.10.2",
            "hf_transfer>=0.1.8",
        ]
        subprocess.run([sys.executable, "-m", "pip", "install", "-q"] + pkgs, check=True)
        if shutil.which("ffmpeg") is None:
            subprocess.run(["apt-get", "-qq", "update"], check=True)
            subprocess.run(["apt-get", "-qq", "install", "-y", "ffmpeg"], check=True)

    try:
        importlib.import_module("hf_transfer")
        os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "1"
        hf_fast = True
    except Exception:
        os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "0"
        hf_fast = False

    torch_patched = apply_torch_weights_only_compat()
    vram = check_vram_gib(min_gib=min_vram_gib)
    if install_packages and not vram["ok"]:
        raise RuntimeError(
            f"InfiniteTalk 14B 720P requires >= {min_vram_gib} GiB VRAM (got {vram})"
        )
    return {
        "pipeline_version": PIPELINE_VERSION,
        "engine": "InfiniteTalk 14B 720P + FusionX 8-step LoRA",
        "hf_transfer_enabled": hf_fast,
        "torch_weights_only_compat": torch_patched,
        "vram": vram,
    }


def main() -> int:
    p = argparse.ArgumentParser(description="Colab environment bootstrap for InfiniteTalk 14B 720P")
    p.add_argument("--check-only", action="store_true")
    p.add_argument("--min-vram-gib", type=float, default=float(os.environ.get("OCS_IT720_MIN_VRAM_GIB", str(MIN_VRAM_GIB))))
    args = p.parse_args()
    report = install_it720_dependencies(install_packages=not args.check_only, min_vram_gib=args.min_vram_gib)
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
