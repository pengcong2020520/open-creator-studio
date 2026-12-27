"""Each double-clickable page contains only its own text and the bundled local UI."""
from __future__ import annotations

import base64
import hashlib
import html
import json
from pathlib import Path

from .sources import KINDS
from .store import BUNDLE, HOME, PAGES, SHORTLIST

HERE = Path(__file__).parent
ICONS = {
    "technique": "M3 5h18v14H3z M8 5v14 M3 10h5 M3 14h5 M13 9l4 3-4 3z",
    "reference": "M5 3h14v18l-7-5-7 5z M9 8h6 M9 11h3",
    "video": "M3 6h12v12H3z M15 10l6-4v12l-6-4",
    "image": "M3 4h18v16H3z M3 17l5-5 4 4 4-6 5 7 M9 9a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
    "music": "M9 17V5l11-2v12 M9 9l11-2 M9 17a3 3 0 1 1-6 0 3 3 0 1 1 6 0 M20 15a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
    "sfx": "M3 10v4 M7 7v10 M12 3v18 M17 6v12 M21 9v6",
    "history": "M4 11a8 8 0 1 1 2 7 M4 5v6h5 M12 8v5l3 2",
}


def icon(kind):
    return (f'<svg aria-hidden="true" viewBox="0 0 24 24" width="22" height="22" fill="none"'
            f' stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round">'
            f'<path d="{ICONS[kind]}"/></svg>')


def integrity(content):
    return "sha256-" + base64.b64encode(hashlib.sha256(content.encode()).digest()).decode()


def shell(kind, title, body, payload=None):
    css = (HERE / "gallery.css").read_text(encoding="utf-8")
    script, tail = "", ""
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False, sort_keys=True)
        safe = data.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
        script = (HERE / "gallery.js").read_text(encoding="utf-8")
        tail = f'<script id="section" type="application/json">{safe}</script><script>{script}</script>'
    policy = (f"default-src 'none'; base-uri 'none'; form-action 'none'; "
              f"style-src '{integrity(css)}'; script-src '{integrity(script)}'; img-src file:; media-src file:")
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>{css}</style></head>
<body class="{kind}">{body}{tail}</body></html>
""".encode()


def start_here():
    # A standalone gallery can also be installed on a desk predating the welcome page.
    try:
        from ..welcome import STEPS, TASKS
    except ModuleNotFoundError as exc:
        if exc.name != "engines.workbench.welcome":
            raise
        STEPS = ("打开分库，搜想解决的问题或素材名称。", "点开画面看详情，把想比较的条目加入备选。",
                 "从备选清单复制给助手，或保存清单让本地助手核对后导入收藏。")
        TASKS = ()
    steps = "".join(f"<li>{html.escape(step)}</li>" for step in STEPS)
    tasks = "".join(f"<dt>{html.escape(name)}</dt><dd>{html.escape(example)}</dd>" for name, example in TASKS)
    return (f'<details><summary>怎么开始</summary><ol>{steps}</ol>'
            + (f"<dl>{tasks}</dl>" if tasks else "") + "</details>")


def home(index, *, note=""):
    links = ""
    for kind, (title, subtitle) in KINDS.items():
        count = index.get(kind, {}).get("count")
        amount = f"{int(count)} 条" if count is not None else "待刷新"
        links += (f'<a class="{kind}" href="{PAGES[kind]}"><i>{icon(kind)}</i>'
                  f'<span><strong>{title}</strong><small>{subtitle}</small></span>'
                  f'<span class="amount">{amount}</span></a>')
    intro = f"<p>{html.escape(note)}</p>" if note else ""
    return shell("home", "创作工作台", f"""
<main><header><h1><i class="mark"></i>创作工作台</h1>
<a class="tray-link" href="{SHORTLIST}">备选清单</a></header>{intro}
<nav aria-label="选择分库">{links}</nav>{start_here()}</main>""")


def bar(kind):
    options, tabs = "", ""
    for key, (title, _) in KINDS.items():
        link = Path(PAGES[key]).name
        current = ' aria-current="page"' if kind == key else ""
        tabs += f'<a href="{link}"{current}>{title}</a>'
        selected = " selected" if kind == key else ""
        options += f'<option value="{link}"{selected}>{title}</option>'
    if not kind:
        options = '<option value="">切换分库</option>' + options
    action = (f'<a class="tray-link" id="chosen" href="{Path(SHORTLIST).name}">备选清单</a>'
              if kind else f'<a class="tray-link" id="back" href="../{HOME}">继续浏览</a>')
    return f"""<header class="bar"><div class="wrap">
  <a class="brand" href="../{HOME}"><i class="mark"></i>工作台</a>
  <nav aria-label="切换分库">{tabs}</nav>
  <select id="switch" aria-label="切换分库">{options}</select>{action}
</div></header>
<p id="notice" role="status" hidden></p>
<noscript>请启用浏览器的本地脚本，或用工作台文字索引查看。</noscript>"""


TRAY = """
<section id="tray" aria-labelledby="tray-title">
  <header><h1 id="tray-title">备选清单</h1><span id="count" aria-live="polite"></span></header>
  <p id="scope">只在这个标签页暂存。保存清单后交给本地助手核对并导入，才会成为收藏。</p>
  <p id="change" role="status" hidden></p>
  <div id="choices"></div>
  <div class="actions">
    <p class="feedback" role="status" hidden></p>
    <button class="solid" id="copy-all">复制整份给助手</button><button id="export">保存清单</button>
  </div>
</section>"""

MANUAL = """
<dialog id="manual" aria-labelledby="manual-title">
  <header><strong id="manual-title">请手动复制下方文字</strong><button autofocus>关闭</button></header>
  <p tabindex="0"></p>
</dialog>"""


def payload(kind, workspace, items):
    return dict(kind=kind, workspace=workspace, items=items, format=BUNDLE,
                labels={key: title for key, (title, _) in KINDS.items()})


def shortlist(index, workspace):
    choices = [row for key in KINDS for row in index.get(key, {}).get("choices", [])]
    return shell("shortlist", "备选清单", bar(None) + "<main>" + TRAY + "</main>" + MANUAL,
                 payload(None, workspace, choices))


def page(kind, cards, updated, workspace):
    title, subtitle = KINDS[kind]
    placeholder = "想解决什么剪辑问题？" if kind == "technique" else "搜索名称、用途或标签"
    return shell(kind, title, bar(kind) + f"""
<main class="wrap">
  <div class="mast">
    <div><h1>{icon(kind)}{title}</h1><p>{subtitle}</p></div>
    <label class="search"><span class="sr">搜索{title}</span>
      <input id="query" type="search" placeholder="{placeholder}" autocomplete="off"></label>
  </div>
  <div class="filters">
    <span id="total" aria-live="polite"></span>
    <select id="category" aria-label="分类" hidden><option value="">全部分类</option></select>
    <select id="status" aria-label="预览状态" hidden><option value="">全部状态</option>
      <option value="ready">可预览</option><option value="blocked">暂无预览</option></select>
    <button id="saved" aria-pressed="false" hidden>只看收藏</button>
  </div>
  <section id="list" aria-label="{title}列表"></section>
  <nav id="pages" aria-label="分页" hidden><button id="prev">上一页</button>
    <span id="page"></span><button id="next">下一页</button></nav>
  <footer><span>浏览和收藏不会授予使用或学习许可。</span><time id="updated"></time></footer>
</main>
<dialog id="viewer" aria-labelledby="name">
  <header><button id="older">上一条</button><span id="position"></span>
    <button id="newer">下一条</button><button id="close" autofocus>关闭</button></header>
  <div id="detail" tabindex="0"></div>
  <div class="actions">
    <p class="feedback" role="status" hidden></p>
    <button class="solid" id="copy">复制给助手</button><button id="pick">加入备选</button>
  </div>
</dialog>
<dialog id="large" aria-label="大图"><button autofocus>退出大图</button><img alt=""></dialog>
<dialog id="leave" aria-labelledby="tray-title">
  <header><button id="stay" autofocus>留下</button><button id="discard">放弃备选并离开</button></header>
  {TRAY}
</dialog>
{MANUAL}""", dict(payload(kind, workspace, cards), updated=updated))
