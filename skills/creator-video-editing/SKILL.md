---
name: creator-video-editing
description: profile 驱动的自动化视频剪辑总装规划 Skill：永久精简字幕硬门禁、双主题 CSS/JSON 动效 Token（含下划线像素规则）、强视觉封面 160px 合规校验、同源带/无配乐 -11 LUFS 双版 ffmpeg 母带方案、24MB 防卡死 QA 抽帧计划与标准化多平台交付打包。
---

# `creator-video-editing`（视频剪辑总装与交付门禁引擎）

本 Skill 读取 `creator-dna/v1` 中的 `public/brand_visual.json`、`public/edit_grammar.json` 与 `public/channel_dna.json`，通过 `engines/video_editing/edit.sh` 提供全套确定性剪辑前检、总装指令与交付清单生成能力（纯 Python 标准库，0 外部付费 API）。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `subtitle-lint` | 精简字幕硬门禁（6–14 字/单行、口水垫话提醒、0 单字孤条、0 跨条断词、0 底部双字幕），产出 `.srt` 与 `subtitle_qa.json` |
| `theme-tokens` | 导出动态双主题 CSS/JSON 动效 Token、三画幅安全区与下划线像素规则（`bottom + 5..8px`） |
| `fx-plan` | 按作者 DNA 的 `motion_fx_profile` 与 `shotlist.json` 生成逐镜特效配方、比例预算核验与 BGM 能量档位 |
| `cover-audit` | 封面主体占比（`>=45%`）、零出镜约束、极简字数、160px 对比度与热词合规校验 |
| `master-plan` | 生成同源视频流（`-c:v copy`）带/无配乐 `-11 LUFS` 双版 `ffmpeg` 母带方案与 24MB 防卡死压缩拼图计划 |
| `package-delivery` | 输出 `delivery_manifest.json` 与分平台洁净发布文案 `publish_copy.md` |
| `test` | 运行 `video_editing` 回归单元测试 |

## 标准执行流程

```bash
# 1. 精简字幕门禁与 SRT 导出（原生兼容裸列表或 voice_tts 产出的 audio_manifest.json；可选 --auto-clean 自动删净口水词）
./engines/video_editing/edit.sh subtitle-lint \
  --input ./voice_out/audio_manifest.json \
  --profile ./my-profile \
  --auto-clean \
  --out-srt ./edit_out/concise.srt \
  --out-qa ./edit_out/subtitle_qa.json

# 2. 导出动态主题 Token
./engines/video_editing/edit.sh theme-tokens \
  --profile ./my-profile \
  --out-json ./edit_out/theme_tokens.json \
  --out-css ./edit_out/theme_tokens.css

# 2.5 按作者 DNA 生成逐镜动效/特效清单与比例预算校验
./engines/video_editing/edit.sh fx-plan \
  --profile ./my-profile \
  --shotlist ./director_out/shotlist.json \
  --out ./edit_out/fx_plan.json

# 3. 封面合规与 160px 盲测门禁
./engines/video_editing/edit.sh cover-audit \
  --spec ./cover_spec.json \
  --profile ./my-profile

# 4. 生成双版母带与 QA 抽帧计划
./engines/video_editing/edit.sh master-plan \
  --profile ./my-profile \
  --base-video ./main_16x9.mp4 \
  --voice-wav ./voice_out/main_voice.wav \
  --platform xiaohongshu \
  --out-dir ./edit_out/master

# 5. 生成标准化多平台交付清单
./engines/video_editing/edit.sh package-delivery \
  --profile ./my-profile \
  --title "AI 工作流实测" \
  --summary "三步复现完整自动化工作流" \
  --out-dir ./edit_out/delivery

# 6. 自检测试
./engines/video_editing/edit.sh test
```
