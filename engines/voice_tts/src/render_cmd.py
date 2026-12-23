"""Build reproducible local Qwen3-TTS render commands (L0 Zero-Shot / L1 / L2) + offline dry-run WAV."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, Optional

from .audio_ops import _make_room_tone, write_wav_mono


def _resolve_profile_paths(profile_dir: Optional[Path]) -> tuple[Optional[Path], Optional[Path]]:
    if profile_dir is None:
        return None, None
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p, p.parent / "private"
    return p / "public", p / "private"


def build_render_command(
    plan_path: Path,
    out_dir: Path,
    tier: str = "L0",
    profile_dir: Optional[Path] = None,
    dry_run_wav: Optional[Path] = None,
) -> Dict[str, Any]:
    tier_up = tier.upper()
    if tier_up not in {"L0", "L1", "L2"}:
        raise ValueError(f"Unsupported tier '{tier}'. Choose from L0, L1, L2.")

    _, priv = _resolve_profile_paths(profile_dir)
    voice_cfg: Dict[str, Any] = {}
    cfg_path: Optional[Path] = None
    if priv is not None:
        candidate = priv / "voice" / "voice_config.json"
        if candidate.exists():
            cfg_path = candidate
            voice_cfg = json.loads(candidate.read_text(encoding="utf-8"))

    if tier_up == "L0":
        model_id = str(voice_cfg.get("base_model") or "Qwen/Qwen3-TTS-12Hz-1.7B-Base")
        ref_audio = str(voice_cfg.get("ref_audio_path") or "<OPTIONAL_REF_AUDIO_WAV>")
        mode_desc = "L0 Zero-Shot (no fine-tuning required)"
    else:
        model_id = str(voice_cfg.get("finetuned_model_path") or "<PATH_TO_PRIVATE_FINETUNED_TTS_WEIGHT>")
        ref_audio = str(voice_cfg.get("ref_audio_path") or "<PATH_TO_PRIVATE_REF_AUDIO_WAV>")
        mode_desc = f"{tier_up} Fine-tuned single-session Qwen3-TTS"

    wrapper_cli = str(voice_cfg.get("wrapper_cli") or "").strip() or None
    wrapper_cmd = None
    if wrapper_cli:
        wrapper_cmd = [
            wrapper_cli,
            "--script", "<CLEAN_SCRIPT_PATH>",
            "--out_dir", str(out_dir.resolve()),
            "--lufs", str(voice_cfg.get("target_lufs_video", voice_cfg.get("target_lufs_narration", -14.0))),
        ]

    cmd = [
        "python3", "-m", "qwen_tts.cli",
        "--model", model_id,
        "--plan", str(plan_path.resolve()),
        "--ref-audio", ref_audio,
        "--out-dir", str(out_dir.resolve()),
        "--sample-rate", "24000",
    ]

    dry_wav_written: Optional[str] = None
    if dry_run_wav is not None:
        sr = 24000
        dur = 0.6
        tone_n = int(sr * 0.45)
        bed = _make_room_tone(int(sr * dur), sr, floor_dbfs=-48.0, seed=12345)
        samples = list(bed)
        for i in range(tone_n):
            env = 1.0
            if i < 480:
                env = i / 480.0
            elif i > tone_n - 720:
                env = (tone_n - i) / 720.0
            samples[i] += 0.3 * env * math.sin(2.0 * math.pi * 240.0 * (i / sr))
        write_wav_mono(dry_run_wav, samples, sr=sr, bit_depth=16)
        dry_wav_written = str(dry_run_wav.resolve())

    return {
        "ok": True,
        "tier": tier_up,
        "mode_description": mode_desc,
        "voice_config_loaded": str(cfg_path) if cfg_path else None,
        "wrapper_cli": wrapper_cli,
        "wrapper_command": wrapper_cmd,
        "adapter_note": (
            "Map this deterministic command plan to your local Qwen3-TTS entrypoint "
            "(for example Qwen3TTSModel.from_pretrained / custom batch wrapper reading tts_plan.json)."
        ),
        "command": cmd,
        "dry_run_wav": dry_wav_written,
    }
