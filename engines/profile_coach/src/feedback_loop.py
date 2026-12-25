"""Inner-loop conversational preference evolution for creator-profile-coach.

Captures human-AI feedback in private/feedback/feedback_log.jsonl (strictly separating
one_off vs recurring preferences), distills pending recurring entries into a reviewable
DNA patch, validates & atomically promotes changes with a rollback snapshot in
private/dna_history/, and optionally appends sanitized preferred lines to private RAG.
"""
from __future__ import annotations

import copy
import datetime as dt
import difflib
import json
import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .validator import PUBLIC_FILES, validate_cross_fields, validate_document, validate_profile

PRESETS_DIR = Path(__file__).resolve().parent.parent / "presets"
FEEDBACK_TARGETS_PATH = PRESETS_DIR / "feedback_targets.json"


def _load_default_targets() -> Dict[str, Tuple[str, str, str]]:
    if FEEDBACK_TARGETS_PATH.is_file():
        raw = json.loads(FEEDBACK_TARGETS_PATH.read_text(encoding="utf-8"))
        return {str(k): (str(v[0]), str(v[1]), str(v[2])) for k, v in raw.items() if isinstance(v, list) and len(v) == 3}
    return {
        "avoid_phrase": ("style_dna.json", "deai_rules.banned_cliches", "append_unique"),
        "prefer_phrase": ("style_dna.json", "colloquial_markers.catchphrases", "append_unique"),
        "tone": ("style_dna.json", "tone_keywords", "append_unique"),
        "narrative": ("style_dna.json", "narrative_logic.hook_style", "set"),
        "pacing": ("style_dna.json", "pacing.target_chars_per_sec", "set"),
        "visual_fx": ("edit_grammar.json", "motion_fx_profile.highlight_style", "set"),
        "avatar": ("edit_grammar.json", "avatar_policy.mode", "set"),
        "compliance": ("channel_dna.json", "publish_defaults.include_chapters", "set"),
    }


DEFAULT_TARGETS: Dict[str, Tuple[str, str, str]] = _load_default_targets()
VALID_SCOPES = {"recurring", "one_off"}
VALID_CATEGORIES = set(DEFAULT_TARGETS.keys())
VALID_OPERATIONS = {"set", "append_unique", "remove"}
ALLOWED_PUBLIC_JSON = {fname for fname, _ in PUBLIC_FILES}
SCHEMA_BY_FILE = dict(PUBLIC_FILES)

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
# Cover 2-segment macOS/Linux user dirs (including Unicode/CJK usernames) & Windows drive paths
_ABS_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_])/(?:Users|home|root|var/folders|tmp)/[^\s\"'<>|,，。；;]+)"
    r"|(?:(?<![A-Za-z0-9_])/[A-Za-z0-9._\u4e00-\u9fff-]+(?:/[A-Za-z0-9._\u4e00-\u9fff-]+){2,})"
    r"|(?:[A-Za-z]:[\\/][^\s\"'<>|,，。；;]+)",
    re.IGNORECASE,
)
_REDACTED_PLACEHOLDER_RE = re.compile(r"<(?:PHONE|EMAIL|URL|PATH|REDACTED)>", re.IGNORECASE)
_MEDIA_OR_WEIGHT_EXTS = (
    ".mp4", ".mov", ".mkv", ".avi", ".webm",
    ".wav", ".mp3", ".m4a", ".flac", ".aac",
    ".pth", ".pt", ".ckpt", ".safetensors", ".onnx", ".npy", ".bin",
)
_SNAPSHOT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,80}$")


def _resolve_profile_roots(profile_dir: Path) -> Tuple[Path, Path]:
    p = profile_dir.resolve()
    if p.name == "public" and p.is_dir():
        return p, p.parent / "private"
    return p / "public", p / "private"


def _feedback_log_path(priv_dir: Path) -> Path:
    return priv_dir / "feedback" / "feedback_log.jsonl"


def _history_dir(priv_dir: Path) -> Path:
    return priv_dir / "dna_history"


def _rag_chunks_path(priv_dir: Path) -> Path:
    return priv_dir / "corpus" / "rag_chunks.jsonl"


def _sanitize_text(text: str) -> str:
    out = _URL_RE.sub("", text)
    out = _EMAIL_RE.sub("", out)
    out = _PHONE_RE.sub("", out)
    out = _ABS_PATH_RE.sub("", out)
    out = _REDACTED_PLACEHOLDER_RE.sub("", out)
    return re.sub(r"\s{2,}", " ", out).strip()


def _sanitize_value(val: Any) -> Any:
    if isinstance(val, str):
        return _sanitize_text(val)
    if isinstance(val, list):
        cleaned_list = []
        for item in val:
            c = _sanitize_value(item)
            if isinstance(c, str) and not c:
                continue
            cleaned_list.append(c)
        return cleaned_list
    if isinstance(val, dict):
        return {k: _sanitize_value(v) for k, v in val.items()}
    return val


def _assert_no_privacy_leak(obj: Any, path_label: str = "$") -> None:
    """Hard guard matching growth_retro/patcher.py before writing anything into public/."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).strip().lower()
            if kl in {"private", "raw_audio", "face_embedding", "voice_weights", "api_key", "token", "secret"}:
                raise ValueError(f"Forbidden privacy key {k!r} at {path_label}")
            _assert_no_privacy_leak(v, f"{path_label}.{k}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _assert_no_privacy_leak(item, f"{path_label}[{i}]")
    elif isinstance(obj, str):
        s = obj.strip()
        if not s:
            return
        if _PHONE_RE.search(s):
            raise ValueError(f"Phone number detected in public DNA patch at {path_label}")
        if _EMAIL_RE.search(s):
            raise ValueError(f"Email address detected in public DNA patch at {path_label}")
        if _URL_RE.search(s):
            raise ValueError(f"URL detected in public DNA patch at {path_label}")
        if _ABS_PATH_RE.search(s):
            raise ValueError(f"Local absolute path detected in public DNA patch at {path_label}: {s!r}")
        low = s.replace("\\", "/").lower()
        base_no_q = low.split("?", 1)[0].split("#", 1)[0]
        if "/private/" in base_no_q or base_no_q.startswith("private/"):
            raise ValueError(f"private/ reference forbidden in public DNA patch at {path_label}: {s!r}")
        for ext in _MEDIA_OR_WEIGHT_EXTS:
            if base_no_q.endswith(ext):
                raise ValueError(f"Media/weight reference ({ext}) forbidden in public DNA patch at {path_label}: {s!r}")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=path.suffix, dir=str(path.parent))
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


def _parse_proposed_value(raw: Optional[str]) -> Any:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        return json.loads(s)
    except Exception:
        return s


def _get_nested(doc: Dict[str, Any], dot_path: str) -> Any:
    cur: Any = doc
    for part in [p for p in dot_path.split(".") if p]:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return copy.deepcopy(cur)


def _apply_op_in_memory(doc: Dict[str, Any], dot_path: str, op: str, val: Any) -> Dict[str, Any]:
    parts = [p for p in dot_path.split(".") if p]
    if not parts:
        raise ValueError("Empty target_path in DNA patch change.")
    updated = copy.deepcopy(doc)
    cur: Any = updated
    for seg in parts[:-1]:
        if seg not in cur or not isinstance(cur[seg], dict):
            cur[seg] = {}
        cur = cur[seg]
    leaf = parts[-1]

    if op == "set":
        cur[leaf] = copy.deepcopy(val)
    elif op == "append_unique":
        existing = cur.get(leaf)
        if existing is None:
            lst: List[Any] = []
        elif isinstance(existing, list):
            lst = list(existing)
        else:
            raise ValueError(f"append_unique requires list at {dot_path}, got {type(existing).__name__}")
        items = val if isinstance(val, list) else [val]
        for item in items:
            if item not in lst:
                lst.append(copy.deepcopy(item))
        cur[leaf] = lst
    elif op == "remove":
        existing = cur.get(leaf)
        if isinstance(existing, list):
            to_rm = val if isinstance(val, list) else [val]
            cur[leaf] = [x for x in existing if x not in to_rm]
        elif leaf in cur:
            del cur[leaf]
    else:
        raise ValueError(f"Unsupported operation: {op!r}")
    return updated


def _load_feedback_entries(log_path: Path) -> List[Dict[str, Any]]:
    if not log_path.exists():
        return []
    entries: List[Dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s:
            entries.append(json.loads(s))
    return entries


def _write_feedback_entries(log_path: Path, entries: List[Dict[str, Any]]) -> None:
    text = "\n".join(json.dumps(e, ensure_ascii=False) for e in entries)
    if text:
        text += "\n"
    _atomic_write_text(log_path, text)


def record_feedback(
    profile_dir: Path,
    *,
    stage: str,
    category: str,
    note: str,
    scope: str = "recurring",
    before: Optional[str] = None,
    after: Optional[str] = None,
    target_file: Optional[str] = None,
    target_path: Optional[str] = None,
    operation: Optional[str] = None,
    proposed_value: Any = None,
) -> Dict[str, Any]:
    """Append a structured conversational correction record under private/feedback/."""
    if scope not in VALID_SCOPES:
        raise ValueError(f"Invalid scope {scope!r}; expected one of {sorted(VALID_SCOPES)}")
    if category not in VALID_CATEGORIES:
        raise ValueError(f"Invalid category {category!r}; expected one of {sorted(VALID_CATEGORIES)}")

    def_file, def_path, def_op = DEFAULT_TARGETS[category]
    t_file = (target_file or def_file).strip()
    t_path = (target_path or def_path).strip()
    op = (operation or def_op).strip()

    if t_file not in ALLOWED_PUBLIC_JSON:
        raise ValueError(f"target_file {t_file!r} must be one of {sorted(ALLOWED_PUBLIC_JSON)}")
    if op not in VALID_OPERATIONS:
        raise ValueError(f"Invalid operation {op!r}; expected one of {sorted(VALID_OPERATIONS)}")

    val = _parse_proposed_value(proposed_value) if isinstance(proposed_value, str) else proposed_value
    if val is None and category == "avoid_phrase" and before:
        val = before.strip()
    if val is None and category == "prefer_phrase" and after:
        val = after.strip()
    val = _sanitize_value(val)
    if isinstance(val, list) and not val:
        val = None
    if isinstance(val, str) and not val:
        val = None

    _, priv = _resolve_profile_roots(profile_dir)
    log_path = _feedback_log_path(priv)
    entries = _load_feedback_entries(log_path)

    now = dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")
    rec = {
        "feedback_id": f"fb_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}",
        "timestamp": now,
        "stage": str(stage).strip(),
        "scope": scope,
        "category": category,
        "note": _sanitize_text(note),
        "before": _sanitize_text(before) if before else None,
        "after": _sanitize_text(after) if after else None,
        "target_file": t_file,
        "target_path": t_path,
        "operation": op,
        "proposed_value": val,
        "status": "pending",
    }
    entries.append(rec)
    _write_feedback_entries(log_path, entries)
    return {"ok": True, "feedback_log_path": str(log_path), "record": rec}


def record_feedback_batch(
    profile_dir: Path,
    items: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Batch-record multi-item episode retrospective feedback, separating recurring vs one_off cleanly."""
    recorded: List[Dict[str, Any]] = []
    recurring_count = 0
    one_off_count = 0
    for item in items:
        res = record_feedback(
            profile_dir,
            stage=str(item["stage"]),
            category=str(item["category"]),
            note=str(item["note"]),
            scope=str(item.get("scope", "recurring")),
            before=item.get("before"),
            after=item.get("after"),
            target_file=item.get("target_file"),
            target_path=item.get("target_path"),
            operation=item.get("operation"),
            proposed_value=item.get("proposed_value"),
        )
        rec = res["record"]
        recorded.append(rec)
        if rec["scope"] == "recurring":
            recurring_count += 1
        else:
            one_off_count += 1
    return {
        "ok": True,
        "recorded_count": len(recorded),
        "recurring_count": recurring_count,
        "one_off_count": one_off_count,
        "records": recorded,
    }


def _extract_draft_diff_phrases(draft_text: str, final_text: str) -> Tuple[List[str], List[str]]:
    def split_clauses(t: str) -> List[str]:
        return [c.strip() for c in re.split(r"[。！？!?；;，,\n]+", re.sub(r"【[^】]*】", "", t)) if len(c.strip()) >= 2]

    def _clean_phrase(raw: str) -> str:
        # Reject phrases containing raw PII/URLs/paths or redaction placeholders entirely
        if (
            _PHONE_RE.search(raw)
            or _EMAIL_RE.search(raw)
            or _URL_RE.search(raw)
            or _ABS_PATH_RE.search(raw)
            or _REDACTED_PLACEHOLDER_RE.search(raw)
        ):
            return ""
        return _sanitize_text(raw)

    d_seg = split_clauses(draft_text)
    f_seg = split_clauses(final_text)
    removed, added = [], []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, d_seg, f_seg).get_opcodes():
        if tag in ("delete", "replace"):
            for s in d_seg[i1:i2]:
                cs = _clean_phrase(s)
                if cs and 2 <= len(cs) <= 16 and s not in f_seg and cs not in removed:
                    removed.append(cs)
        if tag in ("insert", "replace"):
            for s in f_seg[j1:j2]:
                cs = _clean_phrase(s)
                if cs and 2 <= len(cs) <= 16 and s not in d_seg and cs not in added:
                    added.append(cs)
    return removed[:8], added[:8]


def distill_preferences(
    profile_dir: Path,
    out_patch: Path,
    *,
    min_occurrences: int = 1,
    draft_path: Optional[Path] = None,
    final_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Distill pending recurring feedback (and optional draft/final diff) into a reviewable DNA patch."""
    pub, priv = _resolve_profile_roots(profile_dir)
    log_path = _feedback_log_path(priv)
    entries = _load_feedback_entries(log_path)

    ignored_one_off = [e for e in entries if e.get("status") == "pending" and e.get("scope") == "one_off"]
    recurring_pending = [e for e in entries if e.get("status") == "pending" and e.get("scope") == "recurring"]

    grouped: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
    for e in recurring_pending:
        key = (str(e["target_file"]), str(e["target_path"]), str(e["operation"]))
        grouped.setdefault(key, []).append(e)

    docs_cache: Dict[str, Dict[str, Any]] = {}
    for fname in ALLOWED_PUBLIC_JSON:
        fp = pub / fname
        if fp.exists():
            docs_cache[fname] = json.loads(fp.read_text(encoding="utf-8"))

    changes: List[Dict[str, Any]] = []
    rag_candidates: List[Dict[str, Any]] = []
    unstructured_recurring_notes: List[Dict[str, Any]] = []
    seq = 1

    for (t_file, t_path, op), group in grouped.items():
        structured = [x for x in group if x.get("proposed_value") is not None]
        unstructured = [x for x in group if x.get("proposed_value") is None]
        for x in unstructured:
            unstructured_recurring_notes.append({
                "feedback_id": str(x["feedback_id"]),
                "category": str(x.get("category") or ""),
                "target_file": t_file,
                "target_path": t_path,
                "operation": op,
                "note": _sanitize_text(str(x.get("note") or "")),
            })

        if len(structured) < max(1, min_occurrences):
            continue
        doc = docs_cache.get(t_file, {})
        before_val = _get_nested(doc, t_path)
        fb_ids = [str(x["feedback_id"]) for x in structured]
        notes = [_sanitize_text(str(x["note"])) for x in structured if x.get("note")]

        # Merge proposed values cleanly for append_unique/remove; take latest for set
        vals = [x.get("proposed_value") for x in structured if x.get("proposed_value") is not None]
        if op in {"append_unique", "remove"}:
            merged_items: List[Any] = []
            for v in vals:
                for item in (v if isinstance(v, list) else [v]):
                    if item not in merged_items:
                        merged_items.append(item)
            after_val: Any = merged_items
        else:
            after_val = vals[-1]

        changes.append({
            "id": f"P{seq:02d}",
            "target_file": t_file,
            "target_path": t_path,
            "operation": op,
            "before": before_val,
            "after": after_val,
            "occurrences": len(structured),
            "feedback_ids": fb_ids,
            "notes": notes,
        })
        seq += 1

        for x in structured:
            aft_txt = str(x.get("after") or "").strip()
            if aft_txt:
                rag_candidates.append({
                    "feedback_id": x["feedback_id"],
                    "category": x["category"],
                    "text": _sanitize_text(aft_txt),
                })

    # Optional draft vs final rewrite diff (both sides required!)
    if bool(draft_path) != bool(final_path):
        raise ValueError("Provide both --draft and --final together for rewrite diff distillation.")
    if draft_path and final_path:
        removed, added = _extract_draft_diff_phrases(
            draft_path.read_text(encoding="utf-8"),
            final_path.read_text(encoding="utf-8"),
        )
        sd_doc = docs_cache.get("style_dna.json", {})
        if removed:
            changes.append({
                "id": f"P{seq:02d}",
                "target_file": "style_dna.json",
                "target_path": "deai_rules.banned_cliches",
                "operation": "append_unique",
                "before": _get_nested(sd_doc, "deai_rules.banned_cliches"),
                "after": removed,
                "occurrences": 1,
                "feedback_ids": [],
                "notes": ["提炼自改稿 Diff 中被删除的短语"],
            })
            seq += 1
        if added:
            for s in added:
                rag_candidates.append({"feedback_id": "script_diff", "category": "prefer_phrase", "text": _sanitize_text(s)})

    warning = None
    if unstructured_recurring_notes:
        warning = (
            f"{len(unstructured_recurring_notes)} recurring feedback record(s) lack a structured "
            "proposed_value and were skipped from patch changes; inspect unstructured_recurring_notes "
            "or re-record with --proposed-value."
        )

    patch = {
        "schema_version": "1.0",
        "patch_type": "conversational_dna_preference_patch",
        "generated_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "requires_confirmation": True,
        "ignored_one_off_count": len(ignored_one_off),
        "recurring_entries_matched": len(recurring_pending),
        "changes": changes,
        "rag_candidates": rag_candidates,
        "unstructured_recurring_notes": unstructured_recurring_notes,
    }
    if warning:
        patch["warning"] = warning
    out_patch = out_patch.resolve()
    out_patch.parent.mkdir(parents=True, exist_ok=True)
    out_patch.write_text(json.dumps(patch, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    res = {
        "ok": True,
        "out_patch": str(out_patch),
        "changes_count": len(changes),
        "ignored_one_off_count": len(ignored_one_off),
        "rag_candidates_count": len(rag_candidates),
        "unstructured_recurring_notes": unstructured_recurring_notes,
        "patch": patch,
    }
    if warning:
        res["warning"] = warning
    return res


def apply_dna_patch(
    profile_dir: Path,
    patch_path: Path,
    *,
    dry_run: bool = False,
    confirm: bool = False,
    append_rag: bool = False,
) -> Dict[str, Any]:
    """Validate patch in memory, snapshot public/ to private/dna_history/, atomically apply, and optionally append RAG."""
    pub, priv = _resolve_profile_roots(profile_dir)
    patch = json.loads(patch_path.read_text(encoding="utf-8"))
    changes = list(patch.get("changes") or [])
    rag_cands = list(patch.get("rag_candidates") or [])
    if not changes and not (append_rag and rag_cands):
        return {"ok": True, "mode": "no_op", "changes_count": 0, "rag_chunks_added": 0, "snapshot_id": None}

    # Stage candidate public documents in memory FIRST (zero disk writes on validation failure!)
    staged: Dict[str, Dict[str, Any]] = {}
    original_texts: Dict[str, str] = {}
    for fname in ALLOWED_PUBLIC_JSON:
        fp = pub / fname
        if fp.is_symlink():
            raise ValueError(f"Symlink target forbidden: {fp}")
        if fp.exists():
            raw = fp.read_text(encoding="utf-8")
            original_texts[fname] = raw
            staged[fname] = json.loads(raw)

    promoted_fb_ids: set[str] = set()
    for ch in changes:
        t_file = str(ch.get("target_file") or "")
        t_path = str(ch.get("target_path") or "")
        op = str(ch.get("operation") or "")
        if t_file not in ALLOWED_PUBLIC_JSON or ".." in t_file or "/" in t_file or "\\" in t_file:
            raise ValueError(f"Disallowed target_file in DNA patch: {t_file!r}")
        if t_file not in staged:
            raise FileNotFoundError(f"Missing public file for patch: {t_file}")
        _assert_no_privacy_leak(ch.get("after"), f"{ch.get('id', '?')}.after")
        staged[t_file] = _apply_op_in_memory(staged[t_file], t_path, op, ch.get("after"))
        for fid in (ch.get("feedback_ids") or []):
            promoted_fb_ids.add(str(fid))
    for rc in rag_cands:
        if rc.get("feedback_id") and rc.get("feedback_id") != "script_diff":
            promoted_fb_ids.add(str(rc["feedback_id"]))

    # Full schema + cross-field validation on staged candidate profile
    schema_errors: List[str] = []
    for fname, doc in staged.items():
        for err in validate_document(doc, SCHEMA_BY_FILE[fname]):
            schema_errors.append(f"{fname}: {err}")
    schema_errors.extend(validate_cross_fields(staged))
    if schema_errors:
        raise ValueError(f"DNA preference patch rejected by creator-dna/v1 schema: {schema_errors}")

    diffs = []
    modified_files: List[str] = []
    for fname in sorted(staged.keys()):
        old_t = original_texts[fname]
        new_t = json.dumps(staged[fname], ensure_ascii=False, indent=2) + "\n"
        if new_t != old_t:
            modified_files.append(fname)
            diff_txt = "".join(
                difflib.unified_diff(
                    old_t.splitlines(keepends=True),
                    new_t.splitlines(keepends=True),
                    fromfile=f"a/public/{fname}",
                    tofile=f"b/public/{fname}",
                )
            )
            diffs.append({"file": fname, "diff": diff_txt})

    if dry_run or not confirm:
        return {
            "ok": True,
            "mode": "dry_run",
            "modified_files": modified_files,
            "changes_count": len(changes),
            "diffs": diffs,
            "snapshot_id": None,
            "note": "Preview only; pass --confirm to snapshot and write.",
        }

    # Snapshot public/ into private/dna_history/<snapshot_id>/ (collision-proof random suffix!)
    snap_id = None
    snap_dir = None
    if modified_files:
        snap_id = f"snap_{dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{uuid.uuid4().hex[:6]}"
        snap_dir = _history_dir(priv) / snap_id
        snap_dir.mkdir(parents=True, exist_ok=False)
        for fname, raw in original_texts.items():
            (snap_dir / fname).write_text(raw, encoding="utf-8")
        (snap_dir / "snapshot_manifest.json").write_text(
            json.dumps(
                {
                    "snapshot_id": snap_id,
                    "created_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
                    "files": sorted(original_texts.keys()),
                    "promoted_feedback_ids": sorted(promoted_fb_ids),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        # Atomically commit modified public/*.json files
        for fname in modified_files:
            _atomic_write_text(pub / fname, json.dumps(staged[fname], ensure_ascii=False, indent=2) + "\n")

    # Mark promoted records in private/feedback/feedback_log.jsonl
    log_path = _feedback_log_path(priv)
    if log_path.exists() and promoted_fb_ids:
        all_entries = _load_feedback_entries(log_path)
        for e in all_entries:
            if str(e.get("feedback_id")) in promoted_fb_ids:
                e["status"] = "promoted"
                if snap_id is not None:
                    e["promoted_snapshot_id"] = snap_id
        _write_feedback_entries(log_path, all_entries)

    # Optionally append sanitized user-approved `after` sentences to private/corpus/rag_chunks.jsonl
    rag_added = 0
    if append_rag and rag_cands:
        rag_fp = _rag_chunks_path(priv)
        existing_lines = rag_fp.read_text(encoding="utf-8").splitlines() if rag_fp.exists() else []
        existing_texts = set()
        for ln in existing_lines:
            if ln.strip():
                try:
                    existing_texts.add(str(json.loads(ln).get("text") or "").strip())
                except Exception:
                    pass
        new_lines = list(existing_lines)
        rag_tag = snap_id or f"rag_{uuid.uuid4().hex[:6]}"
        for idx, cand in enumerate(rag_cands, start=1):
            txt = _sanitize_text(str(cand.get("text") or ""))
            if not txt or txt in existing_texts:
                continue
            chunk = {
                "chunk_id": f"fb_rag_{rag_tag}_{idx:02d}",
                "text": txt,
                "category": str(cand.get("category") or "prefer_phrase"),
                "tags": ["conversational_feedback", "promoted_dna"],
                "source_feedback_id": str(cand.get("feedback_id") or ""),
            }
            new_lines.append(json.dumps(chunk, ensure_ascii=False))
            existing_texts.add(txt)
            rag_added += 1
        if rag_added > 0:
            _atomic_write_text(rag_fp, "\n".join(new_lines) + "\n")

    return {
        "ok": True,
        "mode": "applied",
        "snapshot_id": snap_id,
        "snapshot_dir": str(snap_dir) if snap_dir is not None else None,
        "modified_files": modified_files,
        "promoted_feedback_count": len(promoted_fb_ids),
        "rag_chunks_added": rag_added,
        "diffs": diffs,
    }


def rollback_dna(profile_dir: Path, snapshot: str) -> Dict[str, Any]:
    """Atomically restore public/*.json strictly from a snapshot ID inside private/dna_history/."""
    pub, priv = _resolve_profile_roots(profile_dir)
    if (
        not snapshot
        or "/" in snapshot
        or "\\" in snapshot
        or ".." in snapshot
        or Path(snapshot).is_absolute()
        or not _SNAPSHOT_ID_RE.match(snapshot)
    ):
        raise ValueError(f"Invalid snapshot ID (must be a plain ID inside private/dna_history/): {snapshot!r}")

    hist_root = _history_dir(priv).resolve()
    raw_cand = _history_dir(priv) / snapshot
    if raw_cand.is_symlink():
        raise ValueError(f"Symlink snapshot forbidden: {snapshot!r}")
    cand = raw_cand.resolve()
    if cand.parent != hist_root or not cand.is_dir():
        raise FileNotFoundError(f"Snapshot directory not found inside private/dna_history/: {snapshot!r}")

    # Load all existing public/ JSON docs + overlay snapshot JSONs IN MEMORY FIRST (zero partial writes!)
    merged_docs: Dict[str, Dict[str, Any]] = {}
    restore_raw: Dict[str, str] = {}
    for fname in sorted(ALLOWED_PUBLIC_JSON):
        pub_fp = pub / fname
        if pub_fp.is_symlink():
            raise ValueError(f"Symlink target forbidden in public/: {pub_fp.name}")
        sf = cand / fname
        if sf.exists():
            if sf.is_symlink():
                raise ValueError(f"Symlink forbidden in snapshot: {sf.name}")
            raw = sf.read_text(encoding="utf-8")
            restore_raw[fname] = raw
            merged_docs[fname] = json.loads(raw)
        elif pub_fp.exists():
            merged_docs[fname] = json.loads(pub_fp.read_text(encoding="utf-8"))

    if not restore_raw:
        raise ValueError(f"Snapshot contains no creator-dna/v1 JSON files: {cand.name}")

    # Full 6-file schema + cross-field validation BEFORE writing a single byte!
    errs: List[str] = []
    for fname, _ in PUBLIC_FILES:
        if fname not in merged_docs:
            errs.append(f"{fname}: missing required public file after rollback merge")
            continue
        for e in validate_document(merged_docs[fname], SCHEMA_BY_FILE[fname]):
            errs.append(f"{fname}: {e}")
    errs.extend(validate_cross_fields(merged_docs))
    if errs:
        raise ValueError(f"Rollback aborted (no files written): {errs}")

    restored: List[str] = []
    for fname, raw in restore_raw.items():
        _atomic_write_text(pub / fname, raw)
        restored.append(fname)

    val = validate_profile(profile_dir)
    if not val["ok"]:
        raise RuntimeError(f"Post-rollback validation failed: {val['errors']}")

    return {
        "ok": True,
        "snapshot_restored": str(cand),
        "restored_files": restored,
        "validation_ok": val["ok"],
    }
