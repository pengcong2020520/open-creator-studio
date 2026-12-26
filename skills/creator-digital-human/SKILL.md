---
name: creator-digital-human
description: DNA 驱动的轻量数字人规划、打包与质检 Skill（出镜配比、全屏开场时长、圆窗直径/坐标/淡出、推理引擎与 6 道硬门禁阈值均以创作者 DNA 与配置为准，文中具体数值与后端仅为参考示例）。
---

# `creator-digital-human`（克制数字人规划、打包与质检引擎）

本 Skill 读取 `public/edit_grammar.json` 与本地 `private/avatar/avatar_registry.json`（0 权重入仓、0 个人路径/哈希硬编码），通过 `engines/digital_human/avatar.sh` 执行规划、Colab Drive 持久化打包、6 道硬门禁验收与 `ffmpeg` 叠层命令生成。

本页的 `./engines/…` 命令从仓库根目录运行。安装后，在创作目录用 `"<技能安装目录>/ocs" digital_human` 替换脚本路径，保留其余参数。先加 `--help` 验证入口。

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
  --inputs-dir ./avatar_inputs \
  --drive-out-subdir avatar_runs \
  --out-dir ./avatar_pack

# 3. 从云端取回本次产物，按段补测后验收。以下示例检查 AV_01
./engines/digital_human/avatar.sh verify \
  --plan ./avatar_work/avatar_plan.json --profile ./my-profile \
  --audio ./avatar_inputs/audio/AV_01.wav --video ./rendered/AV_01.mp4 \
  --metrics ./avatar_qa_metrics.json \
  --round 1 \
  --out-feedback ./avatar_qa/repair_feedback.json

# 4. 若有圆窗，先预览多段叠层命令。去掉 --dry-run 后检查源文件，再执行返回的 command
./engines/digital_human/avatar.sh compose-overlay \
  --base-video ./main_16x9.mp4 --profile ./my-profile \
  --manifest ./rendered/artifacts_sha256.json \
  --out-mp4 ./final_with_avatar.mp4 --dry-run

# 5. 自检测试
./engines/digital_human/avatar.sh test
```

## 从打包到验收

1. 按计划中每个正时长、互不重叠的片段准备 `audio/<id>.wav` 和 `images/<id>_ref.png`。打包仅收入这些文件、计划、固定脚本与清单，总包不超过 25 MiB。权重、链接、保留名称或缺件会阻断。输入、输出目录必须分开。
2. 把 `inputs.tar` 放到 MyDrive 下指定子目录（示例为 `avatar_runs`）。省略 `--inputs-dir` 时只交付模板，需预存与计划、脚本一致的包并指定可信 `EXPECTED_TAR_SHA256`。无出镜段时跳过云端步骤，暂无静听渲染后端。
3. 在 Colab 设置实际推理适配器命令。全屏 `IT720_GENERATOR_CMD` 接收 `--image --audio --output --frame_num --max_frames_num`。圆窗 `MT15_GENERATOR_CMD` 接收 `--image --audio --output --fps --unet --gate-json`，须消费门控参数。通过 `CREATOR_UNET_PATH` 和 `CREATOR_UNET_SHA256` 指定独立存放的权重与可信摘要，也可在打包时传 `--drive-weight-candidates` 和 `--expected-unet-sha256`。只运行可信代码和权重。
4. 运行 Notebook 唯一的代码单元。逐段匹配视频、帧数、时长和元数据后，才在 `runs/<运行 ID>/` 发布 `artifacts_sha256.json`。所有阶段结束或出错均尝试刷盘、卸载、释放运行时。
5. 每段指标需包含 `segment_id`、`plan_sha256`、`audio_sha256`、`video_sha256`、`duration_delta_sec`，并补测 `iod_ratio`、`pause_mar_p95`、`silence_leaks`、`av_lag_frames`、`fps`、`height_px`。若档案启用了裁切或顺序要求，还要提交 `aspect_distortion`、`loudnorm_before_silence_gate`、`alphamerge_at_t0_before_setpts` 的实际证据。指标不能自行改阈值。
6. `compose-overlay` 从清单的 `segments` 读取相对路径 `clip_path`、起点 `t_start` 和 `duration_sec`，跳过由主轨处理的全屏开场。单段可改用 `--clip`、`--start-sec` 和 `--clip-duration-sec`。
