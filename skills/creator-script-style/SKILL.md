---
name: creator-script-style
description: 宿主 Agent 原生、0 外部 LLM API Key 强绑的口播稿风格对齐、去 AI 味硬门禁、导演指令剥离与 ≥90% 盲评放行 Skill。支持从 private/corpus/rag_chunks.jsonl（或优雅回退至 public/style_dna.json）检索风格锚点，产出带行号与 3 轮熔断机制的 repair_ticket.json。
---

# `creator-script-style`（风格口播与去 AI 味引擎）

本 Skill 采用 **宿主 Agent 原生起草润色 + 纯 Python 确定性硬门禁** 架构，通过 `engines/script_style/script.sh` 执行风格锚点检索、去 AI 味/合规检查、`【...】` 导演指令剥离与 `>=90%` 盲评门禁校验。

本页的 `./engines/…` 命令从仓库根目录运行。安装后，在创作目录用 `"<技能安装目录>/ocs" script_style` 替换脚本路径，保留其余参数。先加 `--help` 验证入口。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `retrieve` | 基于 BM25 从 `private/corpus/rag_chunks.jsonl` 召回风格锚点（无私有语料时自动回退至 `public/style_dna.json`） |
| `lint` | 以创作者 DNA（`--profile`）为唯一真相源执行确定性去 AI 味、标题语法与 `platform_compliance_gates` 分平台合规检查（支持任意小写平台 slug，未声明的可选词表不强行注入），产出带行号的 `repair_ticket.json` |
| `strip-cues` | 剥离全部 `【...】` 导演指令并导出 `director_cues.json`，硬断言纯文本 0 残留 |
| `review-gate` | 生成盲评评分 Rubric 或核验多视角盲评分数是否达到 DNA 配置阈值且 `0 P0`（阈值/轮数可由 DNA 或 CLI 指定，参考示例值 `90` / `3`） |
| `test` | 运行 `script_style` 回归单元测试 |

## 正文与盲评契约

写稿、配音和分镜使用相同的正文顺序。开头的 YAML 元数据、标题和 Markdown 分隔线不朗读。清理结果保存原稿行号 `source_lines` 与正文摘要 `clean_sha256`。独立 `【PAUSE_CLICK_PLAY】` 的 `insert_after_beat` 记录前一正文段编号，开头为 0。正文为空、指令越界或清单不匹配时，请重新生成正文和清单。

评分文件和每位评审均可提供 `p0_issues` 数组与非负整数 `p0_count`。同一层取两者较大值，再合并各层阻断项。写稿和终审均要求阻断数为零。

## 标准执行流程

```bash
# 1. 按大纲检索个人风格锚点片段
./engines/script_style/script.sh retrieve \
  --profile ./my-profile \
  --query "0秒开场 实操步骤 避坑对照" \
  --top 5

# 2. 宿主 Agent 起草与润色后运行硬门禁（支持输出 repair_ticket.json）
./engines/script_style/script.sh lint \
  --script ./draft_script.md \
  --profile ./my-profile \
  --platform xiaohongshu \
  --round 1 \
  --max-rounds 3 \
  --out-ticket ./repair_ticket.json

# 3. 生成盲评 Rubric 并核验评分是否达到 >=90% 且 0 P0
./engines/script_style/script.sh review-gate --profile ./my-profile --rubric
./engines/script_style/script.sh review-gate --scores ./review_scores.json --threshold 90 --max-rounds 3

# 4. 剥离导演指令并导出纯口播文本（喂给 creator-voice-tts）与 director_cues.json（喂给导演/剪辑）
./engines/script_style/script.sh strip-cues \
  --script ./FINAL_SCRIPT.md \
  --out-text ./spoken_clean.txt \
  --out-cues ./director_cues.json

# 5. 自检测试
./engines/script_style/script.sh test
```
