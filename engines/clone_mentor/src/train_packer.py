"""Generate runnable, Drive-persistent Colab training notebooks (nbformat v4.5) with AST checks."""
from __future__ import annotations

import ast
import inspect
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.colab import protected_run
from .training_contract import run_training_stage

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def load_train_recipes(recipe_path: Optional[Path] = None) -> Dict[str, Any]:
    fp = recipe_path if recipe_path is not None else (TEMPLATES_DIR / "train_recipes.json")
    return json.loads(fp.read_text(encoding="utf-8"))


_DEFAULT_RECIPES_CFG = load_train_recipes()
GPU_PROFILES: Dict[str, Dict[str, Any]] = dict(_DEFAULT_RECIPES_CFG.get("gpu_profiles") or {})

MODE_ALIASES: Dict[str, str] = {
    "tts": "tts",
    "tts_qwen3": "tts",
    "avatar": "avatar",
    "dh_musetalk15": "avatar",
    "both": "both",
}


def strip_ipython_magics(src: str) -> str:
    """Replace IPython magic/shell lines (! / %) with empty lines for pure Python AST checks."""
    out: List[str] = []
    for ln in src.splitlines():
        if ln.lstrip().startswith(("!", "%")):
            out.append("")
        else:
            out.append(ln)
    return "\n".join(out)


def _to_lines(text: str) -> List[str]:
    lines = text.strip("\n").splitlines()
    return [ln + "\n" for ln in lines[:-1]] + ([lines[-1]] if lines else [])


def _md_cell(text: str) -> Dict[str, Any]:
    return {"cell_type": "markdown", "metadata": {}, "source": _to_lines(text)}


def _code_cell(text: str) -> Dict[str, Any]:
    ast.parse(strip_ipython_magics(text), filename="<colab_cell>")
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": _to_lines(text),
    }


def _py_lit(value: Any) -> str:
    """Safe Python literal serialization (valid Python bool/None + double-quoted strings)."""
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (int, float, str)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_py_lit(v) for v in value) + "]"
    if isinstance(value, dict):
        items = ", ".join(f"{json.dumps(str(k), ensure_ascii=False)}: {_py_lit(v)}" for k, v in value.items())
        return "{" + items + "}"
    return repr(value)


def build_training_notebook(
    mode: str = "both",
    gpu_profile: str = "L4",
    archive_name: str = "creator_dataset.tar",
    expected_sha256: str = "REPLACE_WITH_DATASET_SHA256",
    drive_subdir: str = "open_creator_studio_runs",
    silent_ratio: float = 0.125,
    auto_unassign_after_done: bool = True,
    recipe: Optional[str] = None,
    drive_mount_root: Optional[str] = None,
) -> Dict[str, Any]:
    if mode not in MODE_ALIASES:
        raise ValueError(f"Unsupported training mode: {mode}. Choose from {sorted(MODE_ALIASES.keys())}")
    norm_mode = MODE_ALIASES[mode]

    recipes_cfg = _DEFAULT_RECIPES_CFG
    recipe_key = recipes_cfg.get("default_recipe", "default_qwen3_musetalk")
    if recipe:
        cand_path = Path(recipe)
        if cand_path.is_file():
            custom = load_train_recipes(cand_path)
            recipes_cfg = custom
            recipe_key = custom.get("default_recipe") or next(iter((custom.get("recipes") or {}).keys()), recipe_key)
        else:
            recipe_key = recipe
    gpu_profiles = recipes_cfg.get("gpu_profiles") or GPU_PROFILES
    if gpu_profile not in gpu_profiles:
        raise ValueError(f"Unsupported gpu_profile: {gpu_profile}. Choose from {sorted(gpu_profiles.keys())}")
    if not (0.0 <= silent_ratio <= 0.25):
        raise ValueError("silent_ratio must be within [0.0, 0.25]")

    recipe_obj = (recipes_cfg.get("recipes") or {}).get(recipe_key)
    if not isinstance(recipe_obj, dict):
        raise ValueError(f"Unknown recipe '{recipe_key}'. Available: {sorted((recipes_cfg.get('recipes') or {}).keys())}")
    tts_recipe = dict(recipe_obj.get("tts") or {})
    av_recipe = dict(recipe_obj.get("avatar") or {})
    mount_root = drive_mount_root or str(recipes_cfg.get("drive_mount_root") or "/content/drive/MyDrive")
    work_dir = str(recipes_cfg.get("work_dir") or "/content/ocs_work")

    gp = gpu_profiles[gpu_profile]
    for name in (drive_subdir, archive_name, tts_recipe.get("output_subdir", "tts_out"),
                 av_recipe.get("output_subdir", "avatar_out")):
        if not name or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Use relative dataset and run subdirectories")
    if norm_mode in {"tts", "both"}:
        required = ("min_bandwidth_hz", "valley_silence_min_ms", "lr_talker", "lr_speaker_embedding",
                    "epochs", "stop_epoch", "freeze_text_embedding", "freeze_text_projection", "tokenizer",
                    "base_model", "tilt_span_db_max", "total_speech_sec_min")
        missing = [k for k in required if k not in tts_recipe]
        if missing:
            raise ValueError(f"Missing TTS recipe fields: {missing}")
        if (any(type(tts_recipe[k]) is not bool for k in ("freeze_text_embedding", "freeze_text_projection"))
                or any(type(tts_recipe[k]) is not int for k in ("epochs", "stop_epoch"))
                or not 1 <= tts_recipe["stop_epoch"] <= tts_recipe["epochs"]):
            raise ValueError("Invalid TTS epoch or freeze settings")

        for key in ("min_bandwidth_hz", "valley_silence_min_ms", "lr_talker", "lr_speaker_embedding",
                    "tilt_span_db_max", "total_speech_sec_min"):
            value = tts_recipe[key]
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (key.startswith("lr_") and not value):
                raise ValueError(f"Invalid TTS recipe setting: {key}")
    if norm_mode in {"avatar", "both"}:
        for key in ("polish_lr", "mouth_edge_grad_p2", "checkpoint_sync_every_steps", "engine"):
            if key not in av_recipe:
                raise ValueError(f"Missing avatar recipe field: {key}")
        if type(av_recipe["checkpoint_sync_every_steps"]) is not int or av_recipe["checkpoint_sync_every_steps"] <= 0:
            raise ValueError("Invalid checkpoint interval")
        for key in ("phase1_lr", "polish_lr", "mouth_lap_med_min", "mouth_edge_grad_p2", "phase1_mouth_edge_grad"):
            value = av_recipe.get(key, 1)
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (key.endswith("_lr") and not value):
                raise ValueError(f"Invalid avatar recipe setting: {key}")
    if any(type(gp[k]) is not int or gp[k] <= 0 for k in ("micro_bs", "grad_accum", "eff_bs")) or (
            gp["eff_bs"] != gp["micro_bs"] * gp["grad_accum"]):
        raise ValueError("Invalid effective batch size for GPU profile")
    json.dumps(recipe_obj, allow_nan=False)
    cells: List[Dict[str, Any]] = []
    cells.append(_md_cell(
        f"# Open Creator Studio · Drive 持久化训练 Notebook\n\n"
        f"- **训练模式**：`{norm_mode}`\n"
        f"- **GPU 档位**：`{gpu_profile}`（`eff_bs={gp['eff_bs']}`, `micro_bs={gp['micro_bs']}`, "
        f"`grad_accum={gp['grad_accum']}`, `chunked_vae={gp['chunked_vae']}`, "
        f"`allow_infinitetalk_720p={gp['allow_infinitetalk_720p']}`）\n"
        f"- **持久化原则**：所有中间权重与最终评估报告先写 `.tmp` 再 `os.replace` 原子落盘至 Google Drive，"
        f"写后核验 SHA-256。无论成功或失败，均在 `finally` 中执行 `os.sync()` / `drive.flush_and_unmount()` / 按设置释放 GPU。"
    ))

    # Cell 1: Drive mount + safe tar extraction + PyTorch 2.6+ compat + real VRAM probe
    cells.append(_code_cell(f"""
import hashlib
import json
import os
import shutil
import tarfile
import math
import uuid
from pathlib import Path, PurePosixPath
from google.colab import drive

# PyTorch 2.6+ checkpoint compatibility
os.environ["TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD"] = "1"
try:
    import torch
    _orig_torch_load = torch.load
    def _patched_torch_load(*args, **kwargs):
        kwargs.setdefault("weights_only", False)
        return _orig_torch_load(*args, **kwargs)
    torch.load = _patched_torch_load
except Exception as _exc:
    print(f"torch patch deferred: {{_exc}}")

MODE = {_py_lit(norm_mode)}
GPU_PROFILE = {_py_lit(gpu_profile)}
TARGET_VRAM_GB = {_py_lit(gp['vram_gb_min'])}
EFF_BS = {_py_lit(gp['eff_bs'])}
MICRO_BS = {_py_lit(gp['micro_bs'])}
GRAD_ACCUM = {_py_lit(gp['grad_accum'])}
CHUNKED_VAE = {_py_lit(gp['chunked_vae'])}
USE_GRAD_CKPT = {_py_lit(gp['use_grad_ckpt'])}
ALLOW_INFINITETALK_720P = {_py_lit(gp['allow_infinitetalk_720p'])}
SILENT_RATIO = {_py_lit(silent_ratio)}
drive.mount("/content/drive")

INPUT_ROOT = Path({_py_lit(mount_root)}) / {_py_lit(drive_subdir)}
ARCHIVE_PATH = INPUT_ROOT / {_py_lit(archive_name)}
EXPECTED_SHA256 = {_py_lit(expected_sha256)}
RUN_ID = uuid.uuid4().hex
DRIVE_RUN_DIR = INPUT_ROOT / "runs" / RUN_ID
WORK_DIR = Path({_py_lit(work_dir)}) / RUN_ID
DATASET_DIR = WORK_DIR / "dataset"
REGISTRY_PATH = DRIVE_RUN_DIR / "artifacts_sha256.json"
DRIVE_RUN_DIR.mkdir(parents=True, exist_ok=False)
WORK_DIR.mkdir(parents=True, exist_ok=False)

{inspect.getsource(run_training_stage)}

def measure(stats, key, minimum=0):
    v = stats.get(key)
    if type(v) not in (int, float) or not math.isfinite(v) or v < minimum:
        raise ValueError(f"Invalid training measurement: {{key}}")
    return v

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def atomic_write_json(target: Path, payload: dict) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    os.replace(tmp, target)
    return sha256_file(target)

def atomic_copy_to_drive(src: Path, dst: Path, receipt: dict) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    shutil.copy2(src, tmp)
    expected = receipt["checkpoint_sha256"]
    if sha256_file(tmp) != expected:
        raise RuntimeError("Drive copy differs from the training receipt")
    os.replace(tmp, dst)
    if sha256_file(dst) != expected:
        raise RuntimeError("Published checkpoint differs from the training receipt")
    return expected

def register_artifact(name: str, path: Path) -> None:
    registry = {{}}
    if REGISTRY_PATH.exists():
        registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    registry[name] = {{
        "path": str(path),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }}
    atomic_write_json(REGISTRY_PATH, registry)

def safe_extract_tar(archive: Path, dest: Path) -> int:
    dest.mkdir(parents=True, exist_ok=False)
    dest_resolved = dest.resolve()
    extracted = 0
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            mp = PurePosixPath(member.name)
            if mp.is_absolute() or ".." in mp.parts:
                raise ValueError(f"Unsafe tar member path blocked: {{member.name}}")
            if not member.isfile() and not member.isdir():
                raise ValueError(f"Symlink/hardlink tar member blocked: {{member.name}}")
            out_path = (dest_resolved / member.name).resolve()
            if out_path != dest_resolved and dest_resolved not in out_path.parents:
                raise ValueError(f"Tar path escape blocked: {{member.name}}")
        for member in tf.getmembers():
            target = dest_resolved / member.name
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tf.extractfile(member) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted += 1
    return extracted

# Real GPU VRAM detection with automatic micro_bs safety downgrade
VRAM_GB = 0.0
try:
    import torch
    if torch.cuda.is_available():
        props = torch.cuda.get_device_properties(0)
        VRAM_GB = props.total_memory / (1024 ** 3)
        if VRAM_GB < TARGET_VRAM_GB:
            print(f"WARN: detected VRAM {{VRAM_GB:.1f}} GB < target {{TARGET_VRAM_GB}} GB for {{GPU_PROFILE}}; auto-downgrading micro_bs.")
            if VRAM_GB < 32:
                MICRO_BS = min(MICRO_BS, 4)
                CHUNKED_VAE = True
                USE_GRAD_CKPT = True
                ALLOW_INFINITETALK_720P = False
            elif VRAM_GB < 68:
                MICRO_BS = min(MICRO_BS, 8)
                ALLOW_INFINITETALK_720P = False
            GRAD_ACCUM = max(1, EFF_BS // MICRO_BS)
except Exception as _exc:
    print(f"VRAM probe note: {{_exc}}")

if not ARCHIVE_PATH.exists():
    raise FileNotFoundError(f"Upload {{ARCHIVE_PATH}} to Google Drive before running.")

ACTUAL_SHA = sha256_file(ARCHIVE_PATH)
if EXPECTED_SHA256 != "REPLACE_WITH_DATASET_SHA256" and ACTUAL_SHA != EXPECTED_SHA256:
    raise ValueError(f"Dataset SHA-256 mismatch: expected {{EXPECTED_SHA256}}, got {{ACTUAL_SHA}}")

FILE_COUNT = safe_extract_tar(ARCHIVE_PATH, DATASET_DIR)
print(json.dumps({{
    "status": "stage1_ready",
    "mode": MODE,
    "gpu_profile": GPU_PROFILE,
    "vram_gb": round(VRAM_GB, 2),
    "eff_bs": EFF_BS,
    "micro_bs": MICRO_BS,
    "grad_accum": GRAD_ACCUM,
    "chunked_vae": CHUNKED_VAE,
    "extracted_files": FILE_COUNT,
    "archive_sha256": ACTUAL_SHA,
}}, ensure_ascii=False))
"""))

    # Cell 2: Pure-Python dependency installation (packages loaded from recipe)
    tts_extra_pkgs = list(tts_recipe.get("extra_pip_packages") or [])
    av_extra_pkgs = list(av_recipe.get("extra_pip_packages") or [])
    cells.append(_code_cell(f"""
import importlib
import shutil
import subprocess
import sys

def pip_install(packages):
    cmd = [sys.executable, "-m", "pip", "install", "-q"] + list(packages)
    subprocess.run(cmd, check=True)

base_pkgs = [
    "transformers>=4.46.0",
    "accelerate>=0.34.0",
    "soundfile>=0.12.1",
    "librosa>=0.10.2",
    "diffusers>=0.31.0",
    "einops>=0.8.0",
    "hf_transfer>=0.1.8",
]
if MODE in ("tts", "both"):
    base_pkgs.extend({_py_lit(tts_extra_pkgs)})
if MODE in ("avatar", "both"):
    base_pkgs.extend({_py_lit(av_extra_pkgs)})

pip_install(base_pkgs)

try:
    importlib.import_module("hf_transfer")
    os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "1"
    hf_transfer_enabled = True
except Exception:
    os.environ["HF_HUB_ENABLE_HF_TRANSFER"] = "0"
    hf_transfer_enabled = False

if shutil.which("ffmpeg") is None:
    subprocess.run(["apt-get", "-qq", "update"], check=True)
    subprocess.run(["apt-get", "-qq", "install", "-y", "ffmpeg"], check=True)

print(json.dumps({{
    "status": "env_ready",
    "mode": MODE,
    "hf_transfer_enabled": hf_transfer_enabled,
    "ffmpeg": shutil.which("ffmpeg"),
}}, ensure_ascii=False))
"""))

    # Cell 3: TTS SFT stage (parameterized from recipe)
    if norm_mode in {"tts", "both"}:
        tts_cfg_payload = {k: v for k, v in tts_recipe.items() if k != "extra_pip_packages"}
        cells.append(_code_cell(f"""
# Stage A: TTS SFT execution + atomic Drive sync (recipe-driven)
TTS_CONFIG = {_py_lit(tts_cfg_payload)}

def assert_tts_gate(stats: dict) -> None:
    if measure(stats, "tilt_span_db") > TTS_CONFIG["tilt_span_db_max"]:
        raise ValueError(f"TTS gate blocked: tilt_span_db={{stats['tilt_span_db']}} > {{TTS_CONFIG['tilt_span_db_max']}}")
    if measure(stats, "total_speech_sec") < TTS_CONFIG["total_speech_sec_min"]:
        raise ValueError(f"TTS gate blocked: total_speech_sec={{stats['total_speech_sec']}} < {{TTS_CONFIG['total_speech_sec_min']}}")
    if measure(stats, "bandwidth_hz") < TTS_CONFIG["min_bandwidth_hz"]:
        raise ValueError("TTS gate blocked: bandwidth_hz below recipe minimum")
    if measure(stats, "valley_silence_ms") < TTS_CONFIG["valley_silence_min_ms"]:
        raise ValueError("TTS gate blocked: valley_silence_ms below recipe minimum")
    if stats.get("single_mic_session") is not True:
        raise ValueError("TTS gate blocked: single_mic_session must be True")

TTS_WORK_OUT = WORK_DIR / "tts_out"
TTS_DRIVE_OUT = DRIVE_RUN_DIR / str(TTS_CONFIG.get("output_subdir") or "tts_out")
TTS_WORK_OUT.mkdir(parents=True, exist_ok=True)
TTS_DRIVE_OUT.mkdir(parents=True, exist_ok=True)

tts_stats_path = DATASET_DIR / "tts_manifest_stats.json"
tts_stats = json.loads(tts_stats_path.read_text(encoding="utf-8"))
assert_tts_gate(tts_stats)

tts_manifest_path = DATASET_DIR / "tts_manifest.jsonl"
if not tts_manifest_path.exists():
    raise FileNotFoundError("Missing tts_manifest.jsonl inside extracted dataset.")

bundled_sft = DATASET_DIR / str(TTS_CONFIG.get("bundled_script") or "scripts/sft_12hz.py")
official_sft = Path(str(TTS_CONFIG.get("fallback_script") or "/content/sft_entrypoint.py"))
sft_script = bundled_sft if bundled_sft.exists() else (official_sft if official_sft.exists() else None)
if sft_script is None:
    raise FileNotFoundError(f"Missing TTS training entrypoint: {{bundled_sft}} or {{official_sft}}")

tts_cmd = [
    sys.executable, str(sft_script),
    "--init_model_path", TTS_CONFIG["base_model"],
    "--train_jsonl", str(tts_manifest_path),
    "--output_model_path", str(TTS_WORK_OUT),
    "--batch_size", str(MICRO_BS),
    "--grad_accum", str(GRAD_ACCUM),
    "--lr", str(TTS_CONFIG["lr_talker"]),
    "--num_epochs", str(TTS_CONFIG["epochs"]),
    "--tokenizer", str(TTS_CONFIG["tokenizer"]),
    "--lr_speaker_embedding", str(TTS_CONFIG["lr_speaker_embedding"]),
    "--stop_epoch", str(TTS_CONFIG["stop_epoch"]),
    "--freeze_text_embedding", str(int(TTS_CONFIG["freeze_text_embedding"])),
    "--freeze_text_projection", str(int(TTS_CONFIG["freeze_text_projection"])),
    "--use_grad_ckpt", str(int(USE_GRAD_CKPT)),
]
tts_ckpt, tts_receipt = run_training_stage(tts_cmd, "tts", TTS_WORK_OUT, RUN_ID, ACTUAL_SHA, TTS_CONFIG)
tts_ckpt_drive = TTS_DRIVE_OUT / tts_ckpt.name
atomic_copy_to_drive(tts_ckpt, tts_ckpt_drive, tts_receipt)
register_artifact("tts_checkpoint", tts_ckpt_drive)

tts_eval_summary = {{
    "status": "completed",
    "base_model": TTS_CONFIG["base_model"],
    "manifest_stats": tts_stats,
    "receipt": tts_receipt,
    "effective_recipe": TTS_CONFIG,
    "checkpoint_file": tts_ckpt_drive.name,
    "checkpoint_sha256": sha256_file(tts_ckpt_drive),
    "micro_bs": MICRO_BS,
    "grad_accum": GRAD_ACCUM,
}}
tts_eval_path = TTS_DRIVE_OUT / "tts_eval_summary.json"
atomic_write_json(tts_eval_path, tts_eval_summary)
register_artifact("tts_eval_summary", tts_eval_path)
print(json.dumps(tts_eval_summary, ensure_ascii=False))
"""))

    # Cell 4: Avatar fine-tuning + holdout eval + optional high-res single-chunk opening (recipe-driven)
    if norm_mode in {"avatar", "both"}:
        av_cfg_payload = {k: v for k, v in av_recipe.items() if k != "extra_pip_packages"}
        cells.append(_code_cell(f"""
# Stage B: Avatar two-phase fine-tuning + holdout eval (recipe-driven)
DH_CONFIG = {_py_lit(av_cfg_payload)}
DH_CONFIG["silent_ratio"] = SILENT_RATIO
DH_CONFIG["it720_single_chunk_enabled"] = ALLOW_INFINITETALK_720P

def allocate_silent_quotas(eff_bs: int, micro_bs: int, ratio: float):
    assert eff_bs % micro_bs == 0
    steps = eff_bs // micro_bs
    target = int(round(eff_bs * ratio))
    base, rem = divmod(target, steps)
    return [base + (1 if i < rem else 0) for i in range(steps)]

def assert_avatar_gate(stats: dict) -> None:
    if not DH_CONFIG["silent_ratio"] <= measure(stats, "silent_closed_ratio") <= 1:
        raise ValueError(
            f"Avatar gate blocked: silent_closed_ratio={{stats['silent_closed_ratio']}} < {{DH_CONFIG['silent_ratio']}}"
        )
    if type(stats.get("av_lag_frames")) is not int or abs(stats["av_lag_frames"]) > 1:
        raise ValueError(f"Avatar gate blocked: av_lag_frames={{stats['av_lag_frames']}} (must be <= 1, target 0)")
    lap_min = float(DH_CONFIG.get("mouth_lap_med_min", 6.4))
    if measure(stats, "mouth_lap_med") < lap_min:
        raise ValueError(f"Avatar gate blocked: mouth_lap_med={{stats['mouth_lap_med']}} < {{lap_min}}")

DH_WORK_OUT = WORK_DIR / "avatar_out"
DH_DRIVE_OUT = DRIVE_RUN_DIR / str(DH_CONFIG.get("output_subdir") or "avatar_out")
DH_WORK_OUT.mkdir(parents=True, exist_ok=True)
DH_DRIVE_OUT.mkdir(parents=True, exist_ok=True)

av_stats_path = DATASET_DIR / "avatar_manifest_stats.json"
av_stats = json.loads(av_stats_path.read_text(encoding="utf-8"))
assert_avatar_gate(av_stats)

silent_quotas = allocate_silent_quotas(EFF_BS, MICRO_BS, DH_CONFIG["silent_ratio"])
assert sum(silent_quotas) == int(round(EFF_BS * DH_CONFIG["silent_ratio"]))

train_script = DATASET_DIR / str(DH_CONFIG.get("train_script") or "scripts/train_musetalk15.py")
if not train_script.exists():
    raise FileNotFoundError(f"Missing avatar training script inside dataset archive: {{train_script}}")

stage_receipts = []
def run_avatar_phase(phase_name: str, lr: float, mouth_edge_grad: float, initial=None) -> Path:
    phase_out = DH_WORK_OUT / phase_name
    phase_out.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, str(train_script),
        "--dataset_dir", str(DATASET_DIR),
        "--output_dir", str(phase_out),
        "--drive_sync_dir", str(DH_DRIVE_OUT),
        "--phase", phase_name,
        "--micro_bs", str(MICRO_BS),
        "--grad_accum", str(GRAD_ACCUM),
        "--chunked_vae", str(int(CHUNKED_VAE)),
        "--use_grad_ckpt", str(int(USE_GRAD_CKPT)),
        "--silent_quotas", json.dumps(silent_quotas),
        "--lr", str(lr),
        "--mouth_edge_grad", str(mouth_edge_grad),
        "--sync_every_steps", str(DH_CONFIG["checkpoint_sync_every_steps"]),
    ]
    ckpt, receipt = run_training_stage(cmd, phase_name, phase_out, RUN_ID, ACTUAL_SHA, DH_CONFIG, initial)
    stage_receipts.append(receipt)
    return ckpt

p1_ckpt = run_avatar_phase(
    "phase1_base",
    lr=float(DH_CONFIG.get("phase1_lr", 2e-5)),
    mouth_edge_grad=float(DH_CONFIG.get("phase1_mouth_edge_grad", 0.5)),
)
p1_drive = DH_DRIVE_OUT / "unet_avatar_phase1_fp16.pth"
atomic_copy_to_drive(p1_ckpt, p1_drive, stage_receipts[0])
register_artifact("avatar_phase1", p1_drive)

p2_ckpt = run_avatar_phase(
    "phase2_polish",
    lr=float(DH_CONFIG["polish_lr"]),
    mouth_edge_grad=float(DH_CONFIG["mouth_edge_grad_p2"]),
    initial=p1_ckpt,
)
final_ckpt_drive = DH_DRIVE_OUT / "unet_avatar_fp16.pth"
atomic_copy_to_drive(p2_ckpt, final_ckpt_drive, stage_receipts[1])
register_artifact("avatar_unet_fp16", final_ckpt_drive)

eval_script = DATASET_DIR / str(DH_CONFIG.get("eval_script") or "scripts/eval_musetalk15_holdout.py")
holdout_metrics = {{}}
if eval_script.exists():
    eval_out = DH_WORK_OUT / "holdout_eval.json"
    subprocess.run([
        sys.executable, str(eval_script),
        "--checkpoint", str(final_ckpt_drive),
        "--dataset_dir", str(DATASET_DIR),
        "--ref_strategy", DH_CONFIG["inference_ref_strategy"],
        "--silence_gate_dbfs", str(DH_CONFIG["whisper_silence_gate_dbfs"]),
        "--audio_shift_frames", str(DH_CONFIG["audio_shift_frames"]),
        "--allow_pingpong", str(int(bool(DH_CONFIG.get("allow_pingpong", False)))),
        "--min_silence_run_frames", str(DH_CONFIG["min_silence_run_frames"]),
        "--edge_enter_weight", str(DH_CONFIG["edge_enter_weight"]),
        "--edge_exit_weight", str(DH_CONFIG["edge_exit_weight"]),
        "--circle_diameter_px", str(DH_CONFIG["golden_circle_diameter_px"]),
        "--iod_ratio_range", json.dumps(DH_CONFIG["golden_iod_ratio_range"]),
        "--out_json", str(eval_out),
    ], check=True)
    holdout_metrics = json.loads(eval_out.read_text(encoding="utf-8"))

it720_status = "skipped_requires_high_vram_gpu"
if ALLOW_INFINITETALK_720P:
    it_script = DATASET_DIR / str(DH_CONFIG.get("it720_script") or "scripts/run_it720_single_chunk.py")
    if it_script.exists():
        it_out = DH_DRIVE_OUT / "opening_it720_verify.json"
        subprocess.run([
            sys.executable, str(it_script),
            "--dataset_dir", str(DATASET_DIR),
            "--pad_to_frames", str(DH_CONFIG["it720_pad_to_frames"]),
            "--chunk_threshold_frames", str(DH_CONFIG["it720_chunk_threshold_frames"]),
            "--max_sec", str(DH_CONFIG["it720_opening_max_sec"]),
            "--out_json", str(it_out),
        ], check=True)
        it720_status = "verified_single_chunk"
    else:
        it720_status = "ready_script_not_bundled"

avatar_eval_report = {{
    "status": "completed",
    "engine": DH_CONFIG["engine"],
    "manifest_stats": av_stats,
    "stage_receipts": stage_receipts,
    "effective_recipe": DH_CONFIG,
    "silent_quotas": silent_quotas,
    "inference_contract": {{
        "ref_strategy": DH_CONFIG["inference_ref_strategy"],
        "whisper_silence_gate_dbfs": DH_CONFIG["whisper_silence_gate_dbfs"],
        "audio_shift_frames": DH_CONFIG["audio_shift_frames"],
        "allow_pingpong": bool(DH_CONFIG.get("allow_pingpong", False)),
    }},
    "it720_opening_status": it720_status,
    "holdout_metrics": holdout_metrics,
    "checkpoint_file": final_ckpt_drive.name,
    "checkpoint_sha256": sha256_file(final_ckpt_drive),
}}
avatar_eval_path = DH_DRIVE_OUT / "avatar_eval_report.json"
atomic_write_json(avatar_eval_path, avatar_eval_report)
register_artifact("avatar_eval_report", avatar_eval_path)
print(json.dumps(avatar_eval_report, ensure_ascii=False))
"""))

    # Use one invocation. A failure in any stage still reaches independent cleanup handlers.
    verify = """
registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
required = set()
if MODE in ("tts", "both"):
    required.update(("tts_checkpoint", "tts_eval_summary"))
if MODE in ("avatar", "both"):
    required.update(("avatar_phase1", "avatar_unet_fp16", "avatar_eval_report"))
if not required.issubset(registry):
    raise RuntimeError("Missing artifacts in this run")
for name, item in registry.items():
    path = Path(item["path"])
    if (not path.resolve().is_relative_to(DRIVE_RUN_DIR.resolve()) or path.is_symlink() or not path.is_file()
            or item["bytes"] <= 0 or item["bytes"] != path.stat().st_size or sha256_file(path) != item["sha256"]):
        raise RuntimeError(f"Unverified Drive artifact: {name}")
print(json.dumps({"status": "artifacts_verified", "run_id": RUN_ID, "registry": str(REGISTRY_PATH)}))
"""
    stages = ["".join(cell["source"]) for cell in cells if cell["cell_type"] == "code"]
    runner = protected_run([*stages, verify], auto_unassign=bool(auto_unassign_after_done))
    cells = [cells[0], _code_cell(runner)]
    cells[0]["id"] = "training-guide"
    cells[1]["id"] = "run-training"

    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.11"},
            "accelerator": "GPU",
        },
        "cells": cells,
    }
    return nb


def write_training_notebook(out_path: Path, **kwargs: Any) -> Dict[str, Any]:
    nb = build_training_notebook(**kwargs)
    code_cells = 0
    for cell in nb["cells"]:
        if cell["cell_type"] == "code":
            code_cells += 1
            src = "".join(cell["source"])
            ast.parse(strip_ipython_magics(src), filename=f"<cell_{code_cells}>")
    out_path = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(nb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "notebook_path": str(out_path),
        "nbformat": f"{nb['nbformat']}.{nb['nbformat_minor']}",
        "code_cells_ast_verified": code_cells,
        "mode": MODE_ALIASES.get(str(kwargs.get("mode", "both")), str(kwargs.get("mode", "both"))),
        "gpu_profile": kwargs.get("gpu_profile", "L4"),
    }
