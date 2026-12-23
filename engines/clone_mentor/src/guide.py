"""Preflight recording & shooting checklist generator (L0 / L1 / L2 tiers)."""
from __future__ import annotations

from typing import Any, Dict, List

TIERS: Dict[str, Dict[str, Any]] = {
    "L0": {
        "name": "L0 零训练起步档",
        "gpu_required": "无（纯本机即可）",
        "estimated_time": "0 分钟训练",
        "best_for": "先跑通选题、口播稿、实录/录屏剪辑与发布闭环的新手创作者",
        "pipeline": "真人原声实录或现有语音方案 + 录屏/动效全画幅主视觉（0 出镜或真人实拍片段）",
        "checklist": [
            {"category": "收音基础", "item": "固定单支麦克风与口距（约 15–20 cm），关闭自动增益与重度降噪"},
            {"category": "画面基础", "item": "若需出镜直接使用白天自然窗光或正面柔光，OBS 1080p CBR >= 6–8 Mbps"},
            {"category": "存量复用", "item": "可先盘点已有高清口播原片，挑出无遮挡、无背景音乐的干净段落直接复用"},
        ],
    },
    "L1": {
        "name": "L1 标准克隆档（Colab L4 单卡）",
        "gpu_required": "Colab L4 24GB（单卡低成本）",
        "estimated_time": "录制 15 分钟 + 云端约 20–40 分钟",
        "best_for": "需要稳定专属声音克隆 + 左下角 d=252px 圆窗轻量出镜（~8%–10%）的日更/周更创作者",
        "pipeline": "Qwen3-TTS 1.7B 纯单场微调 + MuseTalk 1.5 双轨圆窗微调（fixed_closed_ref + -35 dBFS 静音门控 + -1f 提前量）",
        "checklist": [
            {"category": "一鱼两吃采集", "item": "同场一次性录 12–15 分钟高覆盖中英混读说话素材，另录独立 2 分钟放松闭口静听素材（勿混在同一未标注时间段）"},
            {"category": "音频硬规范", "item": "48 kHz / 24-bit 或 16-bit PCM 单麦直录，全程零削波，保持同麦恒定距离（确保单场高频比极差 tilt_span <= 8 dB）"},
            {"category": "15 秒试音", "item": "正式开录前先录 15 秒试音，核对 4–8 kHz 明亮度与参考音一致、无明显闷暗或空调轰鸣"},
            {"category": "光照与对焦", "item": "优先白天自然窗光或正面柔光灯补光，避免昏暗顶灯直射与镜片强烈紫光反射（目标 face_lap >= 35, mouth_lap >= 6.4）"},
            {"category": "OBS 编码", "item": "关闭低码率自动 VBR，改为 CBR >= 6–8 Mbps 或 CQP 16–18，1080p 25/30/60fps（静态静听也不得低于 4 Mbps）"},
            {"category": "构图与姿态", "item": "头肩完整入画（为圆窗保留 76.5%–90% 垂直高度），正对镜头微自然点头，严禁手部遮嘴或大幅转头"},
            {"category": "音画同步", "item": "开录前拍手 1 次或做 onset 校准，入库前自动检测并归零至 av_lag_frames == 0"},
        ],
    },
    "L2": {
        "name": "L2 旗舰全模态档（Colab 80GB）",
        "gpu_required": "Colab A100-80GB / 高显存卡（仅单 chunk 开场需要）",
        "estimated_time": "录制 15 分钟 + 双轨训练 + 开场 2–3s 单段推理",
        "best_for": "希望保留 ~10% 克制出镜：开头 2–3s 全屏高清晰开场 + 中途左下角 d=252px 圆窗",
        "pipeline": "L1 全套 + InfiniteTalk 14B 720P 单 chunk 全屏开场（尾补零至 87f > 81f 后裁回原长重封原音）",
        "checklist": [
            {"category": "继承 L1 全项", "item": "必须满足 L1 的单麦、补光、OBS >= 6–8 Mbps、闭口静听分文件与 0 帧音画滞后标准"},
            {"category": "开场参考底图", "item": "单独留存 1 张自然放松、眼神直视镜头、光线均匀、背景整洁的高清正面头肩帧（人脸高度约占 32%–40%）"},
            {"category": "单 chunk 克制时长", "item": "全屏开场控制在 2.0–3.0s（硬上限 <= 3.5s），推理侧自动静音尾补零至 87f 稳过单段门限后裁回原长"},
            {"category": "闭口静听策略", "item": "默认关闭闭口静听数字人（silent_listen_enabled=false），确有原音对比镜头时优先直切真实闭口静听素材"},
            {"category": "云端持久化", "item": "全程通过 Google Drive 挂载读写与 SHA-256 校验，任务结束自动 os.sync() + flush_and_unmount() + 退卡释放"},
        ],
    },
}

EXISTING_VIDEO_REUSE_GUIDE: List[str] = [
    "筛选条件：分辨率 >= 1080p、单人正脸无遮挡、无背景配乐、无他人串音、单场录音设备一致。",
    "时长建议：纯净有效说话段累计 12–18 分钟即可（同声场高纯净语料远胜 50 分钟混杂大杂烩）。",
    "避坑检查：入库前先跑 clone_mentor audit，若发现低码率发软、严重闷暗混拼或音画滞后超过 1 帧，再决定是否局部补录。",
    "静音分离：旧视频通常缺乏干净闭口静听段，建议单独补录 90–120 秒自然放松闭口看镜头画面即可复用。",
]


def build_guide(tier: str = "L1", include_reuse_guide: bool = True) -> Dict[str, Any]:
    key = tier.upper()
    if key not in TIERS:
        raise ValueError(f"Unsupported tier '{tier}'. Choose from: {sorted(TIERS.keys())}")
    info = TIERS[key]
    return {
        "ok": True,
        "tier": key,
        "name": info["name"],
        "gpu_required": info["gpu_required"],
        "estimated_time": info["estimated_time"],
        "best_for": info["best_for"],
        "pipeline": info["pipeline"],
        "checklist": info["checklist"],
        "existing_video_reuse_guide": EXISTING_VIDEO_REUSE_GUIDE if include_reuse_guide else [],
        "core_rules": [
            "单场同麦优先：宁用 12 分钟同场纯净语料，不混拼多场不同明暗麦克风（tilt_span <= 8 dB）。",
            "OBS 硬码率：1080p 录制关闭低码率自动 VBR，锁定 CBR >= 6–8 Mbps（静态静听 >= 4 Mbps）。",
            "双文件分开录：说话轨与闭口静听轨分开保存并明确命名，入库前用脚本实测时间轴与 0 帧音画滞后。",
            "先试音再开拍：正式开录前做 15 秒试音与试拍，通过 audit 后再完成完整 15 分钟录制。",
        ],
    }


def render_guide_markdown(guide: Dict[str, Any]) -> str:
    lines = [
        f"# 录制与克隆准备检查单 · {guide['name']}",
        "",
        f"- **推荐算力**：{guide['gpu_required']}",
        f"- **预计耗时**：{guide['estimated_time']}",
        f"- **适用场景**：{guide['best_for']}",
        f"- **推荐管线**：{guide['pipeline']}",
        "",
        "## 开拍前硬检查项",
        "",
    ]
    for item in guide["checklist"]:
        lines.append(f"- [ ] **[{item['category']}]** {item['item']}")
    lines.extend(["", "## 核心工程准则", ""])
    for rule in guide["core_rules"]:
        lines.append(f"- {rule}")
    if guide.get("existing_video_reuse_guide"):
        lines.extend(["", "## 存量视频免重录筛选指南", ""])
        for tip in guide["existing_video_reuse_guide"]:
            lines.append(f"- {tip}")
    return "\n".join(lines) + "\n"
