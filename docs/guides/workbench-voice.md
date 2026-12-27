# 只改一句读音，按需适配出镜片段

单句配音保留显示文字，交付一份完整的 PCM WAV、实际采样区间和接缝试听点。改片前可先看哪些字幕、动作或出镜片段受影响。只有单独请求出镜时才会写一段 MOV。保留原声时沿用[原声剪辑](workbench.md)。

## 在临时工作台试听

从仓库根目录运行，需 Python 3.11+、带 libx264 的 FFmpeg 和 ffprobe。样例另建临时工作台，只使用自行生成的短音和测试图。

```bash
python3 -B -m tests.workbench_casting --keep
```

从返回的 `directory` 打开 `events.json`。样例用工作台命令完成编排、确认和三句导入，再单独修改中间一句。测试许可仅限这次练习，有效期一小时。文件位置由 `directory`、`folder` 和记录里的 `artifact.file` 拼成。

- 对照 `S2-L1` 和 `new_take`。前景短音从 1,200 毫秒变为 1,600 毫秒。两侧邻句经过原文件指纹复检。查看 `checked.repair` 的时差和影响范围。
- `clip` 用无身份测试图验证独立出镜许可，`revoked` 和 `wrong_audio` 演示撤权、换音后的拦截。
- macOS 有内置 Tingting 通用声线时，加 `--say` 可改用中文实音练习。实际时长由本机决定。试听专名与同形词，判断气口和尾音。此分支只测声音。

## 在已确认编排上操作

填入本次样例的返回值。在仓库根目录执行下列命令。`status` 默认只列已有记录，只有指定 `--line` 才读取对应声像并复验。每次写入后使用最新的 `base`。

```bash
root='<directory>/工作台'
episode='<project>'
base='<base>'
./scripts/ocs workbench status --root "$root" --id "$episode" --line S2-L1
./scripts/ocs workbench voice check --root "$root" --id "$episode" --base "$base" --line S2-L1
```

| 动作 | 何时使用 | 结果 |
| --- | --- | --- |
| `sentence` | 单句确认且有声音许可 | 合成或原样导入 WAV。新文件经项目服务留修订，依赖及文件一致时复用 |
| `check` | 试听或下游使用前 | 只读核对本句当前授权、来源和音频指纹。可加 `--audio '<句音引用>'` 锁定期望版本 |
| `portrait` | 作者已选该段并核准最终音轨及本地出镜用途 | 加 `--audio '<句音引用>'`。按原构图或居中方形裁出许可区间，原样复用句音。仅适配已有画面，无人脸或口型生成 |
| `check-portrait` | 复用片段之前 | 同样要传 `--audio`，再次检查两份许可和源文件 |

缺声音许可时把 `missing` 交给本人补录。出镜被拒时看 `affected`，保留可用原声和画面。核心出镜返回 `blocked`，可选出镜返回 `skipped`。仅在 `ok` 为真且有 `artifact` 时使用产物。旧文件和历史引用不代表当前仍获准。

## 接入已有确认和许可

在[本期编排稿](direction.md)的目标句上填写 `output_ms` 与 `voice`。例如，已许可单句在成片中的原位置是 `[1100,2300]`，声音选择可写为 `{"backend":"wav","asset":"<本期素材版本>","identity":"signal","permit":"take-2@1"}`。只用元数据引用，勿写个人路径。保留稿中显示文字 `text`，指定 `audio` 为 `voice`。确认本句使用 `approve --scope voice`，还要出镜时用 `--scope both`。执行 `voice sentence` 时只认当前有效的编排和许可。

- 按需给相邻句加 `output_ms`，供试听接缝定位。某一句的专名需单独改读法时，在这句加 `lexicon`，例如 `{"ref":"reading@1","polyphones":[{"phrase":"行云","tts_replace":"航云"}]}`。`impact.optional_listen` 可提示同形词所在的其他句子，便于选听，其他句子不会跟着改。通用声线可把 `voice` 换为 `{"backend":"say","identity":"Tingting","rate":170,"permit":"generic-2@2"}`，仅支持已安装的 Tingting 或 Samantha。
- 明确出镜时给对应句加 `portrait`，例如 `{"backend":"clip","asset":"<本期视频版本>","source_ms":[400,1600],"layout":"square","intent":"核对构图","identity":"grid","permit":"visual-2@1","required":false}`。时长须与已选最终句音相符。`layout` 还可选 `full`。封面、训练和远端处理需要另行核准，本入口不执行。
- 已获准入库的 WAV、视频分别使用工作台音频、视频分区的 `final` 素材登记。另由许可管理方在工作台根目录的 `档案/许可/<许可引用>.json` 维护脱敏记录，独立于可恢复的项目历史。许可含 `format=1`、`ref`、`state=active`、Unix 秒 `valid_from`、`expires` 及 `scope`。失效时撤回记录，续许可换版本。不要把身份文件、许可或密钥放进代码仓库。
- `voice.scope(project, line, "voice")` 可核对期望范围，出镜用 `voice.scope(project, line, "portrait", audio)`，其中 `audio` 为选中的句音产物。两者只读元数据。核验包括本期、平台、段句、身份、用途、环境、后端及素材版本，声音绑定发声内容，出镜还绑定源区间、构图、意图和最终音轨引用及指纹。许可来源由人核实，命令不签发许可。

## 交给局部返修

需改片时，先用最新的 `base` 和目标句音引用执行 `voice check`。只有 `ok` 为真且含 `artifact` 才能交接。编辑侧 `handoff --use edit` 会复验目标句的依赖。旧项目独立命令 `python3 -B -m engines.workbench.voice` 仍保留，兼容先前批准的单块正文。已有编排稿时使用同一份稿和按句确认。

时间使用左闭右开的整数毫秒。`artifact.source_ms` 是源区间，WAV 另有 `source_samples` 和 `sample_rate`。`repair.output_ms` 是原片位置，`proposed_ms` 是按实长推算的候选位置。先对照 `before`、`after` 与最新手调版本，避免重复套用差值。增加 400 毫秒时，由返修侧判断留白能吸收多少，再查后续动作、配乐和锁定点。这里不移动时间线、不写片。

只有句级信息时 `alignment.words` 为空。如有实测对齐，在句上提供带版本的 `alignment.ref`、`audio_sha256`、`min_confidence` 和 `words`。每个词给出 `text`、句内 `source_ms` 和 0 到 1 的 `confidence`。音频不匹配时退回句级，置信度低的词标为 `low_confidence`，复听后再用于动作同步。
