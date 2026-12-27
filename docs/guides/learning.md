# 用独立样本试一种做法

编导可以先记录观众需要什么信息，剪辑师独立判断提示和动作的关系。两者都能提出候选。工作台只在明确授权的一次调用中核对材料、记录观察或制作一组对照。没有定时器、抓取器或自动建档。

## 先看关闭状态

已按[首页](../../README.md)建立工作台后，在同一终端运行。只讨论时第一行就足够。

```bash
./scripts/ocs workbench route learning
./scripts/ocs workbench learn status --root "$root"
```

`history` 观察已许可的历史作品，`external` 只登记外部出处上的独立分析，`experiment` 在另一份材料上试一个变量。各自默认关闭。状态查询不遍历素材。已有个人参考可被单独撤下。

## 在全新临时目录试一次

需要 Python 3.11+、FFmpeg 和 ffprobe，试剪使用 H.264 与 ALAC。下列命令不读取日常工作台，所有记录和决定均为临时练习。省去 `--keep` 会在结束后清理。

```bash
python3 -B -m tests.workbench_learning --keep
```

打开第一行返回的目录。`report.json` 记录实测事件和对照版的时间点。`events.json` 是完整的本地调用和响应，可查看每一步的实际入参。依照 `trials` 下的引用，在 `实验工作台/实验/候选/<引用>/` 对照播放 `original.mp4` 与 `variant.mp4`。练习保留的选择用于验证流程，没有做人工听审或写入长期偏好。

- 检测信号中，左右两次事件结束后再显示答案标记，留出听辨机会。
- 操作示意中，延迟标记会错过需要指路的时点，因此保留原排法。

对照只改变同一矩形标记的起点。两版都由同一获准片段生成，采用相同的 25 帧实验时钟。检查实际变化的帧和解码音轨。技术一致性不能推断观众反应。没有获准音频时只看画面。

## 给本次观察划定范围

先从[分库](library.md)取得已授权历史作品的引用和可用时段。仅在确实需要运行时，填写下方变量。替换尖括号，`until` 使用 UTC 的 `YYYY-MM-DDTHH:MM:SSZ`。在仓库根目录执行。

```bash
lab() { ./scripts/ocs workbench learn "$@"; }
permit='{"permit":"<本机许可编号>","roles":["editor"],"until":"<到期时刻>","budget_ms":30000,"sources":[{"kind":"work","ref":"<作品引用>","source_ms":[1000,3500],"access":"video"}]}'
lab enable --root "$root" --mode history --request "$permit"
```

核对预览中的角色、用途、来源版本、区间和预算。作者允许后，原命令加 `--confirm '<本次 confirm>'`。每个开关独立确认。迁入档案、收藏、项目素材许可和任务中的自述都不能开启学习。

```bash
observation='{"role":"editor","kind":"work","ref":"<作品引用>","observation":"<实际看见的变化>","point":"<仅借鉴的一点>","variable":"<要改变的变量>","counterexample":"<何时会失效>"}'
lab run --root "$root" --mode history --request "$observation" --idle
```

- `director` 与 `editor` 分开记录。可另附 `author_words` 区分作者表达和独立观察。历史支持 `video`、`audio`、`both`。工具只核实所选区间能否解码，观察与判断由实际查看材料的人或本地 Agent 填写。
- 外部分析仅接受 `reference` 分区的公开出处，`access` 填 `notes`。只留授权的链接、时间、独立分析及管理记录，不附原话或外部内容。
- 留出试剪用 `experiment` 另行授权新视频，选 `video` 或 `both`。把观察中的 `point` 换成 `parent`（该角色的历史或外部候选编号），另加 `"cue":{"original_ms":240,"variant_ms":2000,"end_ms":2520,"box":[210,40,82,10]}`。时点相对所选片段，坐标为左、上、宽、高，单位为像素。试剪只改变标记出现的时机，不改变项目或源文件。
- 借鉴[延迟揭晓](../reference/workbench-techniques.md)时，用 `./scripts/ocs workbench techniques list --query 延迟揭晓` 查当前引用。例如在试剪许可的对应 `sources` 项加 `"technique":"T04@2","conditions":"两次信号都能听完整，检查先听再揭晓是否合适"`。先按实际材料核对条件。旧许可中的 `T04@1` 仍指向旧版，换版要另行确认。引用不含示例文件或使用权。这里只能试提示时点，不能据此推定比较公平或操作属实。
- 只有本次空闲才传 `--idle`。忙碌、没有许可、过期或停止时不开始处理。工作台会核对占用锁，不替用户判断整台设备是否空闲。同一范围下已处理的来源与角色直接复用，未变化的条目不会因增加另一个角色而重做。完成时计入片段时长和实际处理时间中较大者。解码中断也会扣除已用时间。剩余时间不足时停止。

## 保留结果或退出

`lab show --root "$root" --ref '<候选引用>'` 查看依据。确认时用 `lab decide --root "$root" --ref '<候选引用>' --choice '<选择>' --reason '<适用范围或退出理由>'` 预览，再按作者当前决定加 `--confirm '<本次 confirm>'`。历史与外部候选可选 `reference`，试剪可选 `variant` 或 `original`。原版胜出不推广新方法，`withdraw` 直接撤下候选。个人参考保留在实验区，使用时再次核对许可。

在 `workbench profile read --root "$root" --scene '<场景>'` 或 `workbench status --root "$root" --id '<项目编号>'` 上附 `--reference '<候选引用>'` 才会返回单条参考。参考与生效档案分开，不自动写进本期、长期 DNA、公共库或发布记录。

对一个开关用 `lab stop --root "$root" --mode history` 停止，`disable` 关闭或 `revoke` 撤回许可。换成对应的 `--mode` 可独立处理另一类。原有文件保留供本地核对，失效的候选不再参与引用。重新开启须按新范围再次确认。
