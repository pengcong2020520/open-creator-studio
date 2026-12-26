"""Safe profile patch applicator with dry-run diff, backup, and private/privacy hard blocks."""

from __future__ import annotations

import copy
import datetime as dt
import difflib
import json
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from engines.profile_coach.src.transactions import (
    check_base, check_before, check_documents, commit_files, locked_profile, read_documents,
)
from .evolve import _get_by_path
from .receipts import RECEIPTS, read_receipts, receipt_key
from .constants import (
    ALLOWED_PROFILE_FILES,
    FORBIDDEN_PATCH_EXTENSIONS,
    FORBIDDEN_PRIVACY_KEYS,
)


def _has_private_segment(path: Path) -> bool:
    parts = [p.lower() for p in path.parts]
    for idx, part in enumerate(parts):
        if part == "private":
            # Allow macOS system root symlink targets (/private/tmp, /private/var)
            if idx == 1 and parts[0] == "/" and len(parts) > 2 and parts[2] in {"tmp", "var"}:
                continue
            return True
    return False


def _validate_target_dir(profile_dir: Path) -> Path:
    resolved = profile_dir.resolve()
    if _has_private_segment(resolved):
        raise ValueError(f"Refusing to touch private directory: {resolved}")
    return resolved


def _validate_target_file(profile_dir: Path, target_file: str) -> Path:
    if not target_file or target_file.strip() != target_file:
        raise ValueError(f"Invalid target_file: {target_file!r}")
    if target_file.startswith("/") or target_file.startswith("\\"):
        raise ValueError(f"Absolute path forbidden in patch target_file: {target_file!r}")
    rel = Path(target_file)
    if ".." in rel.parts or any(p.lower() == "private" for p in rel.parts):
        raise ValueError(f"Path traversal or private/ target forbidden: {target_file!r}")
    if target_file not in ALLOWED_PROFILE_FILES:
        raise ValueError(
            f"target_file {target_file!r} not in public whitelist: {sorted(ALLOWED_PROFILE_FILES)}"
        )

    # Explicitly reject symlinks BEFORE calling resolve() (blocks same-dir symlink bypasses!)
    candidate = profile_dir / rel
    if candidate.is_symlink():
        raise ValueError(f"Symlink target forbidden in profile directory: {target_file!r}")
    parent_check = profile_dir
    for part in rel.parts[:-1]:
        parent_check = parent_check / part
        if parent_check.is_symlink():
            raise ValueError(f"Symlink parent segment forbidden in profile directory: {target_file!r}")

    dest = candidate.resolve()
    if dest.parent != profile_dir or dest.name not in ALLOWED_PROFILE_FILES:
        raise ValueError(f"Target escapes profile_dir or violates whitelist after resolve: {dest}")
    if _has_private_segment(dest):
        raise ValueError(f"Resolved target enters private/ directory: {dest}")
    return dest


def _scan_payload_for_forbidden(obj: Any, path_label: str = "$") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_lower = str(k).strip().lower()
            if key_lower in FORBIDDEN_PRIVACY_KEYS:
                raise ValueError(f"Forbidden privacy key {k!r} detected in patch payload at {path_label}")
            _scan_payload_for_forbidden(v, f"{path_label}.{k}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _scan_payload_for_forbidden(item, f"{path_label}[{i}]")
    elif isinstance(obj, str):
        # Normalize backslashes and strip ?query / #fragment before extension & private/ checks
        normalized = obj.strip().replace("\\", "/").lower()
        base_no_query = normalized.split("?", 1)[0].split("#", 1)[0]
        for ext in FORBIDDEN_PATCH_EXTENSIONS:
            if base_no_query.endswith(ext):
                raise ValueError(
                    f"Forbidden binary/media/weight reference ({ext}) in patch payload at {path_label}: {obj!r}"
                )
        if "/private/" in base_no_query or base_no_query.startswith("private/"):
            raise ValueError(f"Forbidden private/ path reference in patch payload at {path_label}: {obj!r}")


def _apply_json_op(doc: dict[str, Any], json_path: str, op: str, after: Any) -> dict[str, Any]:
    parts = [p for p in json_path.split(".") if p]
    if not parts:
        raise ValueError("Empty json_path in patch change")
    for p in parts:
        if p.lower() in FORBIDDEN_PRIVACY_KEYS or p.lower() == "private":
            raise ValueError(f"Forbidden segment {p!r} in json_path {json_path!r}")

    updated = copy.deepcopy(doc)
    cur: Any = updated
    for seg in parts[:-1]:
        if seg not in cur or not isinstance(cur[seg], dict):
            cur[seg] = {}
        cur = cur[seg]
    leaf = parts[-1]

    if op == "set":
        cur[leaf] = copy.deepcopy(after)
    elif op == "append_unique":
        existing = cur.get(leaf)
        if existing is None:
            existing_list: list[Any] = []
        elif isinstance(existing, list):
            existing_list = list(existing)
        else:
            raise ValueError(f"append_unique requires list at {json_path}, got {type(existing).__name__}")
        items = after if isinstance(after, list) else [after]
        for item in items:
            if item not in existing_list:
                existing_list.append(copy.deepcopy(item))
        cur[leaf] = existing_list
    elif op == "remove_item":
        existing = cur.get(leaf)
        if isinstance(existing, list):
            to_remove = after if isinstance(after, list) else [after]
            cur[leaf] = [x for x in existing if x not in to_remove]
    elif op == "merge_dict":
        if not isinstance(after, dict):
            raise ValueError(f"merge_dict requires dict 'after' at {json_path}")
        existing = cur.get(leaf)
        if existing is None:
            cur[leaf] = copy.deepcopy(after)
        elif isinstance(existing, dict):
            merged = dict(existing)
            merged.update(copy.deepcopy(after))
            cur[leaf] = merged
        else:
            raise ValueError(f"merge_dict requires dict at {json_path}, got {type(existing).__name__}")
    else:
        raise ValueError(f"Unsupported JSON op: {op!r}")
    return updated


def _append_markdown_idempotent(existing_text: str, addition: str) -> str:
    clean_add = addition.strip()
    if not clean_add:
        return existing_text
    if not existing_text.strip():
        return clean_add + "\n"

    # If addition starts with "### 迭代记录 · `cap_id`", replace matching existing entry instead of duplicating
    first_line = clean_add.splitlines()[0].strip()
    m = re.match(r"^(###\s+迭代记录\s*·\s*`[^`]+`)", first_line)
    if m:
        prefix = re.escape(m.group(1))
        pattern = re.compile(rf"{prefix}[^\n]*(?:\n(?!###\s+迭代记录\s*·\s*`|##\s+).*)*", re.MULTILINE)
        if pattern.search(existing_text):
            replaced = pattern.sub(clean_add, existing_text, count=1)
            return replaced.rstrip() + "\n"

    return existing_text.rstrip() + "\n\n" + clean_add + "\n"


@locked_profile
def apply_patch(
    patch_path: Path,
    profile_dir: Path,
    *,
    dry_run: bool = False,
    confirm: bool = False,
    selected_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Validate and preview (or apply with backup) a profile_patch.json onto creator-profile/public/."""
    target_root = _validate_target_dir(profile_dir)
    patch = json.loads(patch_path.read_text(encoding="utf-8"))

    if patch.get("schema_version") != "1.0":
        raise ValueError(f"Unsupported patch schema_version: {patch.get('schema_version')!r}")
    if patch.get("requires_user_approval") is not True:
        raise ValueError("Patch must have requires_user_approval=true")

    changes = patch.get("changes")
    if not isinstance(changes, list):
        raise ValueError("Patch missing 'changes' list")

    # P2-3: Validate --only_ids BEFORE creating any backup directory
    if selected_ids is not None:
        available_ids = {str(c.get("id")) for c in changes if c.get("id") is not None}
        unknown_ids = [cid for cid in selected_ids if cid not in available_ids]
        if unknown_ids:
            raise ValueError(
                f"Unknown patch change ID(s) in --only_ids: {unknown_ids}. Available: {sorted(available_ids)}"
            )
        chosen = set(selected_ids)
        active_changes = [c for c in changes if c.get("id") in chosen]
    else:
        active_changes = list(changes)

    if selected_ids is not None and not active_changes:
        raise ValueError("No matching changes to apply.")
    applied = read_receipts(target_root)
    capture = patch.get("source_capture_id")
    pending = set()
    applicable = []
    for change in active_changes:
        _validate_target_file(target_root, str(change.get("target_file") or ""))
        key = receipt_key(capture, change)
        if key is not None:
            if key in applied:
                continue
            if key in pending:
                raise ValueError("Duplicate growth rule in this patch")
            pending.add(key)
        applicable.append(change)
    active_changes = applicable
    if not active_changes:
        marker = receipt_key(capture, {"target_file": "growth_roadmap.md", "json_path": "iteration_log",
                                       "op": "append_markdown_section"})
        if not changes and marker not in applied:
            raise ValueError("No matching changes to apply.")
        check_base(patch, read_documents(target_root))
        return {"ok": True, "mode": "already_applied", "patch_id": patch.get("patch_id"), "changes_count": 0,
                "files_affected": [], "diffs": [], "backup_dir": None, "created_files": []}

    # Pre-validate ALL changes before touching any file or creating any backup dir
    staged_json: dict[Path, dict[str, Any]] = {}
    staged_md: dict[Path, str] = {}
    original_texts: dict[Path, str | None] = {}

    for ch in active_changes:
        target_file = str(ch.get("target_file") or "")
        dest = _validate_target_file(target_root, target_file)
        _scan_payload_for_forbidden(ch.get("after"), f"{ch.get('id')}.after")
        _scan_payload_for_forbidden(ch.get("before"), f"{ch.get('id')}.before")

        op = str(ch.get("op") or "")
        if dest.suffix == ".md":
            if op != "append_markdown_section":
                raise ValueError(f"Markdown target {target_file} only supports append_markdown_section, got {op}")
            if dest not in staged_md:
                orig = dest.read_text(encoding="utf-8") if dest.exists() else None
                original_texts[dest] = orig
                staged_md[dest] = orig or ""
            staged_md[dest] = _append_markdown_idempotent(staged_md[dest], str(ch.get("after") or ""))
        else:
            if dest not in staged_json:
                orig = dest.read_text(encoding="utf-8") if dest.exists() else None
                original_texts[dest] = orig
                staged_json[dest] = json.loads(orig) if orig is not None else {}
            if op in {"set", "merge_dict"}:
                check_before(ch, _get_by_path(staged_json[dest], str(ch.get("json_path") or "")))
            staged_json[dest] = _apply_json_op(
                staged_json[dest],
                str(ch.get("json_path") or ""),
                op,
                ch.get("after"),
            )

    docs = read_documents(target_root)
    check_base(patch, docs)
    docs.update({dest.name: doc for dest, doc in staged_json.items() if dest.name in docs})
    check_documents(docs)

    # Build unified diffs
    diffs: list[dict[str, str]] = []
    final_contents: dict[Path, str] = {}
    for dest, doc in staged_json.items():
        new_text = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        json.loads(new_text)
        final_contents[dest] = new_text
    for dest, text in staged_md.items():
        final_contents[dest] = text

    if pending:
        ledger = target_root / RECEIPTS
        original_texts[ledger] = ledger.read_text(encoding="utf-8") if ledger.exists() else None
        final_contents[ledger] = json.dumps(sorted(applied | pending), indent=2) + "\n"

    for dest in sorted(final_contents.keys()):
        old_text = original_texts[dest] or ""
        new_text = final_contents[dest]
        rel_name = str(dest.relative_to(target_root))
        diff_lines = list(
            difflib.unified_diff(
                old_text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                fromfile=f"a/{rel_name}",
                tofile=f"b/{rel_name}",
            )
        )
        diffs.append({"file": rel_name, "diff": "".join(diff_lines)})

    effective_dry_run = dry_run or not confirm
    if effective_dry_run:
        return {
            "ok": True,
            "mode": "dry_run",
            "patch_id": patch.get("patch_id"),
            "profile_dir": str(target_root),
            "changes_count": len(active_changes),
            "files_affected": [d["file"] for d in diffs],
            "diffs": diffs,
            "backup_dir": None,
            "note": "Preview only (pass --confirm to write changes with automatic backup).",
        }

    # Backup existing affected files & record newly created files
    target_root.mkdir(parents=True, exist_ok=True)
    backup_dir = target_root.parent / "private" / "dna_history" / f"retro_{uuid.uuid4().hex}"
    backup_dir.mkdir(parents=True, exist_ok=False)
    backed_up: list[str] = []
    created_files: list[str] = []
    for dest in final_contents:
        rel_name = str(dest.relative_to(target_root))
        if dest.exists():
            dst_bak = backup_dir / rel_name
            dst_bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, dst_bak)
            backed_up.append(rel_name)
        else:
            created_files.append(rel_name)

    (backup_dir / "backup_manifest.json").write_text(
        json.dumps(
            {
                "patch_id": patch.get("patch_id"),
                "backed_up_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
                "files": backed_up,
                "created_files": created_files,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    changes_by_name = {dest.name: text for dest, text in final_contents.items()}
    commit_files(target_root, changes_by_name)
    written = list(changes_by_name)

    return {
        "ok": True,
        "mode": "applied",
        "patch_id": patch.get("patch_id"),
        "profile_dir": str(target_root),
        "changes_count": len(active_changes),
        "files_affected": written,
        "created_files": created_files,
        "backup_dir": str(backup_dir),
        "diffs": diffs,
    }
