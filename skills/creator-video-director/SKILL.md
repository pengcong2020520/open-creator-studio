---
name: creator-video-director
description: profile 驱动的视频策划导演 Skill：读取 brand_visual.json、edit_grammar.json 与 style_dna.json，将锁定口播稿与 audio_manifest.json 转化为通过 5 大硬门禁的 TREATMENT.md、冻结 v1 契约 shotlist.json 与零外链单文件离线 HTML 审稿分镜板（支持双主题即时换肤与 review/auto 双模式）。
---

# `creator-video-director`（视频策划与分镜导演引擎）

本 Skill 读取 `creator-dna/v1` 中的视觉与剪辑语法，通过 `engines/video_director/director.sh` 确定性生成分镜方案、执行 5 大硬门禁校验并渲染离线 HTML 分镜审稿板（0 外链 CDN、0 付费 API）。

本页的 `./engines/…` 命令从仓库根目录运行。安装后，在创作目录用 `"<技能安装目录>/ocs" video_director` 替换脚本路径，保留其余参数。先加 `--help` 验证入口。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `plan` | 结合 `--profile`、`--script`（可选 `--audio-manifest`、`--cues`、`--title`）按创作者 DNA 显式声明的配置读取 `layout_grammar`、`card_surface_style`、`title_grammar`、`visual_authenticity_policy` 与 `bespoke_motion_policy`（未声明段不强塞默认审美），支持镜头级 `visual_medium`、`bespoke_motion_brief` 与 `asset_gap_list`（含 `ai_video_generation` 等类型），输出 `TREATMENT.md`、`shotlist.json` 与 `lint_report.json` |
| `validate` | 对 `shotlist.json` 执行 5 大基础硬门禁及创作者 DNA 显式声明的扩展校验（含 Opt-In 真实媒体占比、P0 资产缺口阻断、视觉介质多样性与非占位 `bespoke_motion_brief` 核验） |
| `storyboard` | 渲染动态换肤且适配语种的单文件离线 HTML 审稿分镜板（0 CDN 外链，字体与色板全部来自 DNA） |
| `asset-copyboard` | 导出通用零外链离线一键素材采集看板（HTML + 可选 Markdown，工具名称全部读取 `asset_gap_list[].tool_name`，双语文案来自 `presets/i18n/`，零硬编码工具品牌名） |
| `test` | 运行 `video_director` 回归单元测试 |

## 从规划到实证

规划只给出候选介质与待采集任务。传入配音清单时，按 `source_line` 关联拆拍，保留实际起点、停顿和尾垫。正式校验与剪辑、独立 QA 共用 `--asset-manifest`，示例见 [素材与评审契约](../../spec/creator-dna-v1/SPEC.md#素材与评审契约)。

启用 `bespoke_motion_policy` 时，跨镜复用同一生成静帧的路径或 ID 会报 `E_DUP_GENERATED_IMAGE`。允许重复的参考图须在对应镜头标明 `reusable_reference: true`。

## 标准执行流程

```bash
# 1. 生成分镜方案与策划案
./engines/video_director/director.sh plan \
  --profile ./my-profile \
  --script ./FINAL_SCRIPT.md \
  --audio-manifest ./voice_out/audio_manifest.json \
  --cues ./director_cues.json \
  --mode review \
  --out-dir ./director_out

# 2. 有采集任务时，先执行第 4 步并填写素材清单，再独立校验
./engines/video_director/director.sh validate \
  --shotlist ./director_out/shotlist.json \
  --asset-manifest ./director_out/assets.json \
  --profile ./my-profile

# 3. 导出动态换肤的离线 HTML 审稿分镜板
./engines/video_director/director.sh storyboard \
  --shotlist ./director_out/shotlist.json \
  --out ./director_out/storyboard.html

# 4. 如存在待采集真实素材缺口，导出通用离线一键采集看板
./engines/video_director/director.sh asset-copyboard \
  --shotlist ./director_out/shotlist.json \
  --profile ./my-profile \
  --out-html ./director_out/asset_copyboard.html \
  --out-md ./director_out/asset_copyboard.md

# 5. 自检测试
./engines/video_director/director.sh test
```
