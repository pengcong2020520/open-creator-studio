"""Human-facing words, kept separate from the fields used for exact local lookup."""
from __future__ import annotations

from collections import Counter
import re

from .sources import KINDS, label

# Match technical *structures*, not the alphabet. Film titles and proper names may be multilingual.
TECHNICAL = re.compile(
    r"[@<>={}\x60\ufffd]|--[a-z]|[a-z\d]_[a-z\d]|[a-f\d]{12,}|"
    r"(?<![a-z\d])[a-z][a-f\d]{10,}|(?<![a-z\d])[atpfilrvwx]\d+(?![a-z\d])|"
    r"(?<![a-z\d])(?:clip|shot|vid|img|test|demo|temp|untitled|asset|track|file|raw)[ -]?\d+|"
    r"[a-z]+-\d{2,}|(?<![a-z\d])(?-i:[a-z]+-[a-z]{2,})(?![a-z\d])|"
    r"\b(?:undefined|null|nan|debug|traceback|localhost|https?|insights|agent|sha256|"
    r"ffmpeg|ffprobe|untested|verified|retained|preview|unavailable|unknown|offline|missing)\b|"
    r"[a-z\d-]+\.[a-z]{2,}\b|[a-z\d]+(?:-[a-z\d]+){2,}|[a-z\d]{32,}", re.I)
DEFAULT_NAMES = dict(technique="待核对的技法", reference="待核对的参考", image="未命名图片",
                     video="未命名镜头", music="未命名配乐", sfx="未命名声音", history="未命名作品")


def readable(value, fallback="", *, title=False):
    text = label(value)
    if not text or TECHNICAL.search(text):
        return fallback
    if not title and not re.search(r"[\u3400-\u9fff]", text):
        return fallback
    return text


def version(card):
    if card.get("snapshot"):
        return "本次发布观察"
    value = str(card.get("version") or card["revision"])
    number = re.fullmatch(r"(?:[A-Za-z\d]+@|[FfVv])?0*([1-9]\d{0,5})", value)
    if number:
        return f"第 {number[1]} 版"
    return readable(value, "当前登记版")


def interval(clip):
    if not clip or not clip.get("range_ms"):
        return ""
    return " 至 ".join(f"{ms / 1000:.3f}".rstrip("0").rstrip(".") + " 秒"
                      for ms in clip["range_ms"])


def segment(card):
    preview, original = interval(card.get("preview")), interval(card.get("original"))
    if original and preview != original and not card.get("retainedReason"):
        return f"原画 {original}、效果 {preview}"
    return preview


def sentence(card):
    kind = card["kind"]
    subject = f"请在{KINDS[kind][0]}里找《{card['title']}》"
    if not card.get("snapshot"):
        subject += f"（{card['edition']}）"
    if card["span"]:
        subject += "，核对 " + card["span"]
    focus = card.get("focus", "").rstrip("。").removeprefix("只借鉴") or "标注的细节"
    use = {
        "technique": "只借鉴方法，保留原画对照，练习片不能作为实操证据",
        "reference": f"只借鉴{focus}，不取用原作",
        "image": "用来比较构图，使用前先确认许可",
        "video": "用来比较镜头，使用前先确认许可",
        "music": "只试听配乐是否合适，不加入成片",
        "sfx": "只试听声音是否合适，不加入成片",
        "history": ("只核对获准的观察摘要，不推断因果" if card.get("snapshot")
                    else "只回看当时的取舍，不沿用旧规则"),
    }
    return f"{subject}，{use[kind]}，找不准时请先和我确认。"


def present(cards, token):
    """Only compact lookup data goes to the shared shortlist. No media or observation bindings."""
    choices = []
    counts = Counter()
    for card in cards:
        kind = card["kind"]
        card["title"] = readable(card["name"], DEFAULT_NAMES[kind], title=True)
        counts[card["title"]] += 1
    positions = Counter()
    for card in cards:
        title = card["title"]
        if counts[title] > 1:
            positions[title] += 1
            card["title"] = f"{title}（同名第 {positions[title]} 项）"
        host = re.fullmatch(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}", card["source"])
        card["origin"] = ("外部网页，请在来源登记中核对" if host
                          else readable(card["source"], "出处待核对", title=True))
        card["edition"] = version(card)
        card["span"] = segment(card)
        for k in ("summary", "category", "focus", "intent", "scope", "mood", "tempo", "counterexample",
                  "observation", "when", "timing", "cost", "keep", "variation"):
            if k in card:
                card[k] = readable(card[k])
        if "tags" in card:
            card["tags"] = [tag for tag in card["tags"] if readable(tag)]
        if card.get("selectable"):
            card.update(token=token(card), message=sentence(card))
            choices.append({k: card[k] for k in ("kind", "id", "revision", "token", "title", "edition",
                                                  "span", "message", "saved")})
    return choices
