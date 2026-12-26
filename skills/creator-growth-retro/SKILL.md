---
name: creator-growth-retro
description: 0 爬虫 BYOD（截图/CSV/粘贴）线上数据复盘、多平台 5 环节漏斗归因、自循环迭代路谱与 creator-dna/v1 风格档案安全演进补丁 Skill。原生对齐 --profile 档案目录，将 BYOD 快照存入 private/analytics/，经创作者确认后通过 Schema 校验与自动备份安全回写 public/。
---

# `creator-growth-retro`（数据复盘与风格自进化教练）

本 Skill 面向所有支持 Agent Skills 的宿主 Agent，采用 **100% 创作者自带数据（BYOD）+ 纯 Python 标准库确定性引擎** 设计：通过 `engines/growth_retro/retro.sh` 完成数据入库、5 环节定量归因、迭代路谱更新与安全补丁回写，零外部付费 API 依赖。

本页的 `./engines/…` 命令从仓库根目录运行。安装后，在创作目录用 `"<技能安装目录>/ocs" growth_retro` 替换脚本路径，保留其余参数。先加 `--help` 验证入口。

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

## 增量与重放

- 同批次按作品、平台、平台 ID 判重。没有平台 ID 时使用版本标识，再缺失时退回作品与平台。重复会报告冲突的记录序号。并行导入会串行更新，若发布最新视图时中断，下次写入会先核对并恢复已落盘的历史快照。
- `last_observed_at` 保存上次采集时间。未重采的记录标记为 `observed_in_capture: false`，本轮增量留空。保留的旧计数不会与本轮分母混用。缺少曝光量或互动计数时先补录，曝光不足不学习高点击模式。
- 推广状态明确通过时会清空当前拒绝原因。CSV 空列保留旧值，JSON 可用 `promotion_audit: null` 清空当前状态。旧状态可查历史快照。
- `--only_ids` 只确认选中的变更。原子写回会同时登记本地 `public/.growth-applied.json`，其中仅含按采集和规则计算的摘要。该文件不随 `export-pack` 分享。再次复盘同一份诊断只提出未确认项。

## 与下游 Skill 串联闭环

- **`creator-profile-coach`**：回写后的 `public/` 可立即通过 `./engines/profile_coach/coach.sh validate --profile ./my-profile` 校验，并通过 `export-pack` 分享含可选 `growth_roadmap.md` 的公开风格包。
- **选题 / 脚本 / 导演 / 剪辑**：复盘沉淀的 `title_keywords`、`cover_grammar`、`cold_open`、`deai_rules.banned_cliches`、`colloquial_markers.catchphrases` 与 `benchmark_insights` 直接驱动下一轮创作质量提升。
