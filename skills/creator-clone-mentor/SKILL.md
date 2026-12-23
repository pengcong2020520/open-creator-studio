---
name: creator-clone-mentor
description: 带跑「一鱼两吃」专属声音与轻量数字人素材录制、行业专词与词库提词卡定制、真实频谱与容器自动体检及白话返工单、以及防丢机 Google Drive 持久化 Colab 训练（Qwen3-TTS + MuseTalk 1.5 + 可选 InfiniteTalk 14B 720P 单 chunk 开场）与验收报告的教练 Skill。
---

# `creator-clone-mentor`（克隆训练教父）

本 Skill 封装经实战验证的声音克隆与数字人工程标准，采用 **宿主 Agent 引导 + 纯 Python 确定性工具链** 架构（`engines/clone_mentor/mentor.sh`），帮助创作者一次录制同时满足语音与轻量出镜素材需求。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `guide` | 生成 L0 / L1 / L2 三档开拍前硬检查单与存量视频免重录指引 |
| `cue-card` | 定制 15 分钟「一鱼两吃」提词卡（支持 `--profile` / `--lexicon` 读取 `voice_lexicon.json` 与 `--domain-terms` 注入） |
| `audit` | 体检指标 JSON、16/24/32-bit PCM WAV（纯 Python FFT 真实带宽与频谱倾斜极差）或视频容器（明确标注 `PARTIAL_CONTAINER_PASS` 待补测项） |
| `pack-train` | 生成真实可运行的 Google Drive 持久化 Colab 训练 Notebook（`tts` / `avatar` / `both`，含安全解压、PyTorch 2.6+ 兼容、显存探测降档、原子同步与 `finally` 刷盘退卡） |
| `eval-report` | 生成必填项完整校验的训练验收评估报告（JSON / Markdown） |
| `test` | 运行 `clone_mentor` 回归单元测试 |

## 三档门槛选择

- **L0（零训练起步）**：纯本机运行，直接用实录原声或存量视频跑通剪辑与发布闭环。
- **L1（标准 L4 单卡）**：15 分钟「一鱼两吃」同场采集 → `Qwen3-TTS 1.7B` 纯单场声音微调 + `MuseTalk 1.5` 双轨圆窗微调（`d=252px`，`fixed_closed_ref` + Whisper `-35 dBFS` 静音特征门控 + `-1f` 提前量）。
- **L2（旗舰 80GB）**：在 L1 基础上增加 `InfiniteTalk 14B 720P` 单 chunk 全屏开场（2–3 秒，上限 `<= 3.5s`，推理侧静音尾补零至 `87f > 81f` 后裁回原长重封原音）。

## 标准执行流程

### 1. 生成开拍前硬检查单（`guide`）

```bash
./engines/clone_mentor/mentor.sh guide --tier L1 --format md
# 如仅看新录制清单可加 --no-reuse-guide
```

先帮用户逐项核对：正面柔光/白天窗光、OBS `CBR >= 6–8 Mbps`（或 `CQP 16–18`）、单麦恒定距离 15–20 cm、15 秒试音亮暗一致、说话轨与闭口静听轨分开录制，以及存量视频免重录筛选条件。

### 2. 定制 15 分钟「一鱼两吃」提词卡（`cue-card`）

可直接关联创作者档案中的 `public/voice_lexicon.json`，再叠加当期行业专词：

```bash
./engines/clone_mentor/mentor.sh cue-card \
  --profile ./my-profile \
  --domain-terms "Workflow,Kubernetes,Benchmark,RAG" \
  --creator-label "我的频道" \
  --format md \
  --out ./my-profile/private/voice/cue_card.md
# 也可显式传入 --lexicon /path/to/voice_lexicon.json 或 --no-listening
```

### 3. 自动素材体检与白话返工单（`audit`）

支持指标 JSON、16/24/32-bit PCM WAV（自动选取 RMS 最大主通道，实测 FFT 95% 滚降带宽与分段斜率极差）及视频容器（存在 `ffprobe` 时）：

```bash
./engines/clone_mentor/mentor.sh audit --input ./sample_metrics.json --mode auto
./engines/clone_mentor/mentor.sh audit --input ./take1.wav --mode wav
./engines/clone_mentor/mentor.sh audit --input ./listen_take.mp4 --mode video --listening
```

遇 `FAIL` 或 `WARN` 时，按返回的中文 `rework_actions_cn` 指导调光、调增益、锁 OBS 码率或校准音画同步；视频容器仅检查基础参数时返回 `PARTIAL_CONTAINER_PASS` 并列出 `unmeasured_checks` 提醒补测清晰度与同步。

### 4. 生成防丢机 Colab 训练 Notebook（`pack-train`）

产物全程原子写入 Google Drive 并登记 `artifacts_sha256.json`，`finally` 块自动核验 SHA-256、刷盘卸载并释放 GPU（如调试时需保留会话可加 `--no-auto-unassign`）：

```bash
./engines/clone_mentor/mentor.sh pack-train \
  --out ./train_creator_colab.ipynb \
  --mode both \
  --gpu A100-80G \
  --archive-name creator_dataset.tar \
  --expected-sha256 REPLACE_WITH_DATASET_SHA256 \
  --drive-subdir open_creator_studio_runs \
  --silent-ratio 0.125
```

（`--mode` 亦兼容 `tts` / `avatar` / `both` / `tts_qwen3` / `dh_musetalk15`。）

### 5. 训练后验收评估与自检（`eval-report` / `test`）

```bash
./engines/clone_mentor/mentor.sh eval-report --input ./eval_metrics.json --format md
./engines/clone_mentor/mentor.sh test
```

核验必填核心指标集合（缺失或 `None` 自动判 `HOLD_NEEDS_FIX`），全部通过后再将权重指针登记至本地 `private/voice/` 或 `private/avatar/`。
