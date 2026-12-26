# Open Creator Studio

[![CI](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[English](./README_EN.md) · [开放标准 `creator-dna/v1`](./spec/creator-dna-v1/SPEC.md) · [总体设计](./docs/MASTER_PLAN.md) · [贡献指南](./CONTRIBUTING.md)

这是一套**面向创作者的开源自媒体创作 Skill 套件**——不强绑付费接口、不内置平台爬虫、公私数据严格分层。把它装进 Claude Code、Codex、Antigravity、Pi 或 OpenCode 后，只需一份个人风格档案，就能联动 **3 位上手与进化教练 + 6 步日常生产流水线 + 1 位贯穿全程的独立质检（共 10 个模块）**，让工作流在日常使用中越跑越像你自己。

- **内循环**：平时的改稿意见与偏好反馈会沉淀回个人风格档案，支持区分临时指令与长期偏好，并可随时快照回滚。
- **外循环**：结合你自己提供的线上数据与复盘结果提炼爆款规律，反哺下一期选题、写稿和剪辑节奏。

## 架构全景图

![全链路架构全景图](docs/assets/architecture.svg)

## 从一份中性档案开始

在 macOS 或 Linux 上安装 Python 3.11+，从仓库根目录运行以下命令。使用新的目标目录，先查看未启用个性化策略时的默认效果。

```bash
./scripts/ocs profile_coach init --target ./my-profile --preset blank-neutral
./scripts/ocs profile_coach validate --profile ./my-profile
./scripts/ocs video_editing theme-tokens --profile ./my-profile
```

校验应返回 `ok: true` 和 `errors: []`。也可以从 `tech-warm-paper` 或 `geek-dark-minimal` 起步。安装到宿主后，使用安装目录下的 `ocs` 在创作项目里调用引擎。详见[安装、跨目录验证与风格切换](./docs/usage.md)。

## 10-Skill 速查表

| 模块 | 分组 | 它能帮你做什么 |
| --- | --- | --- |
| [风&#8288;格&#8288;建&#8288;档](./skills/creator-profile-coach/SKILL.md) | 冷&#8288;启&#8288;动 | 帮你建立专属风格档案、提炼表达习惯并打包一键换肤；日常聊天的改稿偏好也会沉淀下来，支持随时回滚。 |
| [克&#8288;隆&#8288;指&#8288;导](./skills/creator-clone-mentor/SKILL.md) | 冷&#8288;启&#8288;动 | 给出开拍检查单与行业专词提词卡，自动给录音做质量体检，按配方生成需要训练适配器的云端 Notebook。 |
| [数&#8288;据&#8288;复&#8288;盘](./skills/creator-growth-retro/SKILL.md) | 进&#8288;化&#8288;复&#8288;盘 | 直接读取你提供的后台数据或截图数值，分析五步漏斗瓶颈、提炼爆款规律，并安全回写更新公开风格配置。 |
| [热&#8288;点&#8288;选&#8288;题](./skills/creator-topic-scout/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 结合账号定位与历史表现给选题打分，自动避开重复题材，产出一眼看懂的标题草案与选题简报。 |
| [风&#8288;格&#8288;写&#8288;稿](./skills/creator-script-style/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 参考你过往的真实表达习惯起草口播稿，去掉生硬套话并清理拍摄提示，经过多轮审核达标后再交稿。 |
| [声&#8288;音&#8288;合&#8288;成](./skills/creator-voice-tts/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 提前校准专有词汇与语速节奏，修补句尾自然气口并平滑拼接音频，让配音听起来自然连贯、不生硬。 |
| [分&#8288;镜&#8288;导&#8288;演](./skills/creator-video-director/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 按你的视觉偏好生成整集策划案与逐镜编排，自动校验五项基本规范，并输出离线就能打开审看的分镜板。 |
| [数&#8288;字&#8288;人&#8288;出&#8288;镜](./skills/creator-digital-human/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 按克制比例规划出镜位置与时长，按段打包素材，核验回传视频与口型测量，生成圆窗叠加方案。 |
| [自&#8288;动&#8288;剪&#8288;辑&#8288;动&#8288;效](./skills/creator-video-editing/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 根据风格编排画面动效与包装，把控精简字幕和封面辨识度，按档案选择是否同时交付无配乐版。 |
| [独&#8288;立&#8288;质&#8288;检](./skills/creator-qa-reviewer/SKILL.md) | 全&#8288;程&#8288;质&#8288;检 | 按你的个人风格动态生成审核标尺，贯穿每个环节排查跑偏与音画问题，不达标时自动打回并控制返修次数。 |

## 测试与发布检查

[贡献指南](./CONTRIBUTING.md)说明了 `./scripts/run_all_tests.sh` 的 15 个阶段，涵盖隐私、反硬编码、10 套引擎、跨引擎流程，以及所有社区预设的校验和导出导入测试。

## 致谢与参考出处

本项目在架构设计、镜头动效语法与本地音视频工程上，受益于以下开源项目、开放规范与公开方法论：

- [`video-shotcraft`](https://github.com/Vincentwei1021/video-shotcraft)（镜头配方卡库与动效画廊：[`library.html`](https://vincentwei1021.github.io/video-shotcraft/library.html)）
- [`HyperFrames`](https://github.com/heygen-com/hyperframes)
- [`herk-edit-kit`](https://github.com/nateherkai/herk-edit-kit)
- [`Remotion`](https://github.com/remotion-dev/remotion)
- [`Agent Skills`](https://github.com/agentskills/agentskills)
- [`AIHOT`](https://aihot.news)
- [`Qwen3-TTS`](https://github.com/QwenLM/Qwen3-TTS)
- [`MuseTalk 1.5`](https://github.com/TMElyralab/MuseTalk)
- [`InfiniteTalk`](https://github.com/MeiGen-AI/InfiniteTalk)
- [`FunASR`](https://github.com/modelscope/FunASR)

同时致谢广大开源创作者与知识讲解创作者在叙事结构、镜头节奏与画面编排上的启发。本仓库仅沉淀公开方法论，不包含任何个人隐私或受限数据。

## 许可证

[MIT License](./LICENSE)
