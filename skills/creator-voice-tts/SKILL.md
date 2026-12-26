---
name: creator-voice-tts
description: 底座可配置的本地语音工程闭环 Skill（参考默认 Qwen3-TTS，可通过 voice_config.json 替换为任意兼容本地 TTS 后端）：零导演标记校验、边界保护词库替换、多语种发声单元计速、超速防误提速锁、真实房声尾气口修补、等功率交叉淡化拼接与纯标准库音频质检门禁，参数以创作者 DNA 为准。
---

# `creator-voice-tts`（本地语音合成工程引擎）

本 Skill 读取 `creator-dna/v1` 中的 `public/voice_lexicon.json`、`public/style_dna.json` 与本地 `private/voice/voice_config.json`，通过 `engines/voice_tts/voice.sh` 固化 `v2.6` 全套稳态长音频工程门禁（纯 Python 标准库，0 外部付费 API）。

本页的 `./engines/…` 命令从仓库根目录运行。安装后，在创作目录用 `"<技能安装目录>/ocs" voice_tts` 替换脚本路径，保留其余参数。先加 `--help` 验证入口。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `normalize` | 强断言 0 残留 `【...】`、边界保护词库替换、按 v2.6 中英混合 `spoken_unit_len` 切拍生成 `tts_plan.json` |
| `pace-plan` | 生成含 **超速防误提速锁** 的 `pace_plan.json`，并提供 `check_sentence_break_pause` 句间物理停顿校验（仅当 DNA 显式声明 `expression_guardrails.sentence_break_pause_min_ms` 或显式传参时启用，未声明时标注 `skipped: true`） |
| `stitch` | 纯 Python PCM WAV 真实房声尾气口修补 + 等功率交叉淡化 + 输出 `audio_manifest.json`（配套 `verify_untouched_beats_sha256` 增量单拍重配位级防漂移工具） |
| `audit` | 纯标准库质检门禁（0 削波、0 热尾、0 死静音尾、FFT 频谱倾斜跨度、语速极差与相邻跳变；阈值可通过配置文件自定义） |
| `render-cmd` | 读取 `private/voice/voice_config.json` 与 `brand_visual.bgm_profile` 生成可复现本地语音合成命令（参考默认 Qwen3-TTS，支持 `--tier L0/L1/L2` 与 `--dry-run-wav`，所有模型与响度参数均以配置/DNA 为准） |
| `test` | 运行 `voice_tts` 回归单元测试 |

## 标准执行流程

```bash
# 1. 规范化纯口播文本（先由 creator-script-style strip-cues 产出）
./engines/voice_tts/voice.sh normalize \
  --script ./spoken_clean.txt \
  --profile ./my-profile \
  --out ./voice_out/tts_plan.json

# 2. 生成含超速防误提速锁的节奏计划
./engines/voice_tts/voice.sh pace-plan \
  --plan ./voice_out/tts_plan.json \
  --out ./voice_out/pace_plan.json

# 3. 生成本地 Qwen3-TTS 合成命令（L0 免训练 / L1-L2 微调权重）
./engines/voice_tts/voice.sh render-cmd \
  --plan ./voice_out/tts_plan.json \
  --out-dir ./voice_out/beats \
  --tier L0 \
  --profile ./my-profile

# 按计划顺序提供全部拍，文件名须匹配拍 ID。自定义文件名时用 --beat-ids 按序配对。
# 4. 真实房声尾气口修补 + 等功率交叉淡化拼接（传入 --plan 自动回填每拍文本与默认间隔）
./engines/voice_tts/voice.sh stitch \
  --wavs ./voice_out/beats/B*.wav \
  --plan ./voice_out/tts_plan.json \
  --out-wav ./voice_out/main_voice.wav \
  --out-manifest ./voice_out/audio_manifest.json

# 5. 启用句间停顿规则时，用同一次拼接的清单复测。规划、拼接或审核失败均返回非零退出码。
./engines/voice_tts/voice.sh audit \
  --wav ./voice_out/main_voice.wav \
  --pace-plan ./voice_out/pace_plan.json \
  --manifest ./voice_out/audio_manifest.json

./engines/voice_tts/voice.sh test
```
