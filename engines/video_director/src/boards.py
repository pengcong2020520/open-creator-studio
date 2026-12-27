"""Standalone planning pages. Only display fields cross the boundary into the browser."""
from __future__ import annotations

from base64 import b64encode
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import math
import re

HERE = Path(__file__).parent
PRESETS = HERE.parent / "presets"


def _token(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def matches_assignments(page, gaps):
    """Bind the export to each task, including pages exported by the original writer."""
    if "class='copy-btn'" not in page:
        return False
    for i, gap in enumerate(gaps, 1):
        if not isinstance(gap, dict) or not gap.get("tool_name"):
            continue
        label = str(gap.get("gap_id") or gap.get("id") or f"G{i:02d}")
        tool = str(gap["tool_name"]).strip()
        marker = _token([label, tool])
        if f'data-assignment="{marker}"' in page:
            continue
        if "data-assignment=" in page or f"{escape(label)} · {escape(tool)}" not in page:
            return False
    return True


def words(language):
    code = "zh" if language.lower().startswith("zh") or language.lower() == "bilingual" else "en"
    return json.loads((PRESETS / f"boards-{code}.json").read_text(encoding="utf-8"))


def _seconds(sec, ui):
    try:
        number = float(sec)
        if math.isfinite(number) and number > 0:
            return f"{number:.2f}".rstrip("0").rstrip(".") + ui["unit"]
    except (TypeError, ValueError, OverflowError):
        pass
    return ""


def _time(sec):
    minutes, rest = divmod(max(0, round(float(sec) * 10)), 600)
    return f"{minutes:02d}:{rest // 10:02d}" + (f".{rest % 10}" if rest % 10 else "")


def _label(value, fallback=""):
    """Do not present a source path, internal enum or opaque id as a label."""
    text = str(value or "").strip()
    if (re.search(r"[/\\]|[a-fA-F0-9]{16,}|[a-zA-Z0-9]_[a-zA-Z0-9]|\ufffd", text)
            or re.fullmatch(r"(?i)(?:(?:gap|shot|stage|asset|p|s|g|t)[._ -]?\d+|(?:undefined|null|n/a))", text)):
        return fallback
    return text or fallback


def _theme(theme, defaults):
    mode = "dark" if theme.get("polarity") == "dark" else "light"
    palette = theme.get("palette") or {}
    tokens = {}
    for key in ("bg", "surface", "accent", "text_primary", "text_secondary", "border", "ok_fg", "err_fg"):
        value = str(palette.get(key, ""))
        tokens[key] = value if re.fullmatch(r"#[a-fA-F0-9]{6}", value) else defaults[mode][key]
    font = str((theme.get("typography") or {}).get("body_font_stack") or "")
    if re.fullmatch(r"""[\w .,'"-]{1,300}""", font) and not any(font.count(q) % 2 for q in ("'", '"')):
        tokens["font"] = font
    return mode, "".join(f"--{name.replace('_', '-')}:{value};" for name, value in tokens.items())


def _page(kind, shotlist, language, theme, defaults, fields, content, ui):
    palette, style = _theme(theme, defaults)
    title = _label(shotlist.get("title"))
    heading = title or ui[kind]
    subtitle = ui["explain" if kind == "story" else "getReady"]
    action = ui["copyNotes" if kind == "story" else "copyRest"]
    group = ui["showNotes" if kind == "story" else "summary"]
    footer = ui["foot" if kind == "story" else "disclaimer"]
    # The key includes the version of the source material. No paths or raw shot IDs
    # are needed by either interface. A copy at another location gets its own tab state.
    meta = {"kind": kind, "title": title, "ui": ui, "version": _token([kind, shotlist, fields]), "rows": fields}
    payload = json.dumps(meta, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c").replace(">", r"\u003e")
    css = (HERE / "boards.css").read_text(encoding="utf-8")
    script = (HERE / "boards.js").read_text(encoding="utf-8")
    overline = f'<span class="kicker">{escape(ui[kind])}</span>' if title else ""
    source = f'\n(() => {{\n"use strict";\nconst board = {payload};\n{script}\n}})();\n'
    policy = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-"
              + b64encode(sha256(source.encode()).digest()).decode()
              + "'; base-uri 'none'; form-action 'none'")
    return f"""<!doctype html>
<html lang="{escape(language)}" data-theme="{palette}">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<title>{escape(heading)}</title>
<style>:root{{{style}}}
{css}</style>
</head>
<body><main id="board">
<header><div>{overline}<h1>{escape(heading)}</h1><p>{escape(subtitle)}</p></div>
<div class="count"><strong id="count" role="status"></strong><progress id="progress" value="0" max="{max(len(fields), 1)}" aria-label="{escape(ui['progress'])}"></progress></div></header>
{content}
<footer><p>{escape(footer)}</p><p id="storage"></p></footer>
<div class="tools" id="tools"><button id="show" aria-expanded="false" aria-controls="summary">{group}</button>
<button id="copy" class="primary">{action}</button></div>
<section id="summary" hidden><div class="row"><h2>{ui['preview']}</h2><button id="close">{ui['close']}</button></div>
<p id="manual" role="status"></p>
<textarea id="output" aria-label="{ui['needText']}" aria-describedby="manual" readonly rows="9"></textarea>
<div class="row"><button id="save">{ui['save']}</button><button id="again" class="primary">{action}</button></div></section>
<p class="message" role="status" aria-live="polite" id="message"></p>
</main>
<script>{source}</script></body></html>
"""


def shot_view(shot, index, plan, locale, stage, section, sample, ui):
    def label(group, name, default=""):
        return locale.get(group, {}).get(str(shot.get(name) or default), "")

    start = float(shot.get("t_start") or 0)
    end = float(shot.get("t_end") or start)
    effect = bool(shot.get("fx_enabled"))
    caption = int(shot.get("bottom_caption_layers", 1))
    aspect = plan.get("aspect_profiles") or []
    format_name = locale.get("aspect_labels", {}).get(str(aspect[0]), "") if len(aspect) == 1 else ""
    visual = label("visual_kind_labels", "visual_kind") or ui["planned"]
    if shot.get("visual_medium") == "real_camera_footage" and stage == "window":
        visual, stage = ui["camera"], "still"
    energy = shot.get("bgm_energy") or (plan.get("motion_fx_profile") or {}).get("bgm_energy")
    return {
        "name": ui["shot"].format(n=index + 1), "time": f"{_time(start)} – {_time(end)}",
        "seconds": _seconds(end - start, ui), "weight": max(.1, end - start),
        "text": str(shot.get("narration_excerpt") or "").strip(), "gain": _label(shot.get("viewer_gain")),
        "sample": sample if caption else "", "label": _label(section), "stage": {"avatar_full_open": "host", "still_image": "still"}.get(shot.get("visual_kind"), stage),
        "format": format_name or ui["unknown"], "fx": effect,
        "host": bool(shot.get("avatar_role") and shot.get("avatar_role") != "none"),
        "role": label("avatar_role_labels", "avatar_role", "none") or ui["none"],
        "visual": visual,
        "cut": label("transition_labels", "transition", "clean_cut"),
        "effect": label("fx_recipe_labels", "fx_recipe") if effect else "",
        "focus": label("highlight_labels", "highlight_style") if effect and shot.get("highlight_style") != "none" else "",
        "sound": locale.get("bgm_labels", {}).get(energy, ui["none"]),
        "captions": ui["single"] if caption == 1 else ui["layers"].format(n=caption) if caption else ui["noCaption"],
    }


def storyboard(shotlist, rows, language, defaults, issues, ui):
    if rows:
        track = "".join(
            f'<button class="part" data-jump="{i}" style="flex-grow:{r["weight"]}" '
            f'aria-label="{r["name"]} {r["time"]}">{i + 1}</button>' for i, r in enumerate(rows)
        )
        choices = "".join(f'<option value="{i}">{r["name"]} · {r["time"]}</option>' for i, r in enumerate(rows))
        index = "".join(
            f'<button class="item" data-jump="{i}"><span class="row"><b>{r["name"]}</b>'
            f'<small>{escape(r["seconds"])}</small></span><span class="excerpt">'
            f'{escape(r["text"] or r["visual"])}</span><span class="flag"></span></button>'
            for i, r in enumerate(rows)
        )
        filters = ["all", "pending", "revise"] + [k for k in ("fx", "host") if any(r[k] for r in rows)]
        choices_filter = "".join(f'<option value="{key}">{ui[key]}</option>' for key in filters)
        warning = f'<p class="warning">{ui["reviewWarning"]}</p>' if issues else ""
        content = f"""
<section class="timeline"><div class="row"><h2>{ui['cutTitle']}</h2>
<select id="jump" aria-label="{ui['go']}">{choices}</select></div><div class="track">{track}</div></section>
<div class="layout"><aside><div class="row"><h2>{ui['byShot']}</h2>
<select id="filter" aria-label="{ui['filter']}">{choices_filter}</select></div>
<div class="index">{index}<p id="no-results" hidden>{ui['noResults']}</p></div></aside>
<section class="current" id="current" tabindex="-1">
<div class="row controls"><div><strong id="shot"></strong><small id="clock"></small></div>
<div><button id="prev">{ui['prev']}</button><button id="next">{ui['next']}</button></div></div>
<div class="stage" id="stage"><div class="row"><span>{ui['altShot']}</span><span id="step"></span></div>
<div class="layout-plan"><div class="art" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>
<div class="intention"><strong id="visual"></strong><p id="aim"></p></div></div></div>
<p class="quote" id="voice"></p><div class="choices" role="group" aria-label="{ui['you']}">
<button id="keep">{ui['keep']}</button><button id="revise">{ui['revise']}</button><button id="clear">{ui['clear']}</button></div>
<label for="note">{ui['note']}</label><textarea id="note" rows="2" placeholder="{ui['hint']}"></textarea>
<details><summary>{ui['detail']}</summary><dl id="details"></dl>{warning}</details>
</section></div>"""
    else:
        content = f'<p class="empty">{ui["empty"]}</p>'
    return _page("story", shotlist, language, shotlist.get("theme") or {}, defaults, rows, content, ui)


def capture(shotlist, gaps, language, theme, defaults, cb):
    ui = words(language)
    ui.update(copyLabel=cb["btn_copy"], doneLabel=cb["btn_copied"], manualLabel=cb["btn_copy_manually"])
    shots = {str(s["shot_id"]): (i, s) for i, s in enumerate(shotlist.get("shots") or [], 1)
             if s.get("shot_id")}
    fields, items = [], []
    for i, gap in enumerate(gaps):
        position, shot = shots.get(gap["shot_id"], (None, {}))
        match = re.fullmatch(r"S0*(\d+)", gap["shot_id"], re.I)
        if not position and not shots and match and len(match[1]) <= 5:
            position = int(match[1])
        name = ui["shot"].format(n=position) if position else ui["task"].format(n=i + 1)
        timing = _seconds(gap["target_duration_sec"], ui)
        purpose = _label(shot.get("viewer_gain")) or _label(shot.get("narration_excerpt"))
        tool = _label(gap["tool_name"])
        method = "" if gap["gap_type_label"] == gap["gap_type"] else _label(gap["gap_type_label"])
        method = {"ai_image_generation": ui["imageGenerated"], "ai_video_generation": ui["videoGenerated"],
                  "screen_capture": ui["screenMethod"]}.get(gap["gap_type"], method)
        prompt = gap["prompt"] or ui["promptFallback"]
        urgent = gap["priority"] == "P0"
        done = gap["fulfilled"]
        caption = ui["registered"] if done else ui["priority" if urgent else "later"]
        target = ui["placed"].format(n=position) if position else ui["checkWhere"]
        place = " · ".join(filter(None, (name, timing, _label(gap["target_aspect"]), method or ui["generic"])))
        extra = " · ".join(filter(None, (tool if tool != cb.get("unspecified_tool") else "", gap["notes"])))
        fields.append({"name": place, "prompt": prompt, "extra": extra, "purpose": purpose,
                       "target": target, "done": done, "urgent": urgent})
        purpose_html = f'<p class="purpose">{escape(purpose)}</p>' if purpose else ""
        tip = f'<p class="extra">{escape(extra)}</p>' if extra else ""
        check = (f'<label class="mark"><input type="checkbox" data-mark="{i}">{ui["mark"]}</label>'
                 if not done else f'<span class="complete">{ui["registered"]}</span>')
        assignment = _token([gap["gap_id"], gap["tool_name"]])
        items.append(f"""
<article data-assignment="{assignment}"><div class="row"><h2>{escape(place)}</h2>
<span class="tag">{caption}</span></div>{purpose_html}<p class="prompt" id="prompt-{i}">{escape(prompt)}</p>
{tip}<p class="location">{escape(target)}</p>
<div class="row">{check}<button class='copy-btn' data-idx="{i}">{ui['copyLabel']}</button></div></article>""")
    filters = "".join(f'<button data-filter="{k}">{ui[k]}</button>' for k in ("all", "todo", "priority", "ready"))
    if items:
        content = (f'<nav aria-label="{ui["filter"]}">{filters}</nav><section class="tasks">'
                   + "".join(items) + f'</section><p id="no-results" class="empty" hidden>{ui["noTasksFilter"]}'
                   + f' <button id="reset">{ui["reset"]}</button></p>')
    else:
        content = f'<p class="empty">{ui["noTasks"]}</p>'
    return _page("capture", shotlist, language, theme, defaults, fields, content, ui)
