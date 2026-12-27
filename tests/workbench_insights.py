"""Print one anonymous fictional input. No account, workstation or project needed."""
import argparse
import json


def observation(key="a", value=26):
    day = 3 if key == "a" else 10
    return {
        "format": 1, "capture": f"export-{key}", "source": "export", "permit": "example",
        "stage": "published", "work": f"fold-{key}", "platform": "sample",
        "release": {"post": f"post-{key}", "version": f"cut-{key}",
                    "published_at": f"2025-05-{day:02}T09:00:00+08:00", "title": f"纸盒折角练习 {key}"},
        "topic": "纸盒折角", "variant": "俯拍教程", "aspect": "16:9", "duration_ms": 90000,
        "title_changed": False, "promotion": "organic", "traffic": "站内搜索",
        "observed_at": f"2025-05-{day + 2:02}T09:00:00+08:00",
        "metric": {"kind": "day1_retention", "definition": "首日观众在下一自然日回看此片的占比",
                   "window_s": [0, 140400], "sample_size": 200, "denominator": 200,
                   "basis": "发布当日首次观看的去重人数", "value": value},
    }


def feedback(stage="preview"):
    return {"format": 1, "capture": "test-screening", "source": "feedback", "permit": "example",
            "stage": stage, "work": "fold-c", "score": 99, "note": "折角位置看得清楚"}


def proposal():
    return {
        "question": "为什么刚折好的盒角一松手就翘起来？", "audience": "第一次折纸盒的人",
        "experience": "同一张纸，我调过压折的先后次序，第二次没再弹开。",
        "evidence": [{"source": "trial-a", "detail": "两次折角松手后的俯拍，纸张已经有折痕。"}],
        "proposal": {
            "angle": "先看松手那一刻，再回放两次操作。", "claim": "先压短边可能比反复用力更有效。",
            "alternative": "第二次成功也可能只因纸上已有折痕。", "title": "盒角弹开，换个顺序试试",
            "opening": "手一松，这个角又站起来了。", "test": "拿两张同批新纸，用同样的尺子压一次，只交换长短边顺序。",
            "refute": "如果先压短边仍翘起、先压长边反而贴合，就放弃原判断。",
        },
    }


def example(name):
    if name == "topic":
        return proposal()
    if name == "preview":
        return feedback()
    if name == "a":
        return observation()
    data = observation(name, 30)
    if name == "live":
        data.update(observed_at="2025-05-10T09:05:00+08:00", source="monitor")
        data["metric"] = {"kind": "live_viewers", "definition": "采集瞬间同时观看人数",
                          "window_s": [300, 300], "value": 17}
    elif name == "unknown":
        data["release"]["version"] = None
    elif name == "short":
        data["metric"]["window_s"] = [0, 86400]
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=("a", "b", "short", "live", "unknown", "preview", "topic"))
    print(json.dumps(example(parser.parse_args().name), ensure_ascii=False, indent=2))
