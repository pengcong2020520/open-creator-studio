# 写一份编排稿，按句交给剪辑或配音

从[首页](../../README.md)建好一期后，本地 Agent 可以和作者一起推敲讲法。把作者说过的话、试写和提词分开，给关键判断标出依据。工作台会核对来源、保存版本和确认范围。只想裁掉一段等待时，直接用[原声剪辑](workbench.md)。

## 先看一份候选稿

在仓库根目录，将 `episode` 和 `base` 换成本期的 `id` 和最新修订指纹。下面用一个虚构问题演示，写提案无需媒体工具。

```bash
root="$HOME/创作工作台"
episode='<id>'
base='<base>'
episode_cmd() { ./scripts/ocs workbench "$1" --root "$root" --id "$episode" "${@:2}"; }
episode_cmd status
```

把下列 JSON 作为本地 Agent 的输入示例，或临时保存为仓库外的 `$HOME/candidate.json`。具体说法和取舍由创作者决定。无需模仿例句。

```json
{
  "format": 1, "goal": "决定展示哪次排练", "audience": "刚学剪短片的人",
  "stance": "先请观众找不同", "opening": "从一次选择开始",
  "tone": "像在排练室商量", "style": "先看原画", "suspense": null, "reveal": null,
  "recommendation": "让观众先把注意力放在动作上", "tradeoff": "开头会少一点背景",
  "lines": [
    {"id": "S01-L01", "origin": "trial", "text": "这两次抬手，你更想留下哪一次？",
     "audio": "voice", "sound": "问完留空", "visual": "预留两次动作的同框位置", "evidence": []}
  ]
}
```

```bash
episode_cmd compose --base "$base" --check < "$HOME/candidate.json"
episode_cmd compose --base "$base" < "$HOME/candidate.json"
```

第一条只读检查。第二条首次保存后返回 `drafted` 和新 `base`。每次写入后更新终端中的 `base`。此后只维护本期 `编导/编排稿.md`。项目记录指向这份稿的指纹，历史版本供回退。

要参考本期选择或长期偏好，可在 `compose` 上加 `--scene` 和 `--topic`。详见[按场景查询和撤销偏好](workbench-profile.md)。

## 让材料能支撑具体一句

从[分区扫描与授权](workbench.md)取得版本号。核实许可之前不打开素材。已登记的视频可用下面的命令查来源、可用区间和缺口。只找一个片段时省略 `--blind` 并只列一个编号。

```bash
episode_cmd brief --assets '<素材版本甲>' '<素材版本乙>' --blind
```

- 每个 `id` 由段落和句子编号组成，改顺序时保持编号。拆分或合并时使用新编号，在新句的 `from` 列出被替代的旧编号。依赖其他句的结论用 `depends_on` 列出句子编号。
- `origin` 可选原话 `author`、试写 `trial` 或提词 `cue`。第一句给出开场内容，`opening` 说明选择。要保留悬念时，用 `suspense` 说明问题，用 `reveal` 指定揭晓句编号。声音意图写在 `sound`，预期声轨 `audio` 可选 `original` 或 `voice`。
- 无事实主张可用空 `evidence`。有主张就列明，例如 `[{"type":"operation","claim":"按下后显示进度","ref":"<素材版本>","source_ms":[1200,3600]}]`。音视频使用整数毫秒，包含起点、排除终点。静图填 `"category":"image"` 并省略区间。也可选择 `audio`，默认 `video`。
- `operation` 需要真实录像和登记过的连续操作区间。结果回放只支持 `result`，示意材料标 `illustration`。待补证时留下类型和主张，省略 `ref`。用 `status` 查看 `arrangement.gaps`，继续处理不依赖该主张的句子。
- 盲测在顶层加 `"blind":["S02-L01","S03-L01"]`，用 `reveal` 指向样本播完后的句子。每个样本句引用一段原声视频。为两段视频分别登记许可时用 `grant --conditions` 传入 JSON，填写现场核对过的 `input`、`setup`、`sound`、`mask`，分别记录输入、实验设置、声源和隐藏提示的方式。检查还会比较时长、画幅和音轨。登记一致仍需人工确认实验公平。条件不足时看 `challenge`，可换样本或改成逐段讲解。

## 只确认需要的范围

作者同意示例中的一句后，用最新的 `base` 执行确认。再用确认返回的修订交接。

```bash
base='<成稿后返回的 base>'
episode_cmd approve --base "$base" --scope both --lines S01-L01
base='<确认后返回的 base>'
episode_cmd handoff --base "$base" --use voice --lines S01-L01
```

只交剪辑用 `--scope edit`，只交配音用 `--scope voice`。可按稿件顺序列出多句。提词和原声句只交剪辑。文本交接结果 `handoff_only` 带版本、原文指纹和停止位置。实际补音见[只改一句读音](workbench-voice.md)，需要另核声音许可。编辑交接按需复查该句的声像产物。

确认讲法后，剪辑师可用已许可素材调整镜头。下面的区间需按实际材料替换。

```bash
episode_cmd shot --base "$base" --line S01-L01 --asset '<素材版本>' \
  --source-ms '[1200,3600]' --reason '保留手腕起势，方便比较'
base='<换镜头后返回的 base>'
episode_cmd handoff --base "$base" --use edit --lines S01-L01
```

`shot` 记录选择、理由和相邻检查点，保持整份稿件不变。查看 `arrangement.impact` 了解受影响的句子和待检查项。镜头选择尚未写入剪辑软件。只改同一源视频的原声片段时，可在[剪辑单命令](workbench.md)加 `--lines`，按顺序让每个已确认句子对应一个完全匹配的原声选段。局部可预览，正式输出须覆盖本期全部句子。

需要单句配音、软字幕或等长插入画面时，在编排里指定各句成片区间 `output_ms`、是否出镜 `on_camera`。核对后按[工作台局改](../reference/workbench-repairs.md)建立底片。已有的换镜选择须实际落实到对应镜头再确认。需要原生编辑器或多机位合成时，用交接结果另行制作。

## 改稿、取舍与恢复

- 修改立场、整体风格、已锁表达或样本顺序时，先看 `needs_decision` 的差异、建议和代价。新增费用或用途写在顶层 `cost`、`rights`。保留原版时无需操作。作者选择候选版后，用同一内容和修订再次调用 `compose`，加 `--accept '<decision.accept>'`。采用候选稿不会购买服务或扩大许可。
- 在新项目的「编排稿」里直接改栏目后的内容，例如把“先看右边”改成“先观察左边”。保留段落间隔、小标题、顺序和栏目名。要拆并句子、换来源或改授权时请交给助手。旧项目仍保留原有结构。
- 用 `status` 核对 `manual_digest`，再用 `compose --base … --adopt …` 采用手改。此时无需标准输入。候选变化须重新核对，旧版审片不能沿用。
- 用 `restore --base … --snapshot …` 回到改动前的项目和稿件，生成新修订。项目记录受损时，`recover --snapshot …` 在恢复目录另存通过指纹核验的项目与稿件，保留现场。

## 旧分镜稿也能离线提意见

手上有旧版分镜清单时，可以按需导出两页。把输入换成已有清单，在仓库根目录运行，输出会保存在新建的临时目录里。

```bash
shots="$HOME/分镜/shotlist.json"
boards="$(mktemp -d)"
./engines/video_director/director.sh storyboard --shotlist "$shots" --out "$boards/分镜审稿.html"
./engines/video_director/director.sh asset-copyboard --shotlist "$shots" --out-html "$boards/补拍清单.html"
printf '%s\n' "$boards"
```

- 打开「分镜审稿」，按时间轴或方向键选镜头。标记保留、要修改，或只写备注。点「查看意见」核对，再复制给编导或保存文字。示意图用于讨论画面安排，成片另行审看。
- 打开「补拍清单」，逐条复制拍摄要求。勾掉备好的素材，「复制待补清单」只带走剩下的项目。使用前仍须核对素材与许可。

两页都能离线打开。标记和备注只在当前浏览器标签页临时保留，不会写回项目。关闭前请带走文字。若浏览器禁止自动复制，按页面提示复制选中的文字。
