"""BYOD metrics ingest module (JSON snapshot, compact JSON, CSV/TSV) with atomic writes."""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
import os
import tempfile
from pathlib import Path
from typing import Any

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

    promo_raw = raw.get("promotion_audit") if isinstance(raw.get("promotion_audit"), dict) else None
    if promo_raw is not None:
        promotion_audit = {
            "eligible": _to_bool_or_none(promo_raw.get("eligible")),
            "status": str(promo_raw["status"]).strip() if promo_raw.get("status") not in (None, "") else None,
            "reject_reason": (
                str(promo_raw["reject_reason"]).strip()
                if promo_raw.get("reject_reason") not in (None, "")
                else None
            ),
        }
    else:
        promotion_audit = {
            "eligible": _to_bool_or_none(raw.get("promotion_eligible")),
            "status": (
                str(raw["promotion_status"]).strip()
                if raw.get("promotion_status") not in (None, "")
                else None
            ),
            "reject_reason": (
                str(raw["promotion_reject_reason"]).strip()
                if raw.get("promotion_reject_reason") not in (None, "")
                else None
            ),
        }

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

    delta_raw = raw.get("delta_since_prev") if isinstance(raw.get("delta_since_prev"), dict) else {}
    delta = _empty_delta()
    for key in DELTA_KEYS:
        if key in delta_raw:
            delta[key] = _to_float_or_none(delta_raw.get(key), field_name=f"delta_{key}", allow_negative=True)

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
        "delta_since_prev": delta,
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
            rows = [dict(row) for row in reader if any(str(v or "").strip() for v in row.values())]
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
            idx.setdefault(key, rec)
    return idx


def _records_match(old_rec: dict[str, Any], new_rec: dict[str, Any]) -> bool:
    if old_rec.get("platform") != new_rec.get("platform"):
        return False
    old_pid = old_rec.get("platform_id") or ""
    new_pid = new_rec.get("platform_id") or ""
    if old_pid or new_pid:
        return bool(old_pid and new_pid and old_pid == new_pid)
    old_var = old_rec.get("format_variant") or ""
    new_var = new_rec.get("format_variant") or ""
    if old_var or new_var:
        return bool(old_var and new_var and old_var == new_var)
    return True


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

    # Promotion audit: preserve existing subfields when new round omits them.
    old_promo = merged.get("promotion_audit") or {"eligible": None, "status": None, "reject_reason": None}
    new_promo = new_rec.get("promotion_audit") or {}
    merged["promotion_audit"] = {
        "eligible": new_promo.get("eligible") if new_promo.get("eligible") is not None else old_promo.get("eligible"),
        "status": new_promo.get("status") if new_promo.get("status") not in (None, "") else old_promo.get("status"),
        "reject_reason": (
            new_promo.get("reject_reason")
            if new_promo.get("reject_reason") not in (None, "")
            else old_promo.get("reject_reason")
        ),
    }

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
        return current_rec.get("delta_since_prev") or _empty_delta()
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
            m = rec.get("metrics", {})
            imp = m.get("impressions")
            ctr = m.get("cover_ctr_pct")
            b2 = m.get("bounce_2s_pct")
            b3 = m.get("bounce_3s_pct")
            promo = rec.get("promotion_audit") or {}

            if ctr is not None and ctr < ctr_min:
                if ctr == 0 and (imp is None or imp == 0):
                    alerts.append(
                        {
                            "severity": "info",
                            "platform": plat,
                            "work_key": wk,
                            "type": "low_ctr",
                            "message": "封面点击率 0% 且缺少曝光分母，先核对样本后再判断是否优化封面",
                        }
                    )
                else:
                    alerts.append(
                        {
                            "severity": "medium",
                            "platform": plat,
                            "work_key": wk,
                            "type": "low_ctr",
                            "message": f"封面点击率偏低 ({ctr}%)，建议排查封面反差与标题钩子",
                        }
                    )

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

            if promo.get("eligible") is False or promo.get("reject_reason"):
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


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _unique_snapshot_path(snapshots_dir: Path, capture_id: str) -> tuple[str, Path]:
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    safe_id = "".join(ch if (ch.isalnum() or ch in {"-", "_", "."}) else "_" for ch in capture_id).strip("_")
    if not safe_id:
        safe_id = _default_capture_id()
    candidate = snapshots_dir / f"{safe_id}.json"
    if not candidate.exists():
        return safe_id, candidate
    for idx in range(2, 1000):
        next_id = f"{safe_id}_r{idx}"
        cand = snapshots_dir / f"{next_id}.json"
        if not cand.exists():
            return next_id, cand
    raise RuntimeError(f"Could not allocate unique snapshot file for capture_id={capture_id}")


def load_snapshot(path: Path) -> dict[str, Any]:
    """Read and minimally validate a legacy or standard summary.json snapshot (read-only)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "works_cross_platform" not in data:
        raise ValueError(f"Invalid snapshot file (missing works_cross_platform): {path}")
    return data


def ingest_metrics(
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

    # Normalize incoming works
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
                _, _, _, norm_rec = normalize_record(merged_raw)
                w_entry["records"].append(norm_rec)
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
            w_entry["records"].append(norm_rec)

    if not incoming_works:
        raise ValueError(f"No records found in input: {input_path}")

    # Compute delta_since_prev on all incoming records
    for wk, w_entry in incoming_works.items():
        variants = list(w_entry.get("format_variants") or [])
        for rec in w_entry["records"]:
            id_key = _record_identity_key(wk, rec)
            prev_rec = prev_index.get(id_key)
            if prev_rec is not None:
                rec["delta_since_prev"] = _compute_delta(rec, prev_rec)
            v = rec.get("format_variant")
            if v and v not in variants:
                variants.append(v)
        w_entry["format_variants"] = variants

    # Merge with previous works when merge_mode == "upsert"
    final_works_map: dict[str, dict[str, Any]] = {}
    if merge_mode == "upsert" and prev_snapshot is not None:
        for prev_work in prev_snapshot.get("works_cross_platform", []):
            final_works_map[prev_work["work_key"]] = json.loads(json.dumps(prev_work))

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
        for new_rec in new_work["records"]:
            replaced = False
            for i, old_rec in enumerate(existing_records):
                if _records_match(old_rec, new_rec):
                    existing_records[i] = _merge_record(old_rec, new_rec) if merge_mode == "upsert" else new_rec
                    replaced = True
                    break
            if not replaced:
                existing_records.append(new_rec)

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
        "alerts": payload.get("alerts") if "works_cross_platform" in payload and payload.get("alerts") is not None else _generate_alerts(works_list),
    }

    _atomic_write_json(snapshot_path, snapshot)
    _atomic_write_json(latest_path, snapshot)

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
