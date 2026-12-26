---
name: creator-qa-reviewer
description: Cross-stage DNA-aligned independent QA reviewer for open-creator-studio. Dynamically generates per-author review rubrics, audits all stage artifacts against creator-dna/v1 to prevent homogenization drift (E_DNA_DRIFT), and aggregates multi-perspective blind verdicts with a 3-round circuit breaker. Zero external API keys required.
---

# `creator-qa-reviewer`（第 10 个核心 Skill · 全链路 DNA 独立质检师）

`creator-qa-reviewer` 围绕每位创作者独有的 `creator-dna/v1` 档案贯穿 **选题 → 口播 → 导演 → 配音 → 数字人 → 剪辑总装** 全流程，确保每一期成品都保留作者鲜明个性（而不是退化成一套标准化模板只换背景色）。

> 本 Skill 完全由宿主 Agent 原生驱动，零外部付费 API Key，引擎层采用纯 Python 标准库确定性门禁。

本页的 `./engines/…` 命令从仓库根目录运行。安装后，在创作目录用 `"<技能安装目录>/ocs" qa_reviewer` 替换脚本路径，保留其余参数。先加 `--help` 验证入口。

## 什么时候调用
- 在口播稿、音频、分镜/动效规划、数字人圆窗、封面与成片任一关键节点完成后，执行独立视角评审；
- 更换了新的作者风格包或 `motion_fx_profile` / `narrative_logic` 后，检查下游产物是否真正按新 DNA 生效；
- 多轮修改后汇总独立评审分数与 `P0` 缺陷，决定放行（`PASS`）、一票否决（`REJECT`，任意 `P0` 命中即强制生效）、定点返修（`REPAIR_REQUIRED`）或升级请创作者拍板（`ESCALATE_TO_OWNER`）。

## CLI 命令入口

```bash
./engines/qa_reviewer/review.sh --help
```

### 1. 生成作者专属 DNA 评审标尺（`rubric`）
```bash
./engines/qa_reviewer/review.sh rubric \
  --profile /path/to/creator-profile \
  --stage all \
  --out work/qa_rubric.json
```
根据当前 `public/` 中的 `style_dna.json`（`narrative_logic`、`tone_keywords`、`pacing`）、`edit_grammar.json`（`avatar_policy`、`shot_rhythm`、`motion_fx_profile`、`visual_authenticity_policy`、`bespoke_motion_policy`）与 `brand_visual.json`，动态生成每个阶段的权重与红线，并在 `director` / `editing` 准则中透出核心题材真实媒体实证覆盖与视觉介质多样性要求。

### 2. 反标准化 DNA 对齐硬门禁（`audit-dna`）
```bash
./engines/qa_reviewer/review.sh audit-dna \
  --profile /path/to/creator-profile \
  --shotlist work/shotlist.json \
  --asset-manifest work/assets.json \
  --delivery-manifest work/delivery_manifest.json \
  --evidence-bundle work/evidence.json \
  --fx-plan work/fx_plan.json \
  --avatar-plan work/avatar_plan.json \
  --subtitle-qa work/subtitle_qa.json \
  --cover-spec work/cover_spec.json \
  --fx-insert-report work/fx_insert_report.json \
  --out work/dna_audit.json
```
检查每份产物是否严格匹配当前作者 DNA：
- 视觉主题极性（暖白 vs 深炭）、主背景色与 `motion_fx_profile.fx_family` / `highlight_style` / `transition_style` / `bgm_energy` 是否串台；
- 实配 `fx_ratio` 与 DNA 目标 `fx_density_ratio` 偏差是否越界（触发 `E_DNA_DRIFT`）；
- `avatar_policy.mode == "none"` 时是否误入出镜片段；
- `subtitle_qa` 与 `cover_spec` 是否符合当前作者的字幕字数区间与 `cover_policy`（`forbid_owner_face` / 零线框 / 标题字数与层级上限）；
- 可选 `--source-gates-report` / `--vertical-subtitle-spec` / `--evidence-bundle`：按作者 DNA 动态审查 Gate 3B（`forbid_left_accent_stripe`）、Gate 3C（`max_zoom_scale` 与 `contain` 零裁边）、1:1 圆窗零变形、`vertical_subtitle_policy` 与 4 维源码实证完备性（不同风格预设得出各自 DNA 对齐的差异化审查结论）；
- Opt-In 真实媒体与去单一模板 P0 核查（仅当 DNA 显式声明 `visual_authenticity_policy` / `bespoke_motion_policy` 时触发，命中即输出 `severity: "P0"` 与 `verdict: "REJECT"`）：
  - `E_MISSING_REQUIRED_REAL_MEDIA`：`real_media_ratio < min_real_media_duration_ratio`；
  - `E_MOCK_UI_AS_REAL_DEMO`：`forbid_mock_ui_as_real_demo=true` 且出现模拟假界面演示；
  - `E_UNFULFILLED_P0_ASSET_GAP`：存在未履行的 `P0` 素材缺口；
  - `E_SINGLE_TEMPLATE_MONOTONY`：通用文字信息卡占比超限、单一视觉介质占比超限或不同视觉介质种类不足；
  - `E_CONSECUTIVE_SAME_MEDIUM`：同一视觉介质连续镜头数超限；
  - `E_MISSING_BESPOKE_MOTION_BRIEF`：`require_line_driven_visual_brief=true` 且存在缺失或占位的 `bespoke_motion_brief`；
- 可选 `--fx-insert-report`：拦截已规划却未真实插片（`E_FX_NOT_INSERTED`）或叠层入侵字幕带/左下圆窗安全区（`E_FX_SAFE_ZONE_VIOLATION`）。

### 3. 多视角盲评聚合裁决（`verdict`）
```bash
./engines/qa_reviewer/review.sh verdict \
  --scores work/review_scores.json \
  --profile /path/to/creator-profile \
  --dna-audit work/dna_audit.json \
  --round 1 \
  --out work/qa_verdict.json
```
（`--min-score` 与 `--max-rounds` 省略时自动读取创作者 DNA `qa_and_delivery_policy`，参考示例值 `90.0` / `3` 仅作缺省参考。）
- 只要存在任何 `P0` 项（含评审 `p0_count > 0`、`p0_issues` 或 `--dna-audit` 产出的 `P0` 阻断项），无论评分多高均强制输出 `REJECT`（`p0_veto: true`）；
- 只有无 P0、均分和每位评审达标、已提交审核通过且满足档案要求，才会返回 `PASS`。双评要求两个不同的 `reviewer`，四维实证要求完整的 `code_diff`、`gates_report`、`skill_tests` 和 `invocation_trace`。
- 结构化 `invocation_trace` 核查 `required_stages`、`bypassed` 和 `profile_dna_loaded`。顶层或轨迹中的 `script_audit.cross_family_verified: false` 给出非 P0 警告。旧版非空文本轨迹继续可用。禁用双版后，额外的无配乐交付会产生 `E_UNWANTED_NOMUSIC_EXPORT`。详见[素材与评审契约](../../spec/creator-dna-v1/SPEC.md#素材与评审契约)。
- `total_p0 == 0` 且未达标且 `round < max_rounds` → 生成结构化 `repair_ticket` 定点返修单（`REPAIR_REQUIRED`）；
- `total_p0 == 0` 且 `round >= max_rounds` 仍未通过 → 自动熔断并输出 `ESCALATE_TO_OWNER`，交创作者拍板。

### 4. 自检测试（`test`）
```bash
./engines/qa_reviewer/review.sh test
```
