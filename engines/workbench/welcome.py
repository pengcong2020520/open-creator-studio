"""Local first-run copy shared by the printable guide and the offline start page."""
from __future__ import annotations

from html import escape
import json
from pathlib import Path
import tempfile

# These examples describe intent, never a grant, confirmation or executable request.
TASKS = (
    ("素材准备", "请帮我找到这一期的素材文件夹。先告诉我副本该放在哪里，等我说明用途后再查看素材。"),
    ("内容编导", "我想用同一段素材试两种开场。请分别写成教学和猜结果的讲法，说明还缺什么证据。"),
    ("配音", "我想保留原声，只补一句。请先和我核对这句话和可用的声音，做好试听就停下。"),
    ("数字人", "这段旁白适合加出镜画面吗？先说说取舍，不要打开声像文件。"),
    ("视频剪辑师", "请帮我找出录屏里可以剪掉的等待时间。保留操作过程和原声，先给我看剪辑单。"),
    ("选题与复盘", "请帮我找出上期观众没看懂的地方。先问我有哪些反馈，只讨论下一期可以怎么讲。"),
    ("独立审片", "请列出这期需要重看和重听的位置，把还没有检查的地方单独列出来。"),
    ("个人档案", "这期我想让操作画面占满屏幕。请先告诉我会影响哪些镜头，保留长期偏好。"),
)
STEPS = (
    "给本期起个名字，告诉助手要发到哪个平台。已有项目就直接打开本期文件夹。",
    "在本期的「素材」中打开「视频」「图片」或「声音」，放入一份获准使用的副本。",
    "告诉助手要看哪一份、哪一段，能否用于成片。先核对用途，再决定是否剪辑。",
)
NEW = "请帮我建一期视频项目。先问我标题和发布平台，再告诉我在哪里放第一条素材。"
GUIDE = """# 创作工作台

从[总索引](总索引.md)找材料，或打开[项目](项目/)选择一期。打开「本期」查看下一步，在备注里记下这期想做的事。

## 怎样开始

""" + "\n\n".join(f"{n}. {step}" for n, step in enumerate(STEPS, 1)) + """

## 可以这样对助手说

| 想做的事 | 发给助手 |
| --- | --- |
""" + "".join(f"| {name} | {request} |\n" for name, request in TASKS)


def page():
    from .gallery.view import integrity

    here = Path(__file__).parent
    css = (here / "welcome.css").read_text(encoding="utf-8")
    script = (here / "welcome.js").read_text(encoding="utf-8")
    policy = (f"default-src 'none'; base-uri 'none'; form-action 'none'; "
              f"style-src '{integrity(css)}'; script-src '{integrity(script)}'")
    prompts = (("建立新项目", NEW), *TASKS)
    choices = "".join(f'<button type="button" aria-pressed="{str(i == 0).lower()}" '
                      f'data-request="{escape(request)}">{label}</button>' for i, (label, request)
                      in enumerate(prompts))
    steps = "".join(f"<li><h3>{label}</h3><p>{copy}</p></li>"
                    for label, copy in zip(("找到本期", "放入副本", "核对用途"), STEPS, strict=True))
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>创作工作台</title><style>{css}</style></head>
<body><header><strong><i class="mark" aria-hidden="true"></i>创作工作台</strong><span>仅在本机</span></header>
<main><section class="first">
<div class="intro"><h1>从第一条素材开始</h1>
<p>先把原件留在原处。你可以只聊想法，准备好再动手。</p></div>
<svg class="landscape" viewBox="0 0 300 110" aria-hidden="true">
<defs><linearGradient id="bay" x2="0" y2="1"><stop/><stop offset="1"/></linearGradient></defs>
<circle cx="205" cy="42" r="29" class="sun"/>
<path d="M2 75Q95 75 161 50T300 44V85H2Z" class="hill"/>
<path d="M59 81Q182 77 300 32V82H59Z" class="shore"/>
<path d="M0 77H300V110H0Z" fill="url(#bay)"/>
<path d="M104 76 141 20 137 76Z" class="sail"/><path d="M146 28 166 76H143Z" class="jib"/>
<path d="M98 80H174L166 87H109Z" class="hull"/>
<path d="M74 93h55m22 6h31m18-13h48" class="ripples" stroke-width="2" stroke-linecap="round"/>
</svg>
<ol>{steps}</ol></section>
<section class="ask"><h2>选一句，交给助手</h2>
<div class="options" role="group" aria-label="选择想做的事">{choices}</div>
<div class="request"><p id="message" tabindex="0" aria-live="polite">{NEW}</p>
<button id="copy" type="button">复制这句话</button></div>
<p id="feedback" role="status">复制后，粘贴到你和本地助手的对话中。你可以先改一改再发送。</p>
</section></main>
<footer>想浏览素材？请助手按需整理画廊，再打开这张导航页。</footer>
<script>{script}</script></body></html>""".encode()


def install(root):
    """Claim only a vacant landing page, under the caller's root lock. Never build any sections."""
    from .gallery import store
    from .storage import local

    if any(local(root, name).exists() for name in (store.HOME, store.MANIFEST, store.FAVORITES)):
        return []
    with tempfile.TemporaryDirectory(dir=root, prefix=".start-") as scratch:
        writer = store.Store(root, Path(scratch))
        writer.put(store.HOME, page())
        writer.publish()
    return [store.HOME, store.MANIFEST]


def managed(root):
    """Only advertise a known landing page. Do not open a user's own HTML or favorites."""
    from .gallery import store
    from .storage import fingerprint, local

    home = local(root, store.HOME)
    manifest = local(root, store.MANIFEST)
    if home.is_file() and manifest.is_file():
        try:
            state = json.loads(manifest.read_bytes())
            if state["format"] == "ocs-gallery/v1" and state["files"][store.HOME] == fingerprint(home):
                return store.HOME
        except (KeyError, TypeError, ValueError):
            pass
    return None
