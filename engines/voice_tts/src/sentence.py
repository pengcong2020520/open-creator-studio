"""One isolated, already-authorized utterance. No profile or model discovery."""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

from . import audio_ops, normalizer


def pronunciation(line: dict) -> dict:
    """Apply just the confirmed line's projection of the lexicon, never the display layer."""
    text = line["spoken_text"]
    lex = line.get("lexicon") or {}
    # Do not accept executable regex rules or backend commands from a script.
    rules = {k: lex.get(k, []) for k in ("english_terms", "domain_acronyms", "polyphones")}
    try:
        spoken, changes, hints = normalizer.apply_lexicon_with_boundaries(text, rules)
    except re.error as exc:
        raise ValueError("请核对本句的读音表") from exc
    if (not any(c.isalnum() for c in spoken)
            or any(mark in spoken for mark in ("【", "】", "[[", "]]", "\0"))):
        raise ValueError("请先确认纯口播文字，去掉导演标记或语音指令")
    return {"spoken_text": spoken, "changes": changes, "hints": hints}


def version(backend: str) -> str:
    if backend == "wav":
        return "pcm-copy@1"
    if backend == "say" and sys.platform == "darwin":
        return f"say-pcm@1/macOS-{platform.mac_ver()[0]}"
    raise ValueError("缺本地通用语音，请交本人录制的 PCM WAV")


def audit_settings() -> dict:
    defaults = audio_ops._load_audio_defaults()
    return {"pipeline": defaults["pipeline_version"], "audit": defaults["audit"]}


def synthesize(spoken: str, identity: str, rate: int, output: Path):
    """Explicit built-in voices only. say silently falls back for unknown voices."""
    program = shutil.which("say", path=os.defpath) if sys.platform == "darwin" else None
    if not program or identity not in ("Tingting", "Samantha"):
        raise ValueError("本机未接入此通用声线，请改用已许可的句音 WAV")
    if type(rate) is not int or rate <= 0:
        raise ValueError("需要已确认的每分钟语速")
    env = {"PATH": os.defpath, "HOME": str(output.parent), "TMPDIR": str(output.parent)}
    options = dict(cwd=output.parent, env=env, capture_output=True, check=True, timeout=60)
    installed = subprocess.run([program, "-v", "?"], **options).stdout.decode()
    if not any(row.split()[:1] == [identity] for row in installed.splitlines()):
        raise ValueError("本机没有指定的通用声线，请改用已许可的句音 WAV")
    subprocess.run([program, "-v", identity, "-r", str(rate), "-o", output, "--file-format=WAVE",
                    "--data-format=LEI16@24000", "-f", "-"], input=spoken.encode(), **options)


def measure(path: Path) -> dict:
    """Keep every original sample. A technical tail warning is not a listening verdict."""
    try:
        with wave.open(str(path), "rb") as handle:
            frames = handle.getnframes()
            channels = handle.getnchannels()
        samples, hz, bits = audio_ops.read_wav_mono(path)
    except (EOFError, wave.Error) as exc:
        raise ValueError("句音需要完整的 PCM WAV") from exc
    if frames != len(samples) or not any(samples):
        raise ValueError("句音为空、截断或静音，请检查原件")
    duration = round(frames * 1000 / hz)
    if duration < 1:
        raise ValueError("句音不足一毫秒")
    checks = audio_ops.audit_wav(path)["checks"]
    return {"duration_ms": duration, "source_ms": [0, duration], "source_samples": [0, frames],
            "sample_rate": hz, "channels": channels, "bit_depth": bits, "checks": checks,
            "technical": {"warnings": [c["metric"] for c in checks if not c["pass"]],
                          "last_10ms_dbfs": round(audio_ops._rms_db(samples[-max(1, hz // 100):]), 2)}}
