---
name: creator-digital-human
description: 基于 v2.3 实证标准的克制出镜数字人 Skill（~10% 配比、2–3s 单 chunk 尾补零至 87f、左下 d=252px 黄金圆窗、fixed_closed_ref + Whisper -35 dBFS 静音特征门控 + -1f 提前量、6 道硬门禁与 3 轮返修熔断）。
---

# `creator-digital-human`（克制数字人规划、打包与质检引擎）

本 Skill 读取 `public/edit_grammar.json` 与本地 `private/avatar/avatar_registry.json`（0 权重入仓、0 个人路径/哈希硬编码），通过 `engines/digital_human/avatar.sh` 执行规划、Colab Drive 持久化打包、6 道硬门禁验收与 `ffmpeg` 叠层命令生成。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `plan` | 按 `edit_grammar.avatar_policy` 与 `avatar_crop_policy` 规划 ~10% 克制出镜（`none` 模式拦截任何出镜；`hybrid_restrained` 锁 `full_open <= 3.5s` 与 `87f` 补零），输出 `avatar_plan.json` |
| `pack` | 产出 0 权重 `remote/` 四件套与 AST 全检通过的 Google Drive 持久化 Colab Notebook（`finally` 刷盘退卡，0 `files.download(`） |
| `verify` | 执行 6 道硬门禁（音频 SHA/时长、`iod/252 ∈ [0.16, 0.21]`、停顿 MAR `<=0.12`、0 泄露、AV 同步 0 帧、分辨率/帧率）及可选 1:1 裁切零变形 / `loudnorm_before_silence_gate` 校验，生成 3 轮熔断 `repair_feedback.json` |
| `compose-overlay` | 生成确定性 `ffmpeg` 圆窗叠层命令与滤镜图（按 `avatar_crop_policy` 强制非 1:1 源片人脸居中 1:1 正方裁切、`aspect_distortion` 断言、`alphamerge` 在 `t=0` 先于 `setpts` 执行与 `0.24s` 利落淡出） |
| `test` | 运行 `digital_human` 回归单元测试 |

## 标准执行流程

```bash
# 1. 生成出镜规划 avatar_plan.json
./engines/digital_human/avatar.sh plan \
  --profile ./my-profile \
  --total-duration-sec 180 \
  --shotlist ./director_out/shotlist.json \
  --out ./avatar_work/avatar_plan.json

# 2. 打包 0 权重 remote 脚本与 Colab Notebook
./engines/digital_human/avatar.sh pack \
  --plan ./avatar_work/avatar_plan.json \
  --out-dir ./avatar_pack

# 3. 对回传渲染指标运行 6 道硬门禁
./engines/digital_human/avatar.sh verify \
  --metrics ./avatar_qa_metrics.json \
  --round 1 \
  --out-feedback ./avatar_qa/repair_feedback.json

# 4. 生成 ffmpeg 叠层命令（--clip 指定单段视频，或 --manifest 指定 avatar_manifest.json；--dry-run 仅输出命令与滤镜图）
./engines/digital_human/avatar.sh compose-overlay \
  --base-video ./main_16x9.mp4 \
  --clip ./avatar_clip.mp4 \
  --clip-duration-sec 5.0 \
  --out-mp4 ./final_with_avatar.mp4 \
  --dry-run

# 5. 自检测试
./engines/digital_human/avatar.sh test
```
