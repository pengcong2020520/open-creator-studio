"""Automated recording auditor producing plain-Chinese actionable rework cards.

Supports:
  - Pure metrics JSON (for CI, agent pipelines, dry-run validation)
  - Real PCM WAV files (16-bit / 24-bit / 32-bit, auto-selecting loudest channel)
    using a pure-Python radix-2 FFT for real 95% energy rolloff bandwidth_hz
    and multi-segment spectral tilt span (tilt_span_db)
  - Real video container probes via optional ffprobe (clearly flagged as PARTIAL_CONTAINER_PASS)
"""
from __future__ import annotations

import cmath
import json
import math
import shutil
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"


def load_thresholds(override_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    base_file = TEMPLATES_DIR / "thresholds.json"
    data = json.loads(base_file.read_text(encoding="utf-8")).get("media_audit", {}) if base_file.is_file() else {}
    merged = {
        "tts": dict(data.get("tts") or {}),
        "digital_human": dict(data.get("digital_human") or {}),
    }
    if override_path is not None:
        ovr = json.loads(Path(override_path).read_text(encoding="utf-8"))
        src = ovr.get("media_audit") if isinstance(ovr.get("media_audit"), dict) else ovr
        for sec in ("tts", "digital_human"):
            if isinstance(src.get(sec), dict):
                merged[sec].update(src[sec])
    return merged


THRESHOLDS = load_thresholds()

UNMEASURED_CONTAINER_CHECKS = [
    "av_lag_frames",
    "face_lap_med",
    "mouth_lap_med",
    "listen_mar_in_max",
]


def _check_item(
    name: str,
    value: Any,
    rule: str,
    status: str,
    rework_cn: Optional[str] = None,
) -> Dict[str, Any]:
    out = {
        "metric": name,
        "value": value,
        "threshold": rule,
        "status": status,
    }
    if rework_cn and status in {"FAIL", "WARN"}:
        out["rework_cn"] = rework_cn
    return out


def _fft_radix2(x: List[complex]) -> List[complex]:
    """Pure-Python iterative Cooley-Tukey radix-2 FFT (len(x) must be power of 2)."""
    n = len(x)
    a = list(x)
    # Bit-reversal permutation
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            a[i], a[j] = a[j], a[i]

    size = 2
    while size <= n:
        half = size // 2
        angle = -2.0 * math.pi / size
        w_step = cmath.exp(1j * angle)
        for start in range(0, n, size):
            w = 1.0 + 0.0j
            for k in range(half):
                u = a[start + k]
                v = a[start + k + half] * w
                a[start + k] = u + v
                a[start + k + half] = u - v
                w *= w_step
        size <<= 1
    return a


def _hann_window(n: int) -> List[float]:
    if n <= 1:
        return [1.0] * n
    return [0.5 * (1.0 - math.cos(2.0 * math.pi * i / (n - 1))) for i in range(n)]


def _compute_real_spectrum_metrics(
    mono: List[float],
    sr: int,
    n_fft: int = 512,
) -> Tuple[float, float]:
    """
    Compute real 95% energy rolloff bandwidth_hz and multi-segment tilt_span_db
    (3.5-10 kHz / 150-3.5 kHz ratio across active speech frames).
    """
    if len(mono) < 16 or sr <= 0:
        return 0.0, 0.0

    # Floor to largest power-of-2 <= len(mono) (bounded to [16, n_fft]) so window never exceeds buffer.
    floor_pow2 = 1 << (len(mono).bit_length() - 1)
    win_len = max(16, min(n_fft, floor_pow2))
    hop = max(8, win_len // 2)
    window = _hann_window(win_len)

    # Frame energy threshold to select active frames
    frame_rms: List[Tuple[int, float]] = []
    for start in range(0, len(mono) - win_len + 1, hop):
        seg = mono[start:start + win_len]
        rms = math.sqrt(sum(s * s for s in seg) / win_len)
        frame_rms.append((start, rms))

    if not frame_rms:
        return 0.0, 0.0

    peak_rms = max(r for _, r in frame_rms)
    active_thresh = max(peak_rms * 0.10, 1e-5)
    active_starts = [s for s, r in frame_rms if r >= active_thresh]
    if not active_starts:
        active_starts = [frame_rms[0][0]]

    # Sample up to 64 evenly spaced active frames for fast deterministic FFT
    if len(active_starts) > 64:
        step = len(active_starts) / 64.0
        active_starts = [active_starts[int(i * step)] for i in range(64)]

    half = win_len // 2
    df = sr / float(win_len)
    psd_accum = [0.0] * (half + 1)
    tilts_db: List[float] = []

    low_lo = max(1, int(150.0 / df))
    low_hi = min(half, int(3500.0 / df))
    high_lo = max(low_hi + 1, int(3500.0 / df))
    high_hi = min(half, int(min(10000.0, sr / 2.0) / df))

    for start in active_starts:
        seg = mono[start:start + win_len]
        spec = _fft_radix2([complex(seg[i] * window[i], 0.0) for i in range(win_len)])
        power = [spec[k].real ** 2 + spec[k].imag ** 2 for k in range(half + 1)]
        for k in range(half + 1):
            psd_accum[k] += power[k]
        if high_hi >= high_lo and low_hi >= low_lo:
            e_low = sum(power[low_lo:low_hi + 1]) + 1e-18
            e_high = sum(power[high_lo:high_hi + 1]) + 1e-18
            tilts_db.append(10.0 * math.log10(e_high / e_low))

    total_energy = sum(psd_accum)
    if total_energy <= 1e-18:
        bandwidth_hz = 0.0
    else:
        target = total_energy * 0.95
        cum = 0.0
        roll_bin = half
        for k, p in enumerate(psd_accum):
            cum += p
            if cum >= target:
                roll_bin = k
                break
        bandwidth_hz = roll_bin * df

    if len(tilts_db) >= 2:
        tilt_span_db = max(tilts_db) - min(tilts_db)
    else:
        tilt_span_db = 0.0

    return round(bandwidth_hz, 1), round(tilt_span_db, 2)


def _audit_tts_metrics(m: Dict[str, Any], thresholds: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    t = (thresholds or THRESHOLDS)["tts"]
    checks: List[Dict[str, Any]] = []

    if "tilt_span_db" in m:
        v = float(m["tilt_span_db"])
        if v > t["tilt_span_db_max"]:
            st = "FAIL"
            msg = f"单场高频明暗极差 {v:.2f} dB 超过 8.0 dB 上限：请勿混拼不同麦克风或不同房间的录音，改为纯单场同麦重录并固定口距 15–20 cm。"
        elif v > t["tilt_span_db_ideal"]:
            st = "WARN"
            msg = f"明暗极差 {v:.2f} dB 已达底线但高于理想 6.0 dB：建议检查录制中途是否有明显抬头/远离麦克风动作。"
        else:
            st = "PASS"
            msg = None
        checks.append(_check_item("tts.tilt_span_db", round(v, 2), "<= 8.0 dB (理想 <= 6.0)", st, msg))

    if "bandwidth_hz" in m:
        v = float(m["bandwidth_hz"])
        if v < t["bandwidth_hz_floor"]:
            st = "FAIL"
            msg = f"有效带宽仅 {v:.0f} Hz（低于硬底 7500 Hz）：声音明显偏闷/被重压缩，请关闭平台通话降噪并使用 48 kHz 原轨直录。"
        elif v < t["bandwidth_hz_min"]:
            st = "WARN"
            msg = f"有效带宽 {v:.0f} Hz（理想 >= 9500 Hz）：建议检查麦克风海绵罩或录音采样率是否设为 48 kHz。"
        else:
            st = "PASS"
            msg = None
        checks.append(_check_item("tts.bandwidth_hz", round(v, 1), ">= 9500 Hz (硬底 >= 7500)", st, msg))

    if "clipping_samples" in m:
        v = int(m["clipping_samples"])
        st = "PASS" if v <= t["clipping_samples_max"] else "FAIL"
        msg = f"检测到 {v} 个削波爆麦样点：请将输入增益调低 3–6 dB，或在麦克风前略微侧偏 15° 防喷麦。" if st == "FAIL" else None
        checks.append(_check_item("tts.clipping_samples", v, "== 0", st, msg))

    if "snr_db" in m:
        v = float(m["snr_db"])
        st = "PASS" if v >= t["snr_db_min"] else "FAIL"
        msg = f"信噪比 {v:.1f} dB 偏低（要求 >= 25 dB）：请关闭空调/风扇/主机直吹，拉近麦位并铺设简单吸音软装后重录。" if st == "FAIL" else None
        checks.append(_check_item("tts.snr_db", round(v, 1), ">= 25.0 dB", st, msg))

    if "speech_rate_ups" in m:
        v = float(m["speech_rate_ups"])
        if v < t["speech_rate_ups_min"] or v > t["speech_rate_ups_max"]:
            st = "WARN"
            msg = f"语速 {v:.2f} 音节/秒 偏离稳态区间 [3.8, 5.8]：请按平时聊天节奏均匀朗读，避免过快赶词或过度拖沓。"
        else:
            st = "PASS"
            msg = None
        checks.append(_check_item("tts.speech_rate_ups", round(v, 2), "3.8–5.8 u/s", st, msg))

    if "tail_air_ms" in m:
        v = float(m["tail_air_ms"])
        if v < t["tail_air_ms_min"]:
            st = "FAIL"
            msg = f"尾气口仅 {v:.0f} ms（低于 80 ms 会教会模型急停吞尾音）：切分时保留真实房声尾音，谷底静音门槛 >= 140 ms。"
        elif v < t["tail_air_ms_ideal"]:
            st = "WARN"
            msg = f"尾气口 {v:.0f} ms（理想 >= 120 ms）：建议放宽句尾静音留白。"
        else:
            st = "PASS"
            msg = None
        checks.append(_check_item("tts.tail_air_ms", round(v, 1), ">= 80 ms (理想 >= 120)", st, msg))

    return checks


def _audit_dh_metrics(m: Dict[str, Any], thresholds: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    t = (thresholds or THRESHOLDS)["digital_human"]
    checks: List[Dict[str, Any]] = []
    is_listen = m.get("is_listening_clip", False)
    if type(is_listen) is not bool:
        raise ValueError("is_listening_clip must be boolean")

    if "bitrate_mbps" in m:
        v = float(m["bitrate_mbps"])
        min_req = t["bitrate_mbps_listen_floor"] if is_listen else t["bitrate_mbps_min"]
        st = "PASS" if v >= min_req else "FAIL"
        msg = (
            f"视频码率仅 {v:.2f} Mbps（要求 >= {min_req:.1f} Mbps）：OBS 请关闭低码率自动 VBR，"
            "改用 CBR >= 6–8 Mbps 或 CQP 16–18 重录，否则牙齿和嘴角会明显发软。"
            if st == "FAIL" else None
        )
        checks.append(_check_item("dh.bitrate_mbps", round(v, 2), f">= {min_req:.1f} Mbps", st, msg))

    if "height_px" in m:
        v = int(m["height_px"])
        st = "PASS" if v >= t["height_px_min"] else "FAIL"
        msg = f"画面垂直分辨率 {v}p 低于 1080p：请将采集与 OBS 输出设为 1920×1080 以上再录。" if st == "FAIL" else None
        checks.append(_check_item("dh.height_px", v, ">= 1080 px", st, msg))

    if "av_lag_frames" in m:
        v = int(m["av_lag_frames"])
        st = "PASS" if abs(v) <= t["av_lag_frames_abs_max"] else "FAIL"
        msg = (
            f"检测到音画偏移 {v:+d} 帧：入库前必须依据能量 onset 与口型互相关实测偏移将音频平移归零至 0 帧，"
            "否则模型会学成口型慢半拍。"
            if st == "FAIL" else None
        )
        checks.append(_check_item("dh.av_lag_frames", v, "== 0 frames", st, msg))

    if "face_lap_med" in m:
        v = float(m["face_lap_med"])
        st = "PASS" if v >= t["face_lap_med_min"] else "FAIL"
        msg = (
            f"人脸锐度 {v:.1f} 偏低（要求 >= 35.0）：优先改用白天自然窗光或正面柔光灯补光，检查镜头是否失焦或开启过度美颜磨皮。"
            if st == "FAIL" else None
        )
        checks.append(_check_item("dh.face_lap_med", round(v, 2), ">= 35.0", st, msg))

    if "mouth_lap_med" in m:
        v = float(m["mouth_lap_med"])
        st = "PASS" if v >= t["mouth_lap_med_min"] else "FAIL"
        msg = (
            f"唇齿锐度 {v:.2f} 偏低（要求 >= 6.4）：同时提升正面补光亮度与 OBS 码率（>= 6–8 Mbps），保持摄像头对焦清晰。"
            if st == "FAIL" else None
        )
        checks.append(_check_item("dh.mouth_lap_med", round(v, 2), ">= 6.4", st, msg))

    if "single_face_rate" in m:
        v = float(m["single_face_rate"])
        req = 1.0 if is_listen else t["single_face_rate_min"]
        st = "PASS" if v >= req else "FAIL"
        msg = f"单人正脸帧占比 {v:.3f} 低于 {req:.3f}：检查是否有人影入画、大幅侧转或手部遮挡面部。" if st == "FAIL" else None
        checks.append(_check_item("dh.single_face_rate", round(v, 4), f">= {req:.3f}", st, msg))

    if is_listen and "listen_mar_in_max" in m:
        v = m["listen_mar_in_max"]
        if type(v) not in (int, float) or not math.isfinite(v) or v < 0:
            raise ValueError("listen_mar_in_max must be a finite, nonnegative measurement")
        st = "PASS" if v <= t["listen_mar_in_max"] else "FAIL"
        msg = f"静听片最大张口度 MAR {v:.3f} > 0.080：存在微张嘴或嘟嘴帧，请剔除张口区间或单独重录放松闭口静听画面。" if st == "FAIL" else None
        checks.append(_check_item("dh.listen_mar_in_max", round(v, 4), "<= 0.080", st, msg))

    if "purple_glare" in m:
        v = float(m["purple_glare"])
        st = "PASS" if v <= t["purple_glare_max"] else "WARN"
        msg = f"镜片反光紫光比例 {v:.2f} > 0.10：将补光灯略微抬高并向两侧移开 30°–45°，避开屏幕直映镜片。" if st == "WARN" else None
        checks.append(_check_item("dh.purple_glare", round(v, 3), "<= 0.10", st, msg))

    if "max_abs_roll_deg" in m:
        v = float(m["max_abs_roll_deg"])
        st = "PASS" if v <= t["max_abs_roll_deg"] else "FAIL"
        msg = f"最大歪头角 {v:.1f}° > 10.0°：录制时保持自然坐姿与轻微头偏，避免大幅度摇晃。" if st == "FAIL" else None
        checks.append(_check_item("dh.max_abs_roll_deg", round(v, 1), "<= 10.0°", st, msg))

    return checks


def _decode_pcm_samples(raw: bytes, sampwidth: int, n_channels: int) -> List[List[float]]:
    """Decode 16-bit, 24-bit, or 32-bit little-endian PCM into per-channel floats in [-1, 1]."""
    if sampwidth == 2:
        total = len(raw) // 2
        ints = struct.unpack(f"<{total}h", raw[:total * 2])
        scale = 32768.0
    elif sampwidth == 3:
        total = len(raw) // 3
        ints_list: List[int] = []
        for i in range(0, total * 3, 3):
            b0, b1, b2 = raw[i], raw[i + 1], raw[i + 2]
            val = b0 | (b1 << 8) | (b2 << 16)
            if val & 0x800000:
                val -= 0x1000000
            ints_list.append(val)
        ints = ints_list
        scale = 8388608.0
    elif sampwidth == 4:
        total = len(raw) // 4
        ints = struct.unpack(f"<{total}i", raw[:total * 4])
        scale = 2147483648.0
    else:
        raise ValueError(f"Unsupported PCM bit depth: {sampwidth * 8}-bit (supported: 16, 24, 32)")

    frames = len(ints) // n_channels
    if frames == 0:
        raise ValueError("WAV file contains zero audio frames")
    channels: List[List[float]] = [[] for _ in range(n_channels)]
    for f in range(frames):
        base = f * n_channels
        for ch in range(n_channels):
            channels[ch].append(ints[base + ch] / scale)
    return channels


def _read_wav_metrics(wav_path: Path) -> Dict[str, Any]:
    """Pure stdlib acoustic audit on 16/24/32-bit PCM mono/multi-channel WAV."""
    with wave.open(str(wav_path), "rb") as w:
        n_channels = w.getnchannels()
        sampwidth = w.getsampwidth()
        sr = w.getframerate()
        n_frames = w.getnframes()
        raw = w.readframes(n_frames)

    channels = _decode_pcm_samples(raw, sampwidth, n_channels)

    # Select channel with highest RMS energy automatically
    channel_rms = [
        math.sqrt(sum(s * s for s in ch) / max(1, len(ch)))
        for ch in channels
    ]
    selected_ch = max(range(n_channels), key=lambda i: channel_rms[i])
    mono = channels[selected_ch]

    duration_sec = len(mono) / float(max(1, sr))
    clipping = sum(1 for x in mono if abs(x) >= 0.999)

    win = max(1, int(sr * 0.02))
    rms_list: List[float] = []
    for i in range(0, len(mono) - win + 1, win):
        seg = mono[i:i + win]
        e = sum(s * s for s in seg) / len(seg)
        rms_list.append(math.sqrt(max(e, 1e-12)))

    if not rms_list:
        snr_db = 0.0
        tail_air_ms = 0.0
    else:
        rms_sorted = sorted(rms_list)
        noise_floor = rms_sorted[max(0, int(len(rms_sorted) * 0.05))]
        signal_p95 = rms_sorted[min(len(rms_sorted) - 1, int(len(rms_sorted) * 0.95))]
        snr_db = 20.0 * math.log10(max(signal_p95, 1e-9) / max(noise_floor, 1e-9))
        thresh = max(signal_p95 * 0.05, 1e-5)
        tail_frames = 0
        for r in reversed(rms_list):
            if r <= thresh:
                tail_frames += 1
            else:
                break
        tail_air_ms = tail_frames * 20.0

    bandwidth_hz, tilt_span_db = _compute_real_spectrum_metrics(mono, sr, n_fft=512)

    return {
        "duration_sec": round(duration_sec, 3),
        "sample_rate_hz": sr,
        "bit_depth": sampwidth * 8,
        "channels": n_channels,
        "selected_channel": selected_ch,
        "clipping_samples": clipping,
        "snr_db": round(snr_db, 2),
        "bandwidth_hz": bandwidth_hz,
        "tilt_span_db": tilt_span_db,
        "tail_air_ms": round(tail_air_ms, 1),
    }


def _read_video_metrics_ffprobe(video_path: Path) -> Dict[str, Any]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe not found on PATH; provide a metrics JSON file for offline audit.")
    proc = subprocess.run(
        [
            ffprobe, "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", str(video_path),
        ],
        capture_output=True, text=True, timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    vstream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not vstream:
        raise RuntimeError("No video stream found in file.")
    fmt = data.get("format", {})
    br_bps = int(fmt.get("bit_rate") or vstream.get("bit_rate") or 0)
    return {
        "height_px": int(vstream.get("height") or 0),
        "width_px": int(vstream.get("width") or 0),
        "bitrate_mbps": round(br_bps / 1_000_000.0, 3),
        "duration_sec": round(float(fmt.get("duration") or 0.0), 3),
    }


def audit_metrics(
    payload: Dict[str, Any],
    thresholds: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    active_thresholds = thresholds or THRESHOLDS
    checks: List[Dict[str, Any]] = []
    if isinstance(payload.get("tts"), dict):
        checks.extend(_audit_tts_metrics(payload["tts"], active_thresholds))
    if isinstance(payload.get("digital_human"), dict):
        checks.extend(_audit_dh_metrics(payload["digital_human"], active_thresholds))

    dh = payload.get("digital_human")
    missing_listening = isinstance(dh, dict) and dh.get("is_listening_clip") and "listen_mar_in_max" not in dh
    if not checks and not missing_listening:
        raise ValueError("No auditable metrics found. Expected 'tts' and/or 'digital_human' section.")

    fail_count = sum(1 for c in checks if c["status"] == "FAIL")
    warn_count = sum(1 for c in checks if c["status"] == "WARN")
    overall = "FAIL" if fail_count > 0 else ("WARN" if warn_count > 0 else "PASS")
    rework_actions = [c["rework_cn"] for c in checks if c.get("rework_cn")]

    result = {
        "ok": fail_count == 0,
        "verdict": overall,
        "summary": {
            "total_checks": len(checks),
            "pass_count": sum(1 for c in checks if c["status"] == "PASS"),
            "warn_count": warn_count,
            "fail_count": fail_count,
        },
        "checks": checks,
        "rework_actions_cn": rework_actions,
    }
    if missing_listening:
        result["unmeasured_checks"] = ["dh.listen_mar_in_max"]
        result["rework_actions_cn"].append("静听素材缺少闭口测量值，请补测最大张口度。")
        if result["ok"]:
            result["verdict"] = "PARTIAL_LISTENING_AUDIT"
    return result


def audit_file(
    input_path: Path,
    mode: str = "auto",
    is_listening_clip: bool = False,
    thresholds_json: Optional[Path] = None,
) -> Dict[str, Any]:
    p = input_path.resolve()
    if not p.exists():
        raise FileNotFoundError(f"Audit input not found: {p}")
    suf = p.suffix.lower()
    active_thresholds = load_thresholds(thresholds_json)

    if suf == ".json":
        payload = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Expected an object with grouped metrics")
        dh = payload.get("digital_human")
        if is_listening_clip:
            if not isinstance(dh, dict):
                raise ValueError("--listening requires digital_human metrics")
            dh["is_listening_clip"] = True
        return audit_metrics(payload, thresholds=active_thresholds)

    if suf == ".wav" or mode == "wav":
        wm = _read_wav_metrics(p)
        res = audit_metrics({"tts": wm}, thresholds=active_thresholds)
        res["media_probe"] = wm
        return res

    if suf in {".mp4", ".mov", ".mkv", ".webm"} or mode == "video":
        vm = _read_video_metrics_ffprobe(p)
        vm["is_listening_clip"] = is_listening_clip
        res = audit_metrics({"digital_human": vm}, thresholds=active_thresholds)
        res["media_probe"] = vm
        res["unmeasured_checks"] = list(UNMEASURED_CONTAINER_CHECKS)
        if res["ok"]:
            res["verdict"] = "PARTIAL_CONTAINER_PASS"
            res["rework_actions_cn"].append(
                "容器参数已达标，仍需补测音画同步（av_lag_frames）、人脸/唇齿清晰度（face_lap_med/mouth_lap_med）与静听张口度。"
            )
        return res

    raise ValueError(f"Unsupported input file type for audit: {suf}")
