"""Guard one picture replacement on a disposable copy of a saved timeline.

Adapters supply complete normalized snapshots. There is no operation for writing
the original, relinking a media library, publishing a copy or submitting export.
"""
from __future__ import annotations

import hashlib
import json
import math
from copy import deepcopy
from dataclasses import asdict, dataclass
from typing import Protocol

from engines.video_director.src.evidence import shot_duration


CHECKS = ("arrange", "subtitles", "zoom", "save_reopen", "read_latest", "copy",
          "rollback", "replace_picture", "duration_conflict", "resume", "export")


def capabilities(runtime: tuple, tested: tuple, checks: dict) -> set[str]:
    """Use only evidence for this editor, application, adapter and OS version."""
    if (not isinstance(runtime, tuple) or runtime != tested or len(runtime) != 4
            or not all(_identifier(s) for s in runtime)):
        return set()
    passed = {name for name in CHECKS if checks.get(name) == "verified"}
    allowed = passed & {"export"}
    if {"arrange", "save_reopen"} <= passed:
        allowed.update({"draft"} | (passed & {"subtitles", "zoom"}))
    if {"save_reopen", "read_latest", "copy", "rollback", "replace_picture",
        "duration_conflict", "resume"} <= passed:
        allowed.add("replace_picture")
    return allowed


@dataclass(frozen=True)
class Snapshot:
    project_id: str
    timeline_id: str
    revision: str
    saved: bool
    complete: bool
    content: dict  # shotlist plus every other track, effect and opaque property
    isolated: bool = False


@dataclass(frozen=True)
class PictureEdit:
    track_id: str
    shot_id: str
    source_id: str
    source_in_ms: int
    source_out_ms: int
    target_start_ms: int
    target_end_ms: int


class CopyEditor(Protocol):
    runtime: tuple

    def read_original(self) -> Snapshot: ...

    def fork_once(self, key: str, base: Snapshot) -> bool:
        """Atomically reserve key and clone the revision. False means already reserved."""
        ...

    def reopen_copy(self, key: str) -> Snapshot: ...

    def replace_on_copy(self, key: str, before: Snapshot, edit: PictureEdit) -> None:
        """Only on the isolated fork if its revision still matches before."""
        ...


class _Rejected(ValueError):
    """Only these fixed reason codes are safe to expose to callers."""


def _identifier(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _readable(snapshot: Snapshot) -> bool:
    return (isinstance(snapshot, Snapshot) and snapshot.saved is True and snapshot.complete is True
            and all(_identifier(s) for s in (snapshot.project_id, snapshot.timeline_id, snapshot.revision)))


def _expected_content(base: Snapshot, edit: PictureEdit) -> dict:
    """Whitelist just the three source fields. All other fields must round-trip."""
    content = deepcopy(base.content)
    shots = content["shots"]
    if not isinstance(shots, list) or not all(isinstance(s, dict) for s in shots):
        raise _Rejected("invalid_timeline")
    if not all(_identifier(s) for s in (edit.track_id, edit.shot_id, edit.source_id)):
        raise _Rejected("invalid_target")
    for start, end in ((edit.source_in_ms, edit.source_out_ms), (edit.target_start_ms, edit.target_end_ms)):
        if type(start) is not int or type(end) is not int or not 0 <= start < end:
            raise _Rejected("invalid_range")
    previous = 0
    ids = set()
    target = None
    for shot in shots:
        _, end, valid = shot_duration(shot, previous)
        sid = shot["shot_id"]
        if (not valid or shot["t_start"] != previous or not _identifier(sid) or sid in ids
                or not _identifier(shot["source_id"]) or shot["track_id"] != edit.track_id):
            raise _Rejected("invalid_timeline")
        previous = end
        ids.add(sid)
        if sid == edit.shot_id:
            target = shot
    if target is None or target.get("replaceable") is not True:
        raise _Rejected("protected_or_missing_target")
    if (target.get("independent") is not True
            or sum(s["source_id"] == target["source_id"] for s in shots) != 1):
        raise _Rejected("shared_source")
    if any(s["source_id"] == edit.source_id for s in shots):
        raise _Rejected("reused_source")
    if (not math.isclose(target["t_start"] * 1000, edit.target_start_ms, rel_tol=0, abs_tol=1e-6)
            or not math.isclose(target["t_end"] * 1000, edit.target_end_ms, rel_tol=0, abs_tol=1e-6)):
        raise _Rejected("target_moved")
    duration = edit.target_end_ms - edit.target_start_ms
    if (type(target["source_in_ms"]) is not int or type(target["source_out_ms"]) is not int
            or target["source_in_ms"] < 0 or target["source_out_ms"] - target["source_in_ms"] != duration
            or edit.source_out_ms - edit.source_in_ms != duration):
        raise _Rejected("duration_conflict")
    target.update(source_id=edit.source_id, source_in_ms=edit.source_in_ms, source_out_ms=edit.source_out_ms)
    return content


def replace_picture(base: Snapshot, edit: PictureEdit, editor: CopyEditor | None = None,
                    *, tested: tuple = (), checks: dict | None = None) -> dict:
    """Return a plan, conflict, original to retain, or verified candidate. Never promote it."""
    plan = dict(project_id=base.project_id, timeline_id=base.timeline_id,
                base_revision=base.revision, action="replace_picture", **asdict(edit))
    if editor is None or "replace_picture" not in capabilities(editor.runtime, tested, checks or {}):
        return dict(status="plan_only", plan=plan)
    if not _readable(base):
        return dict(status="conflict", reason="incomplete_base", plan=plan)
    try:
        expected = _expected_content(base, edit)
        original = _canonical(asdict(base))
        key = hashlib.sha256(_canonical(plan).encode()).hexdigest()
    except _Rejected as exc:
        return dict(status="conflict", reason=str(exc), plan=plan)
    except (KeyError, TypeError, ValueError, OverflowError):
        return dict(status="conflict", reason="invalid_timeline", plan=plan)

    def unchanged() -> bool:
        current = editor.read_original()
        return _readable(current) and _canonical(asdict(current)) == original

    def isolated(copy: Snapshot) -> bool:
        return _readable(copy) and copy.isolated is True and copy.project_id != base.project_id

    try:
        if not unchanged():
            return dict(status="conflict", reason="stale_or_unsaved", plan=plan)
        fresh = editor.fork_once(key, deepcopy(base))
        before = editor.reopen_copy(key)
        if type(fresh) is not bool or not isolated(before):
            raise _Rejected("unsafe_copy")
        if fresh:
            if (before.revision != base.revision or _canonical(before.content) != _canonical(base.content)
                    or not unchanged()):
                raise _Rejected("copy_mismatch")
            editor.replace_on_copy(key, deepcopy(before), edit)
        # An existing reservation can only be reconciled by readback. Never retry its write.
        after = editor.reopen_copy(key) if fresh else before
        if (not isolated(after) or after.project_id != before.project_id
                or after.timeline_id != before.timeline_id
                or after.revision == base.revision
                or _canonical(after.content) != _canonical(expected)):
            raise _Rejected("readback_mismatch")
        if not unchanged():
            return dict(status="review", reason="original_changed", plan=plan)
        return dict(status="verified_copy" if fresh else "already_applied", plan=plan,
                    copy_id=after.project_id, revision=after.revision, rollback=base.revision)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        try:
            intact = unchanged()
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            intact = False
        return dict(status="keep_original" if intact else "review", plan=plan,
                    reason=str(exc) if isinstance(exc, _Rejected) else "adapter_error")
