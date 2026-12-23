"""Customize a 'one take, two uses' (一鱼两吃) 15-minute teleprompter cue card."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_BLOCKS: List[Dict[str, Any]] = [
    {
        "id": "B01",
        "title": "00:00–01:30 · 热身与自然开场",
        "emotion": "放松聊天、平实起调",
        "duration_min": 1.5,
        "lines": [
            "哈喽，今天咱们不急着念稿，就按平时聊项目的状态，把这一套流程从头到尾顺一遍。",
            "前面这十几秒先听一下麦位和环境底噪，确认声音清亮、没有明显的轰鸣或者爆音，再往下走。",
            "其实做内容最容易踩的坑，不是工具不会用，而是每次想把所有概念一次塞满，反而让人抓不住重点。",
        ],
    },
    {
        "id": "B02",
        "title": "01:30–04:00 · 稳态陈述与清晰气口",
        "emotion": "节奏平稳（约 4.2–5.3 音节/秒），每句自然留 140–240ms 尾气口",
        "duration_min": 2.5,
        "lines": [
            "一个好的工作流，最重要的是把重复动作交给脚本，把判断和审美留给自己。",
            "每说完一个完整意思，别急着抢下一句，正常吸口气、让尾音自然落下来，声音听起来才会舒服。",
            "你看，同样的十句话，要是语速忽快忽慢、每句都像在赶时间，观众听三分钟就会觉得累。",
            "咱们先把核心步骤拆成三层：采集、体检、验证；哪一层出问题，就定点修哪一层，不用推倒重来。",
        ],
    },
    {
        "id": "B03",
        "title": "04:00–06:30 · 数字、单位与参数对比",
        "emotion": "吐字干脆，重音清晰落在关键数字上",
        "duration_min": 2.5,
        "lines": [
            "把常见指标顺手念一遍：采样率 48000 Hz，目标码率 6 到 8 Mbps，帧率 25 fps 或 60 fps。",
            "频谱倾斜极差控制在 8 dB 以内，理想情况是 6 dB 以内；有效带宽最好保持在 9500 Hz 以上。",
            "响度方面，旁白通常对齐到负 14 LUFS，真峰压在负 1.0 dBTP，避免手机外放破音。",
            "如果是三分钟到六分钟的教程片，出镜比例控制在百分之十左右，开头两到三秒就够了。",
        ],
    },
    {
        "id": "B04",
        "title": "06:30–09:00 · 设问、反问与情绪微起伏",
        "emotion": "略带好奇与强调，但不过度夸张喊麦",
        "duration_min": 2.5,
        "lines": [
            "很多人会问：训练时长是不是越长越好？其实真不是这样，混杂的五十分钟，往往不如纯净的十五分钟。",
            "为什么？因为不同房间、不同麦克风的明暗差太大，模型反而学不准你最自然的那种音色！",
            "那如果手里只有晚上录的暗光视频怎么办？别硬凑，补一盏正面柔光，或者等白天窗边重新试拍十五秒。",
            "真正省时间的办法，永远是在开拍前把光线、码率和距离一次检查到位，对吧？",
        ],
    },
    {
        "id": "B05",
        "title": "09:00–12:00 · 行业专词与多音字高覆盖（含词库与自定义词注入）",
        "emotion": "中英自然切换，不刻意顿读或拖长",
        "duration_min": 3.0,
        "lines": [
            "这部分覆盖日常口语里容易读偏的词组：口癖、空档、调优、还得再核对一遍、别把节奏拉散了。",
            "再顺带串几个常用工程词：Workflow、Pipeline、Prompt、Benchmark、GitHub、JSON 和 Docker。",
            "记住保持你平时聊天怎么读就怎么读，不需要特意切换成播音腔，自然度才是最值钱的。",
        ],
    },
]


def load_lexicon_terms(lexicon_path: Path) -> List[str]:
    """Load English terms, polyphones, and acronyms from public/voice_lexicon.json."""
    if not lexicon_path.exists():
        raise FileNotFoundError(f"Lexicon file not found: {lexicon_path}")
    data = json.loads(lexicon_path.read_text(encoding="utf-8"))
    terms: List[str] = []
    for item in data.get("english_terms", []):
        if isinstance(item, dict) and item.get("term"):
            terms.append(str(item["term"]).strip())
    for item in data.get("polyphones", []):
        if isinstance(item, dict) and item.get("phrase"):
            terms.append(str(item["phrase"]).strip())
    for item in data.get("domain_acronyms", []):
        if isinstance(item, dict) and item.get("acronym"):
            terms.append(str(item["acronym"]).strip())
    return terms


def _inject_domain_terms(terms: List[str]) -> List[str]:
    clean: List[str] = []
    seen = set()
    for t in terms:
        s = t.strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            clean.append(s)
    if not clean:
        return []
    sentences: List[str] = []
    step = 3
    templates = [
        "在我们的日常实践里，经常会同时用到 {chunk}，把它们串起来效率差很多。",
        "如果要在镜头前自然聊到 {chunk}，重点不是背定义，而是用真实案例讲清楚。",
        "复盘数据时我会重点看 {chunk} 这几项，哪一环波动异常，马上就知道该调哪一步。",
    ]
    for idx in range(0, len(clean), step):
        group = clean[idx:idx + step]
        if len(group) == 1:
            chunk = group[0]
        elif len(group) == 2:
            chunk = f"{group[0]} 和 {group[1]}"
        else:
            chunk = "、".join(group[:-1]) + f" 以及 {group[-1]}"
        tpl = templates[(idx // step) % len(templates)]
        sentences.append(tpl.format(chunk=chunk))
    return sentences


def generate_cue_card(
    domain_terms: Optional[List[str]] = None,
    include_listening: bool = True,
    target_minutes: float = 15.0,
    creator_label: str = "个人频道",
    profile_dir: Optional[Path] = None,
    lexicon_path: Optional[Path] = None,
) -> Dict[str, Any]:
    merged_terms: List[str] = []
    loaded_from: Optional[str] = None
    if lexicon_path is not None:
        merged_terms.extend(load_lexicon_terms(lexicon_path))
        loaded_from = str(lexicon_path)
    elif profile_dir is not None:
        p = Path(profile_dir).resolve()
        candidate = p / "public" / "voice_lexicon.json"
        if not candidate.exists():
            candidate = p / "voice_lexicon.json"
        if candidate.exists():
            merged_terms.extend(load_lexicon_terms(candidate))
            loaded_from = str(candidate)
    if domain_terms:
        merged_terms.extend(domain_terms)

    dedup_terms: List[str] = []
    seen = set()
    for t in merged_terms:
        s = t.strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            dedup_terms.append(s)

    blocks: List[Dict[str, Any]] = []
    for blk in BASE_BLOCKS:
        copied = {
            "id": blk["id"],
            "title": blk["title"],
            "emotion": blk["emotion"],
            "duration_min": blk["duration_min"],
            "lines": list(blk["lines"]),
        }
        if blk["id"] == "B05" and dedup_terms:
            copied["lines"].extend(_inject_domain_terms(dedup_terms))
        blocks.append(copied)

    listening_block: Optional[Dict[str, Any]] = None
    if include_listening:
        listening_block = {
            "id": "L01",
            "title": "独立文件录制 · 00:00–02:00 放松闭口静听",
            "emotion": "自然松弛、嘴唇轻闭、正常眨眼与极轻微点头",
            "duration_min": 2.0,
            "instructions": [
                "强烈建议单独另开一个录制文件保存，方便入库时精准区分说话轨与静听轨。",
                "保持与说话时完全相同的机位、补光、距离与 OBS 码率（>= 4–6 Mbps）。",
                "全程嘴唇自然轻闭（不抿嘴、不嘟嘴、不吞咽做怪表情），眼神平视镜头约 90–120 秒。",
                "如期间不慎咳嗽或转头，只需继续安静看镜头多留 15 秒干净段落即可。",
            ],
        }

    speak_min = round(sum(b["duration_min"] for b in blocks), 1)
    listen_min = listening_block["duration_min"] if listening_block else 0.0
    total_min = round(speak_min + listen_min, 1)

    return {
        "ok": True,
        "creator_label": creator_label,
        "target_minutes": target_minutes,
        "speaking_minutes": speak_min,
        "listening_minutes": listen_min,
        "total_minutes": total_min,
        "lexicon_source": loaded_from,
        "domain_terms_injected": dedup_terms,
        "speaking_blocks": blocks,
        "listening_block": listening_block,
        "tips": [
            "说话中途卡壳不用停机重来：停顿 1 秒，整句重新自然念一遍即可，后期会干净剪掉。",
            "全程保持单麦距离稳定，避免中途换麦、拉近或大幅低头翻稿。",
            "念完后顺手拍一次手并停顿 2 秒，方便入库脚本做音画同步校验。",
        ],
    }


def render_cue_card_markdown(card: Dict[str, Any]) -> str:
    lines = [
        f"# 一鱼两吃定制提词卡 · {card['creator_label']}",
        "",
        f"- **总时长规划**：约 {card['total_minutes']} 分钟（说话 {card['speaking_minutes']} 分钟 + 闭口静听 {card['listening_minutes']} 分钟）",
    ]
    if card.get("lexicon_source"):
        lines.append(f"- **已关联词库**：`{card['lexicon_source']}`")
    if card["domain_terms_injected"]:
        lines.append(f"- **已注入行业专词**：{', '.join(card['domain_terms_injected'])}")
    lines.extend(["", "## 录制小贴士", ""])
    for tip in card["tips"]:
        lines.append(f"- {tip}")

    for blk in card["speaking_blocks"]:
        lines.extend([
            "",
            f"## {blk['id']} · {blk['title']}",
            "",
            f"> 语气提示：{blk['emotion']}",
            "",
        ])
        for sent in blk["lines"]:
            lines.append(f"- {sent}")

    if card.get("listening_block"):
        lb = card["listening_block"]
        lines.extend([
            "",
            f"## {lb['id']} · {lb['title']}",
            "",
            f"> 状态提示：{lb['emotion']}",
            "",
        ])
        for inst in lb["instructions"]:
            lines.append(f"- {inst}")

    return "\n".join(lines) + "\n"
