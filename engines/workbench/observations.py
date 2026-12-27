"""One supplied observation per snapshot. Never infer a publication from a delivery."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import math
import re

from engines.profile_coach.src.workbench_dna import decode
from .storage import digest, encode, platform_key


LIMIT = 64 * 1024
HASH = re.compile(r"[a-f0-9]{64}")
KINDS = {
    "live_viewers": "实时观看人数",
    "views": "播放次数",
    "retention": "片段留存率",
    "day1_retention": "次日留存率",
    "completion": "完播率",
}
COUNTS = ("live_viewers", "views")
RELEASE = ("post", "version", "published_at", "title")
CONTEXT = ("platform", "topic", "variant", "aspect", "duration_ms", "traffic",
           "promotion", "title_changed", "observed_at")
METRIC = ("kind", "definition", "value", "sample_size", "denominator", "basis", "window_s", "at_ms")


def require(condition, reason="请核对复盘字段和格式"):
    if not condition:
        raise ValueError(reason)


def fields(row, required=(), optional=()):
    require(isinstance(row, dict) and set(required) <= row.keys() <= set(required) | set(optional))


def known(value):
    return value is not None and (not isinstance(value, str) or value.casefold() not in {
        "unknown", "none", "null", "n/a", "na", "tbd", "?", "-", "未知", "不明", "不详", "未提供", "未核实"})


def code(value):
    require(isinstance(value, str) and known(value) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value),
            "请使用脱敏的本地编号")
    return value


def text(value, limit=160):
    require(isinstance(value, str) and value and value == value.strip() and len(value) <= limit
            and all(ch.isprintable() for ch in value), "请使用简短的单行文字")
    return value


def moment(value):
    require(isinstance(value, str) and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:[0-5]\d)", value),
        "发布和观察时间须含时区及秒")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("日期或时区无效") from None


def integer(value):
    return type(value) is int and 0 <= value < 2**53


def percent(value):
    return type(value) in (int, float) and 0 <= value <= 100 and math.isfinite(value)


class Denied(ValueError):
    """Withdrawn or incorrect consent. Other read failures must not look like an empty index."""


def parse(raw: bytes, permit: str):
    require(len(raw) <= LIMIT, "单条记录过大")
    row = decode(raw)
    common = ("format", "capture", "source", "permit", "stage", "work")
    fields(row, common, (*CONTEXT, "release", "metric", "score", "note", "delivery"))
    require(type(row["format"]) is int and row["format"] == 1, "未知版本，请保留原件")
    if code(permit) != row["permit"]:
        raise Denied("授权编号不匹配")
    code(row["capture"])
    code(row["work"])
    require(row["stage"] in ("draft", "preview", "delivered", "published"))
    if "delivery" in row:
        item = row["delivery"]
        fields(item, ("base", "sha256"))
        require(re.fullmatch(r"[1-9][0-9]*-[a-f0-9]{64}", text(item["base"]))
                and HASH.fullmatch(text(item["sha256"])), "交付修订或指纹无效")
    if row["stage"] != "published":
        fields(row, common, ("score", "note", "delivery"))
        require(row["source"] == "feedback", "未发布版本只能记录创作反馈")
        if "note" in row:
            text(row["note"])
        require(row.get("score") is None or percent(row["score"]))
        return row

    fields(row, common, (*CONTEXT, "release", "metric", "delivery"))
    require(row["source"] in ("export", "screenshot", "monitor"), "发布观察须来自获准副本")
    for key in ("release", "metric"):
        if row.get(key) is None:
            row[key] = {}
    release, metric = row["release"], row["metric"]
    fields(release, optional=RELEASE)
    fields(metric, optional=METRIC)
    for obj, keys in ((row, ("platform", "topic", "variant", "traffic", "aspect", "promotion")),
                      (release, ("post", "version", "title")), (metric, ("kind", "definition", "basis"))):
        for key in keys:
            if obj.get(key) is not None:
                text(obj[key])
                if not known(obj[key]):
                    obj[key] = None
    if row.get("platform"):
        platform_key(row["platform"])
    if row.get("aspect"):
        require(re.fullmatch(r"[1-9]\d{0,4}:[1-9]\d{0,4}", row["aspect"]), "画幅应为宽高比")
    if row.get("promotion"):
        require(row["promotion"] in ("organic", "paid", "mixed"), "推广状态不明时留空")
    require(row.get("title_changed") is None or type(row["title_changed"]) is bool)
    for key in ("post", "version"):
        if release.get(key):
            code(release[key])
    for number in (row.get("duration_ms"), metric.get("at_ms"), metric.get("sample_size"), metric.get("denominator")):
        require(number is None or integer(number), "时长、时点、样本和分母须为非负整数")
    if metric.get("at_ms") is not None and row.get("duration_ms") is not None:
        require(metric["at_ms"] < row["duration_ms"], "片段时点超出作品")
    kind, value, window = metric.get("kind"), metric.get("value"), metric.get("window_s")
    require(kind is None or kind in KINDS, "无法识别指标口径")
    if value is not None:
        require(kind and (integer(value) if kind in COUNTS else percent(value)), "计数须为非负整数，百分率介于 0 和 100")
    if window is not None:
        require(isinstance(window, list) and len(window) == 2 and all(map(integer, window))
                and window[0] <= window[1], "窗口须为发布后起止秒")
    start, end = release.get("published_at"), row.get("observed_at")
    published = moment(start) if start is not None else None
    observed = moment(end) if end is not None else None
    if published and observed:
        elapsed = (observed - published).total_seconds()
        require(elapsed >= 0 and (window is None or window[1] <= elapsed), "观察早于发布或窗口尚未结束")
    return row


def identified(row):
    release = row.get("release", {})
    if (row["stage"] != "published" or not row.get("platform") or not release.get("post")
            or not release.get("published_at") or not release.get("version")):
        return False
    return release["version"].casefold() not in {"current", "latest", "draft", "preview", "unpublished"}


def binding(row):
    """Opaque index keys. Neither the current draft nor its title participates."""
    if not identified(row):
        return None
    key = digest(encode([row["platform"], row["release"]["post"]]))
    fixed = {k: row.get(k) for k in ("work", "platform", "delivery", "release", "variant", "aspect", "duration_ms")}
    return key, digest(encode(fixed))


def limits(row):
    if row["stage"] != "published":
        return ["未发布，仅作创作反馈"]
    result = []
    if not identified(row):
        result.append("平台、发布编号、实际版本或发布时间未知")
    m = row.get("metric", {})
    for obj, label in ((row, {"topic": "题材", "variant": "作品形式", "aspect": "画幅", "duration_ms": "时长",
                              "traffic": "流量来源", "promotion": "推广情况", "observed_at": "观察时间"}),
                       (row.get("release", {}), {"title": "发布时标题"}),
                       (m, {"kind": "指标", "definition": "定义", "window_s": "窗口", "sample_size": "样本量"})):
        result.extend(f"{v}未知或为空" for k, v in label.items() if not obj.get(k))
    if row.get("title_changed") is not False:
        result.append("观察期内改过标题或变更情况未知")
    if row.get("promotion") in ("paid", "mixed"):
        result.append("推广流量未隔离")
    if m.get("value") is None:
        result.append("没有实测值")
    kind, window = m.get("kind"), m.get("window_s")
    if kind not in COUNTS and (not m.get("denominator") or not m.get("basis")):
        result.append("分母或分母口径未知或为空")
    if kind == "retention" and m.get("at_ms") is None:
        result.append("留存时点未知")
    if kind == "live_viewers":
        result.append("实时观看只描述当时在线人数")
    if window and window[0] == window[1]:
        result.append("没有完整统计区间")
    if identified(row) and kind == "day1_retention" and window:
        t = moment(row["release"]["published_at"])
        if window[1] < 86400 - (t.hour * 3600 + t.minute * 60 + t.second):
            result.append("按发布时间所在时区，窗口尚未到次日")
    return result


def differences(left, right):
    reasons = []
    if left["stage"] != "published" or right["stage"] != "published":
        return reasons
    if left["work"] == right["work"] or (left.get("platform") == right.get("platform") and left["release"].get("post")
                                         and left["release"]["post"] == right["release"].get("post")):
        reasons.append("同一作品或同一发布的重复观察")
    for a, b, labels in (
        (left, right, {"platform": "平台", "aspect": "画幅", "variant": "形式", "topic": "题材",
                       "traffic": "流量来源", "promotion": "推广情况"}),
        (left.get("metric", {}), right.get("metric", {}),
         {"kind": "指标类别", "definition": "指标定义", "basis": "分母口径", "window_s": "发布后窗口", "at_ms": "片段时点"}),
    ):
        reasons.extend(f"{v}不同" for k, v in labels.items() if a.get(k) != b.get(k))
    if left.get("duration_ms") and right.get("duration_ms"):
        short, long = sorted([left["duration_ms"], right["duration_ms"]])
        if long * 10 > short * 11:
            reasons.append("时长差超过较短作品的 10%，按默认保守口径不比较")
    return reasons


def experiment(metric):
    if metric["kind"] == "views":
        variable, controls = "标题是否点明具体问题", "视频和封面"
    elif metric["kind"] == "day1_retention":
        variable, controls = "片尾是否标出值得回看的位置", "片长、其余画面、讲稿、音轨、标题和封面"
    elif metric["kind"] == "retention":
        variable, controls = "目标时点是否显示提示字", "其余画面、讲稿、音轨、标题和封面"
    else:
        variable, controls = "首帧是否展示结果", "其余画面、讲稿、音轨、标题和封面"
    return {
        "variable": variable, "hypothesis": f"只改变{variable}，{KINDS[metric['kind']]}会提高吗？",
        "hold": f"固定{controls}，同平台、题材、画幅、时长与流量来源，不加推广。",
        "check": "预先约定样本量，随机分组，按原窗口、时点及同一口径核对两组原值与样本。"
                 "未提高则不支持假设，分流或口径无法核实时保留未知。",
        "measure": {k: metric[k] for k in ("kind", "definition", "window_s", "basis", "at_ms") if k in metric},
    }


def review(rows):
    observations, unresolved, feedback, reasons = [], [], [], []
    for row in rows:
        gaps = limits(row)
        reasons.extend(gaps)
        clean = {k: v for k, v in row.items() if k != "permit"}
        clean["limitations"] = gaps
        if row["stage"] != "published":
            feedback.append(clean)
        elif identified(row) and row["metric"].get("value") is not None:
            observations.append(clean)
        else:
            unresolved.append(clean)
    comparison = None
    if len(rows) == 2:
        reasons.extend(differences(*rows))
        comparison = {"comparable": not reasons}
        if not reasons:
            a, b = [item["metric"] for item in observations]
            delta = Decimal(str(b["value"])) - Decimal(str(a["value"]))
            comparison.update(right_minus_left=float(delta), unit="次" if a["kind"] == "views" else "百分点")
    if not rows:
        reasons.append("尚未指定获准的观察副本")
    return {
        "status": "completed" if rows else "missing_input", "writes": [],
        "observations": observations, "unresolved": unresolved, "creative_feedback": feedback,
        "comparison_policy": "默认只比较时长相差不超过较短作品 10% 的同口径观察，不限制创作或发布。",
        "comparison": comparison, "limitations": list(dict.fromkeys(reasons)),
        "alternatives": ["同一来源的观众构成也可能变化", "发布时间、标题措辞或抽样波动也可能影响差异"] if observations else [],
        "interpretation": "仅描述所选样本，不能据此判断因果或推及其他作品。",
        "next_test": experiment(observations[0]["metric"]) if observations and not reasons else None,
    }
