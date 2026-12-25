"""Generate runnable, Drive-persistent Colab training notebooks (nbformat v4.5) with AST checks."""
from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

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

    cells: List[Dict[str, Any]] = []
    cells.append(_md_cell(
        f"# Open Creator Studio · Drive 持久化训练 Notebook\n\n"
        f"- **训练模式**：`{norm_mode}`\n"
        f"- **GPU 档位**：`{gpu_profile}`（`eff_bs={gp['eff_bs']}`, `micro_bs={gp['micro_bs']}`, "
        f"`grad_accum={gp['grad_accum']}`, `chunked_vae={gp['chunked_vae']}`, "
        f"`allow_infinitetalk_720p={gp['allow_infinitetalk_720p']}`）\n"
        f"- **持久化原则**：所有中间权重与最终评估报告先写 `.tmp` 再 `os.replace` 原子落盘至 Google Drive，"
        f"并在 `finally` 中核验 SHA-256、执行 `os.sync()` / `drive.flush_and_unmount()` / 自动释放 GPU。"
    ))

    # Cell 1: Drive mount + safe tar extraction + PyTorch 2.6+ compat + real VRAM probe
    cells.append(_code_cell(f"""
import hashlib
import json
import os
import shutil
import tarfile
import time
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
AUTO_UNASSIGN_AFTER_DONE = {_py_lit(bool(auto_unassign_after_done))}

drive.mount("/content/drive")

DRIVE_RUN_DIR = Path({_py_lit(mount_root)}) / {_py_lit(drive_subdir)}
DRIVE_RUN_DIR.mkdir(parents=True, exist_ok=True)
ARCHIVE_PATH = DRIVE_RUN_DIR / {_py_lit(archive_name)}
EXPECTED_SHA256 = {_py_lit(expected_sha256)}
WORK_DIR = Path({_py_lit(work_dir)})
DATASET_DIR = WORK_DIR / "dataset"
REGISTRY_PATH = DRIVE_RUN_DIR / "artifacts_sha256.json"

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

def atomic_copy_to_drive(src: Path, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)
    return sha256_file(dst)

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
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()
    extracted = 0
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            mp = PurePosixPath(member.name)
            if mp.is_absolute() or ".." in mp.parts:
                raise ValueError(f"Unsafe tar member path blocked: {{member.name}}")
            if member.issym() or member.islnk():
                raise ValueError(f"Symlink/hardlink tar member blocked: {{member.name}}")
            out_path = (dest_resolved / member.name).resolve()
            if out_path != dest_resolved and dest_resolved not in out_path.parents:
                raise ValueError(f"Tar path escape blocked: {{member.name}}")
        for member in tf.getmembers():
            tf.extract(member, path=dest_resolved)
            if member.isfile():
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
    if float(stats["tilt_span_db"]) > TTS_CONFIG["tilt_span_db_max"]:
        raise ValueError(f"TTS gate blocked: tilt_span_db={{stats['tilt_span_db']}} > {{TTS_CONFIG['tilt_span_db_max']}}")
    if float(stats["total_speech_sec"]) < TTS_CONFIG["total_speech_sec_min"]:
        raise ValueError(f"TTS gate blocked: total_speech_sec={{stats['total_speech_sec']}} < {{TTS_CONFIG['total_speech_sec_min']}}")
    if not bool(stats.get("single_mic_session", False)):
        raise ValueError("TTS gate blocked: single_mic_session must be True")

TTS_WORK_OUT = WORK_DIR / "tts_out"
TTS_DRIVE_OUT = DRIVE_RUN_DIR / str(TTS_CONFIG.get("output_subdir") or "tts_out")
TTS_WORK_OUT.mkdir(parents=True, exist_ok=True)
TTS_DRIVE_OUT.mkdir(parents=True, exist_ok=True)

tts_stats_candidates = [DATASET_DIR / "tts_manifest_stats.json", DRIVE_RUN_DIR / "tts_manifest_stats.json"]
tts_stats_path = next((p for p in tts_stats_candidates if p.exists()), None)
if tts_stats_path is None:
    raise FileNotFoundError("Missing tts_manifest_stats.json in dataset archive or Drive run dir.")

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
]
subprocess.run(tts_cmd, check=True)

tts_ckpt_candidates = sorted(TTS_WORK_OUT.glob("*.safetensors")) + sorted(TTS_WORK_OUT.glob("*.pth"))
if not tts_ckpt_candidates:
    raise FileNotFoundError(f"No TTS checkpoint emitted in {{TTS_WORK_OUT}}")

tts_ckpt_drive = TTS_DRIVE_OUT / tts_ckpt_candidates[-1].name
atomic_copy_to_drive(tts_ckpt_candidates[-1], tts_ckpt_drive)
register_artifact("tts_checkpoint", tts_ckpt_drive)

tts_eval_summary = {{
    "status": "completed",
    "base_model": TTS_CONFIG["base_model"],
    "manifest_stats": tts_stats,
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
    if float(stats["silent_closed_ratio"]) < DH_CONFIG["silent_ratio"]:
        raise ValueError(
            f"Avatar gate blocked: silent_closed_ratio={{stats['silent_closed_ratio']}} < {{DH_CONFIG['silent_ratio']}}"
        )
    if abs(int(stats["av_lag_frames"])) > 1:
        raise ValueError(f"Avatar gate blocked: av_lag_frames={{stats['av_lag_frames']}} (must be <= 1, target 0)")
    lap_min = float(DH_CONFIG.get("mouth_lap_med_min", 6.4))
    if float(stats["mouth_lap_med"]) < lap_min:
        raise ValueError(f"Avatar gate blocked: mouth_lap_med={{stats['mouth_lap_med']}} < {{lap_min}}")

DH_WORK_OUT = WORK_DIR / "avatar_out"
DH_DRIVE_OUT = DRIVE_RUN_DIR / str(DH_CONFIG.get("output_subdir") or "avatar_out")
DH_WORK_OUT.mkdir(parents=True, exist_ok=True)
DH_DRIVE_OUT.mkdir(parents=True, exist_ok=True)

av_stats_candidates = [DATASET_DIR / "avatar_manifest_stats.json", DRIVE_RUN_DIR / "avatar_manifest_stats.json"]
av_stats_path = next((p for p in av_stats_candidates if p.exists()), None)
if av_stats_path is None:
    raise FileNotFoundError("Missing avatar_manifest_stats.json in dataset archive or Drive run dir.")

av_stats = json.loads(av_stats_path.read_text(encoding="utf-8"))
assert_avatar_gate(av_stats)

silent_quotas = allocate_silent_quotas(EFF_BS, MICRO_BS, DH_CONFIG["silent_ratio"])
assert sum(silent_quotas) == int(round(EFF_BS * DH_CONFIG["silent_ratio"]))

train_script = DATASET_DIR / str(DH_CONFIG.get("train_script") or "scripts/train_musetalk15.py")
if not train_script.exists():
    raise FileNotFoundError(f"Missing avatar training script inside dataset archive: {{train_script}}")

def run_avatar_phase(phase_name: str, lr: float, mouth_edge_grad: float) -> Path:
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
        "--silent_quotas", json.dumps(silent_quotas),
        "--lr", str(lr),
        "--mouth_edge_grad", str(mouth_edge_grad),
        "--sync_every_steps", str(DH_CONFIG["checkpoint_sync_every_steps"]),
    ]
    subprocess.run(cmd, check=True)
    ckpt = phase_out / "unet_avatar_fp16.pth"
    if not ckpt.exists():
        raise FileNotFoundError(f"Expected checkpoint missing after {{phase_name}}: {{ckpt}}")
    return ckpt

p1_ckpt = run_avatar_phase(
    "phase1_base",
    lr=float(DH_CONFIG.get("phase1_lr", 2e-5)),
    mouth_edge_grad=float(DH_CONFIG.get("phase1_mouth_edge_grad", 0.5)),
)
atomic_copy_to_drive(p1_ckpt, DH_DRIVE_OUT / "unet_avatar_phase1_fp16.pth")

p2_ckpt = run_avatar_phase(
    "phase2_polish",
    lr=float(DH_CONFIG["polish_lr"]),
    mouth_edge_grad=float(DH_CONFIG["mouth_edge_grad_p2"]),
)
final_ckpt_drive = DH_DRIVE_OUT / "unet_avatar_fp16.pth"
atomic_copy_to_drive(p2_ckpt, final_ckpt_drive)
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

    # Cell 5: try...finally artifact integrity verification, sync, unmount, and auto-release
    cells.append(_code_cell("""
# Final Cell: Verify all Drive artifacts & SHA-256, then flush, unmount, and auto-unassign.
import json
import os
import time

try:
    if REGISTRY_PATH.exists():
        reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        verified = {}
        for name, meta in reg.items():
            p = Path(meta["path"])
            if not p.exists():
                raise FileNotFoundError(f"Registered artifact missing on Drive: {name} -> {p}")
            sz = p.stat().st_size
            if sz <= 0 or sz != int(meta["bytes"]):
                raise ValueError(f"Artifact size mismatch for {name}: got {sz}, expected {meta['bytes']}")
            digest = sha256_file(p)
            if digest != meta["sha256"]:
                raise ValueError(f"Artifact SHA-256 mismatch for {name}: got {digest}, expected {meta['sha256']}")
            verified[name] = {"bytes": sz, "sha256": digest, "verified": True}
        print(json.dumps({"status": "artifacts_verified", "artifacts": verified}, ensure_ascii=False))
    else:
        print(json.dumps({"status": "no_artifacts_registered"}, ensure_ascii=False))
finally:
    os.sync()
    time.sleep(15)
    drive.flush_and_unmount()
    if AUTO_UNASSIGN_AFTER_DONE:
        try:
            from google.colab import runtime
            runtime.unassign()
        except Exception as exc:
            print(f"Manual runtime disconnect needed: {exc}")
"""))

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
