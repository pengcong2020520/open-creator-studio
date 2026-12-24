# Open Creator Studio

[![CI](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[English](./README_EN.md) · [开放标准 `creator-dna/v1`](./spec/creator-dna-v1/SPEC.md) · [总体设计](./docs/MASTER_PLAN.md) · [贡献指南](./CONTRIBUTING.md)

这是一套**面向创作者的开源自媒体创作 Skill 套件**——不强绑付费接口、不内置平台爬虫、公私数据严格分层。把它装进 Claude Code、Codex、Antigravity、Pi 或 OpenCode 后，只需一份个人风格档案，就能联动 **3 位上手与进化教练 + 6 步日常生产流水线 + 1 位贯穿全程的独立质检（共 10 个模块）**，让工作流在日常使用中越跑越像你自己。

- **内循环**：平时的改稿意见与偏好反馈会沉淀回个人风格档案，支持区分临时指令与长期偏好，并可随时快照回滚。
- **外循环**：结合你自己提供的线上数据与复盘结果提炼爆款规律，反哺下一期选题、写稿和剪辑节奏。

## 架构全景图

![全链路架构全景图](docs/assets/architecture.svg)

## 10-Skill 速查表

| 模块 | 分组 | 它能帮你做什么 |
| --- | --- | --- |
| [风&#8288;格&#8288;建&#8288;档](./skills/creator-profile-coach/SKILL.md) | 冷&#8288;启&#8288;动 | 帮你建立专属风格档案、提炼表达习惯并打包一键换肤；日常聊天的改稿偏好也会沉淀下来，支持随时回滚。 |
| [克&#8288;隆&#8288;指&#8288;导](./skills/creator-clone-mentor/SKILL.md) | 冷&#8288;启&#8288;动 | 给出开拍检查单与行业专词提词卡，自动给录音做质量体检，并打包好可直接放到云端运行的训练文件。 |
| [数&#8288;据&#8288;复&#8288;盘](./skills/creator-growth-retro/SKILL.md) | 进&#8288;化&#8288;复&#8288;盘 | 直接读取你提供的后台数据或截图数值，分析五步漏斗瓶颈、提炼爆款规律，并安全回写更新公开风格配置。 |
| [热&#8288;点&#8288;选&#8288;题](./skills/creator-topic-scout/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 结合账号定位与历史表现给选题打分，自动避开重复题材，产出一眼看懂的标题草案与选题简报。 |
| [风&#8288;格&#8288;写&#8288;稿](./skills/creator-script-style/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 参考你过往的真实表达习惯起草口播稿，去掉生硬套话并清理拍摄提示，经过多轮审核达标后再交稿。 |
| [声&#8288;音&#8288;合&#8288;成](./skills/creator-voice-tts/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 提前校准专有词汇与语速节奏，修补句尾自然气口并平滑拼接音频，让配音听起来自然连贯、不生硬。 |
| [分&#8288;镜&#8288;导&#8288;演](./skills/creator-video-director/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 按你的视觉偏好生成整集策划案与逐镜编排，自动校验五项基本规范，并输出离线就能打开审看的分镜板。 |
| [数&#8288;字&#8288;人&#8288;出&#8288;镜](./skills/creator-digital-human/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 按克制比例规划出镜位置与时长，备好单段渲染打包文件，自动检查口型与画质细节并生成干净的叠加方案。 |
| [自&#8288;动&#8288;剪&#8288;辑&#8288;动&#8288;效](./skills/creator-video-editing/SKILL.md) | 日&#8288;常&#8288;生&#8288;产 | 根据风格编排画面动效与包装，把控精简字幕和封面辨识度，最终同时输出带配乐与无配乐两版成片。 |
| [独&#8288;立&#8288;质&#8288;检](./skills/creator-qa-reviewer/SKILL.md) | 全&#8288;程&#8288;质&#8288;检 | 按你的个人风格动态生成审核标尺，贯穿每个环节排查跑偏与音画问题，不达标时自动打回并控制返修次数。 |

<details>
<summary>展开查看：开发者目录与命令行入口速查</summary>

| 模块 | Skill 目录名 | CLI 入口 |
| --- | --- | --- |
| 风格建档 | `creator-profile-coach` | `./engines/profile_coach/coach.sh` |
| 克隆指导 | `creator-clone-mentor` | `./engines/clone_mentor/mentor.sh` |
| 数据复盘 | `creator-growth-retro` | `./engines/growth_retro/retro.sh` |
| 热点选题 | `creator-topic-scout` | `./engines/topic_scout/scout.sh` |
| 风格写稿 | `creator-script-style` | `./engines/script_style/script.sh` |
| 声音合成 | `creator-voice-tts` | `./engines/voice_tts/voice.sh` |
| 分镜导演 | `creator-video-director` | `./engines/video_director/director.sh` |
| 数字人出镜 | `creator-digital-human` | `./engines/digital_human/avatar.sh` |
| 自动剪辑动效 | `creator-video-editing` | `./engines/video_editing/edit.sh` |
| 独立质检 | `creator-qa-reviewer` | `./engines/qa_reviewer/review.sh` |

</details>

## 1 条命令切换风格包

仓库内置两套完全脱敏的社区公开风格包：`tech-warm-paper`（暖白纸感 + 暖橙 + 克制出镜）与 `geek-dark-minimal`（极客深炭 + 科技蓝 + 零出镜）。导入公开包即可一键切换视觉与剪辑偏好，同时完整保留本机 `private/` 原素材不覆盖：

```bash
# 初始化个人档案
./engines/profile_coach/coach.sh init --target ./my-profile --preset tech-warm-paper

# 导出极客深炭公开包并导入切换（保留 ./my-profile/private/ 不覆盖）
./engines/profile_coach/coach.sh export-pack --profile community-profiles/geek-dark-minimal --out /tmp/geek-dark.zip
./engines/profile_coach/coach.sh import-pack --pack /tmp/geek-dark.zip --target ./my-profile

# 查看新风格生效后的设计 Token 与出镜策略
./engines/video_editing/edit.sh theme-tokens --profile ./my-profile
```

## 快速安装到宿主 Agent

```bash
# 查看仓库内全部 10 个 Skill
./scripts/install_skills.sh --list

# 软链安装到指定宿主 Agent（支持 claude | codex | antigravity | agents）
./scripts/install_skills.sh --agent claude

# 或自定义目标目录并先做 dry-run 预览
./scripts/install_skills.sh --target /path/to/skills --dry-run
```

## 一键运行测试与隐私门禁

```bash
./scripts/run_all_tests.sh
```

脚本会依次执行：
1. 隐私与零爬虫门禁：`python3 scripts/privacy_release_gate.py --root . --strict --json`
2. 根目录全量单元与 10-Skill 端到端闭环测试
3. 全部 10 套引擎各自测试与安全检查（共 13 个阶段）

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
