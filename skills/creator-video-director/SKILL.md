---
name: creator-video-director
description: profile 驱动的视频策划导演 Skill：读取 brand_visual.json、edit_grammar.json 与 style_dna.json，将锁定口播稿与 audio_manifest.json 转化为通过 5 大硬门禁的 TREATMENT.md、冻结 v1 契约 shotlist.json 与零外链单文件离线 HTML 审稿分镜板（支持双主题即时换肤与 review/auto 双模式）。
---

# `creator-video-director`（视频策划与分镜导演引擎）

本 Skill 读取 `creator-dna/v1` 中的视觉与剪辑语法，通过 `engines/video_director/director.sh` 确定性生成分镜方案、执行 5 大硬门禁校验并渲染离线 HTML 分镜审稿板（0 外链 CDN、0 付费 API）。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `plan` | 结合 `--profile`、`--script`（可选 `--audio-manifest`、`--cues`、`--title`）按创作者 DNA 显式声明的配置读取 `layout_grammar`、`card_surface_style` 与 `title_grammar`（未声明段不强塞默认审美），输出 `TREATMENT.md`、`shotlist.json` 与 `lint_report.json` |
| `validate` | 对 `shotlist.json` 执行 5 大基础硬门禁及创作者 DNA 显式声明的扩展校验（具体阈值以 DNA 为准） |
| `storyboard` | 渲染动态换肤且适配语种的单文件离线 HTML 审稿分镜板（0 CDN 外链，字体与色板全部来自 DNA） |
| `test` | 运行 `video_director` 回归单元测试 |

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

# 2. 独立执行 5 大硬门禁校验
./engines/video_director/director.sh validate \
  --shotlist ./director_out/shotlist.json \
  --profile ./my-profile

# 3. 导出动态换肤的离线 HTML 审稿分镜板
./engines/video_director/director.sh storyboard \
  --shotlist ./director_out/shotlist.json \
  --out ./director_out/storyboard.html

# 4. 自检测试
./engines/video_director/director.sh test
```
