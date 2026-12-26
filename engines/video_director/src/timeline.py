"""Map the original script, optional inserts and narration beats to one master clock."""
from __future__ import annotations

import math
import re
from collections import defaultdict


def bind_narration(lines: list[str], manifest: dict, cues: dict, inserts: dict) -> tuple:
    beats = manifest.get("beats")
    if not isinstance(beats, list) or not beats:
        raise ValueError("Missing audio manifest beats")
    total = float(manifest.get("total_duration_s", beats[-1]["end_s"]))
    if not math.isfinite(total) or total <= 0:
        raise ValueError("Invalid audio duration")
    grouped = defaultdict(list)
    ids = set()
    previous_line = 0
    previous_end = 0
    boundaries = []
    excerpts = []
    for idx, beat in enumerate(beats):
        source = beat.get("source_line", idx + 1)
        key = beat.get("id", f"B{idx + 1:02d}")
        if type(source) is not int or not 1 <= source <= len(lines) or source < previous_line:
            raise ValueError("Missing or unordered narration source lines")
        if not isinstance(key, str) or not key or key in ids:
            raise ValueError("Duplicate or invalid narration beat ID")
        ids.add(key)
        start, end = float(beat["start_s"]), float(beat["end_s"])
        if not (0 <= start < end <= total and start >= previous_end - 1e-6):
            raise ValueError(f"{key}: overlapping or invalid audio range")
        if "dur_s" in beat and not math.isclose(float(beat["dur_s"]), end - start, abs_tol=0.0002):
            raise ValueError(f"{key}: inconsistent audio duration")
        grouped[source].append(idx + 1)
        excerpts.append(str(beat.get("text") or lines[source - 1]))
        boundaries.append((start, end))
        previous_line, previous_end = source, end

    def compact(value):
        return re.sub(r"\s+", "", value)

    for source, original in enumerate(lines, 1):
        combined = "".join(excerpts[i - 1] for i in grouped[source])
        if not grouped[source] or compact(combined) != compact(original):
            raise ValueError(f"Narration differs from script line {source}")
    mapped_cues = {grouped[k][0]: v for k, v in cues.items()}
    mapped_inserts = {(grouped[k][-1] if k else 0): v for k, v in inserts.items()}
    insert_lengths = {}
    lengths = []
    for idx, (start, end) in enumerate(boundaries):
        next_start = boundaries[idx + 1][0] if idx + 1 < len(beats) else total
        # Hold the shot through room tone and tail padding. A separate insert
        # consumes only its recorded gap, never shifts subsequent speech.
        if idx + 1 in mapped_inserts:
            insert_lengths[idx + 1] = (next_start - end) / len(mapped_inserts[idx + 1])
            next_start = end
        lengths.append(next_start - start)
    if 0 in mapped_inserts:
        insert_lengths[0] = boundaries[0][0] / len(mapped_inserts[0])
    elif boundaries[0][0] > 0:
        lengths[0] += boundaries[0][0]
    if any(duration <= 0 for duration in insert_lengths.values()):
        raise ValueError("An audio insert needs a reserved interval in the narration master")
    return excerpts, mapped_cues, mapped_inserts, lengths, insert_lengths, total
