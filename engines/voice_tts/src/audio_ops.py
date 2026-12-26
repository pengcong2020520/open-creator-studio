"""Pure-stdlib 16/24-bit PCM WAV room-tone tail repair, equal-power stitching & v2.6 audit."""
from __future__ import annotations

import cmath
import hashlib
import json
import math
import random
import re
import struct
import wave
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .pace import check_sentence_break_pause

ENGINE_ROOT = Path(__file__).resolve().parents[1]
VOICE_DEFAULTS_PATH = ENGINE_ROOT / "presets" / "voice_defaults.json"


def _load_audio_defaults() -> Dict[str, Any]:
    return json.loads(VOICE_DEFAULTS_PATH.read_text(encoding="utf-8"))


def read_wav_mono(path: Path) -> Tuple[List[float], int, int]:
    """Read 16-bit or 24-bit PCM WAV into mono floats in [-1.0, 1.0]."""
    with wave.open(str(path), "rb") as w:
        n_ch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())

    if sw == 2:
        total = len(raw) // 2
        vals = struct.unpack(f"<{total}h", raw[:total * 2])
        scale = 32768.0
    elif sw == 3:
        total = len(raw) // 3
        vals_list: List[int] = []
        for i in range(0, total * 3, 3):
            v = raw[i] | (raw[i + 1] << 8) | (raw[i + 2] << 16)
            if v & 0x800000:
                v -= 0x1000000
            vals_list.append(v)
        vals = vals_list
        scale = 8388608.0
    else:
        raise ValueError(f"Unsupported PCM width {sw * 8}-bit (supported: 16, 24)")

    frames = len(vals) // max(1, n_ch)
    if n_ch <= 1 or frames == 0:
        mono = [vals[f * n_ch] / scale for f in range(frames)]
    else:
        # Automatically pick the channel with the highest RMS energy
        best_ch = 0
        best_e = -1.0
        for c in range(n_ch):
            e = 0.0
            for f in range(frames):
                v = vals[f * n_ch + c] / scale
                e += v * v
            if e > best_e:
                best_e = e
                best_ch = c
        mono = [vals[f * n_ch + best_ch] / scale for f in range(frames)]
    return mono, sr, sw * 8


def write_wav_mono(path: Path, samples: List[float], sr: int = 24000, bit_depth: int = 16) -> None:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = bytearray()
    for s in samples:
        clamped = max(-1.0, min(1.0, s))
        if bit_depth == 16:
            iv = max(-32768, min(32767, int(clamped * 32767)))
            buf.extend(struct.pack("<h", iv))
        elif bit_depth == 24:
            iv = max(-8388608, min(8388607, int(clamped * 8388607)))
            if iv < 0:
                iv += 0x1000000
            buf.extend(bytes((iv & 0xFF, (iv >> 8) & 0xFF, (iv >> 16) & 0xFF)))
        else:
            raise ValueError(f"Unsupported output bit_depth: {bit_depth}")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(bit_depth // 8)
        w.setframerate(sr)
        w.writeframes(bytes(buf))


def _make_room_tone(length: int, sr: int, floor_dbfs: float = -48.0, seed: int = 20261223) -> List[float]:
    """Deterministic gentle warm room-tone noise bed matching target dBFS."""
    rng = random.Random(seed)
    raw = [rng.gauss(0.0, 1.0) for _ in range(max(1, length))]
    # Simple 5-tap moving average low-pass for gentle natural room warmth
    smoothed: List[float] = []
    acc = 0.0
    for i, x in enumerate(raw):
        acc += x
        if i >= 5:
            acc -= raw[i - 5]
        smoothed.append(acc / min(5, i + 1))
    rms = math.sqrt(sum(v * v for v in smoothed) / len(smoothed) + 1e-12)
    target = 10.0 ** (floor_dbfs / 20.0)
    scale = target / rms
    return [v * scale for v in smoothed[:length]]


def _rms_db(samples: List[float]) -> float:
    if not samples:
        return -120.0
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    return 20.0 * math.log10(max(rms, 1e-6))


def repair_tail_with_room_tone(
    samples: List[float],
    sr: int,
    fade_ms: float = 30.0,
    floor_dbfs: float = -48.0,
) -> List[float]:
    """
    v2.6 tail repair: eliminate digital-zero cliffs (-80/-120 dB) via smooth raised-cosine
    fade + gentle continuous room-tone floor blended into ultra-quiet tail samples.
    """
    out = list(samples)
    if len(out) < max(16, int(sr * 0.04)):
        return out

    fade_n = min(len(out) // 4, max(8, int(sr * fade_ms / 1000.0)))
    # Smoothly taper trailing active speech before silence gap if any
    nz_indices = [i for i, v in enumerate(out) if abs(v) > 2e-4]
    if nz_indices:
        end_i = nz_indices[-1] + 1
        f0 = max(0, end_i - fade_n)
        fl = end_i - f0
        if fl > 2:
            for k in range(fl):
                ang = (math.pi / 2.0) * (k / float(fl - 1))
                out[f0 + k] *= math.cos(ang)
        for j in range(end_i, len(out)):
            out[j] = 0.0

    # Blend continuous room-tone floor into the trailing zone wherever ORIGINAL local RMS < -44 dBFS
    # (read from unmodified snapshot so earlier blended noise does not damp later weights!)
    tail_zone = min(len(out), int(sr * 0.14))
    bed = _make_room_tone(tail_zone, sr, floor_dbfs=floor_dbfs)
    start_tail = len(out) - tail_zone
    orig_tail = out[start_tail:]
    win = max(8, int(sr * 0.015))
    for i in range(tail_zone):
        lo = max(0, i - win // 2)
        hi = min(tail_zone, i + win // 2 + 1)
        env_db = _rms_db(orig_tail[lo:hi])
        weight = max(0.0, min(1.0, (-44.0 - env_db) / 24.0))
        out[start_tail + i] = orig_tail[i] + bed[i] * weight
    return out


def _beat_key(name: str) -> str:
    match = re.fullmatch(r"[Bb]0*(\d+)", name)
    return f"B{int(match[1])}" if match else name


def _pause_checks(samples, sr, timeline, minimum):
    if minimum is None:
        return []
    checks = []
    for left, right in zip(timeline, timeline[1:]):
        if not left.get("sentence_break_after", True):
            continue
        start = max(0, round((left["end_s"] - 0.08) * sr))
        end = min(len(samples), round((right["start_s"] + 0.08) * sr))
        measured = measure_acoustic_silence_ms(samples[start:end], sr)
        result = check_sentence_break_pause(measured, min_ms=minimum)
        checks.append({"metric": "sentence_break_pause_ms", "id": left["id"],
                       "pass": result["ok"], **result})
    return checks


def overlap_stitch(
    beat_wavs: List[Path],
    gaps_ms: List[int],
    out_wav: Path,
    manifest_path: Optional[Path] = None,
    xfade_ms: Optional[float] = None,
    floor_dbfs: Optional[float] = None,
    end_pad_ms: Optional[int] = None,
    plan_path: Optional[Path] = None,
    beat_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if not beat_wavs:
        raise ValueError("No beat WAV files supplied to stitch.")
    sdef = dict(_load_audio_defaults().get("stitch") or {})
    eff_xfade = float(xfade_ms if xfade_ms is not None else sdef.get("xfade_ms", 36.0))
    eff_floor = float(floor_dbfs if floor_dbfs is not None else sdef.get("floor_dbfs", -48.0))
    eff_end_pad = int(end_pad_ms if end_pad_ms is not None else sdef.get("end_pad_ms", 300))

    plan_beats: List[Dict[str, Any]] = []
    minimum = None
    if plan_path is not None:
        pdata = json.loads(plan_path.read_text(encoding="utf-8"))
        plan_beats = pdata.get("beats")
        if not isinstance(plan_beats, list) or len(plan_beats) != len(beat_wavs) or (
            pdata.get("beat_count", len(plan_beats)) != len(plan_beats)
        ):
            raise ValueError("Plan beat_count must match WAV count")
        ids = [b.get("id") for b in plan_beats]
        if any(not isinstance(i, str) or not i.strip() for i in ids):
            raise ValueError("Plan requires nonempty beat IDs")
        keys = [_beat_key(i) for i in ids]
        supplied = beat_ids if beat_ids is not None else [p.stem for p in beat_wavs]
        if (len(set(keys)) != len(keys) or keys != [_beat_key(i) for i in supplied]
                or len({p.resolve() for p in beat_wavs}) != len(beat_wavs)):
            raise ValueError("Duplicate or mismatched WAV IDs. Use ordered --beat-ids for custom filenames.")
        if not gaps_ms:
            gaps_ms = [b.get("gap_after_ms", 220) for b in plan_beats[:-1]]
        minimum = pdata.get("sentence_break_pause_min_ms")
    elif beat_ids is not None:
        raise ValueError("--beat-ids requires --plan")
    if (gaps_ms and len(gaps_ms) != len(beat_wavs) - 1) or any(
        type(gap) is not int or gap < 0 for gap in gaps_ms
    ):
        raise ValueError("Expected one nonnegative integer gap per beat boundary")

    loaded: List[List[float]] = []
    sr_ref = 0
    for wp in beat_wavs:
        mono, sr, _ = read_wav_mono(wp)
        if not mono:
            raise ValueError("Empty beat recording")
        if sr_ref == 0:
            sr_ref = sr
        elif sr != sr_ref:
            raise ValueError(f"Sample rate mismatch: {wp.name} is {sr} Hz, expected {sr_ref} Hz")
        loaded.append(repair_tail_with_room_tone(mono, sr_ref, floor_dbfs=eff_floor))

    xfade_n = max(8, int(sr_ref * eff_xfade / 1000.0))
    stitched: List[float] = []
    timeline: List[Dict[str, Any]] = []
    seed_offset = 100

    for idx, seg in enumerate(loaded):
        seg_len = len(seg)
        if idx == 0:
            seg_start_n = 0
            stitched = list(seg)
        else:
            prev_gap_ms = int(gaps_ms[idx - 1]) if idx - 1 < len(gaps_ms) else 220
            gap_n = max(0, int(sr_ref * prev_gap_ms / 1000.0))
            if gap_n > 0:
                gap = _make_room_tone(gap_n, sr_ref, floor_dbfs=eff_floor, seed=2026 + seed_offset)
                seed_offset += 1
                f = min(xfade_n, len(stitched) // 6, len(seg) // 6, max(1, gap_n // 2))
                if f > 1:
                    gh = _make_room_tone(f, sr_ref, floor_dbfs=eff_floor, seed=3026 + seed_offset)
                    gt = _make_room_tone(f, sr_ref, floor_dbfs=eff_floor, seed=4026 + seed_offset)
                    for k in range(f):
                        ang = (math.pi / 2.0) * (k / float(f - 1))
                        c, s = math.cos(ang), math.sin(ang)
                        stitched[-f + k] = stitched[-f + k] * c + gh[k] * s
                        seg[k] = gt[k] * c + seg[k] * s
                stitched.extend(gap)
                seg_start_n = len(stitched)
                stitched.extend(seg)
            else:
                f = min(xfade_n, len(stitched) // 4, len(seg) // 4)
                if f > 1:
                    seg_start_n = len(stitched) - f
                    blended: List[float] = []
                    for k in range(f):
                        ang = (math.pi / 2.0) * (k / float(f - 1))
                        blended.append(stitched[-f + k] * math.cos(ang) + seg[k] * math.sin(ang))
                    stitched = stitched[:-f] + blended + seg[f:]
                else:
                    seg_start_n = len(stitched)
                    stitched.extend(seg)

        start_s = round(seg_start_n / float(sr_ref), 4)
        dur_s = round(seg_len / float(sr_ref), 4)
        end_s = round((seg_start_n + seg_len) / float(sr_ref), 4)
        tail_db = round(_rms_db(seg[-min(len(seg), int(sr_ref * 0.06)):]), 2)
        entry: Dict[str, Any] = {
            "id": plan_beats[idx]["id"] if idx < len(plan_beats) and plan_beats[idx].get("id") else f"B{idx + 1:02d}",
            "start_s": start_s,
            "end_s": end_s,
            "dur_s": dur_s,
            "tail_db": tail_db,
        }
        if plan_beats:
            entry["source_line"] = plan_beats[idx].get("source_line", idx + 1)
            entry["sentence_break_after"] = plan_beats[idx].get("sentence_break_after", True)
        if idx < len(plan_beats) and plan_beats[idx].get("display_text"):
            entry["text"] = str(plan_beats[idx]["display_text"])
        timeline.append(entry)

    if eff_end_pad > 0:
        pad_n = int(sr_ref * eff_end_pad / 1000.0)
        stitched.extend(_make_room_tone(pad_n, sr_ref, floor_dbfs=eff_floor, seed=9999))

    write_wav_mono(out_wav, stitched, sr=sr_ref, bit_depth=16)
    pauses = _pause_checks(stitched, sr_ref, timeline, minimum)
    manifest = {
        "sentence_break_pause_min_ms": minimum,
        "pause_checks": pauses,
        "wav_sha256": sha256_file_map({"mix": out_wav})["mix"],
        "schema_version": "1.0",
        "pipeline_version": "v2.6",
        "wav_path": str(out_wav.resolve()),
        "sample_rate_hz": sr_ref,
        "xfade_ms": eff_xfade,
        "room_tone_dbfs": eff_floor,
        "total_duration_s": round(len(stitched) / float(sr_ref), 4),
        "beats": timeline,
    }
    if manifest_path is not None:
        manifest_path = manifest_path.resolve()
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": all(p["pass"] for p in pauses), "manifest": manifest, "out_wav": str(out_wav.resolve())}


def _fft_radix2(x: List[complex]) -> List[complex]:
    n = len(x)
    a = list(x)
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
        w_step = cmath.exp(-2j * math.pi / size)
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


def _tilt_span_db(samples: List[float], sr: int) -> float:
    """
    Compute spectral tilt span (dB) across voiced segments.
    For audio >= 2.0s, average power spectra inside 1.0s voiced windows (RMS > -32 dBFS)
    so brief unvoiced consonants do not create false >15 dB transient spikes.
    """
    if len(samples) < 32:
        return 0.0
    floor_pow2 = 1 << (len(samples).bit_length() - 1)
    win = max(16, min(512, floor_pow2))
    hop = max(8, win // 2)
    half = win // 2
    df = sr / float(win)
    lo_a, lo_b = max(1, int(150.0 / df)), min(half, int(3500.0 / df))
    hi_a, hi_b = max(lo_b + 1, int(3500.0 / df)), min(half, int(min(10000.0, sr / 2.0) / df))
    if hi_b < hi_a or lo_b < lo_a:
        return 0.0

    hann = [0.5 * (1.0 - math.cos(2.0 * math.pi * i / max(1, win - 1))) for i in range(win)]
    min_voiced_rms = 10.0 ** (-32.0 / 20.0)

    def _window_tilt(seg_samples: List[float]) -> Optional[float]:
        frame_tilts: List[float] = []
        for st in range(0, len(seg_samples) - win + 1, hop):
            sub = seg_samples[st:st + win]
            r = math.sqrt(sum(s * s for s in sub) / len(sub))
            if r < min_voiced_rms:
                continue
            spec = _fft_radix2([complex(sub[i] * hann[i], 0.0) for i in range(win)])
            pwr = [spec[k].real ** 2 + spec[k].imag ** 2 for k in range(half + 1)]
            e_lo = sum(pwr[lo_a:lo_b + 1]) + 1e-18
            e_hi = sum(pwr[hi_a:hi_b + 1]) + 1e-18
            frame_tilts.append(10.0 * math.log10(e_hi / e_lo))
        if len(frame_tilts) < 3:
            return None
        frame_tilts.sort()
        return frame_tilts[len(frame_tilts) // 2]

    # Multi-second audio: compute averaged spectral tilt per 1.0s voiced segment
    if len(samples) >= int(sr * 2.0):
        chunk_n = int(sr * 1.0)
        seg_tilts: List[float] = []
        for c0 in range(0, len(samples) - chunk_n + 1, chunk_n):
            val = _window_tilt(samples[c0:c0 + chunk_n])
            if val is not None:
                seg_tilts.append(val)
        if len(seg_tilts) >= 2:
            ts = sorted(seg_tilts)
            if len(ts) >= 6:
                lo_i = max(0, int(len(ts) * 0.05))
                hi_i = min(len(ts) - 1, int(len(ts) * 0.95))
                return round(ts[hi_i] - ts[lo_i], 2)
            return round(max(ts) - min(ts), 2)
        return 0.0

    # Short clips (< 2.0s): frame-level steady-state tilt
    frame_starts: List[int] = []
    frame_rms_vals: List[float] = []
    for start in range(0, len(samples) - win + 1, hop):
        seg = samples[start:start + win]
        r = math.sqrt(sum(s * s for s in seg) / len(seg))
        frame_starts.append(start)
        frame_rms_vals.append(r)

    if not frame_rms_vals:
        return 0.0
    active_thresh = max(max(frame_rms_vals) * 0.5, 1e-4)
    tilts: List[float] = []
    for start, r in zip(frame_starts, frame_rms_vals):
        if r < active_thresh:
            continue
        seg = samples[start:start + win]
        spec = _fft_radix2([complex(seg[i] * hann[i], 0.0) for i in range(win)])
        pwr = [spec[k].real ** 2 + spec[k].imag ** 2 for k in range(half + 1)]
        e_lo = sum(pwr[lo_a:lo_b + 1]) + 1e-18
        e_hi = sum(pwr[hi_a:hi_b + 1]) + 1e-18
        tilts.append(10.0 * math.log10(e_hi / e_lo))
        if len(tilts) >= 64:
            break
    if len(tilts) < 2:
        return 0.0
    if len(tilts) >= 6:
        ts = sorted(tilts)
        lo_i = max(0, int(len(ts) * 0.05))
        hi_i = min(len(ts) - 1, int(len(ts) * 0.95))
        return round(ts[hi_i] - ts[lo_i], 2)
    return round(max(tilts) - min(tilts), 2)


def audit_wav(
    wav_path: Path,
    pace_plan_path: Optional[Path] = None,
    audit_config: Optional[Dict[str, Any]] = None,
    manifest_path: Optional[Path] = None,
) -> Dict[str, Any]:
    adef = dict(_load_audio_defaults().get("audit") or {})
    if isinstance(audit_config, dict):
        adef.update(audit_config)
    tail_max = float(adef.get("tail_max_dbfs", -42.0))
    tail_min = float(adef.get("tail_min_dbfs", -53.0))
    max_tilt = float(adef.get("max_tilt_span_db", 8.0))
    max_rr = float(adef.get("max_rate_ratio", 1.15))
    max_adj = float(adef.get("max_adj_jump_pct", 10.0))

    mono, sr, bit_depth = read_wav_mono(wav_path)
    clipping = sum(1 for x in mono if abs(x) >= 0.999)
    tail_n = min(len(mono), max(16, int(sr * 0.06)))
    tail_db = round(_rms_db(mono[-tail_n:]), 2)
    tilt_span = _tilt_span_db(mono, sr)

    checks: List[Dict[str, Any]] = [
        {"metric": "clipping_samples", "value": clipping, "rule": "== 0", "pass": clipping == 0},
        {"metric": "tail_not_hot_dbfs", "value": tail_db, "rule": f"<= {tail_max} dBFS", "pass": tail_db <= tail_max},
        {"metric": "tail_not_dead_zero_dbfs", "value": tail_db, "rule": f"> {tail_min} dBFS", "pass": tail_db > tail_min},
        {"metric": "tilt_span_db", "value": tilt_span, "rule": f"<= {max_tilt} dB", "pass": tilt_span <= max_tilt},
    ]

    pp = {}
    if pace_plan_path is not None:
        pp = json.loads(pace_plan_path.read_text(encoding="utf-8"))
        rr = float(pp.get("rate_ratio", 1.0))
        aj = float(pp.get("max_adj_jump_pct", 0.0))
        checks.append({"metric": "rate_ratio", "value": rr, "rule": f"<= {max_rr}x", "pass": rr <= max_rr})
        checks.append({"metric": "max_adj_jump_pct", "value": aj, "rule": f"<= {max_adj}%", "pass": aj <= max_adj})

    mf = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path else {}
    minimum = pp.get("sentence_break_pause_min_ms") or mf.get("sentence_break_pause_min_ms")
    if minimum is not None:
        timeline = mf.get("beats") or []
        if not timeline or mf.get("wav_sha256") != sha256_file_map({"mix": wav_path})["mix"]:
            raise ValueError("A matching --manifest from stitch is required for sentence pause audit")
        if pp and [b["id"] for b in pp["beats"]] != [b["id"] for b in timeline]:
            raise ValueError("Pace and audio beat IDs differ")
        pauses = _pause_checks(mono, sr, timeline, minimum)
        if pp and [b["id"] for b in pp.get("planned_pauses", [])] != [b["id"] for b in pauses]:
            raise ValueError("Pace and audio sentence boundaries differ")
        checks.extend(pauses)
    passed = all(c["pass"] for c in checks)
    return {
        "ok": passed,
        "verdict": "PASS" if passed else "FAIL",
        "pause_gate_skipped": minimum is None,
        "wav_path": str(wav_path.resolve()),
        "sample_rate_hz": sr,
        "bit_depth": bit_depth,
        "duration_s": round(len(mono) / float(sr), 4),
        "checks": checks,
    }


def measure_acoustic_silence_ms(
    samples: List[float],
    sr: int,
    threshold_dbfs: Optional[float] = None,
    window_ms: float = 10.0,
) -> float:
    """Measure the longest contiguous low-energy acoustic pause window (ms) in mono samples."""
    if not samples or sr <= 0:
        return 0.0
    eff_thr = float(
        threshold_dbfs
        if threshold_dbfs is not None
        else (_load_audio_defaults().get("audit") or {}).get("silence_threshold_dbfs", -36.0)
    )
    step = max(1, int(round(sr * window_ms / 1000.0)))
    best_run = 0
    cur_run = 0
    for idx in range(0, len(samples), step):
        seg = samples[idx:idx + step]
        if not seg:
            continue
        if _rms_db(seg) < eff_thr:
            cur_run += 1
            if cur_run > best_run:
                best_run = cur_run
        else:
            cur_run = 0
    return round(best_run * (step / float(sr)) * 1000.0, 2)


def sha256_file_map(paths_by_id: Dict[str, Path]) -> Dict[str, str]:
    """Compute SHA-256 hex digests for a mapping of beat_id -> WAV path."""
    out: Dict[str, str] = {}
    for bid, fp in paths_by_id.items():
        h = hashlib.sha256()
        with Path(fp).open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        out[str(bid)] = h.hexdigest()
    return out


def verify_untouched_beats_sha256(
    before_map: Dict[str, str],
    after_map: Dict[str, str],
    edited_ids: Iterable[str],
) -> Dict[str, Any]:
    """Surgical beat reroll bit-lock guard: assert all untouched beats keep identical SHA-256."""
    edited = {str(x) for x in edited_ids}
    drifted: List[Dict[str, str]] = []
    missing: List[str] = []
    checked = 0

    for bid, prev_sha in sorted(before_map.items()):
        if bid in edited:
            continue
        checked += 1
        if bid not in after_map:
            missing.append(bid)
        elif str(after_map[bid]) != str(prev_sha):
            drifted.append({"beat_id": bid, "before": str(prev_sha), "after": str(after_map[bid])})

    passed = (len(drifted) == 0) and (len(missing) == 0)
    return {
        "ok": passed,
        "code": "PASS" if passed else "E_UNTOUCHED_BEAT_DRIFT",
        "checked_untouched_count": checked,
        "edited_ids": sorted(edited),
        "drifted_ids": [d["beat_id"] for d in drifted],
        "drifted_details": drifted,
        "missing_ids": missing,
    }
