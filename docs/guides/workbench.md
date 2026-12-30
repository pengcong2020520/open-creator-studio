# 可选项目模式与旧项目留档

日常剪辑可[直接看听和导出](direct-editing.md)。下面的步骤适用于旧工程和需要保留修订、许可或复核记录的项目。

工作台在本地保存项目、素材来源、剪辑单和修订历史。每期只选一个平台。已有录屏可以直接指定保留区间，无需写稿、配音、封面或发布账号。

想先推敲开场、核对盲测条件或按句锁稿，参阅[内容编导](direction.md)。已有编排稿时，下面的 `plan` 还要用 `--lines` 指定已确认、与选段匹配的原声句。

要换一句声音、精简字幕或插入无声画面，请看[局改与重新交付](../reference/workbench-repairs.md)。该路径用 `plan --repair-base` 建立待加工底片。只剪原声可继续下面的步骤。

## 打开本期

首次使用项目模式时，从仓库根目录运行以下命令，选择仓库外的新目录。已有项目请直接[继续制作或恢复](#继续制作或恢复)。

```bash
root="$HOME/创作工作台"
./scripts/ocs workbench init --root "$root" &&
  ./scripts/ocs workbench create --root "$root" --series 练习 --title 日期筛选 --platform youtube
```

双击工作台的 `00-工作台导航.html` 可复制一句试剪请求，按需构建[画廊](workbench-gallery.md)后再打开同一文件。「总索引」可以找到[共享分库](library.md)、项目和偏好说明。进入项目后，先读「本期」中的进度和下一步，在末尾的备注区写下要求。助手会在操作前重新核对当前许可和文件。

### 从命令行操作

创建时返回的 `directory` 相对于工作台，`id` 标识本期，`base` 标识修订。进入仓库根目录，在同一终端设置命令和工作台位置，检查媒体依赖。使用自选目录时把 `root` 改成该位置。

```bash
ocs_workbench() { ./scripts/ocs workbench "$@"; }
root="$HOME/创作工作台"
ocs_workbench doctor
```

默认中性档案可选 `youtube` 或 `tiktok`，每期只传一个小写平台标识。已有文件的陌生目录、代码仓库及其子目录、软链和链接素材会被拒绝。需要接入宿主时，参阅[安装剪辑 Skill](skill-installation.md)。

**先试一个可复检的样例。** 有媒体工具时，在仓库根目录运行 `python3 -B -m tests.workbench_journey --keep`。它会另建临时工作台，用变帧率闪光和短音生成 7 秒成片。返回的 `directory` 下有 `summary.json` 和 `events.json`。前者给出项目位置、预览、成片和抽看点，后者列出独立测得的声画事件。加 `--seconds 270` 试长片，省略 `--keep` 则自动清理。两种样例都停在 `pending_review`。

`doctor` 仅检查工具是否存在。缺少媒体端或 FFmpeg 时，已有剪辑单仍可查看，导出返回 `plan_only` 且退出码非零。缺少 ffprobe 时无法核实新素材。样例需要两种工具，缺少任一种会返回 `dependencies_missing`。支持的编码、轨道与技术检查见[媒体接口](../reference/workbench-media.md)，原生编辑器情况见[离线能力检查](../reference/editor-probe.md)。

## 从素材到剪辑单

将一份获准使用的视频副本放进本期的 `素材/视频/`。下列命令沿用上面的终端变量，将尖括号整体换成输出里的值。每次写入都使用最近一次返回的 `base`。遗失时运行 `status`，先核对改动再继续。

```bash
episode='<id>'
ocs_workbench status --root "$root" --id "$episode"
ocs_workbench scan --root "$root" --id "$episode"
```

`scan` 返回素材版本 `items[].ref`、时长、音轨和登记指纹 `catalog`。同一分区内唯一匹配的改名保留编号，删除会标记缺失。相同内容的多个候选需重新核对许可。更换内容会生成未授权版本。索引可从登记表重建。

图片和声音可放入同级的 `图片/`、`声音/`。刷新和登记时在 `scan` 与 `grant` 两条命令上都加 `--category image` 或 `--category audio`，使用该分区的 `ref` 和 `catalog`。许可只适用于本期、本分区和该版本。原声直剪只用视频及其内置音轨。

查看 `probe.audio_tracks`。原声直剪需要一条原声音轨。无音轨或多轨时，`plan` 在 `gaps` 说明原因，保留剪辑单供核对。多轨请先选取一轨另存获准副本。无声画面可作插入镜头，主声另行保留。需要旁白请先[补一句并试听](workbench-voice.md)。`missing_dependencies` 列出当前无法导出的工具缺口。

下面假设输入至少 8 秒，已经核实第 3 至 6 秒包含完整操作，并获准用于本期成片。区间采用源文件的整数毫秒，包含起点、排除终点。示例省略第 2 至 3 秒，剪辑单会列出省略区间和建议抽看时间。按实际证据和许可调整，不要用示例代替核实。

```bash
asset='<ref>'
ocs_workbench grant --root "$root" --id "$episode" --asset "$asset" --catalog '<catalog>' \
  --kind capture --use final --permit '<许可编号>' --proof '[[3000,6000]]'
ocs_workbench plan --root "$root" --id "$episode" --base '<base>' --asset "$asset" \
  --segments '[[0,2000],[3000,8000]]' --operations '[[3000,6000]]' --action-points-ms '[4000,5000]'
```

- `grant` 记录已有许可。仅供预览用 `--use preview`，撤回用 `--use revoked`。每次更新前重新读取登记指纹。来源可选 `capture`、`edited`、`replay`、`diagram`、`generated`。只有原始录制可登记操作证据。工具无法从像素自动判定事件真假。
- `--operations` 列出本次需要证明的操作。仅在没有这类主张时省略。有缺口仍能查看剪辑单，先补证或修正区间再确认。动作起点和区间末毫秒自动抽检，`--action-points-ms` 可指定更多源时间点，合计最多 64 个。抽点不能代替实操证据。
- 剪辑单的 `mapping` 将 `source_ms` 对应到 `output_ms`。示例省略 1,000 毫秒，原片第 4 秒移到成片第 3 秒。`removed` 列出删去的区间和成片接缝，`cut_notice` 提醒说明删时。涉及实际耗时请按原片核对。
- `plan.file` 为相对本期目录的剪辑单。检查画面、保留区间、来源和 `review_ms`。只需要方案时到此停止。

## 预览、交付与复核

```bash
ocs_workbench preview --root "$root" --id "$episode" --base '<剪辑单的 base>'
ocs_workbench confirm --root "$root" --id "$episode" --base '<预览后的 base>'
ocs_workbench final --root "$root" --id "$episode" --base '<确认后的 base>'
```

`preview` 只生成预览。`confirm` 绑定当前正文、标题、平台、剪辑单及已有预览。`final` 重连原件，核对指纹、版本、许可、动作点和时间映射，回读后才登记待审成片。原声直剪不要求配乐。重复执行会重新检查结果，`reused=true` 表示复用编码。

以本期目录为起点，打开 `delivery.file` 看听正式输出，查看 `delivery.report` 中的黑场、静音和峰值提示。按成片时间记录实际看过、听过的毫秒区间，包含起点、排除终点。工具只检查登记范围，复核结论由人判断。

- 发现问题用 `needs_changes`，未完成用 `partial`。可仅用 `--watched` 报实际连续观看的区间，或仅用 `--heard` 报实际听过的区间。`watched_missed` 和 `heard_missed` 分别列出仍缺少上下文的复核点。
- 只看截图或抽帧时，用 `--visual-mode frames --frames-ms '[800,1600]'` 登记实际成片时点。可单独退回，也可同时记录听过的时段。静帧不贡献观看时长，配合整段听审也不能通过。另有连续观看区间时用 `mixed`，单列只看静帧的位置，避免重复计算。
- 查看 `delivery.review_prompts`。短断音、遮挡、画面与叙述错配仍需逐项核实。可以多次加 `--issue '{"channel":"audio","at_ms":3000,"note":"约 300 毫秒断音"}'` 登记待修项。画面问题用 `video`。时点须在对应的观察范围内，有待修项时不能同时报通过。技术检查无法证明人工看听。
- 通过用 `reviewed`。看和听都须完整覆盖 `delivery.review_windows_ms`。这些区间包含实操全过程，以及 `delivery.review_ms` 各点和接缝两侧的画面与声音，首尾按片长裁剪。只命中时间点不够。相邻或重叠区间自动合并，重复部分只计一次。
- 抽检标为 `scope=sample`。只有画面和声音均覆盖整片才标为 `scope=full`。重开旧项目时，若出现 `review_blocked`，旧记录仍保留，当前状态为 `partial`。补看、补听后用最新 `base` 重新提交完整记录。

例如，只听到声音问题时，登记返修后就停下。替换尖括号内的内容，按实际检查结果填写。

```bash
ocs_workbench review --root "$root" --id "$episode" --base '<当前 base>' \
  --verdict needs_changes --heard '<实际听过的区间列表>' --note '<问题和位置>'
```

看听均通过后，按以下步骤生成交付清单。

```bash
ocs_workbench review --root "$root" --id "$episode" --base '<当前 base>' \
  --verdict reviewed --watched '<实际看过的区间列表>' --heard '<实际听过的区间列表>' --note '<复核结论>'
ocs_workbench package --root "$root" --id "$episode" --base '<复核后的 base>'
```

`package.file` 是本平台的交付清单，指向一份成片，保留删时说明、版本和复核范围。重开后先运行 `status` 核对 `ready_for_delivery`。若出现 `blocked`，旧文件仍在，按原因找回原件或核对人工变更。更新许可后重做剪辑单和确认。工作台没有发布命令。

## 继续制作或恢复

备份或搬家时，请复制完整工作台，包括隐藏文件和「历史」目录。只复制可读文稿会丢失项目编号、许可关联和修订记录。旧版工作台重新初始化会保留已有导航和索引内容。

| 操作 | 使用方式 |
| --- | --- |
| 找回编号 | `ocs_workbench identify --root "$root" --directory '项目/练习/日期筛选'` 返回本期编号。用 `status` 核对当前修订 |
| 改标题 | `title --root … --id … --base … --title …` 更新概况，保留文件夹位置和编号。同名新一期会在目录名后加「（2）」等序号 |
| 新一期 | `create` 加 `--previous` 引用上一期编号。单独选择平台，不继承许可 |
| 回退 | 写入返回的 `snapshot` 对应先前版本。用 `restore --root … --id … --base … --snapshot …` 生成新修订。历史副本位于本期的 `历史/` |
| 文件损坏 | `recover --root … --id … --snapshot …` 将可校验的版本写入 `恢复/`，保留原文件 |
| 保存中断 | 仅在提示保存中断时，运行 `ocs_workbench resume --root "$root" --id "$episode"`。已提交则核对新版本，尚未提交则恢复前一版。发现另有手改会停止，先另存手改 |
| 继续旧项目 | 旧目录和文稿保留原格式。用 `overview --root … --id … --base …` 另存当前修订的中文概览。手改概览不会改动原项目 |
| 换入口 | `python3 -B -m engines.workbench route preview --located --locked` 与 `ocs_workbench route preview --located --locked` 等价。路由只读参数。临时安装目录也可调用 `ocs workbench` |
| 只讨论 | `route discuss` 不执行项目动作。`route pronunciation` 和 `route retro` 只提示咨询或分析范围，跳过合成、数据导入和立项 |
| 需要素材的路线 | 按 `permission` 检查许可，缺少授权就停止。路由不会自动调用 `grant` |

离线验证覆盖合成短片和长片的预览、原件重连、导出、重开、重试及改动保护。单平台清单使用临时副本中的模拟复核输入测试。样例中的技术检查和同步信号测量不能证明已完成人工视听复核。宿主自动发现、原生剪辑软件写入和发布均未在这条路径中验证。

## 兼容旧项目

原有引擎命令保留默认行为。单独调用 `script_style lint`、`video_director validate`、`video_editing real-media-gate`、`video_editing master-plan` 或 `qa_reviewer audit-dna` 时，加 `--workbench` 选择工作台规则。写稿保留用语建议，媒体检查按实际操作缺口判断，单版母片计划指定一个目标平台。`verify-master` 和 `package-delivery --master-plan` 从该计划读取混音版本和目标。旧版行为记录见[迁移基线](../reviews/workbench-p0-baseline.md)。
