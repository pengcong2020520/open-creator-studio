---
name: creator-growth-retro
description: 0 爬虫 BYOD（截图/CSV/粘贴）线上数据复盘、多平台 5 环节漏斗归因、自循环迭代路谱与 creator-dna/v1 风格档案安全演进补丁 Skill。原生对齐 --profile 档案目录，将 BYOD 快照存入 private/analytics/，经创作者确认后通过 Schema 校验与自动备份安全回写 public/。
---

# `creator-growth-retro`（数据复盘与风格自进化教练）

本 Skill 面向所有支持 Agent Skills 的宿主 Agent，采用 **100% 创作者自带数据（BYOD）+ 纯 Python 标准库确定性引擎** 设计：通过 `engines/growth_retro/retro.sh` 完成数据入库、5 环节定量归因、迭代路谱更新与安全补丁回写，零外部付费 API 依赖。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `guide` | 输出各平台 BYOD 2 张后台截图 / CSV / 粘贴收数指南与宿主 Agent 读图映射规范 |
| `ingest` | 吃入标准快照 JSON / 扁平 JSON / CSV / TSV，增量计算 `delta_since_prev` 并原子落盘 |
| `diagnose` | 执行 5 环节漏斗定量归因、爆款基因提炼与跨平台分诊矩阵 |
| `evolve` | 生成迭代路谱 `growth_roadmap.md` 与 `creator-dna/v1` 兼容的待审补丁 `profile_patch.json` |
| `apply-patch` | `--dry_run` 预览 unified diff；创作者拍板后 `--confirm` 自动备份、校验 Schema 并原子回写 `public/` |
| `security-check` | 运行代码级 AST 零爬虫静态审计 |
| `test` | 运行 `growth_retro` 全套单测（含 24 类动态绕过拦截测试） |

## 原生 `--profile` 端到端协作流程

直接传入创作者档案根目录 `--profile ./my-profile`，引擎自动将分析快照落入 `private/analytics/`，并只读/安全补丁 `public/`：

```bash
# 1. 输出平台收数指南（B站 / 抖音 / 小红书 / 视频号 / YouTube）
./engines/growth_retro/retro.sh guide \
  --platforms bilibili,xiaohongshu,douyin --format md

# 2. 吃入 BYOD 数据（默认写入 ./my-profile/private/analytics/）
./engines/growth_retro/retro.sh ingest \
  --profile ./my-profile \
  --input ./my_byod_data.json \
  --capture_id 2026-12-24_r1

# 3. 5 环节定量归因（自动读取 ./my-profile/public/channel_dna.json 热词配置）
./engines/growth_retro/retro.sh diagnose \
  --profile ./my-profile \
  --out_json ./out/diagnosis.json \
  --out_md ./out/diagnosis.md

# 4. 生成 growth_roadmap.md 与 creator-dna/v1 兼容的 profile_patch.json（支持可选口播初稿 vs 终稿 Diff）
./engines/growth_retro/retro.sh evolve \
  --profile ./my-profile \
  --diagnosis ./out/diagnosis.json \
  --out_dir ./out/evolve \
  --script_draft ./draft.md \
  --script_final ./final.md

# 5. 先预览 Diff，确认后再原子备份回写 public/（写入前自动校验 creator-dna/v1 Schema）
./engines/growth_retro/retro.sh apply-patch \
  --profile ./my-profile \
  --patch ./out/evolve/profile_patch.json \
  --dry_run

./engines/growth_retro/retro.sh apply-patch \
  --profile ./my-profile \
  --patch ./out/evolve/profile_patch.json \
  --confirm

# 6. 安全审计与回归测试
./engines/growth_retro/retro.sh security-check
./engines/growth_retro/retro.sh test
```

复盘工作区会保存原始证据。请将 `--out_dir` 放在 `public/` 之外，避开作为输入的历史路谱。公开层只接收按规则提炼的模式。确认时会比对档案及字段原值，冲突后需重新生成补丁。旧文件备份在本地 `private/dna_history/`。

## 与下游 Skill 串联闭环

- **`creator-profile-coach`**：回写后的 `public/` 可立即通过 `./engines/profile_coach/coach.sh validate --profile ./my-profile` 校验，并通过 `export-pack` 分享含可选 `growth_roadmap.md` 的公开风格包。
- **选题 / 脚本 / 导演 / 剪辑**：复盘沉淀的 `title_keywords`、`cover_grammar`、`cold_open`、`deai_rules.banned_cliches`、`colloquial_markers.catchphrases` 与 `benchmark_insights` 直接驱动下一轮创作质量提升。
