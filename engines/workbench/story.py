"""The local author/Agent writes the story. Validate its references, not its style."""
from __future__ import annotations

import json
import re
from functools import lru_cache

from . import assets
from .storage import MEDIA, digest, encode

HEADER = "# 本期编排稿\n\n~~~json\n"
FOOTER = "~~~\n"
DIRECTION = ("goal", "audience", "stance", "opening", "tone", "style", "suspense")
CHOICES = ("recommendation", "tradeoff")
ORIGINS = ("author", "trial", "cue")
TAKE_FIELDS = ("voice", "portrait", "lexicon", "alignment", "consumers")


def distinct(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("编排稿存在重名字段")
    return data


def text(value):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("请填写非空文字")
    return value


def fields(obj, required, optional=()):
    if not isinstance(obj, dict) or not set(required) <= obj.keys() <= set(required) | set(optional):
        raise ValueError("请核对编排字段 " + ", ".join(required))


def lines(draft):
    return {line["id"]: line for line in draft["lines"]}


def ids(draft):
    keys = set(lines(draft))
    return keys | {key.split("-")[0] for key in keys}


def parse(raw: bytes, *, document=False):
    content = raw.decode().replace("\r\n", "\n")
    if document:
        if not content.startswith(HEADER) or not content.endswith(FOOTER):
            raise ValueError("保留编排稿的标题和唯一 JSON 块")
        content = content[len(HEADER):-len(FOOTER)]
    draft = json.loads(content, object_pairs_hook=distinct)
    fields(draft, (*DIRECTION, *CHOICES, "format", "lines", "reveal"), ("blind", "cost", "rights"))
    if type(draft["format"]) is not int or draft["format"] != 1:
        raise ValueError("不支持的编排格式")
    for key in (*DIRECTION, *CHOICES, "cost", "rights"):
        if key in draft and not (key == "suspense" and draft[key] is None):
            text(draft[key])
    if not isinstance(draft["lines"], list) or not draft["lines"]:
        raise ValueError("请提供带稳定段句编号的编排")
    seen = set()
    for line in draft["lines"]:
        fields(line, ("id", "origin", "text", "visual", "sound", "audio", "evidence"),
               ("from", "depends_on", "output_ms", "on_camera", "movable", "pause_ms", *TAKE_FIELDS))
        key = text(line["id"])
        if not re.fullmatch(r"S[0-9]+-L[0-9]+", key) or key in seen:
            raise ValueError("段句编号须唯一，格式如 S03-L02")
        seen.add(key)
        if line["origin"] not in ORIGINS or line["audio"] not in ("original", "voice"):
            raise ValueError("请区分原话、试写、提示及预期声轨")
        if "output_ms" in line:
            span = line["output_ms"]
            if not isinstance(span, list) or len(span) != 2:
                raise ValueError("请填写本句在成片中的起止毫秒")
            assets.intervals([span], span[1])
        if (any(type(line.get(k, False)) is not bool for k in ("movable", "on_camera"))
                or type(line.get("pause_ms", 0)) is not int or line.get("pause_ms", 0) < 0):
            raise ValueError("请核对出镜、可移动标记和句后可用停顿")
        if "voice" in line or "portrait" in line:
            if (line["origin"] == "cue" or line["audio"] != "voice"
                    or "output_ms" not in line or "voice" not in line):
                raise ValueError("用声请指定口播句、预期成片区间和声线")
            fields(line["voice"], ("backend", "identity", "permit"), ("asset", "rate"))
        if "portrait" in line:
            fields(line["portrait"], ("backend", "identity", "permit", "asset", "source_ms", "layout", "intent"),
                   ("required",))
            if type(line["portrait"].get("required", False)) is not bool:
                raise ValueError("请说明出镜是否必需")
        if "lexicon" in line:
            fields(line["lexicon"], ("ref",), ("english_terms", "polyphones", "domain_acronyms"))
            for group in ("english_terms", "polyphones", "domain_acronyms"):
                rules = line["lexicon"].get(group, [])
                if not isinstance(rules, list) or not all(isinstance(rule, dict) for rule in rules):
                    raise ValueError("请使用本句的读音词条列表")
        for spec in ("voice", "portrait"):
            if spec in line:
                for field in ("permit", "identity", "backend"):
                    assets.name(line[spec][field])
                if "asset" in line[spec] and not re.fullmatch(r"A[0-9a-f]{12}@[1-9][0-9]*", text(line[spec]["asset"])):
                    raise ValueError("声音和出镜只使用本期素材引用")
        for part in ("text", "visual", "sound"):
            text(line[part])
        for relation in ("from", "depends_on"):
            parents = line.get(relation, [])
            if (not isinstance(parents, list) or not all(isinstance(p, str) for p in parents)
                    or len(parents) != len(set(parents))):
                raise ValueError("拆并来源和句子依赖请使用不重复的编号")
        if not isinstance(line["evidence"], list):
            raise ValueError("证据按主张列出，无事实主张时用空列表")
        for claim in line["evidence"]:
            fields(claim, ("type", "claim"), ("category", "ref", "source_ms"))
            text(claim["claim"])
            if claim["type"] not in ("operation", "result", "illustration"):
                raise ValueError("明确标注操作、结果或示意，不能推断未知证据类型")
            if claim.get("category", "video") not in MEDIA:
                raise ValueError("无效素材分区")
            if claim.get("ref") is not None and not re.fullmatch(r"A[0-9a-f]{12}@[1-9][0-9]*", text(claim["ref"])):
                raise ValueError("请使用 scan 返回的素材版本")
    private = {line[k]["asset"] for line in draft["lines"] for k in ("voice", "portrait")
               if "asset" in line.get(k, {})}
    if any(claim.get("ref") in private for line in draft["lines"] for claim in line["evidence"]):
        raise ValueError("专用声像不能兼作普通证据，请另选已授权的普通材料")
    if draft["reveal"] is not None and draft["reveal"] not in seen:
        raise ValueError("揭晓点需要引用本稿的一句")
    for line in draft["lines"]:
        if not set(line.get("depends_on", [])) <= seen - {line["id"]}:
            raise ValueError("依赖句须存在，不能引用自身")
    if "blind" in draft:
        group = draft["blind"]
        if (not isinstance(group, list) or not group or len(set(group)) != len(group)
                or not set(group) <= seen or draft["reveal"] is None):
            raise ValueError("盲测需给出样本所在句和揭晓句")
    return draft


def document(draft):
    return HEADER.encode() + encode(draft) + FOOTER.encode()


def validate_ids(project, before, draft):
    previous = lines(before) if before else {}
    current = lines(draft)
    if (ids(draft) - (ids(before) if before else set())) & set(project.data.get("used_ids", [])):
        raise ValueError("已删除的段句编号不能复用")
    for key, line in current.items():
        parents = line.get("from", [])
        if key in previous:
            if previous[key].get("from", []) != parents:
                raise ValueError("已有句的拆并来源不能改写")
        elif not set(parents) <= previous.keys() - current.keys():
            raise ValueError("拆并句须指向本次被替代的原句")


def source(project, category, ref, *, use="preview", grant_sha256=None, locate=False):
    path, row, *_ = assets.resolve(project, ref, category, use=use, grant_sha256=grant_sha256)
    grant = row["grant"]
    probe = row["probe"]
    return {"category": category, "ref": ref, "sha256": row["sha256"], "kind": grant["kind"],
            "grant_sha256": digest(encode(grant)), "grant_revision": grant["revision"], "use": grant["use"],
            "proof": grant["proof"], "conditions": grant.get("conditions"),
            **({"file": str(path.relative_to(project.folder))} if locate else {}),
            **{k: probe[k] for k in ("duration_ms", "size", "audio")}}


def comparable(samples):
    """Registered controls are reviewer observations. Matching values cannot prove fairness."""
    if len(samples) < 2 or len({s["sha256"] for s in samples}) < len(samples):
        return "需要至少两个不同且可用的样本"
    for sample in samples:
        controls = sample.get("conditions") or {}
        if (sample["category"] != "video" or set(controls) != {"input", "setup", "sound", "mask"}
                or not all(isinstance(v, str) and v.strip() for v in controls.values())):
            return "缺少已核实的输入、实验条件、原声或遮蔽方式"
    for key in ("input", "setup", "sound", "mask"):
        if len({s["conditions"][key] for s in samples}) > 1:
            return f"样本条件不一致（{key}）"
    if len({(tuple(s["size"]), s["audio"]) for s in samples}) > 1:
        return "样本画幅或声音轨不一致"
    spans = [s.get("source_ms", [0, s["duration_ms"]]) for s in samples]
    if len({b - a for a, b in spans}) > 1:
        return "展示区间时长不一致"
    return None


def brief(project, category, refs, blind):
    items, gaps = [], []
    for ref in dict.fromkeys(refs):
        try:
            items.append(source(project, category, ref, locate=True))
        except (ValueError, OSError):
            gaps.append({"ref": ref, "reason": "本期该分区无可用授权原件，请核对登记与版本"})
    challenge = None
    if blind:
        challenge = "部分样本不可用" if gaps else comparable(items)
    return {"format": 1, "project": project.data["id"], "base": project.base,
            "items": items, "gaps": gaps, "challenge": challenge, "writes": [],
            "status": "needs_input" if gaps or challenge else "inspection_only"}


def support(claim, loader):
    from .edit import contains

    if not claim.get("ref"):
        raise ValueError("缺少来源")
    item = loader(claim.get("category", "video"), claim["ref"])
    if item["category"] == "image":
        if "source_ms" in claim:
            raise ValueError("静图不使用源时间")
    else:
        if not claim.get("source_ms"):
            raise ValueError("请定位素材源区间")
        assets.intervals([claim["source_ms"]], item["duration_ms"])
        item = {**item, "source_ms": claim["source_ms"]}
    if claim["type"] == "operation":
        if (item["category"] != "video" or item["kind"] != "capture"
                or not contains(item["proof"], item["source_ms"])):
            raise ValueError("实操缺少完整的原录证据")
    if claim["type"] == "result" and item["kind"] not in ("capture", "edited", "replay"):
        raise ValueError("示意或生成材料不能证明实际结果")
    return item


def dependencies(draft):
    entries = lines(draft)
    group = {*draft["blind"], draft["reveal"]} if "blind" in draft else set()
    result = {}
    for key in entries:
        seen, pending = set(), [key]
        while pending:
            target = pending.pop()
            if target in seen:
                continue
            seen.add(target)
            pending.extend(entries[target].get("depends_on", []))
            if target in group:
                pending.extend(group - seen)
        result[key] = [k for k in entries if k in seen]
    return result


def evaluate(project, draft, *, only=None):
    """Recheck only selected dependencies, including linked trials and their reveal."""
    @lru_cache(maxsize=None)
    def lookup(category, ref):
        return source(project, category, ref)

    entries = lines(draft)
    blind = draft.get("blind", [])
    related = {*blind, draft["reveal"]} if blind else set()
    deps = dependencies(draft)
    wanted = set(entries) if only is None else {k for target in only for k in deps[target]}
    result = {}
    for key, line in entries.items():
        if key not in wanted:
            continue
        proofs, gaps = [], []
        for claim in line["evidence"]:
            try:
                proofs.append(support(claim, lookup))
            except (OSError, ValueError) as exc:
                gaps.append({"claim": claim["claim"], "reason": str(exc) if isinstance(exc, ValueError) else "材料离线"})
        result[key] = {"sources": proofs, "gaps": gaps}
    if wanted & related:
        samples = [result[k]["sources"][0] for k in blind if len(result[k]["sources"]) == 1]
        order = list(entries)
        reason = None
        if len(samples) != len(blind) or any(result[k]["gaps"] for k in blind):
            reason = "每个样本需要一个可核实的来源"
        elif any(entries[k]["audio"] != "original" for k in blind):
            reason = "样本未保留用于比较的原声"
        elif any(order.index(k) >= order.index(draft["reveal"]) for k in blind):
            reason = "请等全部样本展示完再揭晓"
        else:
            reason = comparable(samples)
        if reason:
            for key in related:
                result[key]["gaps"].append({"reason": reason, "alternative": "重新控制条件或改为分别介绍"})
    context = [project.data["id"], project.data["platform"], project.data["title"], project.body,
               {k: v for k, v in draft.items() if k not in ("lines", *CHOICES)}]
    missing = {k for k, state in result.items() if state["gaps"]}
    for key, state in result.items():
        state["depends_on"] = [k for k in deps[key] if k != key]
        for related_key in state["depends_on"]:
            if related_key in missing:
                state["gaps"].append({"reason": "所依赖的句子缺证", "line": related_key})
        state["fingerprint"] = digest(encode([context, [(entries[k], result[k]["sources"]) for k in deps[key]]]))
    return result
