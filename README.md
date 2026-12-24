# Open Creator Studio

[![CI](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[English](./README_EN.md) · [开放标准 `creator-dna/v1`](./spec/creator-dna-v1/SPEC.md) · [基线方案 `MASTER_PLAN.md`](./docs/MASTER_PLAN.md) · [Phase 1 评审报告](./docs/reviews/phase_1_review.md) · [贡献指南](./CONTRIBUTING.md)

这套**宿主 Agent 原生、公私双分层、零外部付费 API 强绑、零平台爬虫**的开源自媒体创作 Skill 套件。加载到 Claude Code、Codex、Antigravity、Pi 或 OpenCode 后，只需一份 `creator-dna/v1` 风格档案，即可串联 **3 位冷启动与进化教练 + 6 套生产流水线 + 1 位贯穿全程的 DNA 独立质检师（共 10 个 Skill）**，并内置**双引擎自进化飞轮**——**外循环**由 `creator-growth-retro` 从线上数据提炼 `viral_genes` 爆款基因迭代 DNA，**内循环**由 `creator-profile-coach` 持续捕获人机对话偏好纠偏与改稿 Diff（严格区分 `one_off` / `recurring`、带快照回滚）固化进 DNA 与本地 RAG，让工作流越跑越像本人。

## 架构全景图

```text
                ┌──────────────────────────────────────────────────────────┐
                │          creator-dna/v1 开放个人风格档案                 │
                │  public/（可分享、导出、PR 互换）                        │
                │    profile / style_dna / brand_visual / edit_grammar /   │
                │    channel_dna / voice_lexicon / growth_roadmap.md       │
                │  private/（仅存本地，.gitignore 隔离）                   │
                │    corpus / voice / avatar / analytics                   │
                └───────────────────────────┬──────────────────────────────┘
                                            │
         ┌──────────────────────────────────┴──────────────────────────────────┐
         ▼                                                                     ▼
  【3 位冷启动与进化教练】                                               【6 套生产流水线】
  1. creator-profile-coach  (建档/拆解/导入导出)                         4. creator-topic-scout    (选题打分/爆款基因)
  2. creator-clone-mentor   (一鱼两吃/体检/Colab)                        5. creator-script-style   (RAG/去AI/盲评)
  3. creator-growth-retro   (BYOD 复盘/爆款基因进化)                     6. creator-voice-tts      (v2.6 稳态配音)
         │                                                               7. creator-video-director (5门禁/分镜与FX)
         └────────────────────── 爆款基因 & DNA 演进反哺 ◄───────────────┤ 8. creator-digital-human  (~10% v2.3出镜)
                                                                         9. creator-video-editing  (特效/字幕/双版)
                                                                         ▼
                                              【贯穿全程】10. creator-qa-reviewer (DNA 标尺 / E_DNA_DRIFT / 3 轮熔断)
```

## 10-Skill 完整速查表

| # | Skill | 类型 | CLI 入口 | 核心能力 |
| --- | --- | --- | --- | --- |
| 1 | [`creator-profile-coach`](./skills/creator-profile-coach/SKILL.md) | 教练 | `./engines/profile_coach/coach.sh` | 初始化档案、语言特征提取、内循环对话纠偏固化/回滚（`record-feedback` / `distill-preferences` / `apply-dna-patch` / `rollback-dna`）与公开包导入导出 |
| 2 | [`creator-clone-mentor`](./skills/creator-clone-mentor/SKILL.md) | 教练 | `./engines/clone_mentor/mentor.sh` | L0/L1/L2 开拍检查单、行业专词提词卡、FFT 真实音频体检与 Drive 持久化 Colab 训练包 |
| 3 | [`creator-growth-retro`](./skills/creator-growth-retro/SKILL.md) | 教练 | `./engines/growth_retro/retro.sh` | 0 爬虫 BYOD 数据入库、5 环节定量归因、迭代路谱与 Schema 校验安全回写 `public/` |
| 4 | [`creator-topic-scout`](./skills/creator-topic-scout/SKILL.md) | 生产 | `./engines/topic_scout/scout.sh` | 多维可解释选题评分、重复饱和扣分、标题草案净化与 `topic_brief.json` 锁定 |
| 5 | [`creator-script-style`](./skills/creator-script-style/SKILL.md) | 生产 | `./engines/script_style/script.sh` | BM25 风格锚点召回、去 AI 味/合规硬门禁、0 残留导演指令剥离与 `>=90%` 盲评放行 |
| 6 | [`creator-voice-tts`](./skills/creator-voice-tts/SKILL.md) | 生产 | `./engines/voice_tts/voice.sh` | 边界保护词库、中英混速锁、真实房声尾气口修补、等功率交叉淡化与 `Qwen3-TTS` 命令生成 |
| 7 | [`creator-video-director`](./skills/creator-video-director/SKILL.md) | 生产 | `./engines/video_director/director.sh` | 动态换肤策划案、`shotlist.json` 5 大硬门禁与零外链离线 HTML 审稿分镜板 |
| 8 | [`creator-digital-human`](./skills/creator-digital-human/SKILL.md) | 生产 | `./engines/digital_human/avatar.sh` | ~10% 克制出镜规划、`87f` 单段补零、Colab `v2.3` 打包、6 道硬门禁与 `ffmpeg` 叠层命令 |
| 9 | [`creator-video-editing`](./skills/creator-video-editing/SKILL.md) | 生产 | `./engines/video_editing/edit.sh` | DNA 动效三步闭环（`fx-plan` / `fx-generate` / `fx-insert`）、精简字幕硬门禁、双主题令牌、封面 160px 校验与 `-11 LUFS` 同源双版 |
| 10 | [`creator-qa-reviewer`](./skills/creator-qa-reviewer/SKILL.md) | 质检 | `./engines/qa_reviewer/review.sh` | 围绕个人 DNA 动态生成标尺、反标准化漂移拦截（`E_DNA_DRIFT`）与 3 轮盲评熔断 |

## 1 条命令切换风格包演示

仓库内置两套完全脱敏的社区标杆公开包：`tech-warm-paper`（暖白纸感 `#FAF7F2` + 暖橙 `#B4531A` + ~10% 克制出镜）与 `geek-dark-minimal`（极客深炭 `#111318` + 科技蓝 `#38BDF8` + 0 出镜）。通过 `export-pack` / `import-pack` 即可一键换肤，并完整保留本地 `private/` 资产：

```bash
# 初始化个人档案
./engines/profile_coach/coach.sh init --target ./my-profile --preset tech-warm-paper

# 导出极客深炭公开包并导入切换（保留 ./my-profile/private/ 不覆盖）
./engines/profile_coach/coach.sh export-pack --profile community-profiles/geek-dark-minimal --out /tmp/geek-dark.zip
./engines/profile_coach/coach.sh import-pack --pack /tmp/geek-dark.zip --target ./my-profile

# 立刻校验新风格的设计 Token 与出镜策略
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

## 一键运行全部测试与发版硬门禁

```bash
./scripts/run_all_tests.sh
```

该脚本依次执行：
1. `python3 scripts/privacy_release_gate.py --root . --strict --json`（零真人、零媒体/权重、零爬虫 AST 与可选 `--extra-blocklist-file` 发版门禁）
2. 根目录全量单元与 10-Skill 端到端 / 两代 DNA 自进化闭环测试
3. 全部 10 套引擎各自 `*.sh test` 与 `retro.sh security-check`（共 13 阶段）

## 阶段进展与基线评审

- [x] **Phase 1 — 开放标准底座 + 2 位冷启动教练 Skill + 零真人发版门禁**（已获独立 Review `9.5/10`，详见 [`docs/reviews/phase_1_review.md`](docs/reviews/phase_1_review.md)）
- [x] **Phase 2 — 集成第 3 位教练 Skill + 6 大生产 Skill 解耦迁移 + 双语门面文档**（已获独立 Review `9.6/10`，详见 [`docs/reviews/phase_2_review.md`](docs/reviews/phase_2_review.md)）
- [ ] **Phase 3 — 本机挂载独立私有档案全链路实战出片 + 持续 PR 迭代打磨**
- [ ] **Phase 4 — 成片终审交付与开源首发收官**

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

同时致谢广大开源创作者与知识讲解创作者（如公开教学频道在叙事结构、镜头节奏与画面编排上的启发；本仓库仅沉淀公开方法论，不包含任何个人隐私或受限数据）。

## 许可证

[MIT License](./LICENSE)
