"""Strip 【...】 director cues into structured director_cues.json with 0-residue assertion."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from engines.path_checks import protect_inputs

ENGINE_ROOT = Path(__file__).resolve().parents[1]
LOCALES_DIR = ENGINE_ROOT / "presets" / "locales"
_CUE_RE = re.compile(r"【([^【】]*)】")
_RULE = re.compile(r"(?:-(?:[ \t]*-){2,}|\*(?:[ \t]*\*){2,}|_(?:[ \t]*_){2,})")
_YAML_KEY = re.compile(r"^[\w.-]+[ \t]*:(?:[ \t]|$)")


def _frontmatter_end(lines: list[str]) -> int:
    """Keep prose between horizontal rules unless a leading metadata block is unambiguous."""
    first = next((i for i, v in enumerate(lines) if v.strip()), len(lines))
    if first == len(lines) or lines[first].rstrip() != "---":
        return 0
    has_key = False
    for idx in range(first + 1, len(lines)):
        line = lines[idx].rstrip()
        if line in ("---", "..."):
            return idx + 1
        if not line or line.lstrip().startswith("#"):
            continue
        if _YAML_KEY.match(line):
            has_key = True
        elif not has_key or not line[0].isspace():
            return 0
    if has_key:
        raise ValueError("Unclosed YAML frontmatter")
    return 0


def _load_cue_keywords(custom_keywords: Optional[Dict[str, List[str]]] = None) -> Dict[str, List[str]]:
    merged: Dict[str, List[str]] = {"visual_cut": [], "pacing": [], "audio_cue": []}
    if LOCALES_DIR.is_dir():
        for fp in sorted(LOCALES_DIR.glob("*.json")):
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                continue
            ck = data.get("cue_keywords")
            if isinstance(ck, dict):
                for cat in merged:
                    for kw in ck.get(cat) or []:
                        s = str(kw).strip()
                        if s and s not in merged[cat]:
                            merged[cat].append(s)
    if isinstance(custom_keywords, dict):
        for cat, kws in custom_keywords.items():
            merged.setdefault(cat, [])
            for kw in kws or []:
                s = str(kw).strip()
                if s and s not in merged[cat]:
                    merged[cat].append(s)
    return merged


def _classify_cue(cue_text: str, cue_keywords: Optional[Dict[str, List[str]]] = None) -> str:
    t = cue_text.upper()
    if "PAUSE_CLICK_PLAY" in t:
        return "audio_insert"
    kw_map = cue_keywords if cue_keywords is not None else _load_cue_keywords()
    low = cue_text.lower()
    for cat in ("visual_cut", "pacing", "audio_cue"):
        for kw in kw_map.get(cat) or []:
            matched = (kw.lower() in low) if kw.isascii() else (kw in cue_text)
            if matched:
                return cat
    return "director_note"


def parse_script(script_text: str, cue_keywords=None, *, for_lint: bool = False) -> Dict[str, Any]:
    """Map original line numbers to one-based speakable paragraphs before TTS segmentation."""
    lines = script_text.lstrip("\ufeff").splitlines()
    errors = []
    try:
        start = _frontmatter_end(lines)
    except ValueError as exc:
        errors.append(("invalid_frontmatter", 1, str(exc)))
        start = len(lines)
    kw_map = _load_cue_keywords(cue_keywords)
    paragraphs = []
    cues = []
    offset = 0
    for lineno, raw_line in enumerate(lines[start:], start + 1):
        line = raw_line.strip()
        if not line or line.startswith("#") or _RULE.fullmatch(line):
            continue
        matches = list(_CUE_RE.finditer(line))
        cleaned = re.sub(r"[ \t]{2,}", " ", _CUE_RE.sub("", line)).strip()
        if "【" in cleaned or "】" in cleaned or any(not m[1].strip() for m in matches):
            errors.append(("unclosed_cue_bracket", lineno, "Use nonempty, balanced, single-line director cues"))
            continue
        if cleaned and (_RULE.fullmatch(cleaned) or cleaned.startswith("#")):
            cleaned = ""
        if cleaned:
            paragraphs.append({"line": lineno, "beat_index": len(paragraphs) + 1, "text": cleaned})
        beat = len(paragraphs)
        for match in matches:
            text = match[1].strip()
            action = _classify_cue(text, kw_map)
            cue = {
                "cue_id": f"cue_{len(cues) + 1:03d}", "beat_index": max(1, beat),
                "line": lineno, "char_offset": offset, "action_type": action, "text": text,
            }
            if not cleaned and action == "audio_insert":
                cue.update(standalone=True, insert_after_beat=beat)
            cues.append(cue)
        if cleaned:
            offset += len(cleaned) + 1

    if not paragraphs:
        errors.append(("empty_script", 1, "Script contains no speakable lines."))
    if errors and not for_lint:
        raise ValueError(f"Line {errors[0][1]}: {errors[0][2]}")
    clean_text = "".join(p["text"] + "\n" for p in paragraphs)
    return {
        "ok": not errors, "errors": errors, "paragraphs": paragraphs,
        "cue_count": len(cues), "director_cues": cues, "clean_text": clean_text,
        "clean_sha256": hashlib.sha256(clean_text.encode()).hexdigest(),
        "source_lines": [p["line"] for p in paragraphs],
    }


def strip_director_cues(script_text: str, cue_keywords: Optional[Dict[str, List[str]]] = None) -> Dict[str, Any]:
    return parse_script(script_text, cue_keywords)


def bind_cues(parsed: dict, external: dict | None = None) -> tuple[dict, dict]:
    """Reject stale cue sheets and out-of-range references, retaining legacy cue lists."""
    items = parsed["director_cues"]
    if external is not None:
        if not isinstance(external, dict) or not isinstance(external.get("cues"), list):
            raise ValueError("Expected a cue sheet containing a cues list")
        if external.get("clean_sha256", parsed["clean_sha256"]) != parsed["clean_sha256"]:
            raise ValueError("Cue sheet belongs to a different script")
        items = external["cues"]
        if "cue_count" in external and external["cue_count"] != len(items):
            raise ValueError("Mismatched cue count")
    total = len(parsed["paragraphs"])
    assigned, inserts = {}, {}
    for cue in items:
        if not isinstance(cue, dict) or type(cue.get("standalone", False)) is not bool:
            raise ValueError("Invalid director cue")
        standalone = cue.get("standalone") and cue.get("action_type") == "audio_insert"
        beat = cue.get("beat_index")
        if beat is not None and (type(beat) is not int or not 1 <= beat <= total):
            raise ValueError("Cue refers to a missing source line")
        if standalone:
            after = cue.get("insert_after_beat", beat)
            if type(after) is not int or not 0 <= after <= total or (beat is not None and beat != max(1, after)):
                raise ValueError("Insert refers to a missing or inconsistent source line")
            inserts.setdefault(after, []).append(cue)
        else:
            if beat is None:
                raise ValueError("Cue requires a source beat_index")
            assigned.setdefault(beat, []).append(cue)
    if external is not None:
        for cue in parsed["director_cues"]:
            if cue.get("standalone") and not inserts.get(cue["insert_after_beat"]):
                raise ValueError("Cue sheet omits an audio insert in the script")
    return assigned, inserts


def strip_cues_file(
    script_path: Path,
    out_text: Path,
    out_cues: Path,
) -> Dict[str, Any]:
    res = strip_director_cues(script_path.read_text(encoding="utf-8"))
    protect_inputs([out_text, out_cues], [script_path])
    out_text = out_text.resolve()
    out_cues = out_cues.resolve()
    out_text.parent.mkdir(parents=True, exist_ok=True)
    out_cues.parent.mkdir(parents=True, exist_ok=True)
    out_text.write_text(res["clean_text"], encoding="utf-8")
    out_cues.write_text(
        json.dumps({"schema_version": "1.0", "cue_count": res["cue_count"], "cues": res["director_cues"],
                    "source_lines": res["source_lines"], "clean_sha256": res["clean_sha256"]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "ok": True,
        "cue_count": res["cue_count"],
        "out_text": str(out_text),
        "out_cues": str(out_cues),
    }
