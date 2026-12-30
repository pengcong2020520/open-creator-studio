"""Local first-run copy shared by the printable guide and the offline start page."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile

# These examples describe intent, never a grant, confirmation or executable request.
REQUEST = "只看我指定的这段录屏，保留点击前的停顿和原声。先给我看一段小样，原件留在原处。"
STEPS = (
    "说清允许使用的文件、时段和用途。直接在同一个会话里剪，无需建期。",
    "核对动作和原声。需要时用 ocs peek 看带源时码的片段。",
    "按想看的顺序试剪，可用 ocs render 输出新文件，回看接缝再调整。",
)
ARCHIVE = "已有项目或需要留档时，用 ocs workbench 继续核对版本与许可。"
GUIDE = """# 创作工作台

## 在一个会话里试剪

""" + "\n\n".join(f"{n}. {step}" for n, step in enumerate(STEPS, 1)) + f"""

> {REQUEST}

{ARCHIVE} 从[总索引](总索引.md)找材料，或从[项目](项目/)打开本期记录。
"""


def page():
    from .gallery.view import integrity

    here = Path(__file__).parent
    css = (here / "welcome.css").read_text(encoding="utf-8")
    script = (here / "welcome.js").read_text(encoding="utf-8")
    policy = (f"default-src 'none'; base-uri 'none'; form-action 'none'; "
              f"style-src '{integrity(css)}'; script-src '{integrity(script)}'")
    steps = "".join(f"<li><h3>{label}</h3><p>{copy}</p></li>"
                    for label, copy in zip(("指定素材", "看听原片", "试剪一版"), STEPS, strict=True))
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>创作工作台</title><style>{css}</style></head>
<body><header><strong><i class="mark" aria-hidden="true"></i>创作工作台</strong><span>仅在本机</span></header>
<main><section class="first">
<div class="intro"><h1>从第一条素材开始</h1>
<p>在同一个会话里剪，工具按需使用。</p></div>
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
<section class="ask"><h2>可以这样说</h2>
<div class="request"><p id="message" tabindex="0" aria-live="polite">{REQUEST}</p>
<button id="copy" type="button">复制这句话</button></div>
<p id="feedback" role="status">复制后，粘贴到你和本地助手的对话中。你可以先改一改再发送。</p>
</section></main>
<footer>{ARCHIVE}</footer>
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
