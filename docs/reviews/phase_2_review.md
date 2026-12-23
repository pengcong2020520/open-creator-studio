# `open-creator-studio` Phase 2 基线对照评审报告（Round 2 终审通过）

> **评审基线**：`docs/MASTER_PLAN.md`（Baseline v1.0，核查范围：`R01–R05`、`P2-01` ~ `P2-08`）  
> **评审分支**：`feat/phase2-production-skills-part2-and-docs`（PR #7，终审提交 `af4ab36`）  
> **评审方式**：独立只读全量代码/Schema/文档对照审计 + 本地全量单元测试、发版门禁、CLI `--help` 与跨 Skill 临时目录实跑验真（只读零改动，临时目录均已即时清理）  
> **评审轮次**：Round 1（`7.1 / 10`，`FIX_BEFORE_MERGE`，检出 3 P0 / 5 P1 / 6 P2）→ Round 2 复审（**`9.6 / 10`**，**`PASS_MERGE_PHASE2`**，**0 P0 / 0 P1**）

---

## 一、实跑验证命令与结果

所有验证均在仓库根目录干净实跑（未修改任何仓库文件，临时目录均即时清理）：

| 验证项 | 执行命令 | 实测结果 |
| --- | --- | --- |
| 全仓一键总检与严格门禁 | `./scripts/run_all_tests.sh` | **PASS（12/12 阶段退出码 0，`ALL_TESTS_AND_GATES_PASSED`）**：`privacy_release_gate.py --strict`（`files_scanned: 116`, `python_files_ast_checked: 63`, `text_files_scanned: 116`, `images_scanned: 0`, `vision_status: "not_needed"`, `violation_count: 0`）；根目录单测与 9-Skill 真串联 E2E `27/27`；9 套引擎各自测试全绿（`profile_coach 11` / `clone_mentor 8` / `growth_retro security-check 0 违规 + 13` / `topic_scout 2` / `script_style 4` / `voice_tts 7` / `video_director 3` / `digital_human 9` / `video_editing 4`）。 |
| 9 套引擎根 CLI `--help` | 全部 9 个 `engines/*/*.sh --help` | **PASS（9/9 退出码 0）**：`avatar.sh --help` 正确渲染 `~10%`（零字典乱码）；`retro.sh --help` 已统一为 `creator-growth-retro`。 |
| Skill 列表与空格路径安装模拟 | `./scripts/install_skills.sh --list` 与 `--dry-run --target "<tmp_with_spaces>"` | **PASS**：正确识别全部 9 个 `creator-*` Skill，含空格目标目录安全无分词错误（临时目录已清理）。 |
| 隐私/旧前缀/本机路径全仓扫查 | 全仓正则检索旧前缀、本机绝对路径与私有标识 | **PASS（`ZERO_HITS`）**：0 本机绝对路径、0 个人姓名/账号/私有权重名、0 旧命名残留。 |
| 跨 Skill 真实契约与边界冒烟 | 临时目录独立串跑 `strip-cues -> normalize(polyphone_hints) -> stitch(gap=500ms & gap=0ms) -> director plan -> avatar plan + schema check -> edit subtitle-lint / master-plan / compose-overlay` | **PASS（`ALL_ROUND2_SMOKE_CHECKS_PASSED`）**：实测 `B02` 间隔时间轴精确为 `1.1s–1.7s`、等功率重叠精确为 `0.564s–1.164s`、`polyphone_hints` 命中 `口癖/调优`、独立行 `PAUSE_CLICK_PLAY` 独立插入 `insert` 镜而不污染 `S01`、短片 `shotlist` 直通 `avatar.sh plan` 且 100% 匹配 `avatar_plan.schema.json`、`audio_manifest.json` 直通 `edit.sh subtitle-lint`、`master-plan` 流索引 `< -i 数量`、`compose-overlay` 含 `format=rgba`/`geq=` 圆形蒙版与动态 `st=4.760`。 |

---

## 二、基线需求逐项追踪表

### 2.1 五条核心原则（`R01–R05`）

| 编号 | 基线原则摘要 | 状态 | 精确代码与实测实证 |
| --- | --- | --- | --- |
| **`R01`** | 宿主 Agent 原生、0 外部付费 LLM API Key 强绑、纯确定性本地引擎 | `DONE` | 全仓 63 个 `.py` 与 11 个 `.sh` 均基于 Python 标准库（可选本地 `ffmpeg`/`ffprobe`），0 外部付费 LLM API Key/SDK 强绑；9 份 `skills/creator-*/SKILL.md` 均遵循开放 Agent Skills 规范。 |
| **`R02`** | `creator-dna/v1` 公私双分层（`public/` 6 JSON + 可选 `growth_roadmap.md`；`private/{corpus,voice,avatar,analytics}`）与导入导出换肤 | `DONE` | 9 套 Skill 全部原生对齐 `public/` 与 `private/{corpus,voice,avatar,analytics}`；`voice_lexicon.schema.json:38` 已补可选 `tts_replace` 且 `voice_tts` 透出 `polyphone_hints`；`avatar_plan.schema.json:30` 已补 `registry_loaded` 并与 `plan_avatar()` 100% 一致；`test_phase2_full_9skill_e2e.py` 实证 `tech-warm-paper` 与 `geek-dark-minimal` 双预设全链路无缝切换。 |
| **`R03`** | 实证最优模型选型固化（`Qwen3-TTS`、`InfiniteTalk 14B 720P`、`MuseTalk 1.5`）与全套外围工程化 | `DONE` | `voice_tts` 固化边界保护词库、中英 `spoken_unit_len`、防误提速锁（`tempo <= 1.00`）、最大 RMS 声道选择、真实房声尾气口修补、精确时间轴等功率拼接与 FFT 频谱倾斜门禁；`digital_human` 固化 ~10% 克制配比、`remote/` 四件套真实可执行实现（87f 真实 WAV 补零与裁回重封、Whisper `-35 dBFS` 2.0s 全零波静音特征门控 + `0.65/0.50` 边缘平滑 + `fixed_closed_ref` + `-1f` 提前量、PyTorch 2.6+ `weights_only=False`、`hf_transfer` 先装后开）、4-Cell Drive 持久化退卡 Notebook、6 道硬门禁与 RGBA 圆形 Alpha 叠层滤镜。 |
| **`R04`** | 0 爬虫 BYOD 数据自进化飞轮 + AST 静态硬门禁 | `DONE` | `scripts/privacy_release_gate.py --strict`（63 个 Python 文件 AST 全检）与 `engines/growth_retro/src/security_lint.py`（24 类绕过拦截）双门禁 0 违规；`growth_retro` 与 `topic_scout` 全量 BYOD，支持 5 环节漏斗归因、迭代路谱与内存 Schema 校验原子回写 `public/`。 |
| **`R05`** | 开源零真人 / 零隐私 / 正面实用表达 | `DONE` | 全仓 0 真人图片/音视频/权重文件、0 本机路径、0 个人标识/私有哈希、0 旧命名残留；文档、代码与 9 份 `SKILL.md` 表达正面实用。 |

### 2.2 Phase 2 里程碑交付项（`P2-01` ~ `P2-08`）

| 编号 | 里程碑交付项 | 状态 | 精确代码与测试实证 |
| --- | --- | --- | --- |
| **`P2-01`** | 教练 3 `creator-growth-retro`（0 爬虫 BYOD 迁入，全量 P1 清零） | `DONE` | `skills/creator-growth-retro/SKILL.md` + `engines/growth_retro/`（命名已统一为 `creator-growth-retro`）：BYOD 入库、5 环节定量归因、口播亲改 Diff、`creator-dna/v1` 兼容补丁与内存校验原子回写，`security-check` 0 违规 + 13/13 单测 PASS；同时收口 Phase 1 遗留的 2 项 `clone_mentor` P2 备忘。 |
| **`P2-02`** | 生产 1 `creator-topic-scout`（解耦读 `channel_dna.json` + `growth_roadmap.md` + BYOD 快照） | `DONE` | `engines/topic_scout/src/{scoring,cli}.py` 读取 `channel_dna.json`、`growth_roadmap.md` 与 `private/analytics/latest/summary.json`，实现 4 维加权打分、重复饱和扣分、标题极限词净化与 `topic_brief.json` 锁定，2/2 单测 + 集成测试 PASS。 |
| **`P2-03`** | 生产 2 `creator-script-style`（宿主 Agent 原生 + RAG + `deai_linter` + 三层返修闭环） | `DONE` | `engines/script_style/src/{retriever,linter,cues,review_gate,cli}.py` 实现纯标准库 BM25 检索（私有 RAG 优雅回退公开 `style_dna.json`）、去 AI 味/极限词/外链/括号平衡硬门禁、3 轮熔断、`>=90%` 盲评门禁与 0 残留 `strip-cues`（含独立行 `PAUSE_CLICK_PLAY` `standalone`/`insert_after_beat` 标记），4/4 单测 PASS。 |
| **`P2-04`** | 生产 3 `creator-voice-tts`（L0 Zero-Shot + `v2.6` 全套工程化） | `DONE` | `engines/voice_tts/src/{normalizer,pace,audio_ops,render_cmd,cli}.py` 完整落地 `polyphone_hints` + 可选 `tts_replace`、中英 `spoken_unit_len`、超速防误提速锁、最大 RMS 声道选择、房声尾气口修补、精确 `gap>0`/`gap==0` 时间轴拼接 + `--plan` 文本回填、FFT 频谱倾斜质检与 L0/L1/L2 命令（含 `adapter_note`），7/7 单测 PASS。 |
| **`P2-05`** | 生产 4 `creator-video-director`（动态注入 `brand_visual.json` + `edit_grammar.json`、5 大硬门禁 + HTML 分镜板） | `DONE` | `engines/video_director/src/{director,cli}.py` 实现双主题动态换肤、5 大可执行硬门禁、0 外链 CDN 单文件离线 HTML 分镜板、独立 `audio_wave_stage` 插播镜与短片 `avatar_budget` 前置收敛，3/3 单测 PASS。 |
| **`P2-06`** | 生产 5 `creator-digital-human`（~10% 克制出镜、87f 补零、`v2.3` 静音门控 + `-1f`、6 道硬门禁） | `DONE` | `engines/digital_human/remote/` 4 个真实可执行脚本 + `src/digital_human.py` 4-Cell AST 校验 Drive 持久化退卡 Notebook（0 `files.download(`、0 `cv2.addWeighted`）+ 6 道硬门禁 3 轮熔断 + `avatar_plan.schema.json` 严格一致 + RGBA 圆形 Alpha 叠层与动态淡出，9/9 单测 PASS。 |
| **`P2-07`** | 生产 6 `creator-video-editing`（双主题动效 Token、精简字幕门禁、封面校验、`-11 LUFS` 同源双版、24MB QA 包） | `DONE` | `engines/video_editing/src/{editing,cli}.py` 实现严格精简字幕门禁（口水词/下限/上限/单字孤条/跨条断词/单字幕、保留英文空格、兼容 `audio_manifest.json` 字典与 `--auto-clean`）、双主题 Token 与下划线像素规则、160px 封面审计、流索引严谨的同源双版 `-11 LUFS` 母带方案与全平台标题/摘要极限词净化，4/4 单测 PASS。 |
| **`P2-08`** | 根目录统一安装与总检入口 + 双语 `README` / `CONTRIBUTING` + CI + 独立基线评审 | `DONE` | `scripts/install_skills.sh`（支持 `--list`/`--dry-run`/`--agent`/`--target`/`--copy` 与空格路径）、`scripts/run_all_tests.sh`、`.github/workflows/ci.yml`、对称中英文 `README.md` / `README_EN.md`、`CONTRIBUTING.md` 全部就位且 0 死链，12/12 总检与本次独立 Round 2 复审裁决 **`PASS_MERGE_PHASE2`**。 |

---

## 三、Round 1 → Round 2 缺陷清零闭环表

| 编号 | 级别 | Round 1 缺陷摘要 | Round 2 复核结论与实证 |
| --- | --- | --- | --- |
| `P0-1` | P0 | `digital_human` 的 `remote/` 四件套与 Colab Notebook 空壳占位 | **CLOSED** — `engines/digital_human/remote/{remote_setup_it720,remote_setup_mt15_base,remote_run_it720_single,remote_run_mt15_v23}.py` 完整落地真实依赖安装（`hf_transfer` 先装后开）、PyTorch 2.6+ `weights_only=False`、87f 真实 WAV 补零与 `ffmpeg` 裁回重封、Whisper `-35 dBFS` 静音门控（`0.65/0.50/1.0`）+ `fixed_closed_ref` + `-1f` 偏移；`digital_human.py:249-410` 生成 4-Cell AST 校验 Drive 持久化 Notebook（调用真实 `./remote/`、SHA-256 核验、`try/finally` 刷盘退卡、0 `files.download(`、0 `cv2.addWeighted`），经 `test_remote_scripts_real_logic` 与 `test_pack_bundle_ast_and_zero_banned_calls` 验真。 |
| `P0-2` | P0 | `video_editing` `build_master_plan` `ffmpeg` 流索引 `[2:a]` 越界崩溃且缺显式映射 | **CLOSED** — `engines/video_editing/src/editing.py:243-260` 已为 `cmd_no_bgm` 补 `-map 0:v:0 -map 1:a:0 -shortest`、`cmd_with_bgm` 修正为 `[1:a]volume=-12.5dB[b];[0:a][b]amix=inputs=2:duration=first:normalize=0[aout]` + `-map 0:v:0 -map [aout]`、`bgm_wav=None` 时置 `None` + `requires_bgm_wav=true`，经流索引上界单测与独立冒烟验真。 |
| `P0-3` | P0 | `voice_tts` `overlap_stitch` 写入 `audio_manifest.json` 的逐拍时间戳偏移出错 | **CLOSED** — `engines/voice_tts/src/audio_ops.py:173-224` 已改为按实际写入样点 `seg_start_n`（含 `gap_n > 0` 与 `gap_n == 0` 等功率重叠 `-f`）精确计算 `start_s`/`end_s`，经单测及独立冒烟实证 `B02` 精确对齐 `1.1s–1.7s`（500ms 间隔）与 `0.564s–1.164s`（36ms 重叠）。 |
| `P1-1` | P1 | `digital_human` `compose-overlay` 缺圆形 Alpha 遮罩、硬编码 `st=2.0`、`dry_run` 恒真且 `--manifest` 混用 | **CLOSED** — `engines/digital_human/src/digital_human.py:466-586` 与 `cli.py:51-59,102-112` 已加入 `format=rgba` + `geq` 抗锯齿圆形 Alpha 蒙版、按时长动态计算 `st = dur - fade_sec`、区分 `--clip` 与 `--manifest` JSON 解析、修正 `dry_run=bool(args.dry_run)`，经单测与独立冒烟验真。 |
| `P1-2` | P1 | `avatar_plan.json` 输出 `registry_loaded` 违反 `avatar_plan.schema.json` `additionalProperties: false` | **CLOSED** — `engines/digital_human/schema/avatar_plan.schema.json:30` 已补 `"registry_loaded": { "type": "boolean" }`，并在 `test_digital_human.py:54-62` 与独立冒烟中验证双预设零多出键。 |
| `P1-3` | P1 | 3 处跨 Skill 契约断层与 9-Skill E2E 未真串联 | **CLOSED** — `voice_tts stitch --plan` 回填文本与默认间隔 + `video_editing subtitle-lint` 兼容 `{"beats": [...]}`；`script_style cues.py` 标记独立行 `PAUSE_CLICK_PLAY` + `video_director` 插入独立 `audio_wave_stage` 不覆写 `S01` 且预检 `avatar_budget`；`tests/test_phase2_full_9skill_e2e.py` 已实现全 9-Skill 真串联验真。 |
| `P1-4` | P1 | `subtitle-lint` 漏检下限与口水词并误删英文空格；`package_delivery` 漏净标题极限词 | **CLOSED** — `engines/video_editing/src/editing.py:32-117,315-374` 默认严格拦截 `E_FILLER_RESIDUE` 与 `E_LINE_TOO_SHORT`（并提供 `--auto-clean`）、`_normalize_spacing_keep_latin` 保留英文词间空格、`package_delivery` 对全平台标题与摘要统一去极限词（洁净平台同时去 URL）。 |
| `P1-5` | P1 | `voice_tts` `polyphones` 逻辑为跨 Schema 死代码 | **CLOSED** — `spec/creator-dna-v1/voice_lexicon.schema.json:38` 增加可选 `tts_replace`；`engines/voice_tts/src/normalizer.py:130-141,238,251` 对命中多音字输出 `polyphone_hints` 并统计 `polyphone_hints_count`，经单测与独立冒烟验真。 |
| `P2-1..6` | P2 | `avatar.sh --help` `%` 乱码、双语 README 不对称、`owner-growth-retro` 旧名、`install_skills.sh` 空格路径、ch0 硬取与 `adapter_note`、`silent_listen` 与 `request_manual_circle` | **CLOSED** — 全部 6 项 P2 均已在源码、脚本、文档与单元测试中完整收口并实跑验真。 |

---

## 四、9 套 Skill 契约衔接与 `SKILL.md` / CLI 对齐核对表

| # | Skill | CLI 入口 | 跨 Skill 输入/输出契约与对齐状态 |
| --- | --- | --- | --- |
| 1 | `creator-profile-coach` | `./engines/profile_coach/coach.sh` | **PASS** — `public/` 6 JSON + `private/{corpus,voice,avatar,analytics}` 标准化供给全链路。 |
| 2 | `creator-clone-mentor` | `./engines/clone_mentor/mentor.sh` | **PASS** — 读 `voice_lexicon.json`，Phase 1 两项 P2 备忘已清零，产出对齐本地 `private/{voice,avatar}/`。 |
| 3 | `creator-growth-retro` | `./engines/growth_retro/retro.sh` | **PASS** — BYOD 写 `private/analytics/latest/summary.json`，经 `creator-dna/v1` Schema 校验安全回写 `public/`。 |
| 4 | `creator-topic-scout` | `./engines/topic_scout/scout.sh` | **PASS** — 消费 `channel_dna.json`、`growth_roadmap.md` 与 `private/analytics/latest/summary.json`，锁定 `topic_brief.json`。 |
| 5 | `creator-script-style` | `./engines/script_style/script.sh` | **PASS** — BM25 召回 + 去 AI/合规硬门禁 + `>=90%` 盲评；`strip-cues` 输出 `clean.txt` 与含 `standalone` 标记的 `director_cues.json`。 |
| 6 | `creator-voice-tts` | `./engines/voice_tts/voice.sh` | **PASS** — 消费 `clean.txt` + `voice_lexicon.json`（含 `polyphone_hints`）；`stitch --plan` 输出精确时间轴与文本的 `audio_manifest.json`。 |
| 7 | `creator-video-director` | `./engines/video_director/director.sh` | **PASS** — 消费 `audio_manifest.json` + `director_cues.json` + `brand_visual.json` + `edit_grammar.json`，输出通过 5 门禁的 `shotlist.json` 与双主题离线 HTML 分镜板。 |
| 8 | `creator-digital-human` | `./engines/digital_human/avatar.sh` | **PASS** — 消费 `shotlist.json` 与 `edit_grammar.json`，产出合规 `avatar_plan.json`、4 个真实可执行 `remote/` 脚本、4-Cell Drive 持久化退卡 Notebook、6 门禁校验与 RGBA 圆形叠层命令。 |
| 9 | `creator-video-editing` | `./engines/video_editing/edit.sh` | **PASS** — 直接兼容上游 `audio_manifest.json` 与字幕列表，输出严格精简 `.srt`、双主题 Token、160px 封面审计、流索引严谨的同源双版 `-11 LUFS` 母带方案与多平台洁净交付包。 |

---

## 五、收尾细项（已随本次合入顺手收口）

1. **`SKILL.md` 新增可选参数与双语 README 状态同步**：同步补录 `voice.sh stitch --plan`、`avatar.sh compose-overlay --clip/--clip-duration-sec`、`edit.sh subtitle-lint --auto-clean`，并在 `README.md` / `README_EN.md` 将 Phase 2 标为已完成并链接本评审报告 `docs/reviews/phase_2_review.md`。
2. **`safe_extract_tar` 前缀边界加固**：在 `engines/digital_human/src/digital_human.py` 使用 `os.path.commonpath` 校验解压目标路径边界，彻底杜绝同级前缀碰撞。

---

## 六、总评分与终审裁决

- **总评分**：**`9.6 / 10`**（`0 P0` / `0 P1`）
- **终审裁决**：**`PASS_MERGE_PHASE2`**

> Phase 2 全部交付物（第 3 位教练 Skill + 6 大解耦生产 Skill + 9-Skill 统一安装/总检/CI 与双语门面）已对照 `docs/MASTER_PLAN.md`（`R01–R05`、`P2-01` ~ `P2-08`）全部达标，Round 1 检出的 3 P0 / 5 P1 / 6 P2 缺陷全部实证清零，全仓严格发版门禁、12 阶段测试套件与独立跨 Skill 冒烟全绿通过。批准归档本评审报告、合并 PR #7 至 `main`，并正式启动 Phase 3 独立私有档案全链路实战出片。
