---
name: creator-profile-coach
description: 引导创作者建立、校验、迭代并分享符合 creator-dna/v1 开放标准的个人风格档案（public/ 可分享层与 private/ 本地私有层严格分离），支持从历史文稿提取语言特征、拆解吸收顶级创作者的公开内容逻辑与剪辑节奏，以及安全导出/导入社区公开风格包。
---

# `creator-profile-coach`（个人风格建档教练）

本 Skill 面向所有支持 Agent Skills 的宿主 Agent，采用 **0 外部 API Key 强绑、纯本地确定性引擎** 设计：认知提问、文案理解与标杆方法论拆解由当前宿主 Agent 完成，Schema 校验、统计分析、隐私拦截与打包切换由 `engines/profile_coach/coach.sh` 执行。

本页的 `./engines/…` 命令从仓库根目录运行。安装后，在创作目录用 `"<技能安装目录>/ocs" profile_coach` 替换脚本路径，保留其余参数。先加 `--help` 验证入口。

## 可用子命令速查

| 子命令 | 核心作用 |
| --- | --- |
| `init` | 从社区预设初始化 `public/` + 空 `private/{corpus,voice,avatar,analytics}` 骨架 |
| `extract-style` | 从历史 `.txt`/`.md` 统计句式节奏与口语习惯，增量更新 `style_dna.json` 并产出保留原标点的脱敏 `rag_chunks.jsonl` |
| `benchmark-adopt` | 将宿主 Agent 拆解出的标杆创作者公开方法论 JSON 经内存全量校验后原子合入 `public/` |
| `validate` | 校验全部 6 份 `public/*.json`、可选 `growth_roadmap.md` 与跨字段不变量 |
| `record-feedback` | 记录对话中的偏好纠偏至 `private/feedback/feedback_log.jsonl`（严格区分 `recurring` 与 `one_off`，Python API 支持 `record_feedback_batch` 批量沉淀整期复盘多条反馈并安全演进 v1.2 扩展字段） |
| `distill-preferences` | 汇总 `pending` 且 `recurring` 的纠偏（含可选改稿 Diff）生成可审阅 `dna_preference_patch.json` |
| `apply-dna-patch` | 内存 Schema 校验 → 备份至 `private/dna_history/` → 原子写回 `public/`（可选 `--append-rag`） |
| `rollback-dna` | 从 `private/dna_history/` 快照一键原子回滚 `public/` 并复检 Schema |
| `export-pack` | 先跑 Schema + 零隐私/零媒体硬门禁，再打包 `public/`（含可选 `growth_roadmap.md`）与 `manifest.json`（SHA-256） |
| `import-pack` | 校验解压总量（含清单，最多 10 MiB）、路径安全、SHA-256 与门禁后导入 `public/`，完整保留本地 `private/` |
| `test` | 运行 `profile_coach` 与 Schema 回归单元测试 |

## 标准协作流程

### 1. 初始化档案（`init`）

先向用户确认 4 个关键问题：赛道定位、受众画像、视觉倾向（暖白纸感 / 深炭极客 / 空白中性 / 自定义色值）、出镜偏好（`none` / `circle_only` / `hybrid_restrained` / `talking_head` / `full_host` / `custom`，具体配比与色值以用户确认值为准，下方命令中参数仅为示例）。然后运行：

```bash
./engines/profile_coach/coach.sh init \
  --target ./my-profile \
  --preset tech-warm-paper \
  --profile-id my-tech-channel \
  --display-name "我的科技频道" \
  --niche "AI 工具实操" \
  --tagline "清晰拆解每一步可复现工作流" \
  --language zh-CN \
  --avatar-mode hybrid_restrained \
  --bg-color "#FAF7F2" \
  --accent-color "#B4531A"
```

### 2. 提取语言风格（`extract-style`）

若用户提供了自己的 `.txt`/`.md` 历史文稿，运行统计并自动脱敏生成片段库（增量更新只改 `sentence_profile`、`transitions` 和 `colloquial_markers`，保留叙事、表达准则等其他设置）：

```bash
./engines/profile_coach/coach.sh extract-style \
  --input ./my-profile/private/corpus \
  --profile ./my-profile \
  --out-style ./my-profile/public/style_dna.json \
  --out-chunks ./my-profile/private/corpus/rag_chunks.jsonl \
  --chunk-chars 160
```

宿主 Agent 再结合统计结果和自然对话补充 `tone_keywords`、`persona_summary`、`deai_rules` 与 `voice_lexicon.json`。

### 3. 拆解吸收标杆创作者方法论（`benchmark-adopt`）

当用户希望学习某个顶级创作者时，宿主 Agent 先围绕公开方法论维度完成拆解并写入 JSON：

- `label`：方法论标签（例如「高完播工程拆解结构」）
- `narrative_logic`：开场、铺垫、核心论证与收束逻辑数组
- `pacing_pattern`：节奏与停顿规律说明
- `visual_structure`：画面层次与信息呈现结构
- `data_patterns`：表现较好的选题切角与指标规律
- `growth_direction`：可迁移的长期系列化与内容演进方向
- 可选：`category`、`edit_rhythm_hints`、`channel_keywords`、`benchmark_feed_notes`

然后安全合入用户自己的 `public/` 档案（全部候选修改先在内存完成 Schema 与跨字段校验，通过后才原子写入磁盘）：

```bash
./engines/profile_coach/coach.sh benchmark-adopt \
  --profile ./my-profile \
  --input ./methodology.json
```

### 4. 校验、导出、导入与自检（`validate` / `export-pack` / `import-pack` / `test`）

已有档案请用 `import-pack` 切换，重复执行 `init` 会保留原件并报错。整份更新依赖本地 Linux 或 macOS 文件系统的原子目录交换，文件系统不支持时中止写入。

导出只接受公开目录内的普通文件，拒绝链接。门禁检查邮箱、手机号等常见模式，私有术语可用可重复的 `--extra-blocklist-file` 补充。分享前还应人工检查项目名及自由文本。

```bash
# 校验 creator-dna/v1 全部必填文件与跨字段规则
./engines/profile_coach/coach.sh validate --profile ./my-profile

# 通过隐私门禁后导出可分享公开包（含可选 growth_roadmap.md 与 SHA-256 清单）
./engines/profile_coach/coach.sh export-pack --profile ./my-profile --out ./my-profile.zip

# 导入他人分享的公开包一键切换视觉与剪辑语法（完整保留本地 private/）
./engines/profile_coach/coach.sh import-pack \
  --pack ./community-pack.zip \
  --target ./my-profile

# 如需附带本地私有词表做发布前二次核验：
python3 scripts/privacy_release_gate.py --root . --strict \
  --extra-blocklist-file ./local.blocklist.local

# 运行本引擎回归测试
./engines/profile_coach/coach.sh test
```

### 5. 内循环自进化：对话纠偏 → DNA 固化与一键回滚（`record-feedback` / `distill-preferences` / `apply-dna-patch` / `rollback-dna`）

将平时与宿主 Agent 交流中的长期偏好（`--scope recurring`）沉淀下来，临时一次性需求（`--scope one_off`）绝不污染长期 DNA：

```bash
# 记录一条长期偏好纠偏（one_off 仅用于当期，蒸馏时自动跳过）
./engines/profile_coach/coach.sh record-feedback \
  --profile ./my-profile --stage script --category avoid_phrase \
  --scope recurring --note "避免空洞总结词" \
  --proposed-value "综上所述" --after "说到底就这三步"

# 蒸馏所有 pending + recurring 纠偏（可附带 --draft / --final 改稿对比）
./engines/profile_coach/coach.sh distill-preferences \
  --profile ./my-profile --out-patch ./dna_preference_patch.json

# 先预览差异。档案身份、版本或目标原值已变时重新蒸馏和确认。
./engines/profile_coach/coach.sh apply-dna-patch \
  --profile ./my-profile --patch ./dna_preference_patch.json --dry-run

# 确认后备份并应用，可选择将改写句脱敏追加至本地 RAG
./engines/profile_coach/coach.sh apply-dna-patch \
  --profile ./my-profile --patch ./dna_preference_patch.json --confirm --append-rag

# 需要时一键回滚至历史快照
./engines/profile_coach/coach.sh rollback-dna \
  --profile ./my-profile --snapshot snap_YYYYMMDD_HHMMSS_xxx
```
