---
name: creator-video-editing
description: profile 驱动的自动化视频剪辑总装规划 Skill：DNA 驱动精简字幕硬门禁、双主题 CSS/JSON 动效 Token、强视觉封面合规校验、同源带/无配乐双版 ffmpeg 母带方案、24MB 防卡死 QA 抽帧计划与标准化多平台交付打包（所有审美与数值门禁严格以创作者 DNA 配置为准，未声明的可选段默认跳过）。
---

# `creator-video-editing`（视频剪辑总装与交付门禁引擎）

本 Skill 读取 `creator-dna/v1` 中的 `public/brand_visual.json`、`public/edit_grammar.json` 与 `public/channel_dna.json`，通过 `engines/video_editing/edit.sh` 提供全套确定性剪辑前检、总装指令与交付清单生成能力（纯 Python 标准库，0 外部付费 API）。

本页的 `./engines/…` 命令从仓库根目录运行。安装后，在创作目录用 `"<技能安装目录>/ocs" video_editing` 替换脚本路径，保留其余参数。先加 `--help` 验证入口。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `subtitle-lint` | DNA 驱动字幕硬门禁（行长区间、口水垫话提醒、0 单字孤条、0 跨条断词、0 底部双字幕；未配置时按通用语义规则校验），产出 `.srt` 与 `subtitle_qa.json` |
| `theme-tokens` | 导出动态双主题 CSS/JSON 动效 Token（含可选 `card_surface_style`、`layout_grammar`、`vertical_subtitle_policy`、`audio_playback_distinction`，以创作者 DNA 配置为准）、画幅安全区与下划线像素规则 |
| `audit-source-gates` | DNA 驱动源码静态视觉门禁（Opt-In by Presence）：仅强制校验创作者 DNA 显式声明的 `card_surface_style`、`layout_grammar`、`BeforeAfterSlider` 规则，传入可选 `--shotlist` 时同步运行 `real_media_and_variety_gate`，未声明项标注 `skipped: true` |
| `real-media-gate` | DNA 驱动的 Opt-In 真实媒体与视觉介质多样性门禁（`real_media_and_variety_gate`）：按 DNA 显式声明的 `visual_authenticity_policy` / `bespoke_motion_policy` 核查真实媒体占比、单一模板上限、连续同介质上限、`bespoke_motion_brief` 完备性及未履行 P0 素材缺口阻断 |
| `fx-plan` | 按作者 DNA 的 `motion_fx_profile` 与 `shotlist.json` 生成逐镜特效配方、比例预算核验、安全区坐标盒与可选 `--shotcraft-lib` 外部配方卡匹配；当 DNA 开启 `block_render_on_unfulfilled_p0_gaps=true` 且存在未履行 P0 素材缺口时 Fail-Fast 阻断 |
| `fx-generate` | 真实生成带透明通道的 RGBA `.mov` 动效叠层片段与可选本地合成音效 WAV（支持 `native` 默认后端与 `remotion-shotcraft` 只读适配器） |
| `fx-insert` | 使用 `ffmpeg` `filter_complex` 将已渲染透明动效片段与可选音效按时间戳真实叠入底片时间轴，并校验安全区与时长偏差 |
| `cover-audit` | 按创作者 DNA 的 `cover_grammar` 与可选 `cover_policy` 校验封面主体占比、对比度、标题字数/层级与热词合规（具体阈值以 DNA 为准） |
| `master-plan` | 从原始配音分别规划母带。若 `publish_defaults.dual_bgm_export` 显式为 `false`，只规划带配乐版。开启 P0 阻断时必须提供分镜和已落实的证据 |
| `verify-master` | 复测编码后的音视频时长、真峰值和带页码的拼图清单，失败返回非零 |
| `package-delivery` | 输出 `delivery_manifest.json` 与分平台洁净发布文案 `publish_copy.md` |
| `test` | 运行 `video_editing` 回归单元测试 |

## 证据与预算

- 字幕需要非空正文和递增、不重叠的起止时间。正式剪辑使用导演校验时的同一份素材清单。未开启相关规则且无清单时可省略 `--asset-manifest`。
- `fx-plan` 返回每镜帧数和 `render_budget.batches`。为规划与生成指定相同的宽、高和帧率。多批时每次传 `--batch-index N`（从 1 开始）或 `--resume` 完成下一批。沿用同一输出目录，直到 `fx_manifest.json` 的 `complete` 为真。替换输入后使用新目录。插入前会复查 SHA-256、透明通道、帧数和缩放后的安全区。
- 交付清单将发布提示与可复制正文分离。要求独立洁净素材的平台可用 `--dedicated-assets` 传入平台名到文件路径列表的 JSON 映射。缺件时 `ready_for_delivery` 保持为假。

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

# 2.4 Opt-In 真实媒体实证与去单一模板门禁（未在 DNA 声明时自动 skipped）
./engines/video_editing/edit.sh real-media-gate \
  --profile ./my-profile \
  --shotlist ./director_out/shotlist.json \
  --asset-manifest ./director_out/assets.json \
  --out ./edit_out/real_media_gate.json

# 2.5 按作者 DNA 生成逐镜动效/特效清单（支持可选 --shotcraft-lib 兼容 video-shotcraft 镜头配方库）
./engines/video_editing/edit.sh fx-plan \
  --profile ./my-profile \
  --shotlist ./director_out/shotlist.json \
  --asset-manifest ./director_out/assets.json \
  --shotcraft-lib /path/to/video-shotcraft/gallery/api/library.json \
  --out ./edit_out/fx_plan.json

# 2.6 真实生成透明 RGBA 动效片段与可选轻柔音效（默认 native 纯标准库+ffmpeg）
# 注：--backend remotion-shotcraft 仅只读解析外部库并生成 remotion_fx_props.json 与 npx remotion render 命令清单，不自动执行 Node 渲染（可配合 --fallback-native 显式回落 native）
./engines/video_editing/edit.sh fx-generate \
  --profile ./my-profile \
  --fx-plan ./edit_out/fx_plan.json \
  --out-dir ./edit_out/fx_assets \
  --backend native \
  --render-sfx

# 2.7 将透明动效与音效按时间戳真实插进底片时间轴
./engines/video_editing/edit.sh fx-insert \
  --base-video ./main_16x9.mp4 \
  --fx-manifest ./edit_out/fx_assets/fx_manifest.json \
  --out-video ./edit_out/main_with_fx.mp4 \
  --out-report ./edit_out/fx_insert_report.json \
  --mix-sfx \
  --profile ./my-profile

# 3. 封面合规与 160px 盲测门禁
./engines/video_editing/edit.sh cover-audit \
  --spec ./cover_spec.json \
  --profile ./my-profile

# 4. 按档案生成母带与 QA 抽帧计划
./engines/video_editing/edit.sh master-plan \
  --profile ./my-profile \
  --shotlist ./director_out/shotlist.json \
  --asset-manifest ./director_out/assets.json \
  --base-video ./main_16x9.mp4 \
  --bgm-wav ./music.wav \
  --voice-wav ./voice_out/main_voice.wav \
  --platform xiaohongshu \
  --out-dir ./edit_out/master

# 检查并执行 master_plan.json 中已生成的母带及拼图命令，再复测编码结果
./engines/video_editing/edit.sh verify-master --plan ./edit_out/master/master_plan.json

# 5. 生成标准化多平台交付清单
./engines/video_editing/edit.sh package-delivery \
  --profile ./my-profile \
  --master-plan ./edit_out/master/master_plan.json \
  --title "AI 工作流实测" \
  --summary "三步复现完整自动化工作流" \
  --out-dir ./edit_out/delivery

# 6. 自检测试
./engines/video_editing/edit.sh test
```
