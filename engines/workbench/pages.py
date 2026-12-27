"""Human views contain no workflow tokens. Only notes and labelled prose are editable."""
from __future__ import annotations

from copy import deepcopy
import html


def next_action(data):
    # Only live status can verify a source or a review.
    if data.get("delivery"):
        return "核对成片", "请助手检查当前版本和许可，再一起核对画面与声音。"
    if data.get("preview"):
        return "查看预览", "请助手找到这版预览，先看剪接处，再决定要不要导出。"
    if data.get("plan"):
        return "核对剪辑单", "请助手列出保留的片段和还缺的证据，核对后再看预览。"
    if data.get("arrangement"):
        return "推敲编排", "打开「编导」中的「编排稿」。请助手逐句核对手改和材料。"
    return "准备素材", "放好副本后，告诉助手要核对哪段内容。只剪原声也可以。"


def heading(data):
    stage, action = next_action(data)
    title = html.escape(data["title"]).replace("[", "［").replace(chr(96), "′")
    return (f"# {title}\n\n第 {data['revision']} 版 · {stage}\n\n{action}\n\n"
            "本期文件夹里的「素材」分为视频、图片和声音。只放获准使用的副本。\n\n"
            "## 备注\n\n在下方记录想法，修改后请让助手重新核对本期。\n\n")


def episode(data, body, *, crlf=False):
    page = heading(data) + body
    return (page.replace("\n", "\r\n") if crlf else page).encode()


def notes(raw, data):
    text = raw.decode().replace("\r\n", "\n")
    prefix = heading(data)
    if not text.startswith(prefix):
        raise ValueError("本期概况与记录不一致，已保留手改。请核对原件或从历史另存副本")
    return text[len(prefix):]


def _parts(draft):
    """Keep references, approvals and permissions out of the editable prose."""
    yield "# 本期编排稿\n\n可以修改文字。请保留小标题与每行开头的栏目名，改好后交给助手核对。\n\n", None
    for key, label in (("goal", "这期要讲"), ("audience", "讲给谁听"), ("opening", "开场"),
                       ("stance", "立场"), ("tone", "语气"), ("style", "画面风格"),
                       ("suspense", "悬念"), ("recommendation", "建议"), ("tradeoff", "取舍"),
                       ("cost", "成本"), ("rights", "使用范围")):
        if draft.get(key) is not None:
            yield label, (draft, key)
    origins = {"author": "作者原话", "trial": "试写", "cue": "画面提示"}
    claims = {"operation": "核对操作", "result": "核对结果", "illustration": "仅作示意"}
    for n, line in enumerate(draft["lines"], 1):
        sound = "保留原声" if line["audio"] == "original" else "另配声音"
        reveal = " · 在这里揭晓" if draft["reveal"] == line["id"] else ""
        yield f"\n## 第 {n} 句 · {origins[line['origin']]} · {sound}{reveal}\n\n", None
        for key, label in (("text", "文字"), ("visual", "画面"), ("sound", "声音")):
            yield label, (line, key)
        for claim in line["evidence"]:
            yield claims[claim["type"]], (claim, "claim")


def manuscript(draft, *, crlf=False):
    parts = []
    for label, slot in _parts(draft):
        if slot is None:
            parts.append(label)
            continue
        target, key = slot
        value = target[key].replace("\r\n", "\n").replace("\n", "\n　")
        parts.append(f"{label}　{value}\n\n")
    text = "".join(parts)
    return (text.replace("\n", "\r\n") if crlf else text).encode()


def amended(draft, raw):
    """Merge intentional edits into the verified source. Reject ambiguous structure."""
    updated = deepcopy(draft)
    text = raw.decode().replace("\r\n", "\n")
    offset = 0
    for label, slot in _parts(updated):
        prefix = label if slot is None else label + "　"
        if not text.startswith(prefix, offset):
            raise ValueError("编排栏目或顺序发生变化，已保留手改。请与助手核对结构")
        offset += len(prefix)
        if slot is not None:
            target, key = slot
            end = text.find("\n\n", offset)
            if end < 0:
                raise ValueError("请保留编排稿的段落分隔")
            value = text[offset:end].replace("\n　", "\n")
            if value != target[key].replace("\r\n", "\n"):
                target[key] = value
            offset = end + 2
    if offset != len(text) or manuscript(updated, crlf=b"\r\n" in raw) != raw:
        raise ValueError("编排稿有未能核对的手改")
    return updated
