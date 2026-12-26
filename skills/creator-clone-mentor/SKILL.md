---
name: creator-clone-mentor
description: 带跑「一鱼两吃」专属声音与轻量数字人素材录制、多语种与 DNA 联动提词卡定制、真实频谱与容器自动体检及返工单、以及可配置配方（参考默认 Qwen3-TTS + MuseTalk 1.5 + 可选全屏单段引擎）的云盘持久化训练与验收报告教练 Skill。
---

# `creator-clone-mentor`（克隆训练教父）

本 Skill 封装经实战验证的声音克隆与数字人工程标准，采用 **宿主 Agent 引导 + 纯 Python 确定性工具链** 架构（`engines/clone_mentor/mentor.sh`），帮助创作者一次录制同时满足语音与轻量出镜素材需求。

本页的 `./engines/…` 命令从仓库根目录运行。安装后，在创作目录用 `"<技能安装目录>/ocs" clone_mentor` 替换脚本路径，保留其余参数。先加 `--help` 验证入口。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `guide` | 生成 L0 / L1 / L2 三档开拍前硬检查单与存量视频免重录指引 |
| `cue-card` | 定制 15 分钟「一鱼两吃」提词卡（支持 `--profile` / `--lexicon` 读取 `voice_lexicon.json` 与 `--domain-terms` 注入） |
| `audit` | 体检指标 JSON、16/24/32-bit PCM WAV（纯 Python FFT 真实带宽与频谱倾斜极差）或视频容器（明确标注 `PARTIAL_CONTAINER_PASS` 待补测项） |
| `pack-train` | 生成真实可运行的 Google Drive 持久化 Colab 训练 Notebook（`tts` / `avatar` / `both`，含安全解压、PyTorch 2.6+ 兼容、显存探测降档、原子同步与 `finally` 刷盘退卡） |
| `eval-report` | 生成必填项完整校验的训练验收评估报告（JSON / Markdown） |
| `test` | 运行 `clone_mentor` 回归单元测试 |

## 三档门槛选择（以下底座与数值为参考示例，以创作者 DNA 与 `--recipe` / `--thresholds-json` 配置为准）

- **L0（零训练起步）**：纯本机运行，直接用实录原声或存量视频跑通剪辑与发布闭环。
- **L1（标准单卡档，参考 24GB GPU）**：约 15 分钟「一鱼两吃」同场采集 → 单场声音微调 + 双轨圆窗微调（默认配方见 `templates/train_recipes.json`，可自由替换为兼容底座）。
- **L2（旗舰全模态档，参考 80GB GPU）**：在 L1 基础上增加高清晰单段全屏开场（具体开场时长与出镜比以创作者 DNA `avatar_policy` 为准）。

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

对指标 JSON 也可传 `--listening`，该参数优先于 `digital_human.is_listening_clip: false`。静听片缺少 `listen_mar_in_max` 时，已测项目通过也只返回 `PARTIAL_LISTENING_AUDIT`，需要补测。

### 4. 生成防丢机 Colab 训练 Notebook（`pack-train`）

从可信来源获取数据集摘要，替换下方占位值。每次执行使用独立工作目录与 Drive 下的 `runs/<运行 ID>/`。训练结束后核对检查点与 `artifacts_sha256.json`。所有阶段在同一执行单元中，异常也会分别尝试刷盘、卸载、释放 GPU。调试时可加 `--no-auto-unassign`。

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

#### 数据和训练入口

- 仅使用可信归档与适配器。按 `engines/clone_mentor/templates/train_recipes.json` 的相对位置准备脚本。TTS 需要 `tts_manifest.jsonl` 及 `tts_manifest_stats.json` 中的 `total_speech_sec`、`tilt_span_db`、`single_mic_session`、`bandwidth_hz`、`valley_silence_ms`。数字人需要 `avatar_manifest_stats.json` 中的 `silent_closed_ratio`、`av_lag_frames`、`mouth_lap_med`。
- 入口须支持 Notebook 传入的训练参数、`--run_id --stage --dataset_sha256 --recipe_json --result_json`。按生效配方执行，数字人第二阶段须消费 `--init_checkpoint`。原生脚本缺少这些接口时需配套适配器，不能忽略不支持的参数。
- 入口在 `--result_json` 路径写入对象，包含本轮 `run_id`、`stage`、`dataset_sha256`、`recipe_sha256`、正整数 `step`、本阶段目录内的 `checkpoint` 文件名和 `checkpoint_sha256`。第二阶段还需附上输入权重的 `initial_sha256`。摘要以对应文件原始字节计算。示例见 `tests/test_avatar_training.py`。

### 5. 训练后验收评估与自检（`eval-report` / `test`）

```bash
./engines/clone_mentor/mentor.sh eval-report --mode both --input ./eval_metrics.json --format md
./engines/clone_mentor/mentor.sh test
```

按 `--mode tts|avatar|both` 和输入声明检查 `tts`、`digital_human` 分组。显式提交的组必须完整且数值合法。核验必填核心指标集合（缺失或 `None` 自动判 `HOLD_NEEDS_FIX`），全部通过后再将权重指针登记至本地 `private/voice/` 或 `private/avatar/`。
