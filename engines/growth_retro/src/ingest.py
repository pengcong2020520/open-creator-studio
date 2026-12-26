"""BYOD metrics ingest module (JSON snapshot, compact JSON, CSV/TSV) with atomic writes."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

from engines.profile_coach.src.transactions import directory_lock

from .constants import DEFAULT_THRESHOLDS, DELTA_KEYS, METRIC_KEYS, PCT_METRIC_KEYS, is_valid_platform


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def _default_capture_id(now_iso: str | None = None) -> str:
    now = dt.datetime.fromisoformat(now_iso) if now_iso else dt.datetime.now().astimezone()
    return now.strftime("%Y-%m-%d_%H%M%S")


def _to_float_or_none(value: Any, *, field_name: str, allow_negative: bool = False) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"Field '{field_name}' must be a number or null, got bool")
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str):
        raw = value.strip()
        if raw == "" or raw.lower() in {"null", "none", "n/a", "-", "--"}:
            return None
        if raw.endswith("%"):
            raw = raw[:-1].strip()
        raw = raw.replace(",", "")
        try:
            num = float(raw)
        except ValueError as exc:
            raise ValueError(f"Field '{field_name}' cannot parse number: {value!r}") from exc
    else:
        raise ValueError(f"Field '{field_name}' unsupported type: {type(value).__name__}")

    if not math.isfinite(num):
        raise ValueError(f"Field '{field_name}' must be finite, got {value!r}")
    if not allow_negative and num < 0:
        raise ValueError(f"Field '{field_name}' must be >= 0, got {num}")
    if field_name in PCT_METRIC_KEYS and num > 100.0:
        raise ValueError(f"Percentage field '{field_name}' must be <= 100, got {num}")
    return int(num) if num.is_integer() else round(num, 4)


def _to_bool_or_none(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in {"", "null", "none", "unknown"}:
            return None
        if raw in {"true", "1", "yes", "y", "是", "可投放"}:
            return True
        if raw in {"false", "0", "no", "n", "否", "不可投放", "受限"}:
            return False
    raise ValueError(f"Cannot parse boolean value: {value!r}")


def _to_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        sep = "|" if "|" in raw else ","
        return [part.strip() for part in raw.split(sep) if part.strip()]
    return [str(value).strip()]


def infer_format_variant(
    aspect: str | None,
    duration_sec: float | int | None,
    thresholds: dict[str, float] | None = None,
) -> str | None:
    t = thresholds or DEFAULT_THRESHOLDS
    short_max = float(t.get("short_max_sec", 75.0))
    mid_max = float(t.get("mid_max_sec", 240.0))
    asp = (aspect or "").strip() or "unknown"
    if duration_sec is None:
        return None if asp == "unknown" else asp
    dur = float(duration_sec)
    if dur <= short_max:
        bucket = f"short_{int(round(dur))}s"
    elif dur <= mid_max:
        bucket = f"mid_{int(round(dur))}s"
    else:
        bucket = f"full_{int(round(dur))}s"
    return f"{asp}_{bucket}"


def _empty_metrics() -> dict[str, Any]:
    return {k: None for k in METRIC_KEYS}


def _empty_delta() -> dict[str, Any]:
    return {k: None for k in DELTA_KEYS}


def _promotion_state(raw: dict, previous: dict | None = None) -> dict:
    """Blank CSV cells retain prior observations. JSON null explicitly clears a field."""
    nested = raw.get("promotion_audit")
    if "promotion_audit" in raw and nested is None:
        return dict(eligible=None, status=None, reject_reason=None)
    if nested is not None and not isinstance(nested, dict):
        raise ValueError("Expected a promotion audit object or null")
    values = nested if nested is not None else {
        k: raw["promotion_" + k] for k in ("eligible", "status", "reject_reason") if "promotion_" + k in raw
    }
    update = dict(values)
    result = dict(eligible=None, status=None, reject_reason=None)
    result.update(previous or {})
    if not update:
        return result
    status = str(update.get("status") or "").strip() or None
    eligible = _to_bool_or_none(update.get("eligible"))
    reason = str(update.get("reject_reason") or "").strip() or None
    code = (status or "").casefold()
    accepted = code in {"approved", "accepted", "passed", "eligible", "normal", "通过", "已通过", "可投放"}
    rejected = code in {"rejected", "restricted", "denied", "ineligible", "revoked", "拒绝", "受限", "不可投放"}
    if (accepted and eligible is False) or (rejected and eligible is True):
        raise ValueError("Contradictory promotion status and eligibility")
    if eligible is True or accepted:
        return dict(eligible=True, status=status, reject_reason=None)
    if eligible is False or rejected or reason:
        if "reject_reason" not in update and result.get("eligible") is False:
            reason = result.get("reject_reason")
        return dict(eligible=False, status=status, reject_reason=reason)
    if "eligible" in update or "status" in update:
        return dict(eligible=None, status=status, reject_reason=None)
    if "reject_reason" in update:
        result["reject_reason"] = None
    return result


def promotion_rejected(audit: dict) -> bool:
    return _promotion_state({"promotion_audit": audit})["eligible"] is False


def observed_metrics(rec: dict) -> dict:
    """Preserve last-known values for display but never pair old counters with new denominators."""
    if rec.get("observed_in_capture") is False:
        return {}
    data = rec.get("metrics") or {}
    fields = rec.get("observed_metrics")
    return {key: data.get(key) for key in fields} if isinstance(fields, list) else data


def has_ctr_sample(metrics: dict, thresholds: dict, *, winning: bool = False) -> bool:
    impressions = metrics.get("impressions")
    minimum = thresholds["cover_ctr_min_impressions"]
    if winning:
        minimum = max(minimum, thresholds["winning_ctr_min_impressions"])
    return metrics.get("cover_ctr_pct") is not None and impressions is not None and impressions > 0 and impressions >= minimum


def normalize_record(raw: dict[str, Any]) -> tuple[str, str | None, list[str], dict[str, Any]]:
    """Normalize a single flat or nested record into (work_key, canonical_title, topic_tags, record)."""
    platform = str(raw.get("platform") or "").strip().lower()
    if not is_valid_platform(platform):
        raise ValueError(f"Invalid platform slug {platform!r}; expected lowercase ^[a-z0-9_-]{{2,32}}$")

    work_key = str(raw.get("work_key") or "").strip()
    if not work_key:
        raise ValueError(f"Missing required field 'work_key' for platform={platform}")

    canonical_title = raw.get("canonical_title") or raw.get("title")
    if canonical_title is not None:
        canonical_title = str(canonical_title).strip() or None

    topic_tags = _to_str_list(raw.get("topic_tags"))

    metrics_src = raw.get("metrics") if isinstance(raw.get("metrics"), dict) else raw
    metrics = _empty_metrics()
    for key in METRIC_KEYS:
        if key in metrics_src:
            metrics[key] = _to_float_or_none(
                metrics_src.get(key),
                field_name=key,
                allow_negative=(key == "new_followers"),
            )

    duration_sec = _to_float_or_none(raw.get("duration_sec"), field_name="duration_sec")
    aspect = str(raw.get("aspect")).strip() if raw.get("aspect") not in (None, "") else None
    format_variant = (
        str(raw.get("format_variant")).strip()
        if raw.get("format_variant") not in (None, "")
        else infer_format_variant(aspect, duration_sec)
    )

    promotion_audit = _promotion_state(raw)

    aud_raw = raw.get("audience_signals") if isinstance(raw.get("audience_signals"), dict) else None
    if aud_raw is not None:
        audience_signals = {
            "top_questions": _to_str_list(aud_raw.get("top_questions")),
            "positive_feedback": _to_str_list(aud_raw.get("positive_feedback")),
            "friction_points": _to_str_list(aud_raw.get("friction_points")),
        }
    else:
        audience_signals = {
            "top_questions": _to_str_list(raw.get("top_questions")),
            "positive_feedback": _to_str_list(raw.get("positive_feedback")),
            "friction_points": _to_str_list(raw.get("friction_points")),
        }

    record: dict[str, Any] = {
        "platform": platform,
        "platform_id": str(raw["platform_id"]).strip() if raw.get("platform_id") not in (None, "") else None,
        "url": str(raw["url"]).strip() if raw.get("url") not in (None, "") else None,
        "title": str(raw["title"]).strip() if raw.get("title") not in (None, "") else None,
        "published_at": str(raw["published_at"]).strip() if raw.get("published_at") not in (None, "") else None,
        "duration_sec": duration_sec,
        "aspect": aspect,
        "format_variant": format_variant,
        "cover_style": str(raw["cover_style"]).strip() if raw.get("cover_style") not in (None, "") else None,
        "hook_type": str(raw["hook_type"]).strip() if raw.get("hook_type") not in (None, "") else None,
        "metrics": metrics,
        "delta_since_prev": _empty_delta(),
        "promotion_audit": promotion_audit,
        "audience_signals": audience_signals,
        "evidence_screenshots": _to_str_list(raw.get("evidence_screenshots")),
    }
    if raw.get("note") not in (None, ""):
        record["note"] = str(raw["note"]).strip()

    return work_key, canonical_title, topic_tags, record


def _load_input_payload(input_path: Path) -> dict[str, Any]:
    """Read JSON (full snapshot, compact {records}, list, or single record) or CSV/TSV."""
    suffix = input_path.suffix.lower()
    if suffix in {".csv", ".tsv"}:
        delimiter = "\t" if suffix == ".tsv" else ","
        with input_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delimiter)
            rows = [{k: v for k, v in row.items() if str(v or "").strip()}
                    for row in reader if any(str(v or "").strip() for v in row.values())]
        return {"collector": "byod-csv", "records": rows}

    data = json.loads(input_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"collector": "byod-json-list", "records": data}
    if isinstance(data, dict):
        if "works_cross_platform" in data:
            return data
        if "records" in data and isinstance(data["records"], list):
            return data
        if "platform" in data and "work_key" in data:
            return {"collector": "byod-single-record", "records": [data]}
    raise ValueError(f"Unrecognized BYOD input format in {input_path}")


def _record_identity_key(work_key: str, rec: dict[str, Any]) -> tuple[str, ...]:
    """Return strict identity key preventing cross-version mismatches.

    - Records with platform_id ONLY match by ("pid", work_key, platform, pid).
    - Records without platform_id but with format_variant ONLY match by ("var", ...).
    - Only records lacking BOTH platform_id and format_variant use ("base", ...).
    """
    platform = rec["platform"]
    pid = rec.get("platform_id") or ""
    variant = rec.get("format_variant") or ""
    if pid:
        return ("pid", work_key, platform, pid)
    if variant:
        return ("var", work_key, platform, variant)
    return ("base", work_key, platform)


def _index_snapshot_records(snapshot: dict[str, Any]) -> dict[tuple[str, ...], dict[str, Any]]:
    idx: dict[tuple[str, ...], dict[str, Any]] = {}
    for work in snapshot.get("works_cross_platform", []):
        wk = work["work_key"]
        for rec in work.get("records", []):
            key = _record_identity_key(wk, rec)
            if key in idx:
                raise ValueError(f"Duplicate record identity in snapshot: {key!r}")
            idx[key] = rec
    return idx


def _merge_record(old_rec: dict[str, Any], new_rec: dict[str, Any]) -> dict[str, Any]:
    """Merge partial upsert record into existing record without wiping omitted metadata or metrics."""
    merged = json.loads(json.dumps(old_rec))
    for field in ("platform_id", "url", "title", "published_at", "duration_sec", "aspect", "format_variant", "cover_style", "hook_type", "note"):
        val = new_rec.get(field)
        if val not in (None, ""):
            merged[field] = val

    # Metrics: preserve previously recorded metric values when the new round leaves a column blank/omitted.
    merged_metrics = dict(merged.get("metrics") or _empty_metrics())
    for key in METRIC_KEYS:
        new_val = (new_rec.get("metrics") or {}).get(key)
        if new_val is not None:
            merged_metrics[key] = new_val
    merged["metrics"] = merged_metrics

    # Keep delta_since_prev computed strictly against the pre-merge previous snapshot.
    merged["delta_since_prev"] = new_rec.get("delta_since_prev") or _empty_delta()

    for field in ("promotion_audit", "observed_in_capture", "last_observed_at", "observed_metrics"):
        merged[field] = new_rec[field]

    # Audience signals: preserve existing non-empty lists when omitted.
    old_aud = merged.get("audience_signals") or {"top_questions": [], "positive_feedback": [], "friction_points": []}
    new_aud = new_rec.get("audience_signals") or {}
    merged["audience_signals"] = {
        "top_questions": new_aud.get("top_questions") or old_aud.get("top_questions") or [],
        "positive_feedback": new_aud.get("positive_feedback") or old_aud.get("positive_feedback") or [],
        "friction_points": new_aud.get("friction_points") or old_aud.get("friction_points") or [],
    }

    # Evidence screenshots: preserve old list when new input omits screenshots.
    new_shots = new_rec.get("evidence_screenshots") or []
    if new_shots:
        merged["evidence_screenshots"] = new_shots
    return merged


def _compute_delta(current_rec: dict[str, Any], prev_rec: dict[str, Any] | None) -> dict[str, Any]:
    if prev_rec is None:
        return _empty_delta()
    cur_m = current_rec.get("metrics", {})
    prev_m = prev_rec.get("metrics", {})
    delta: dict[str, Any] = {}
    for key in DELTA_KEYS:
        c = cur_m.get(key)
        p = prev_m.get(key)
        if c is None or p is None:
            delta[key] = None
        else:
            diff = c - p
            delta[key] = int(diff) if float(diff).is_integer() else round(diff, 4)
    return delta


def _generate_alerts(
    works: list[dict[str, Any]],
    thresholds: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    t = thresholds or DEFAULT_THRESHOLDS
    ctr_min = float(t.get("cover_ctr_min_pct", 4.0))
    b2_high = float(t.get("bounce_2s_high_pct", 50.0))
    b3_high = float(t.get("bounce_3s_high_pct", 55.0))
    alerts: list[dict[str, Any]] = []
    for work in works:
        wk = work["work_key"]
        for rec in work.get("records", []):
            plat = rec["platform"]
            m = observed_metrics(rec)
            imp = m.get("impressions")
            ctr = m.get("cover_ctr_pct")
            b2 = m.get("bounce_2s_pct")
            b3 = m.get("bounce_3s_pct")
            promo = rec.get("promotion_audit") or {}

            if ctr is not None and not has_ctr_sample(m, t):
                alerts.append({
                    "severity": "info", "platform": plat, "work_key": wk, "type": "ctr_sample_missing",
                    "message": "曝光分母缺失或样本不足，请补录后再判断封面表现",
                })
            elif ctr is not None and ctr < ctr_min:
                alerts.append({
                    "severity": "medium", "platform": plat, "work_key": wk, "type": "low_ctr",
                    "message": f"封面点击率偏低 ({ctr}%)，建议排查封面反差与标题钩子",
                })

            if b2 is not None and b2 >= b2_high:
                alerts.append(
                    {
                        "severity": "high",
                        "platform": plat,
                        "work_key": wk,
                        "type": "high_3s_bounce",
                        "message": f"2s 跳出率偏高 ({b2}%)，检查前 2 秒是否慢热或回顾式开场",
                    }
                )
            elif b3 is not None and b3 >= b3_high:
                alerts.append(
                    {
                        "severity": "high",
                        "platform": plat,
                        "work_key": wk,
                        "type": "high_3s_bounce",
                        "message": f"3s 跳出率偏高 ({b3}%)，检查前 3 秒钩子密度",
                    }
                )

            if promotion_rejected(promo):
                reason = promo.get("reject_reason") or "未提供原因"
                alerts.append(
                    {
                        "severity": "high",
                        "platform": plat,
                        "work_key": wk,
                        "type": "promo_rejected",
                        "message": f"推广受限：{reason}",
                    }
                )
    return alerts


def _serialize(payload: dict) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _atomic_write_json(path: Path, payload: dict[str, Any], *, exclusive: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = _serialize(payload)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if exclusive:
            # Link a complete, synced file without ever replacing someone else's history.
            os.link(tmp_name, path)
        else:
            os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def _unique_snapshot_path(snapshots_dir: Path, capture_id: str) -> tuple[str, Path]:
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    safe_id = "".join(ch if (ch.isalnum() or ch in {"-", "_", "."}) else "_" for ch in capture_id).strip("_")
    if not safe_id:
        safe_id = _default_capture_id()
    candidate = snapshots_dir / f"{safe_id}.json"
    if not candidate.exists() and not candidate.is_symlink():
        return safe_id, candidate
    for idx in range(2, 1000):
        next_id = f"{safe_id}_r{idx}"
        cand = snapshots_dir / f"{next_id}.json"
        if not cand.exists() and not cand.is_symlink():
            return next_id, cand
    raise RuntimeError(f"Could not allocate unique snapshot file for capture_id={capture_id}")


def load_snapshot(path: Path) -> dict[str, Any]:
    """Read and minimally validate a legacy or standard summary.json snapshot (read-only)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "works_cross_platform" not in data:
        raise ValueError(f"Invalid snapshot file (missing works_cross_platform): {path}")
    return data


def _recover_publication(data_dir: Path) -> None:
    """Complete a publication interrupted after the exclusive snapshot but before latest."""
    journal = data_dir / ".pending-capture.json"
    if not journal.exists():
        return
    pending = json.loads(journal.read_text(encoding="utf-8"))
    name = pending.get("name")
    if not isinstance(name, str) or Path(name).name != name or not name.endswith(".json"):
        raise ValueError("Invalid pending capture filename")
    path = data_dir / "snapshots" / name
    if path.is_symlink():
        raise ValueError("Linked recovery snapshot")
    if path.exists():
        body = path.read_bytes()
        if hashlib.sha256(body).hexdigest() != pending.get("sha256"):
            raise ValueError("Interrupted publication has a different history entry. Review before continuing.")
        _atomic_write_json(data_dir / "latest" / "summary.json", json.loads(body))
    journal.unlink()


def _publish(data_dir: Path, history: Path, latest: Path, snapshot: dict) -> None:
    journal = data_dir / ".pending-capture.json"
    _atomic_write_json(journal, {"name": history.name, "sha256": hashlib.sha256(_serialize(snapshot)).hexdigest()},
                       exclusive=True)
    try:
        _atomic_write_json(history, snapshot, exclusive=True)
    except OSError:
        if not history.exists() or history.is_symlink() or history.read_bytes() != _serialize(snapshot):
            journal.unlink()
        raise
    # A failed latest write leaves a verified, recoverable history entry for the next locked writer.
    _atomic_write_json(latest, snapshot)
    journal.unlink()


def ingest_metrics(
    data_dir: Path,
    input_path: Path,
    *,
    capture_id: str | None = None,
    captured_at: str | None = None,
    collector: str | None = None,
    merge_mode: str = "upsert",
) -> dict[str, Any]:
    """Serialize the full read/merge/publish operation across processes."""
    if data_dir.is_symlink():
        raise ValueError("Linked analytics directory")
    data_dir.mkdir(parents=True, exist_ok=True)
    with directory_lock(data_dir):
        for name in ("latest", "latest/summary.json", "snapshots", ".pending-capture.json"):
            if (data_dir / name).is_symlink():
                raise ValueError(f"Linked analytics path: {name}")
        _recover_publication(data_dir)
        return _ingest_locked(data_dir, input_path, capture_id=capture_id, captured_at=captured_at,
                              collector=collector, merge_mode=merge_mode)


def _ingest_locked(
    data_dir: Path,
    input_path: Path,
    *,
    capture_id: str | None = None,
    captured_at: str | None = None,
    collector: str | None = None,
    merge_mode: str = "upsert",
) -> dict[str, Any]:
    """Validate, merge with previous latest/summary.json, compute deltas, and write snapshot atomically."""
    if merge_mode not in {"upsert", "replace"}:
        raise ValueError(f"Unsupported merge_mode: {merge_mode!r}")

    payload = _load_input_payload(input_path)
    ts = captured_at or payload.get("captured_at") or _now_iso()
    raw_cid = capture_id or payload.get("capture_id") or _default_capture_id(ts)
    col = collector or payload.get("collector") or "byod-user-provided"

    # Load previous latest snapshot if it exists (read-only!)
    latest_path = data_dir / "latest" / "summary.json"
    prev_snapshot: dict[str, Any] | None = None
    if latest_path.exists():
        prev_snapshot = load_snapshot(latest_path)
    prev_index = _index_snapshot_records(prev_snapshot) if prev_snapshot else {}

    # One identity index covers the compact, CSV, grouped, first, replace and upsert paths.
    seen: dict[tuple[str, ...], int] = {}

    def collect(raw, record, wk):
        key = _record_identity_key(wk, record)
        row = len(seen) + 1
        if key in seen:
            raise ValueError(f"Duplicate record identity at rows {seen[key]} and {row}: {key!r}")
        seen[key] = row
        old = prev_index.get(key)
        prior_promo = (old or {}).get("promotion_audit") if merge_mode == "upsert" else None
        record["promotion_audit"] = _promotion_state(raw, prior_promo)
        record["observed_in_capture"] = True
        record["last_observed_at"] = ts
        record["observed_metrics"] = [k for k, v in record["metrics"].items() if v is not None]
        record["delta_since_prev"] = _compute_delta(record, old)
        return record

    incoming_works: dict[str, dict[str, Any]] = {}
    if "works_cross_platform" in payload:
        for work in payload["works_cross_platform"]:
            wk = str(work.get("work_key") or "").strip()
            if not wk:
                raise ValueError("work entry missing work_key")
            w_entry = incoming_works.setdefault(
                wk,
                {
                    "work_key": wk,
                    "canonical_title": work.get("canonical_title"),
                    "local_archive_dir": work.get("local_archive_dir"),
                    "topic_tags": list(work.get("topic_tags") or []),
                    "format_variants": list(work.get("format_variants") or []),
                    "records": [],
                },
            )
            for raw_rec in work.get("records", []):
                merged_raw = dict(raw_rec)
                merged_raw.setdefault("work_key", wk)
                merged_raw.setdefault("canonical_title", work.get("canonical_title"))
                raw_key, _, _, norm_rec = normalize_record(merged_raw)
                if raw_key != wk:
                    raise ValueError("Record work_key does not match its group")
                w_entry["records"].append(collect(merged_raw, norm_rec, wk))
    else:
        for raw_rec in payload.get("records", []):
            wk, c_title, tags, norm_rec = normalize_record(raw_rec)
            w_entry = incoming_works.setdefault(
                wk,
                {
                    "work_key": wk,
                    "canonical_title": c_title,
                    "local_archive_dir": raw_rec.get("local_archive_dir"),
                    "topic_tags": [],
                    "format_variants": [],
                    "records": [],
                },
            )
            if not w_entry.get("canonical_title") and c_title:
                w_entry["canonical_title"] = c_title
            for tag in tags:
                if tag not in w_entry["topic_tags"]:
                    w_entry["topic_tags"].append(tag)
            w_entry["records"].append(collect(raw_rec, norm_rec, wk))

    if not seen or any(not work["records"] for work in incoming_works.values()):
        raise ValueError(f"No records found in input: {input_path}")

    for w_entry in incoming_works.values():
        variants = list(w_entry.get("format_variants") or [])
        for rec in w_entry["records"]:
            v = rec.get("format_variant")
            if v and v not in variants:
                variants.append(v)
        w_entry["format_variants"] = variants

    # Merge with previous works when merge_mode == "upsert"
    final_works_map: dict[str, dict[str, Any]] = {}
    if merge_mode == "upsert" and prev_snapshot is not None:
        for prev_work in prev_snapshot.get("works_cross_platform", []):
            prior = json.loads(json.dumps(prev_work))
            if prior["work_key"] in final_works_map:
                raise ValueError("Duplicate work group in previous snapshot")
            for rec in prior["records"]:
                rec["delta_since_prev"] = _empty_delta()
                rec.setdefault("last_observed_at", prev_snapshot.get("captured_at"))
                rec["observed_metrics"] = []
                rec["observed_in_capture"] = False
            final_works_map[prior["work_key"]] = prior

    for wk, new_work in incoming_works.items():
        if wk not in final_works_map:
            final_works_map[wk] = new_work
            continue
        existing = final_works_map[wk]
        if new_work.get("canonical_title"):
            existing["canonical_title"] = new_work["canonical_title"]
        if new_work.get("local_archive_dir"):
            existing["local_archive_dir"] = new_work["local_archive_dir"]
        for tag in new_work.get("topic_tags") or []:
            if tag not in existing.setdefault("topic_tags", []):
                existing["topic_tags"].append(tag)
        for v in new_work.get("format_variants") or []:
            if v not in existing.setdefault("format_variants", []):
                existing["format_variants"].append(v)

        existing_records = existing.setdefault("records", [])
        positions = {_record_identity_key(wk, rec): i for i, rec in enumerate(existing_records)}
        for new_rec in new_work["records"]:
            index = positions.get(_record_identity_key(wk, new_rec))
            if index is None:
                existing_records.append(new_rec)
            else:
                existing_records[index] = _merge_record(existing_records[index], new_rec)

    works_list = list(final_works_map.values())

    # Merge platforms_status
    platforms_status: dict[str, Any] = {}
    if merge_mode == "upsert" and prev_snapshot is not None:
        platforms_status = json.loads(json.dumps(prev_snapshot.get("platforms_status") or {}))
    incoming_status = payload.get("platforms_status") or {}
    for plat, st in incoming_status.items():
        if is_valid_platform(str(plat)) and isinstance(st, dict):
            platforms_status[str(plat).strip().lower()] = dict(st)
    for w_entry in incoming_works.values():
        for rec in w_entry["records"]:
            plat = rec["platform"]
            entry = platforms_status.setdefault(
                plat,
                {
                    "status": "ok",
                    "account_name": None,
                    "followers": None,
                    "video_count": None,
                    "last_captured_at": ts,
                    "note": "",
                },
            )
            entry["status"] = "ok"
            entry["last_captured_at"] = ts

    final_cid, snapshot_path = _unique_snapshot_path(data_dir / "snapshots", str(raw_cid))
    snapshot: dict[str, Any] = {
        "schema_version": "1.0",
        "capture_id": final_cid,
        "captured_at": ts,
        "collector": col,
        "platforms_status": platforms_status,
        "works_cross_platform": works_list,
        "alerts": _generate_alerts(works_list),
    }

    _publish(data_dir, snapshot_path, latest_path, snapshot)

    return {
        "ok": True,
        "capture_id": final_cid,
        "snapshot_path": str(snapshot_path),
        "latest_path": str(latest_path),
        "ingested_works": len(incoming_works),
        "ingested_records": sum(len(w["records"]) for w in incoming_works.values()),
        "total_works": len(works_list),
        "total_records": sum(len(w.get("records", [])) for w in works_list),
        "alerts_count": len(snapshot["alerts"]),
        "had_previous_snapshot": prev_snapshot is not None,
    }
