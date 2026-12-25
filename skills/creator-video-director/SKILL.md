---
name: creator-video-director
description: profile 驱动的视频策划导演 Skill：读取 brand_visual.json、edit_grammar.json 与 style_dna.json，将锁定口播稿与 audio_manifest.json 转化为通过 5 大硬门禁的 TREATMENT.md、冻结 v1 契约 shotlist.json 与零外链单文件离线 HTML 审稿分镜板（支持双主题即时换肤与 review/auto 双模式）。
---

# `creator-video-director`（视频策划与分镜导演引擎）

本 Skill 读取 `creator-dna/v1` 中的视觉与剪辑语法，通过 `engines/video_director/director.sh` 确定性生成分镜方案、执行 5 大硬门禁校验并渲染离线 HTML 分镜审稿板（0 外链 CDN、0 付费 API）。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `plan` | 结合 `--profile`、`--script`（可选 `--audio-manifest`、`--cues`、`--title`）读取 `layout_grammar`、`card_surface_style` 与 `title_grammar`，输出带分屏/缩放上限/闭环飞轮提示与 Skill 导览标签的 `TREATMENT.md`、`shotlist.json` 与 `lint_report.json` |
| `validate` | 对 `shotlist.json` 执行 5 大硬门禁及 v1.2 DNA 扩展校验（时间轴连续、0–3s 冷开场、防干晾静图与 `max_zoom_scale`、出镜预算、相关性/卡片字数/单字幕与短标题规范） |
| `storyboard` | 渲染动态换肤的单文件离线 HTML 审稿分镜板（0 CDN 外链） |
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
