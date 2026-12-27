# 在预览上局部返修

有了[原声直剪](../guides/workbench.md)预览，可以试换一句声音、精简一条字幕或换掉一个镜头。每次生成带时间定位的替换素材和一份待看的副本。新候选会撤下旧确认、复核与交付状态，旧文件和快照仍保留。工具只处理当前项目的单个平台，不连接剪辑软件。

## 从一份编排改到第二版

在仓库根目录执行以下命令。需要 Python 3.11+、FFmpeg 和 ffprobe。命令新建练习工作台，素材包括色块和测试音。短音只验证时间、信号和版本，不代表真人讲解。

```bash
python3 -B -m tests.workbench_revision --keep
```

从输出的 `directory` 进入 `folder`，对照 `first` 和 `second` 指向的两个全尺寸文件。前一句变长后，先用 150 毫秒留白，再把可移动的后一句顺延 250 毫秒。第 4 至 8 秒换画，原来的提示音保留。两版均待审。临时目录下的 `events.json` 保存每一步返回的内容和修订，练习许可一小时后到期。

## 采用当前编排和手调切点

1. 在[本期编排](../guides/direction.md)上为每句标明 `output_ms`、`on_camera`，仅对确能让出的停顿填 `pause_ms`。确认后一句允许连同声音和字幕一起移动时，才在该句加 `movable: true`。核对硬字幕、说话人和动作锁点。每句须落在单个镜头内。
2. 通过 `approve` 确认本期剪辑，需用声的句子确认 `both`。用[单句配音](../guides/workbench-voice.md)生成或导入获准的句音。只要试听可以在此停止。
3. 选一份含单条音轨的获准原件，按[剪辑单与预览](../guides/workbench.md)运行 `plan`，将 `--lines` 换成 `--repair-base`，再执行 `preview`。底片不能直接交付。纯画面文件可作为后面的 `picture` 输入。需证明的动作仍要列入 `--operations`，勿用插入画面遮盖。
4. 用下面的命令提取当前编排，按需加锁点和硬字幕区间。已有候选时直接请求 `take`，无需重新准备。每次写入后用返回的 `base` 替换原值，保留同一终端变量。下面的示例需要换成自己本期的编号。

```bash
root='<工作台根目录>'
episode='<项目编号>'
base='<预览返回的 base>'
edit_episode() { ./scripts/ocs workbench "$1" --id "$episode" --root "$root" --base "$base" "${@:2}"; }
edit_episode repair --request '{"op":"prepare"}'
base='<准备后的 base>'
take='{"op":"take","line_id":"S1-L1"}'
edit_episode repair --request "$take"
```

检查 `proposed_ms`、`moves`、邻句和锁点，确认可以按这些绝对位置修改才继续。首次安装和换音都要用刚返回的提案指纹。原稿、许可、音轨、手调时间线或项目修订有变时，先重开核对。重复请求不会再次挪动。只有本地工作台的已核验时间线可写。原生工程无法读回时只交定位替换包。

```bash
edit_episode repair --request "$take" --accept '<本次 accept>'
base='<局改后的 base>'
edit_episode confirm
base='<确认后的 base>'
edit_episode final
```

需继续改字幕、换画或混音时，在 `confirm` 之前用下表的操作。通过 `repairs.files.preview.file` 查看候选，`impact.review_ms` 提示首要核对区域。先核对原音和改后声音的两个接缝，再检查字幕、动作与后句时点。超出可用气口、遇到出镜或锁点时，保留原版，对照替换包人工决定。无可信本地时间线时，`replacement_only` 只给已核验的句音和定位。

正式输出重新连接原件和各项获准输入，按当前修订重放音、字、画，回读画面、PCM 和字幕。软字幕可在支持的播放器中切换。交付版使用 H.264 与 ALAC，检查报告中的 `original_cut` 仅指重连原件后的底片，`checks.steps` 对应各次实际合成。用 `delivery.file` 打开新成片，按[独立复核步骤](../guides/workbench.md)重新看听，核对 `delivery.review_windows_ms` 后再决定是否 `package`。仅完成技术检查时状态为 `pending`。

## 先看信号灯，再听两次对照

在仓库根目录运行。需要 Python 3.11+、FFmpeg 和 ffprobe。除直剪依赖外，FFmpeg 需支持 ALAC、`mov_text`、PNG 和 `overlay`。下列命令在仓库外建立一个测试工作台，生成 12 秒变帧率画面、脉冲和测试噪声。示例不含人声或音乐。

```sh
work=$(mktemp -d "${TMPDIR:-/tmp}/ocs-repair.XXXXXXXX")
python3 -B -m engines.video_editing.tests.repair_sample --output-dir "$work/example"
printf '%s\n' "$work/example"
```

打开 `portable` 目录里的 MP4，启用播放器的字幕轨。原目录保留无损比对版、单独的 WAV 和 `review.json` 中的实际请求与返回值。

| 时间 | 从哪一版看到哪一版 | 看听重点 |
| --- | --- | --- |
| 0.65–2.28 秒 | `before` → `voice` | 句内音高改变，2.05 秒的下一声提示保留。两个同名 WAV 可独立抽听 |
| 3.25–8.75 秒 | `caption` → `picture` → `original` | 对照框突出基线，恢复后重新看到原色。字幕已缩短，台词留在记录中 |
| 6.00–7.25 秒 | `original` 或 `focus` | 对照灯光、波形、游标和下方读数时看全景 `original`。若只看灯是否随短音亮起，可用 `focus`。放大会裁掉波形、游标和读数 |
| 5.90–7.30 秒 | `focus` → `duck` → `dry` | 依次听背景噪声、局部避让和同版纯前景。三份同名 WAV 可独立抽听 |

`review.json` 中的 `compare` 记录全景保留的原因。`dry` 只供隔离测试，复制 `duck` 的画面和内嵌字幕，用同一修订的前景音轨替换混音。它不新增项目修订或交付版本。样例最终回到聚焦版。接着改一条字幕，命令会输出下一修订和可看片文件的项目内相对位置。

```sh
report="$work/example/review.json"
id=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["focus"]["result"]["repairs"]["project"])' "$report")
base=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["rollback"])' "$report")
./scripts/ocs workbench repair --root "$work/example/studio" --id "$id" --base "$base" \
  --request '{"op":"caption","line_id":"L02","caption":"核对指示灯"}' > "$work/change.json"
python3 -c 'import json,sys; r=json.load(open(sys.argv[1])); print(r["base"], r["repairs"]["files"]["preview"]["file"])' "$work/change.json"
```

## 换成自己的项目

先用 `./scripts/ocs workbench` 完成素材登记、许可、剪辑单和预览。用 `status` 核对当前 `id` 与 `base`。请求只传本期分区里的版本引用，形如 `A0123456789ab@1`。新增声音或画面先经 `scan` 和 `grant` 登记。工具在取用素材前检查本期实际许可，在提交前复核版本、内容和许可。预览许可仅供试片。

旧项目没有编排时，首次发送 `prepare` 可从剪辑单的 `shots` 取稳定的 `shot_id`，为每句保留稳定的 `line_id`。下例的镜头编号需要换成本期值。已经指定 `--repair-base` 时由工作台读取本期确认稿，不再接受手填 `lines`。源时间 `source_ms` 和成片时间 `output_ms` 均为整数毫秒，含起点，不含终点。

```json
{
  "op": "prepare",
  "lines": [
    {"line_id":"L01","shot_id":"S0123456789ab","output_ms":[900,1900],
     "text":"先核对读数","caption":"核对读数","pause_ms":150,"on_camera":false}
  ],
  "locks_ms": [2050],
  "burned_ms": []
}
```

句子按时间排列，每句限一个镜头。先人工核对出镜、硬字幕和可用气口。`burned_ms` 填画面已有文字占用的区间，工具不会识别画面文字。字幕不得与这些区间或其他字幕重叠。若源文件已有独立字幕流，先人工决定保留哪一轨。剪辑单动作点自动加入锁点。可省略 `lines` 和背景轨。需要对照音轨时加 `"bed":{"asset":"A0123456789ab@1","gain_db":-10}`，素材需覆盖全片。

| 后续 `op` | 其余字段 | 处理范围 |
| --- | --- | --- |
| `take` | `line_id` | 从当前编排确认和独立许可核验已选句音。先比较时点和移动列表，再按指纹采用 |
| `audio` | `line_id`、`asset` | 旧项目普通音频替换，复核新旧两端 10 毫秒低电平和句后可用静音。已有编排稿时改用 `take` |
| `caption` | `line_id`、`caption` | 只改显示文字，重新封装单条软字幕轨。人工复核数字、否定和专名 |
| `picture` | `shot_id`、`asset`、`source_ms`、`reason` | 指定等长源区间，只取视频流。纯画面素材可换画，现有声音与字幕保留。切点需对齐画面帧，禁止遮挡剪辑单中的操作证据 |
| `original` | `shot_id`、`reason` | 从原预览恢复该镜头，保留改过的字幕与声音 |
| `focus` | `shot_id`、`box`、`reason`，可选 `output_ms`、`keep_visible` | 用原预览像素给出偶数坐标和尺寸 `[左,上,宽,高]`，保持宽高比。局部聚焦前先将已换画的镜头恢复原画 |
| `mix` | `duck_ms` | 在指定成片区间内短渐变并静音背景，前景照常。未铺背景时跳过此操作 |
| `cover` | `shot_id`、`at_ms` | 仅从登记为正式可用的示意视频原画或等长替换画面截帧。先人工核对无未获许可的肖像。不会自动识别人脸 |
| `reset` | 无 | 撤下本期局改候选，回到原预览，保留历史文件 |

若参照物必须同时可见，在聚焦请求中提供 `"keep_visible":[{"label":"波形与游标","output_ms":[6500,6650],"box":[230,134,70,240]}]`。指定时段与聚焦时段重叠时，裁切框须完整包含该区域，否则返回 `FOCUS_CROPS_REFERENCE`，在 `change.framing.missing` 列出对象与受影响区间，当前版本保留。没有适用标注时为 `unassessed`。工具只检查标注的几何范围，构图仍需看片。

## 如何复核、重试和退回

成功返回 `ok=true`、新 `base`、上一版 `snapshot` 及 `repairs`。在项目目录下按 `files` 定位文件和 SHA-256。替换包里的 `patch.json` 记录项目、基准修订、素材绑定、`change`、`impact.parts` 源片对照及 `review_ms` 抽看片段。替换音视频从零起播，单句 SRT 保留成片时码。原生读回能力未知时按[编辑器保护约定](editor-probe.md)手工定位，仅用副本。

- `local_ms` 统计局部计算和替换素材制作。`mux_ms` 统计整片封装，其中需要重编码时同一段耗时也记为 `encode_ms`，两者不相加。看 `video_reencoded` 和 `audio_reencoded` 区分重编轨道。纯字幕修改复制音视频流。
- `checks` 对照时间戳、逐帧散列、逐采样音频和字幕读回。待审片使用 H.264 与 ALAC，有些播放器需改用支持无损编码的播放器。样例中 `portable` 为另转的 H.264/AAC 观看片，不参与精确比对。
- `pending_review` 要求独立看听，不能证明语义、气口或对口型自然。候选不自动进入 `final` 或 `package`。用最新修订重复最后一次请求会复用结果。旧修订、被改过的文件或已撤销的许可会阻止继续。
- 非零退出时先看 `error`。`LOCKED_TIMING`、出镜或动作冲突只交出定位记录、选项和未截断的声音，不推进版本。样例的 `conflict.wav` 多出 400 毫秒，可用 150 毫秒，余下 250 毫秒不能挤过锁点。缺工具时 `plan_only` 和 `missing` 提示保留剪辑单人工处理。
- 退回上一个局改版本时，用 `./scripts/ocs workbench restore --root "$root" --id "$id" --base "$current" --snapshot "$snapshot"` 产生新修订。撤下全部局改用 `{"op":"reset"}`。

## 接入已核验的单句配音

在项目锁内调用 `repairs.plan_voice(project, handoff, check_voice=check_voice, read_timeline=read_timeline)`。两个回调由主线提供，不能来自请求 JSON。

- `check_voice(project, sentence_id, ref)` 返回配音服务针对本期当前句音执行 `check` 的完整结果。先核对项目、修订、段句和旧音引用及指纹，通过当前许可检查后再读 WAV 核实采样数。出镜适配仍需另行核验。
- `read_timeline(project)` 返回当前手调版的 `project`、`base`、`duration_ms`、`locks_ms` 和顺序排列的 `sentences`。锁点应包含手调切点、关键动作和不可移的声音落点。每句有 `segment_id`、`sentence_id`、`output_ms`、`on_camera`。目标句还需当前 `voice` 的 `ref` 和 `sha256`。仅标明 `movable=true` 的后句可参与移位提案。

返回的 `source_ms` 指向新音本身，`output_ms` 与 `proposed_ms` 是成片中的旧、新位置。先用句间空隙，余量从后句依次核对。`moves` 给出绝对的 `from_ms` 和 `to_ms`。遇锁点返回 `conflict` 和空移位表，已套用时返回 `reused`。没有词级证据时保留句级信息。此接口只计算提案，不移动工程轨道。实际提交前须核对 `base`、`timeline_digest` 和许可，并复听声音、复看关联字幕与动作。

实现见[项目入口](../../engines/workbench/repairs.py)、[媒体处理](../../engines/video_editing/src/repair_media.py)和[样例生成器](../../engines/video_editing/tests/repair_sample.py)。

延长句音后若下一句紧接，`take` 的提案与应用结果会附带 `listen.at_ms` 和下一句编号。在该成片时点前后试听接缝，自行决定是否保留。提示不要求补停顿，也不允许跳过对移动方案的核准。
