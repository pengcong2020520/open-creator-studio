# Open Creator Studio

> 宿主 Agent 原生、基于开放个人风格标准（`creator-dna/v1`）的自进化自媒体视频生产 Agent Skills 套件。  
> Host-agent native, self-evolving video creator skills suite built on the open `creator-dna/v1` profile standard.

[![CI](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/pengcong2020520/open-creator-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

---

## 核心设计原则（Core Principles）

1. **宿主 Agent 原生（0 外部付费 LLM API Key 强绑）**：全部 Skill 遵循开放 Agent Skills 规范，直接加载到你正在使用的 Claude Code / Codex / Antigravity / Pi / OpenCode 中运行；本地引擎仅依赖纯确定性脚本与可执行门禁。
2. **开放个人风格 DNA 标准（`creator-dna/v1` 公私双分层）**：
   - `public/`：结构化文本风格档案（人格、口播节奏、视觉主题、剪辑语法、频道定位、词库与可选增长路谱），支持一键脱敏导出与社区换肤导入；
   - `private/`（`.gitignore` 永不入库）：创作者本机独有的音色权重、数字人素材、原始语料与后台数据快照。
3. **实证最优开源模型 + 工程化闭环**：声音底座锁定 `Qwen3-TTS`（兼支持 L0 零训练体验），数字人底座锁定 `InfiniteTalk 14B 720P`（开头 2–3s 单 chunk）+ `MuseTalk 1.5`（`d=252px` 圆窗 + `fixed_closed_ref` + Whisper `-35 dBFS` 静音门控 + `-1f` 提前量）。
4. **0 爬虫 BYOD 自进化飞轮**：严格禁止内置平台自动化爬虫（AST 静态硬门禁守护），支持创作者自带截图/CSV/文本数据复盘并反哺迭代个人风格档案。
5. **绝对零真人 / 零隐私开源红线**：发版与每次 PR 自动执行 `scripts/privacy_release_gate.py --strict`（0 媒体/权重文件、图片人脸检测、0 本机路径/凭证、0 爬虫静态分析）。

---

## 当前进展（Roadmap & Baseline Reviews）

项目严格以冻结基线方案 [`docs/MASTER_PLAN.md`](docs/MASTER_PLAN.md) 推进，每完成一个阶段均执行独立基线对照 Review 并归档评审报告：

- [x] **Phase 1 — 开放标准底座 + 2 位冷启动教练 Skill + 零真人发版门禁**（已通过独立 Review **`9.5 / 10`**，详见 [`docs/reviews/phase_1_review.md`](docs/reviews/phase_1_review.md)）
  - [`spec/creator-dna-v1/`](spec/creator-dna-v1/SPEC.md)：开放标准规范 + 6 份严格 JSON Schema
  - [`community-profiles/`](community-profiles/)：2 套 0 隐私 0 真人标杆公开风格包（`tech-warm-paper` / `geek-dark-minimal`）
  - [`skills/creator-profile-coach/`](skills/creator-profile-coach/SKILL.md) + [`engines/profile_coach/`](engines/profile_coach/coach.sh)：建档、风格萃取、标杆拆解与风格包导入导出
  - [`skills/creator-clone-mentor/`](skills/creator-clone-mentor/SKILL.md) + [`engines/clone_mentor/`](engines/clone_mentor/mentor.sh)：一鱼两吃录制指引、定制提词卡、FFT 音频/视频体检与 Colab Drive 训练打包
  - [`scripts/privacy_release_gate.py`](scripts/privacy_release_gate.py)：严格隐私、零媒体与零爬虫发版门禁
- [ ] **Phase 2 — 集成第 3 位教练 Skill（`creator-growth-retro`）+ 6 大生产 Skill 解耦迁移 + 双语完整文档**（PR 推进中）
- [ ] **Phase 3 — 本机挂载独立私有档案全链路实战出片 + 持续 PR 迭代打磨**
- [ ] **Phase 4 — 成片终审交付与开源首发收官**

---

## 快速自检（Quick Verification）

```bash
# 1. 运行严格发版门禁（零媒体 / 零敏感路径 / 零爬虫 AST）
python3 scripts/privacy_release_gate.py --root . --strict --json

# 2. 运行全量单元测试
python3 -m unittest discover -s tests -p "test_*.py" -v
./engines/profile_coach/coach.sh test
./engines/clone_mentor/mentor.sh test

# 3. 基于社区标杆包初始化你自己的创作者档案（放在仓库外独立目录）
./engines/profile_coach/coach.sh init \
  --target ~/my-creator-profile \
  --preset tech-warm-paper \
  --profile-id my-tech-channel \
  --display-name "My Tech Lab"
```

---

## License

[MIT](LICENSE)
