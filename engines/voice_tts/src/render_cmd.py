"""Build reproducible local TTS render commands (L0/L1/L2) from voice_config.json / presets + offline dry-run WAV."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, Optional

from .audio_ops import _make_room_tone, write_wav_mono

ENGINE_ROOT = Path(__file__).resolve().parents[1]
VOICE_DEFAULTS_PATH = ENGINE_ROOT / "presets" / "voice_defaults.json"


def _load_backend_defaults() -> Dict[str, Any]:
    data = json.loads(VOICE_DEFAULTS_PATH.read_text(encoding="utf-8"))
    return dict(data.get("backend") or {})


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

    bdef = _load_backend_defaults()
    pub, priv = _resolve_profile_paths(profile_dir)
    voice_cfg: Dict[str, Any] = {}
    cfg_path: Optional[Path] = None
    if priv is not None:
        candidate = priv / "voice" / "voice_config.json"
        if candidate.exists():
            cfg_path = candidate
            voice_cfg = json.loads(candidate.read_text(encoding="utf-8"))

    dna_lufs: Optional[float] = None
    if pub is not None and (pub / "brand_visual.json").exists():
        bv = json.loads((pub / "brand_visual.json").read_text(encoding="utf-8"))
        bgm = bv.get("bgm_profile") if isinstance(bv.get("bgm_profile"), dict) else {}
        if bgm.get("target_lufs_narration") is not None:
            dna_lufs = float(bgm["target_lufs_narration"])

    cli_module = str(voice_cfg.get("cli_module") or bdef.get("cli_module", "qwen_tts.cli"))
    sample_rate = int(voice_cfg.get("sample_rate_hz") or bdef.get("sample_rate_hz", 24000))
    eff_lufs = float(
        voice_cfg.get(
            "target_lufs_video",
            voice_cfg.get(
                "target_lufs_narration",
                dna_lufs if dna_lufs is not None else bdef.get("default_target_lufs", -14.0),
            ),
        )
    )

    if tier_up == "L0":
        model_id = str(voice_cfg.get("base_model") or bdef.get("base_model", ""))
        ref_audio = str(voice_cfg.get("ref_audio_path") or "<OPTIONAL_REF_AUDIO_WAV>")
        mode_desc = "L0 Zero-Shot (no fine-tuning required)"
    else:
        model_id = str(voice_cfg.get("finetuned_model_path") or "<PATH_TO_PRIVATE_FINETUNED_TTS_WEIGHT>")
        ref_audio = str(voice_cfg.get("ref_audio_path") or "<PATH_TO_PRIVATE_REF_AUDIO_WAV>")
        mode_desc = f"{tier_up} Fine-tuned single-session local TTS"

    wrapper_cli = str(voice_cfg.get("wrapper_cli") or "").strip() or None
    wrapper_cmd = None
    if wrapper_cli:
        wrapper_cmd = [
            wrapper_cli,
            "--script", "<CLEAN_SCRIPT_PATH>",
            "--out_dir", str(out_dir.resolve()),
            "--lufs", str(eff_lufs),
        ]

    cmd = [
        "python3", "-m", cli_module,
        "--model", model_id,
        "--plan", str(plan_path.resolve()),
        "--ref-audio", ref_audio,
        "--out-dir", str(out_dir.resolve()),
        "--sample-rate", str(sample_rate),
    ]

    dry_wav_written: Optional[str] = None
    if dry_run_wav is not None:
        sr = sample_rate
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
        "target_lufs": eff_lufs,
        "sample_rate_hz": sample_rate,
        "wrapper_cli": wrapper_cli,
        "wrapper_command": wrapper_cmd,
        "adapter_note": (
            "Map this deterministic command plan to your configured local TTS backend "
            "(override cli_module, base_model, and sample_rate_hz in private/voice/voice_config.json)."
        ),
        "command": cmd,
        "dry_run_wav": dry_wav_written,
    }
