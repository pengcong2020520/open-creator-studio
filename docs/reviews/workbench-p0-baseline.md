# 工作台迁移基线 · P0

2026-12-27，`main` 的 `5bb926e`（#24）。复核时 GitHub 的标签和 Releases 均为空。这里按提交复现，不能用组件的版本号推断发布版本。[档案规范](../../spec/creator-dna-v1/SPEC.md)仍为 `creator-dna/v1`，媒体策略见 v1.2.2 扩展。该提交已包含 #22 的素材探测和编码复查。分镜、母片计划、交付清单分别写入 `1.2.2`、`1.2.1`、`1.2`。

这份记录描述上述提交在 P0 的表现。当前分支已启用工作台参数并将目标用例纳入常规回归，运行结果会随修复变化。[当前工作台命令](../guides/workbench.md)另列。

## 复跑

在仓库根目录使用 Python 3.11+、FFmpeg 和 ffprobe。先列出入口（基线有 10 个引擎），再分别检查已有能力和迁移目标。总检另需 Node.js 22+。

```bash
./scripts/ocs --list
python3 -B -m unittest -v tests.test_workbench_controls
python3 -B -m unittest -v tests.workbench_acceptance
```

- [对照组](../../tests/test_workbench_controls.py)的 6 项均通过，随 `./scripts/run_all_tests.sh` 执行。总检的 15 个阶段在原提交和增加对照后均通过，测试数从 182 增至 188，3 个社区预设往返一致。
- [迁移目标](../../tests/workbench_acceptance.py)单独运行。旧版 7 个测试方法共报告 9 个失败，退出码为 1。单镜和三镜各计一次，两种无配乐设置也分别计数。没有把现存差异标为预期失败。
- [夹具](../../tests/workbench_fixture.py)从临时工作目录调用 [ocs](../../scripts/ocs)，仅复制公开预设。输入包括[虚构口播](../../tests/fixtures/sort_dates.txt)、6 秒界面状态变化和测试音。对照中的录屏标签用于模拟输入。未验证真人声像、原生编辑器、真实平台或发布。
- 实测环境为 macOS、Python 3.14.6、FFmpeg / ffprobe 9.0.1、Node.js 24.17.0。媒体在临时目录生成，逐次隔离输出，结束时比对源视频和音轨字节。

## 当前观测

下表中暖白指 `tech-warm-paper`，中性指 `blank-neutral`。分镜从外部提供，分别经过 `video_director validate`、`video_editing real-media-gate`、`qa_reviewer audit-dna` 和 `video_editing master-plan`。计划成功只说明可以生成命令。

| 输入与对照 | 旧版实际结果 | 触发位置 |
| --- | --- | --- |
| 两类口语标记都为零 | 暖白 399 字通过，400 字报 `sterile_no_particles` 和 `sterile_no_quirks`，中性 400 字通过 | [lint_script](../../engines/script_style/src/linter.py) 从 400 字开始检查非空词表与正下限。暖白每千字下限为 4 和 3，两条 P1 发现都会让 CLI 返回 1 |
| 同一全屏源、无叠加、证据齐全 | 暖白一镜的分镜、媒体检查和母片计划通过，QA 因 `fx_ratio=0` 提示返修。分成连续三镜后四处都拒绝。中性三镜通过媒体入口 | [evaluate_media_gate](../../engines/video_director/src/director.py) 核对单类时长上限 0.45、最少种类数和连续上限 2，触发 `E_SINGLE_TEMPLATE_MONOTONY` 与 `E_CONSECUTIVE_SAME_MEDIUM`。[独立复核](../../engines/qa_reviewer/src/reviewer.py)还检查动效密度 |
| 暖白，一个标题和一张封面规格 | 标题和封面均可单独通过，降低对比度触发 `E_COVER_LOW_CONTRAST_160PX`。未发现要求交齐多张封面的运行时检查 | [audit_cover](../../engines/video_editing/src/editing.py) 按单份规格校验。预设列出的四种比例没有变成数量门槛。未测试真实封面图片 |
| 已指定一个母片目标，编码和回测成功 | 默认暖白产生三份平台文案，另两站专用素材为 `pending`，`ready_for_delivery=false`。只把临时档案的平台列表缩到一项后，一份文案即可就绪 | [package_delivery](../../engines/video_editing/src/editing.py) 遍历档案全部平台，未沿用母片目标。对照另给第二路测试信号来满足旧混音要求 |
| 原声轨单独输出 | 暖白实际编码了 `no_bgm`，仍报 `E_MISSING_BGM_MASTER`。中性未产生任何母片，还缺抽帧图 | [build_master_plan](../../engines/video_editing/src/editing.py) 在 `dual_bgm_export=false` 时省去原声版，未给配乐又无法生成混音版。[verify_master](../../engines/video_editing/src/master_checks.py)始终检查配乐版 |
| 示意图和结果回放分别绑定实操缺口 | 两者计划占比均为 0，实测 `real_media_ratio=1`，缺口被关闭，分镜和母片计划通过。QA 仅报动效偏差。文字卡和模拟界面的占比对照均为 0 | [resolve_assets](../../engines/video_director/src/evidence.py) 验证可探测流，[compute_shotlist_media_metrics](../../engines/video_director/src/director.py) 排除部分标签后累计时长。两处均未验证素材能否支持该动作 |
| 必需媒体缺失，清单只确认任务编号 | 暖白四处均报 `E_UNFULFILLED_P0_ASSET_GAP`，另有可播片但指定原件离线时仍拦截。中性报告缺口，却返回 `SKIPPED_NOT_IN_DNA`，四处都放行 | `requires_media` 约束缺口关闭。是否阻断另由 `visual_authenticity_policy.block_render_on_unfulfilled_p0_gaps` 控制 |

示意样本采用旧引擎已有的 `bespoke_kinetic_diagram`。回放仅重复最后两秒，抽查第 1、3、5 秒的按钮和结果行像素，三个时点均为完成态。`result_replay` 是测试输入标签，旧接口未定义专门的回放语义。旧指标统计可探测媒体，无法单独证明操作过程。

## 建议的提交顺序

| 顺序 | 在原模块上改动 | 合入前验证 |
| --- | --- | --- |
| P1.1 | 复用 `scripts/ocs`、`install_skills.py` 和 `profile_coach`，把项目目标、交付范围与档案预设分开。沿用 `path_checks` 和档案事务的冲突检查思路 | 旧命令继续工作，新项目能从外部目录打开，旧修订不能覆盖手改 |
| P1.2 | 扩展 `video_director` 的素材解析和时间线，记录素材来源、片段范围及要证明的动作。剪辑和 QA 共享判断 | 示意和回放可展示，不能填补操作证据。任何预设下缺失必需证据均阻断相关交付 |
| P1.3 | 在 `script_style`、`video_director` 和 `qa_reviewer` 区分风格建议与事实、技术错误。直剪无需调用写稿或生成分镜 | 无口癖和连续全屏均可交付，时间线、证据与平台合规检查继续生效 |
| P1.4 | 让 `video_editing` 的计划、编码复查、打包与 QA 共用项目目标和所需混音版本，沿用 `platform_policy` | 单一目标只生成相应文案和母片，原声版可回读，仍需验证真实短片与长片 |
| P2 | 先把稿件与镜头意图绑定，再接 `voice_tts` 和可选的 `digital_human`，最后复用剪辑、字幕、封面和档案事务 | 单句改动可追踪，未变音轨与手工调整可复查，声音和形象权限分开 |
| P3 | 先复用离线分镜板和 `fx_engine` 配方索引，再把 `topic_scout`、`growth_retro` 的记录关联到交付修订 | 离线查阅不触发制作，发布记录与内部评分分开，未授权时不启动学习 |

保留 [v1 兼容测试](../../tests/test_evidence_timeline.py) 对可选策略及双版导出的断言。新入口具备项目参数后，在夹具中显式选择它，逐项把通过的目标测试移入默认发现范围。若拆分媒体覆盖与操作证据指标，改查操作证据的时长、镜头和未满足项。旧项目按原契约读取，先在副本上比较。
