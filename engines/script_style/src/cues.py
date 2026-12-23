"""Strip 【...】 director cues into structured director_cues.json with 0-residue assertion."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

_CUE_RE = re.compile(r"【([^】]*)】")


def _classify_cue(cue_text: str) -> str:
    t = cue_text.upper()
    if "PAUSE_CLICK_PLAY" in t:
        return "audio_insert"
    if any(k in cue_text for k in ("切", "特写", "全屏", "圆窗", "镜头", "画面", "录屏")):
        return "visual_cut"
    if any(k in cue_text for k in ("停顿", "留白", "气口", "慢")):
        return "pacing"
    if any(k in cue_text for k in ("音效", "BGM", "音乐", "SFX")):
        return "audio_cue"
    return "director_note"


def strip_director_cues(script_text: str) -> Dict[str, Any]:
    # Verify bracket balance before extraction
    depth = 0
    for ch in script_text:
        if ch == "【":
            depth += 1
        elif ch == "】":
            depth -= 1
            if depth < 0:
                raise ValueError("Unbalanced closing director cue bracket '】' detected.")
    if depth != 0:
        raise ValueError(f"Unclosed director cue bracket '【' detected (depth={depth}).")

    cues: List[Dict[str, Any]] = []
    clean_lines: List[str] = []
    running_offset = 0
    beat_idx = 0

    for lineno, raw_line in enumerate(script_text.splitlines(), start=1):
        line_cues = list(_CUE_RE.finditer(raw_line))
        cleaned = _CUE_RE.sub("", raw_line)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
        is_standalone_line = (not cleaned) and bool(line_cues)
        if cleaned and not cleaned.startswith("#"):
            beat_idx += 1
        for m in line_cues:
            txt = m.group(1).strip()
            action_type = _classify_cue(txt)
            cue_obj: Dict[str, Any] = {
                "cue_id": f"cue_{len(cues) + 1:03d}",
                "beat_index": max(1, beat_idx),
                "line": lineno,
                "char_offset": running_offset,
                "action_type": action_type,
                "text": txt,
            }
            if is_standalone_line and action_type == "audio_insert":
                cue_obj["standalone"] = True
                cue_obj["insert_after_beat"] = beat_idx
            cues.append(cue_obj)
        clean_lines.append(cleaned)
        running_offset += len(cleaned) + 1

    clean_text = "\n".join(clean_lines).strip() + "\n"
    # Hard code-level zero-residue assertion
    if "【" in clean_text or "】" in clean_text:
        raise AssertionError("Director cue residue detected after stripping!")

    return {
        "ok": True,
        "cue_count": len(cues),
        "director_cues": cues,
        "clean_text": clean_text,
    }


def strip_cues_file(
    script_path: Path,
    out_text: Path,
    out_cues: Path,
) -> Dict[str, Any]:
    res = strip_director_cues(script_path.read_text(encoding="utf-8"))
    out_text = out_text.resolve()
    out_cues = out_cues.resolve()
    out_text.parent.mkdir(parents=True, exist_ok=True)
    out_cues.parent.mkdir(parents=True, exist_ok=True)
    out_text.write_text(res["clean_text"], encoding="utf-8")
    out_cues.write_text(
        json.dumps({"schema_version": "1.0", "cue_count": res["cue_count"], "cues": res["director_cues"]}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "ok": True,
        "cue_count": res["cue_count"],
        "out_text": str(out_text),
        "out_cues": str(out_cues),
    }
