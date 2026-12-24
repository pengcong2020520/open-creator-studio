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
