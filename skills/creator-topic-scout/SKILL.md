---
name: creator-topic-scout
description: 0 爬虫、profile 驱动的多维选题评分与契约锁定 Skill。读取 creator-dna/v1 的 channel_dna.json、可选 growth_roadmap.md 与 private/analytics/ 历史快照，对宿主 Agent 或创作者自带的候选选题打分、生成合规标题草案并输出 topic_brief.json 交接给 creator-script-style。
---

# `creator-topic-scout`（选题评分与简报引擎）

本 Skill 采用 **0 外部付费 API、0 平台爬虫、宿主 Agent 原生** 架构：外部趋势与痛点调研由宿主 Agent 或创作者自行整理成 JSON / CSV / Markdown，多维权重打分、近期重复度扣分、标题草案净化与下游契约锁定由 `engines/topic_scout/scout.sh` 确定性执行。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `template` | 读取 `--profile` 下 `public/channel_dna.json`，生成候选选题模板与宿主 Agent 调研提示词 |
| `score` | 对 `--candidates`（JSON/CSV/TSV/Markdown）做多维可解释打分，产出 `topic_pool.json` 与 Markdown 选题简报 |
| `brief` | 将选定 `--topic-id` 锁定为下游标准契约 `topic_brief.json`，交给 `creator-script-style` |
| `test` | 运行 `topic_scout` 回归单元测试 |

## 标准执行流程

```bash
# 1. 生成候选输入模板与调研提示词
./engines/topic_scout/scout.sh template \
  --profile ./my-profile \
  --out ./candidates_template.json

# 2. 对候选选题执行多维打分（自动融合 growth_roadmap.md 与 private/analytics/ 去重）
./engines/topic_scout/scout.sh score \
  --profile ./my-profile \
  --candidates ./candidates.json \
  --top 10 \
  --out-dir ./topic_runs/latest

# 3. 选定选题并锁定下游交接契约 topic_brief.json
./engines/topic_scout/scout.sh brief \
  --pool ./topic_runs/latest/topic_pool.json \
  --topic-id cand_001 \
  --out ./topic_runs/latest/topic_brief.json

# 4. 自检测试
./engines/topic_scout/scout.sh test
```

## 与下游 Skill 串联

将 `topic_brief.json` 的核心问题、目标受众与 `outline_seed` 交给 `creator-script-style`，结合创作者实测记录与调研要点起草自然口播稿。
