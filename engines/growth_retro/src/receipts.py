"""Local, non-exported receipts committed with the profile directory swap."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

# No raw work identifiers or metrics. Only the explicit pack inventory is exported.
RECEIPTS = ".growth-applied.json"


def receipt_key(capture_id, change: dict) -> str | None:
    if not isinstance(capture_id, str) or not capture_id.strip():
        return None
    # Sequence IDs, computed values and review timestamps can all change on regeneration.
    rule = [capture_id.strip(), change["target_file"], change["json_path"], change["op"]]
    if any(str(item).startswith("script_diff:") for item in change.get("evidence", [])):
        rule.append(change["after"])
    encoded = json.dumps(rule, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def read_receipts(public: Path | None) -> set[str]:
    if public is None:
        return set()
    path = public / RECEIPTS
    if path.is_symlink():
        raise ValueError("Linked growth receipt file")
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or any(not isinstance(v, str) or not re.fullmatch("[a-f0-9]{64}", v) for v in data):
        raise ValueError("Invalid local growth receipts. Restore the profile backup before applying.")
    return set(data)
