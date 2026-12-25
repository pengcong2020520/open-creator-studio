---
name: creator-digital-human
description: DNA 驱动的轻量数字人规划、打包与质检 Skill（出镜配比、全屏开场时长、圆窗直径/坐标/淡出、推理引擎与 6 道硬门禁阈值均以创作者 DNA 与配置为准，文中具体数值与后端仅为参考示例）。
---

# `creator-digital-human`（克制数字人规划、打包与质检引擎）

本 Skill 读取 `public/edit_grammar.json` 与本地 `private/avatar/avatar_registry.json`（0 权重入仓、0 个人路径/哈希硬编码），通过 `engines/digital_human/avatar.sh` 执行规划、Colab Drive 持久化打包、6 道硬门禁验收与 `ffmpeg` 叠层命令生成。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `plan` | 按 `edit_grammar.avatar_policy` 与可选 `avatar_crop_policy` 规划出镜方案（`none` 模式拦截任何出镜；具体配比、开场上限与单段帧数均以 DNA 与配置为准），输出 `avatar_plan.json` |
| `pack` | 产出 0 权重 `remote/` 四件套与 AST 全检通过的云盘持久化 Colab Notebook（`finally` 刷盘退卡，0 `files.download(`，支持自定义 `--drive-out-subdir` 与后端参数） |
| `verify` | 执行 6 道硬门禁及可选 1:1 裁切零变形 / `loudnorm_before_silence_gate` 校验（阈值可由 profile/配置注入），生成熔断 `repair_feedback.json` |
| `compose-overlay` | 生成确定性 `ffmpeg` 圆窗叠层命令与滤镜图（圆窗直径、坐标与淡出时长默认读取 DNA `avatar_policy`，支持 CLI 显式覆写；按 `avatar_crop_policy` 执行人脸居中 1:1 裁切与 `alphamerge` 先于 `setpts` 合成） |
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
