# `creator-dna/v1` 开放个人风格档案标准

`creator-dna/v1` 是一套面向自媒体创作者与 Agent 协作的**开放、可校验、可分享、分层隔离**的风格档案规范。任何支持 Agent Skills 或本地 Python 工具链的宿主 Agent（如 Claude Code、Codex、Antigravity、OpenCode 等）都可以直接读取同一套档案驱动选题、口播、配音、导演、剪辑、数字人出镜与复盘流程。

## 1. 核心分层设计：`public/` vs `private/`

```text
<creator-profile>/
├── public/                        # 可安全分享、导出、版本管理与社区交换的纯结构化风格层
│   ├── profile.json               # 档案元数据、版本、目标受众与导出策略
│   ├── style_dna.json             # 说话节奏、句式特征、口语习惯、去 AI 味规则与标杆拆解方法论
│   ├── brand_visual.json          # 配色体系、字体层级、封面语法、字幕样式与背景音乐曲风
│   ├── edit_grammar.json          # 片种预设、冷开场结构、出镜配比与切镜节奏语法
│   ├── channel_dna.json           # 赛道定位、多平台规范、热词策略、对标信源与选题权重
│   ├── voice_lexicon.json         # 行业英文术语、中英混读与多音字读音词库
│   └── growth_roadmap.md          # 可选：由复盘闭环迭代生成的内容演进路线图
└── private/                       # 仅存本地、绝不打包进公开风格包的私有资产层
    ├── corpus/                    # 个人原始文稿、历史转写与脱敏前语料
    ├── voice/                     # 本地参考音频、录音母轨与声音微调权重指针
    ├── avatar/                    # 个人数字人权重指针、参考底图、母片与闭口静听原子
    └── analytics/                 # 创作者自带的平台后台导出数据（BYOD）
```

## 2. 六份核心契约说明

| 文件 | Schema | 核心用途 |
| --- | --- | --- |
| `public/profile.json` | `profile.schema.json` | 标识档案 ID、名称、版本、`schema_version: "creator-dna/v1"`、语言与共享许可 |
| `public/style_dna.json` | `style_dna.schema.json` | 描述口语节奏、句长区间、过渡词、口癖比例、去 AI 味检查阈值及吸收的标杆方法论 |
| `public/brand_visual.json` | `brand_visual.schema.json` | 定义背景/主强调/辅强调/文字色、字体策略、封面构图、精简字幕规则与 BGM 风格 |
| `public/edit_grammar.json` | `edit_grammar.schema.json` | 定义默认片种、冷开场时长、出镜配比（如 ~10% 克制出镜：开场 2–3s + 左下圆窗）、安全区与镜头节奏 |
| `public/channel_dna.json` | `channel_dna.schema.json` | 定义垂直赛道、平台发布口径、标题热词策略、公开 RSS 对标列表与四维选题评分权重 |
| `public/voice_lexicon.json` | `voice_lexicon.schema.json` | 维护行业专词、英文缩写发音映射及中文多音字保护规则 |

## 3. 标杆 UP 主方法论吸收与风格切换

- **拆解吸收**：通过 `creator-profile-coach` 的 `benchmark-adopt` 能力，宿主 Agent 可将顶级创作者的公开内容逻辑、叙事结构、剪辑节奏、数据规律与发展方向整理为结构化 JSON，合入你自己的 `public/` 档案，再结合整套 Skill 推演后续选题与内容。
- **即插即换**：社区公开包仅包含 `public/` 层结构化方法论与视觉语法。导入新的公开风格包（如 `tech-warm-paper` ↔ `geek-dark-minimal`）即可一键切换视觉与剪辑节奏，同时完整保留你本地 `private/` 里的个人资产。

## 4. 安全与兼容性原则

- **零外部密钥强绑**：全部校验、统计、导入导出均由纯 Python 标准库确定性完成，所有认知分析由用户当前宿主 Agent 原生执行。
- **零平台爬虫**：数据与对标信息采用创作者自带材料（BYOD）和公开结构化元数据。
- **发版硬门禁**：公开分享或导出 `.zip` 前自动通过 `privacy_release_gate.py` 校验，确保不包含任何私有路径、媒体文件、权重文件或个人信息。
- **语义化演进**：`v1` 内仅做向后兼容的新增字段；每个 JSON 均设置 `additionalProperties: false` 以保证字段拼写错误能被即时捕获。

## Baseline v1.1 可选扩展字段（全链路 DNA 驱动与爆款基因自进化）

为确保全部 10 个 Skill 围绕作者个人风格动态调整并完成「复盘 → 爆款基因 → 回写 DNA → 下游变化」自进化飞轮，新增三组向后兼容的可选字段：

1. `edit_grammar.json -> motion_fx_profile`：`fx_family`、`fx_density_ratio`（`0.05..0.95`）、`highlight_style`、`transition_style`、`subtitle_motion`、`bgm_energy`、`cue_tag_map`（语义标签到作者专属特效配方的映射）；
2. `style_dna.json -> narrative_logic`：`reasoning_pattern`、`hook_style`、`density_level`；
3. `channel_dna.json -> viral_genes`：`generation`（随迭代自增）、`winning_hook_patterns`、`winning_title_formulas`、`proven_topic_angles`、`optimal_duration_sec`、`effective_fx_density_range`、`effective_avatar_ratio_range`。

## Baseline v1.2 可选扩展字段（生产级视觉/同步/圆窗/合规硬门禁）

在完全保持 v1.0 / v1.1 向后兼容的前提下，新增 11 组可选顶层扩展对象，由作者个人 DNA 动态开关各生产级门禁（不同风格预设可启用不同规则，绝不强行一刀切）：

- **`brand_visual.json`**：
  - `palette`：7 个基础色键（必填）+ 8 个可选扩展语义色键（`bg_primary`/`bg_secondary`/`accent_bright`/`highlight`/`focus_ring`/`status_good`/`status_bad`/`dark_bg`）；
  - `card_surface_style`：卡片视觉语法（`design_language`、`window_chrome` 均支持自定义 slug；推荐如 `mac_minimal_solid_block`、`dark_neon_frame`、`editorial_outline`、`glass_elevated`）；
  - `cover_policy`：封面约束（`forbid_owner_face`、`forbid_wireframe_and_crosshair`、`max_text_layers`、`max_headline_chars` 放宽至 `80`、`required_ratios` 支持任意 `^\d+:\d+$`、`thumbnail_blind_test_px`）；
  - `vertical_subtitle_policy`：竖屏独立字幕与落版卡规范（`source_mode`、`font_size_px`、`safe_bottom_min_pct` 范围 `[10, 60]`、`safe_right_max_pct` 范围 `[60, 98]`、`endcard_hold_sec`、`endcard_bgm_fadeout_sec`，单字段范围由 Schema 单一真相源管控）；
  - `audio_playback_distinction`：成片响度上限与双风格视频回放声场区分参数。
- **`edit_grammar.json`**：
  - `avatar_policy`：支持 `none` / `hybrid_restrained` / `circle_only` / `talking_head` / `full_host` / `custom`，支持自定义 `circle_position_norm`（`[cx/W, cy/H]`）与 `circle_fade_sec`；
  - `layout_grammar`：左右分屏（`split_left_ratio + split_right_ratio ≈ 1.0`）、`media_fit_mode`（`contain`/`fit`/`cover`/`fill`）、`max_zoom_scale`（`1.0..4.0`）、`forbid_code_and_dark_terminal`、`require_circular_flywheel_for_loop`、`skill_scope_hud_enabled`、对比滑块行程与安全视口；
  - `sync_and_capture_policy`：词级 ASR 声画同步、真实浏览器录屏、动效源码溯源与防静态占比门槛；
  - `avatar_crop_policy`：圆窗 1:1 人脸居中裁切与零变形阈值、`loudnorm_before_silence_gate`、`alphamerge_at_t0_before_setpts` 与音锁后置渲染策略；
  - `qa_and_delivery_policy`：4 维源码实证交付、模型无关双路独立多模态复检（`require_dual_independent_multimodal_review`）、审校阈值与轮数、增量外科重渲开关。
- **`style_dna.json`**：
  - `expression_guardrails`：禁用提纲目录开场、空洞排比、营销鸡汤过场（支持自定义 `banned_bridges`/`jargon_terms`）、句间物理停顿底线（`sentence_break_pause_min_ms`）与单拍重配 SHA-256 锁定。
- **`channel_dna.json`**：
  - `platforms`：`platform` 放宽为通用小写 slug（`^[a-z0-9_-]{2,32}$`），支持任意平台；
  - `title_grammar`：短标题字数区间（`preferred_char_range`）、分平台字数上限（`platform_max_chars`）、可选模板与禁用词清单；
  - `platform_compliance_gates`：通用全局禁词 `global_banned_terms` + 按平台映射 `per_platform.<platform_slug>`（`forbid_external_urls`、`strict_zero_terms`、`require_dedicated_sanitized_assets`、`highlight_duration_sec`、`publish_notes`）。

## Baseline v1.2.1 零硬编码与显式声明即生效原则（Opt-In by Presence）

- 引擎代码不内置特定创作者审美默认值、特定平台分支或特定厂商模型代号；DNA 未声明的可选策略在引擎端自动跳过（`enforced: false`）。
- 单字段取值范围由 `spec/creator-dna-v1/*.schema.json` 单一真相源管控，`validator.py` 仅负责跨字段逻辑不变量校验。
- `profile.language` 支持任意 BCP-47 语种标签以及 `bilingual` / `multilingual`。

## Baseline v1.2.2 可选扩展字段（真实媒体实证与去单一模板定制动效门禁）

在完全保持 v1.0–v1.2.1 向后兼容与 `Opt-In by Presence` 原则的前提下，于 `edit_grammar.json` 新增两组可选策略对象（空白档案 `blank-neutral` 默认不声明，声明后才在导演、剪辑与独立质检链路生效）：

- **`visual_authenticity_policy`**：真实媒体实证门禁
  - `require_real_media_for_visual_topics`（boolean）：视觉/生图/生视频等题材要求真实媒体实证；
  - `min_real_media_duration_ratio`（number，`[0, 1]`）：真实媒体镜头时长占比下限；
  - `forbid_mock_ui_as_real_demo`（boolean）：禁止用模拟假网页/假界面冒充真实工具演示；
  - `block_render_on_unfulfilled_p0_gaps`（boolean）：存在未履行的 `P0` 必选素材缺口时在渲染/剪辑前 Fail-Fast 阻断；
  - `require_creator_copyboard_for_web_tools`（boolean）：涉及外部网页工具采集时导出通用离线一键采集看板（工具名称从 `asset_gap_list[].tool_name` 读取，零硬编码）。
- **`bespoke_motion_policy`**：去单一模板与台词驱动定制动效门禁
  - `require_line_driven_visual_brief`（boolean）：要求每镜提供非空、非占位的台词驱动视觉/动效简报（`bespoke_motion_brief`）；
  - `max_saas_text_card_ratio`（number，`[0, 1]`）：通用文字信息卡片占比上限；
  - `max_single_visual_medium_ratio`（number，`[0, 1]`）：单一视觉介质时长占比上限；
  - `max_consecutive_same_medium`（integer，`>= 1`）：同一视觉介质连续出现镜头数上限；
  - `min_distinct_visual_media`（integer，`>= 1`）：整片最少覆盖的不同视觉介质种类数。

当 DNA 显式声明上述策略且产物违背任一红线时，`creator-qa-reviewer` 将其升格为 `severity: "P0"` 一票否决项，强制裁决为 `REJECT`。

## 素材与评审契约

`channel_dna.publish_defaults.dual_bgm_export` 省略或为 `true` 时兼容双版。显式为 `false` 时，交付清单和命令省略 `no_bgm`。QA 若在交付物或证据中发现 `nomusic` 或 `no_bgm` 版本，报告 `E_UNWANTED_NOMUSIC_EXPORT`。

导演的 `planned_real_media_ratio` 仅用于规划。正式 `real_media_ratio` 从 `t_start` 和 `t_end` 计算，要求按镜头绑定可探测的本地素材。导演校验、剪辑和 QA 可共用如下 `--asset-manifest`。

```json
{
  "assets": [{"shot_id": "S01", "path": "media/capture.mp4"}],
  "fulfilled_gap_ids": ["approval"],
  "copyboard_path": "director_out/asset_copyboard.html"
}
```

`fulfilled_gap_ids` 可关闭无文件要求的任务，不能替代 `requires_media` 的素材，也不增加真实时长。只有显式打开 `block_render_on_unfulfilled_p0_gaps` 才按未兑现 P0 阻断。启用网页采集看板要求时，带 `tool_name` 的任务需匹配已导出的看板。存在 `bespoke_motion_policy` 时，同一 `generated_image_path` 或 `generated_image_id` 跨镜出现会触发 `E_DUP_GENERATED_IMAGE`，显式 `reusable_reference: true` 的镜头除外。

启用双评时，`reviews` 必须含两个不同的 `reviewer`，分数为 0–100 的有限数。启用四维证据时，`verdict` 必须收到同一档案的通过报告，`audit-dna` 核验非空的 `code_diff`、`gates_report`、`skill_tests`、`invocation_trace`。旧的非空文本轨迹仍可用，结构化轨迹可传步骤列表或如下对象。

```json
{
  "required_stages": ["script", "director"],
  "profile_dna_loaded": true,
  "steps": [{"stage": "script", "status": "completed"}, {"stage": "director", "status": "passed"}],
  "script_audit": {"cross_family_verified": true}
}
```

证据顶层、轨迹或步骤的 `bypassed: true` 和 `profile_dna_loaded: false` 分别触发 P0 `E_SKILL_BYPASS_DETECTED` 和 `E_DNA_NOT_LOADED`。声明的必经阶段缺失、跳过或失败会触发 P0 `E_WORKFLOW_STEP_SKIPPED`。证据顶层或轨迹内的 `script_audit.cross_family_verified: false` 产生非 P0 提示 `W_SAME_FAMILY_SCRIPT_AUDIT`。
