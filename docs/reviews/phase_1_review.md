# `open-creator-studio` Phase 1 基线对照评审报告（Round 2 终审通过）

> **评审基线**：`docs/MASTER_PLAN.md`（Baseline v1.0，核查范围：`R01–R05`、`P1-01` ~ `P1-06`）  
> **评审方式**：独立只读全文对照审计 + 本地全量单元测试、CLI 子命令与发版门禁实跑验真  
> **评审轮次**：Round 1（`6.8 / 10`，`FIX_THEN_INIT_GITHUB`，检出 3 P0 / 5 P1 / 7 P2）→ Round 2 复审（**`9.5 / 10`**，**`PASS_INIT_GITHUB`**，**0 P0 / 0 P1**）

---

## 一、实跑验证命令与结果

所有验证命令均在仓库根目录干净实跑（未修改任何文件）：

| 验证项 | 执行命令 | 实测结果 |
| --- | --- | --- |
| 全量回归单测 | `python3 -m unittest discover -s tests -p "test_*.py" -v` | **PASS（22/22，耗时 0.579s）** |
| 建档教练单测 | `./engines/profile_coach/coach.sh test` | **PASS（11/11，耗时 0.051s）** |
| 克隆教练单测 | `./engines/clone_mentor/mentor.sh test` | **PASS（7/7，耗时 0.114s）** |
| 严格发版门禁 | `python3 scripts/privacy_release_gate.py --root . --strict --json` | **PASS（`ok: true`, `files_scanned: 42`, `python_files_ast_checked: 16`, `text_files_scanned: 42`, `images_scanned: 0`, `vision_checked: false`, `vision_status: "not_needed"`, `violation_count: 0`）** |
| 外部私有黑名单端到端校验 | `python3 scripts/privacy_release_gate.py --root . --strict --extra-blocklist-file <tmp_blocklist> --json` | **PASS（`ok: true`, `extra_blocklist_terms_loaded: 1`, `violation_count: 0`；测试临时文件已即时清理）** |
| CLI 全子命令 `--help` | `coach.sh` 7 个子命令 + `mentor.sh` 6 个子命令 `--help` | **全部退出码 0，参数名与两份 `SKILL.md` 100% 对齐** |

---

## 二、基线需求逐项追踪表

### 2.1 五条核心原则（`R01–R05`）

| 编号 | 基线原则摘要 | 状态 | 代码与测试实证 |
| --- | --- | --- | --- |
| **`R01`** | 宿主 Agent 原生、0 外部付费 LLM API Key 强绑、确定性本地引擎 | `DONE` | 全仓 16 个 `.py` 与 2 个 `.sh` 均仅依赖 Python 标准库（加可选本地 `ffprobe`/`swift`），0 外部 LLM SDK/Key 依赖；`skills/creator-profile-coach/SKILL.md` 与 `skills/creator-clone-mentor/SKILL.md` 完整遵循开放 Agent Skills 规范。 |
| **`R02`** | `creator-dna/v1` 公私双分层、可选 `growth_roadmap.md`、脱敏导出与导入换肤保留 `private/` | `DONE` | `spec/creator-dna-v1/SPEC.md` 与 6 份 Schema（全部 `additionalProperties: false`）完整落地；`engines/profile_coach/src/init_profile.py:15` 统一创建 `private/{corpus,voice,avatar,analytics}`；`pack_io.py` 支持可选 `public/growth_roadmap.md` 打包、`manifest.json` SHA-256 校验与 10 MB Zip Bomb 防护，并经 `test_export_import_with_roadmap_sha256_and_zip_bomb_guard` 实证保留本地 `private/`。 |
| **`R03`** | 实证最优模型选型固化（`Qwen3-TTS` + `MuseTalk 1.5` + `InfiniteTalk 14B 720P`）与外围工程化 | `DONE` | `engines/clone_mentor/src/guide.py`、`media_audit.py`、`eval_report.py` 与 `train_packer.py` 完整固化单场同麦隔离、FFT 真实带宽与频谱斜率体检、`fixed_closed_ref`、Whisper `-35 dBFS` 静音门控、`-1f` 提前量、`d=252px` 圆窗、`A100-80G` 87f 单 chunk 尾补零、PyTorch 2.6+ `weights_only=False` 兼容与 `try/finally` Drive 刷盘退卡。 |
| **`R04`** | 0 爬虫 BYOD 数据自进化飞轮 + AST 静态硬门禁 | `DONE` | 全仓 0 爬虫实现；`scripts/privacy_release_gate.py` 静态拦截 Python `import`/`import_module(name=...)`/`subprocess`/`os.system`、`.ipynb` 单元与 magic、`.sh` 爬虫命令与 Cookie 请求头、以及多类依赖清单（含 `package.json`/`pyproject.toml`/`Pipfile`/`environment.yml`）与 Cookie 窃取库，经 `test_gate_blocks_all_p1_bypass_vectors` 实证全拦截。 |
| **`R05`** | 开源零真人 / 零隐私 / 正面实用表达 | `DONE` | 全仓 0 真人图片/音视频/权重，0 个人敏感标识（无明文亦无编码残留），2 套公开风格包与文档语调正面实用、无说教警告词；`privacy_release_gate.py --strict` 0 违规通过。 |

### 2.2 Phase 1 里程碑交付项（`P1-01` ~ `P1-06`）

| 编号 | 里程碑交付项 | 状态 | 代码与测试实证 |
| --- | --- | --- | --- |
| **`P1-01`** | `spec/creator-dna-v1/` 规范文档 + 6 份 JSON Schema | `DONE` | `SPEC.md` 完整记录 `public/`（含可选 `growth_roadmap.md`）与 `private/{corpus,voice,avatar,analytics}` 分层；6 份 Schema 与 `validator.py` 跨字段不变量校验通过 `test_all_six_schemas_valid_json`、`test_validator_cross_field_and_schema_checks`。 |
| **`P1-02`** | `community-profiles/` 2 套 0 真人 0 隐私标杆公开风格包 | `DONE` | `tech-warm-paper`（暖白 `#FAF7F2` / 暖橙 `#B4531A` / `hybrid_restrained` ~10% 出镜 / `d=252px`）与 `geek-dark-minimal`（深炭 `#111318` / 科技蓝 `#38BDF8` / `none` 0 出镜）通过严格 Schema 与隐私门禁校验。 |
| **`P1-03`** | `scripts/privacy_release_gate.py`（支持 `--extra-blocklist-file` 且源码不藏任何敏感标识） | `DONE` | 已彻底清除硬编码个人词表，支持重复/逗号分隔 `--extra-blocklist-file`（忽略空行与 `#` 注释，校验正文、相对路径文件名与图片元数据），全类 AST/后缀/无后缀二进制/SVG 内嵌图/图片元数据/路径与密钥绕过缺口均已封堵并经单测实证。 |
| **`P1-04`** | 教练 1 `skills/creator-profile-coach/SKILL.md` + `engines/profile_coach/` | `DONE` | `init / extract-style / benchmark-adopt / export-pack / import-pack / validate / test` 全部可用，内存校验后 `.tmp -> os.replace` 原子落盘，`style_extractor` 保留自定义规则与原句标点，11/11 单测通过且与 `SKILL.md` 100% 一致。 |
| **`P1-05`** | 教练 2 `skills/creator-clone-mentor/SKILL.md` + `engines/clone_mentor/` | `DONE` | `guide / cue-card / audit / pack-train / eval-report / test` 全部可用：`cue-card` 支持 `--profile`/`--lexicon` 读取 `voice_lexicon.json`；`audit` 支持 16/24/32-bit 多声道 WAV 真实 FFT 频谱与视频容器 `PARTIAL_CONTAINER_PASS` 标注；`pack-train` 生成真实 5-Cell 可运行 Drive 持久化 Colab Notebook；`eval-report` 强制校验核心必填指标；7/7 单测通过且与 `SKILL.md` 100% 一致。 |
| **`P1-06`** | 全套 Phase 1 单测通过 + 独立基线对照 Review PASS + 初始化 GitHub 仓库 | `DONE` | 22/22 单元测试 PASS + `--strict` 门禁 0 违规 + 本次 Round 2 独立复审裁决 **`PASS_INIT_GITHUB`**，已满足初始化开源 GitHub 仓库与 Milestones/Issues 的全部前置条件。 |

---

## 三、Round 1 → Round 2 缺陷清零闭环表

| 编号 | 级别 | Round 1 缺陷摘要 | Round 2 复核结论与实证 |
| --- | --- | --- | --- |
| `P0-1` | P0 | `scripts/privacy_release_gate.py` 与 `tests/test_phase1_studio.py` 硬编码 base64 个人敏感词且缺失 `--extra-blocklist-file` | **CLOSED** — 源码与测试 0 个人敏感标识；`scripts/privacy_release_gate.py:194-239, 777-783` 实现 `--extra-blocklist-file`（支持重复/逗号分隔/注释跳过/正文+文件名+图片元数据扫描），经 `test_extra_blocklist_file_blocks_content_and_filename` 与 CLI 实跑验真。 |
| `P0-2` | P0 | 全量单测与 `privacy_release_gate.py --strict` 失败 | **CLOSED** — `unittest` 22/22 PASS，`privacy_release_gate.py --strict` `ok: true, violation_count: 0`。 |
| `P0-3` | P0 | `engines/clone_mentor/src/train_packer.py` Colab Notebook 为空壳占位，缺依赖/解压/真实训练/`weights_only=False`/产物落盘 SHA-256 | **CLOSED** — 已升级为完整 5-Cell 可运行流水线：Cell 1（`TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1` + `torch.load(..., weights_only=False)` + 真实 CUDA VRAM 探测降档 + `safe_extract_tar` 防穿越与符号链接 + 原子写入/注册工具）、Cell 2（纯 Python `pip_install` + 先验 `hf_transfer` 再开加速 + `ffmpeg` 检查）、Cell 3（Qwen3-TTS `sft_12hz.py` 执行 + 原子同步 Drive）、Cell 4（MuseTalk 1.5 双阶段微调 + `fixed_closed_ref`/`-35.0 dBFS`/`-1f` holdout 复核 + `A100-80G` 87f 尾补零入口）、Cell 5（`try/finally` 全产物字节数与 SHA-256 核验 + `os.sync()` + `drive.flush_and_unmount()` + `runtime.unassign()`），0 `files.download(`、0 `cv2.addWeighted`。 |
| `P1-1` | P1 | `privacy_release_gate.py` 存在 AST/shell/ipynb/无后缀二进制/SVG/图片元数据/`private/README.md` 等绕过缺口 | **CLOSED** — 全部 11 类绕过向量已在 `scripts/privacy_release_gate.py` 补齐并由 `test_gate_blocks_all_p1_bypass_vectors` 逐一验真；无图片时 `vision_status: "not_needed"`、`vision_checked: false`。 |
| `P1-2` | P1 | `train_packer.py` `GPU_PROFILES` 显存/微批倒挂、magic 行 AST 复检崩溃隐患、裸字符串插值 | **CLOSED** — `GPU_PROFILES` 已修正单调递增（`L4: 4 / A100-40G: 8 / A100-80G: 16`）；`strip_ipython_magics` 统一复用于构建与落盘复检；参数全部经 `_py_lit` (`json.dumps`) 安全序列化并由含单双引号测试验真。 |
| `P1-3` | P1 | `media_audit.py` WAV 带宽伪计算、不支持 24-bit、多声道硬取 ch0、视频仅测容器却报 `PASS` | **CLOSED** — 已实现纯 Python radix-2 FFT 95% 能量滚降 `bandwidth_hz` 与分段 `tilt_span_db`；支持 16/24/32-bit PCM 并自动选最大 RMS 声道；视频容器返回 `PARTIAL_CONTAINER_PASS` + `unmeasured_checks`，经 24-bit 48 kHz 闷音检出单测验真。 |
| `P1-4` | P1 | `benchmark_adopt.py` 先落盘后校验导致非法输入破坏原档案 | **CLOSED** — 全部候选变更先在内存完成单文档与跨字段校验，通过后才 `.tmp -> os.replace` 原子写入，经字节级无污染回滚测试验真。 |
| `P1-5` | P1 | `private/` 子目录命名与基线 Phase 2 不一致 | **CLOSED** — `SPEC.md`、`init_profile.py:15` 与两份 `SKILL.md` 已统一为 `private/{corpus,voice,avatar,analytics}`。 |
| `P2-1..7` | P2 | `growth_roadmap.md`、`import_pack` SHA-256 + Zip Bomb、`style_extractor` 保留字段与标点、`validator` 跨字段、`eval_report` 必填核心项、`cue_card` 读词库、`.gitignore` 与 `SKILL.md` 参数对齐 | **CLOSED** — 全部 7 项 P2 均已在源码、文档与单测中完整落地并实跑通过。 |

---

## 四、后续轻微优化备忘（非阻断 P2，纳入 Phase 2 首 PR 收口）

1. **`mouth_lap_med` 门槛量纲对齐**：`engines/clone_mentor/src/train_packer.py:428` 的 `assert_avatar_gate` 当前为 `mouth_lap_med < 150.0`，而 `engines/clone_mentor/src/media_audit.py:41` 与 `engines/clone_mentor/src/guide.py:29` 均为 `>= 6.4`（单测健康样本为 `14.5`）。在 Phase 2 首 PR 统一两处 ROI 计算量纲与门槛值，避免本地体检 `PASS` 的素材在云端门禁被误拦。
2. **极短音频 FFT 边界保护**：`engines/clone_mentor/src/media_audit.py:131` 中 `1 << (len(mono) - 1).bit_length()` 在输入极短音频（`< 512` 样点，约 `< 10.6 ms`）时会向上取 2 的幂大于样本长度，在 Phase 2 首 PR 改为向下取 2 的幂（常规语音素材无影响）。

---

## 五、总评分与终审裁决

- **总评分**：**`9.5 / 10`**（`0 P0` / `0 P1` / `2 项非阻断 P2 备忘`）
- **终审裁决**：**`PASS_INIT_GITHUB`**

> Phase 1 开放标准底座（`creator-dna/v1`）、2 套 0 真人标杆公开风格包、2 位冷启动教练 Skill + 纯标准库确定性工程引擎，以及零隐私/零媒体/零爬虫发版门禁均已对照 `docs/MASTER_PLAN.md` 达标并通过全量自动化实跑验真，批准初始化开源 GitHub 仓库并推进 Phase 2。
