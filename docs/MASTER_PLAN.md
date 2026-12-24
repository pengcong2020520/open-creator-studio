# Open Creator Studio — Master Plan (Baseline v1.0)

> 本文档为 `open-creator-studio` 项目的**冻结基线方案**。每完成一个阶段（Phase 1 / 2 / 3 / 4），必须对照本文档逐项执行全文 Review，并在 `docs/reviews/phase_<k>_review.md` 与对应 GitHub Issue/PR 中输出《阶段对照评审报告》（列清：已实现实证、未做项、偏差项与纠偏清单），防止项目越做越偏。

---

## 一、项目定位与不可逾越的 5 条核心原则

- **`R01` 宿主 Agent 原生（0 外部 LLM API Key 强绑）**：全部 Skill 遵循开放 Agent Skills 规范，用户加载到 Claude Code / Codex / Antigravity / Pi / OpenCode（Gemini / Claude / GPT / DeepSeek / Kimi 等）后，由当前宿主 Agent 负责提问引导、写稿润色、审稿与决策；仓库内工程引擎保持 0 外部付费 LLM API Key、确定性脚本与可执行硬门禁。
- **`R02` 开放个人风格 DNA 标准（`creator-dna/v1` 公私双分层）**：
  - `public/`（可一键脱敏导出、开源分享、社区 PR 互换）：`profile.json`、`style_dna.json`、`brand_visual.json`、`edit_grammar.json`、`channel_dna.json`、`voice_lexicon.json`、可选 `growth_roadmap.md`；
  - `private/`（`.gitignore` 永不入库，仅存创作者本机）：个人声音权重/参考音、个人数字人权重/底图/母片、私密原始语料、各期后台数据快照；
  - 支持社区生态闭环：`export-pack` 脱敏分享公开风格包 + `import-pack` 导入他人公开包并保留本地 `private/` 不覆盖。
- **`R03` 实证最优模型选型固化 + 全套外围工程化**：声音底座锁定 **`Qwen3-TTS`**（兼支持 L0 零训练 Zero-Shot 体验），数字人底座锁定 **`InfiniteTalk 14B 720P`**（开头 2–3s 单 chunk 全屏）+ **`MuseTalk 1.5`**（左下 `d=252px` 圆窗），固化全部外围工程化（TTS 单场同麦隔离/中英混速锁/真实房声气口/多音字词库；数字人 ~10% 克制出镜硬门禁、`fixed_closed_ref`、Whisper `-35 dBFS` 静音特征门控、`-1f` 提前量、短开场尾补零过 81f 单 chunk、`drive.flush_and_unmount()` 自动刷盘退卡）。
- **`R04` 0 爬虫 BYOD 数据自进化飞轮**：严禁内置任何自动化登录或平台后台爬虫脚本（AST 静态硬门禁拦截）；100% 引导用户自带数据（后台截图交宿主 Agent 多模态读数 / 导 CSV / 粘贴 / JSON），完成 5 环节漏斗归因、自循环迭代 `growth_roadmap.md` 与经用户确认的 `profile_patch.json` 回写。
- **`R05` 开源零真人 / 零隐私 / 正面实用表达**：
  - 仓库内严禁包含任何真人照片、出镜视频、原声音频、个人权重、私密语料、本机个人路径或真实账号标识（发版前必过 `privacy_release_gate.py --strict` + 图片 `face_count == 0` 校验）；
  - 支持把标杆 UP 主的公开内容逻辑、剪辑节奏、视觉语法、数据规律与发展方向拆解内化为自己的 `public/` 档案用于推演后续选题与内容；底层天然只处理结构化方法论，对外文案保持正面实用、不堆说教式警告词。

---

## 二、9-Skill 全景清单与阶段里程碑追踪

### Phase 1：开放标准底座 + 2 位冷启动教练 Skill + 零真人发版门禁（初始化 GitHub 仓库基线）
- **`P1-01`** `spec/creator-dna-v1/` 规范文档 + 6 份 JSON Schema（`profile / style_dna / brand_visual / edit_grammar / channel_dna / voice_lexicon`）
- **`P1-02`** `community-profiles/` 2 套 0 真人 0 隐私标杆公开风格包：`tech-warm-paper`（暖白纸感 + ~10% 克制出镜 + 教程实操）与 `geek-dark-minimal`（深炭极简 + 0 出镜 + 硬核评测）
- **`P1-03`** `scripts/privacy_release_gate.py`（0 媒体/权重文件、图片人脸检测 `face_count == 0`、0 本机绝对路径/个人凭证、0 爬虫 AST 扫描、支持本地外部 `--extra-blocklist-file` 且仓库源码本身不藏任何个人敏感明文或编码！）
- **`P1-04`** 教练 1 `skills/creator-profile-coach/SKILL.md` + `engines/profile_coach/`（`init / extract-style / benchmark-adopt / export-pack / import-pack / validate / test`）
- **`P1-05`** 教练 2 `skills/creator-clone-mentor/SKILL.md` + `engines/clone_mentor/`（`guide / cue-card / audit / pack-train / eval-report / test`，支持 L0/L1/L2 三档与存量视频免重录指引，锁定 `Qwen3-TTS` + `MuseTalk 1.5` + `InfiniteTalk 720P`）
- **`P1-06`** 全套 Phase 1 单元测试通过 + 独立 Neon 基线对照 Review PASS + 初始化 GitHub 仓库 `pengcong2020520/open-creator-studio`（含 Milestones 与 Issues）

### Phase 2（PR 推进）：集成第 3 位教练 Skill + 6 大生产 Skill 解耦迁移 + 双语门面
- **`P2-01`** 教练 3 `skills/creator-growth-retro/SKILL.md` + `engines/growth_retro/`（0 爬虫 BYOD 完整迁入，全量 P1 清零）
- **`P2-02`** 生产 1 `skills/creator-topic-scout/` + `engines/topic_scout/`（解耦读取 `channel_dna.json` + `growth_roadmap.md` + BYOD 数据快照）
- **`P2-03`** 生产 2 `skills/creator-script-style/` + `engines/script_style/`（宿主 Agent 原生 + `style_dna.json` / RAG + `deai_linter` + 三层返修闭环）
- **`P2-04`** 生产 3 `skills/creator-voice-tts/` + `engines/voice_tts/`（读取 `private/voice/` + `public/voice_lexicon.json`，支持 L0 Zero-Shot 与 `v2.6` 全套工程化）
- **`P2-05`** 生产 4 `skills/creator-video-director/` + `engines/video_director/`（动态注入 `brand_visual.json` + `edit_grammar.json`，5 大硬门禁 + HTML 分镜板）
- **`P2-06`** 生产 5 `skills/creator-digital-human/` + `engines/digital_human/`（读取 `private/avatar/`，~10% 克制出镜、2–3s 单 chunk 尾补零、`v2.3` 静音门控 + `-1f`、6 道硬门禁）
- **`P2-07`** 生产 6 `skills/creator-video-editing/` + `engines/video_editing/`（双主题动效、永久精简字幕门禁、`-11 LUFS` 同源双版、三平台封面与 160px 盲测、24MB 防卡死 QA 包）
- **`P2-08`** 根目录统一安装与总检入口 + 高质量中英文 `README.md` / `README_EN.md` + `CONTRIBUTING.md`（社区贡献公开风格包 PR 指南）+ 全仓单测 + `privacy_release_gate.py --strict` + Phase 2 独立基线对照评审报告

## Phase 3（本机实战全链路跑通 + 持续 PR 迭代）
- **`P3-01`** 在仓库外部独立目录建立私有创作者档案，用 `open-creator-studio` 9-Skill 全链路真刀真枪跑通本期「开源发布 + 实战验真」视频（严格按总→分→总结构、~10% 克制出镜：开头 2–3s 全屏 + 中途左下圆窗 + 0 闭口静听、穿插教练 Skill 交互录屏、全网理论支撑真网页录屏、选型/工程化/坦诚不足与建议、数据自循环路谱演示）
- **`P3-02`** 实跑中暴露的任何架构断点、脚本缺陷或体验瑕疵，全部通过 GitHub 分支 + Pull Request 迭代修复并合入 `main`
- **`P3-03`** 输出 Phase 3 独立基线对照评审报告（含全链路真实跑通证据与 PR 列表）

### Phase 4（成片终审交付 + 开源首发收官）
- **`P4-01`** 本期验证发布视频完成三平台双版（带/无配乐、小红书 0 外链洁净版）渲染、封面 160px 盲测与独立 Gemini 4 Neon 1.0–5.0 FPS 全模态终审 `PASS`
- **`P4-02`** 输出最终 Phase 4 基线对照评审报告，核实 GitHub 仓库 Release/README/Issue 全部闭环并交付创作者亲自发布！

---

## 三、Baseline v1.1 架构演进记录（2026-12-24，创作者拍板）

1. **升级为 10-Skill 全链路 DNA 驱动架构**：动效特效继续合并在 `creator-video-editing` 中，新增独立第 10 个 Skill **`creator-qa-reviewer`**（`rubric` / `audit-dna` / `verdict` / `test`），围绕作者专属 DNA 贯穿全程执行评审与反标准化漂移拦截（`E_DNA_DRIFT`）。
2. **`creator-dna/v1` 向后兼容扩展（全部可选字段）**：
   - `edit_grammar.json -> motion_fx_profile`：`fx_family`、`fx_density_ratio`、`highlight_style`、`transition_style`、`subtitle_motion`、`bgm_energy`、`cue_tag_map`；
   - `style_dna.json -> narrative_logic`：`reasoning_pattern`、`hook_style`、`density_level`；
   - `channel_dna.json -> viral_genes`：`generation`、`winning_hook_patterns`、`winning_title_formulas`、`proven_topic_angles`、`optimal_duration_sec`、`effective_fx_density_range`、`effective_avatar_ratio_range`。
3. **打通双引擎自进化飞轮**：
   - **外循环（线上数据驱动）**：`growth_retro` 诊断高转化与瓶颈后自动提炼/递增 `viral_genes`、演化 `narrative_logic.hook_style` 与 `motion_fx_profile.fx_density_ratio`，经 `apply-patch --confirm` 安全回写 `public/` 后，下游全部 Skill 真实发生可量化产出变化；
   - **内循环（人机对话纠偏驱动）**：`profile_coach` 新增 `record-feedback` / `distill-preferences` / `apply-dna-patch` / `rollback-dna`，将对话偏好严格区隔 `one_off` 与 `recurring`、经内存 Schema 校验与 `private/dna_history/` 快照备份后原子写回 `public/` 并支持 `--append-rag` 沉淀本地语料与一键字节级回滚（均由 `tests/test_phase3_10skill_dna_e2e.py` 自动化断言守护）。

