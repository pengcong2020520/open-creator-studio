# 用短片试一种剪辑方法

想让观众自己判断谁先到，还是先告诉他看哪里？用同一段动画试两种剪法。白天的赛道上有圆球和菱形，夜景里两根电平条向同一条线升起。每段开头都有一句观察提示。看清形状、终点线和亮灯时刻，再比较两段的结果。

## 先试一次揭晓时机

在仓库根目录运行。查卡需要 Python 3.11 或更新版本，制作练习还需要 FFmpeg（含 libx264、AAC）和 ffprobe。图形与中文提示由本地程序绘制，无需安装字体或准备素材。

```bash
root="$(mktemp -d)"
./scripts/ocs workbench init --root "$root"
./scripts/ocs workbench techniques list --query 先别告诉我答案
./scripts/ocs workbench techniques demo --root "$root" --id T04
./scripts/ocs workbench techniques demo --root "$root" --id T04 --variant teaching
printf '%s\n' "$root/技法/示例/T04@2"
```

打开输出目录，先看 `race-blind/original.mp4`。看完第一遍，猜一猜谁先碰到终点线。再看同目录的 `effect.mp4`，第二遍开始时才会给出答案。换到 `race-teaching/effect.mp4`，开头就会提示看哪个形状。两版的原片和提示音相同。

## 按问题选卡

用 `list --query` 加上自己的说法或技法名称。也可以用 `list --category 声音` 查一类，用 `show T07` 看什么时候适合、代价和替代方案。

| 你想解决的问题 | 对应技法 | 看哪里、听什么 |
| --- | --- | --- |
| 按钮太小，看不清 | T01 局部推近 | 重看时才放大，形状、灯和终点线一起留在画面里。需要看两边时用 `--variant compare` 保留全景 |
| 两边怎么对比 | T02 双点对照 | 同时标出两盏灯，留意共同的基准线 |
| 删掉等待，去掉停顿 | T03 省略剪辑 | 比较两次动作间的空等时间。计时评测需保留全过程 |
| 先别揭晓 | T04 延迟揭晓 | 先观察再给答案。条件没核对时用 `--variant unmatched` 保留原画 |
| 变化太快，帮我标出来 | T05 脉冲角标 | 重看时四个角标出变化的位置，中间留给亮灯动作 |
| 换段太突然 | T06 淡出再淡入 | 换段时最暗，下一轮开始移动前恢复亮度 |
| 背景声太大，听不清 | T07 背景避让 | 手动开声，先听原片再听效果。两声短响之间仍有轻微底噪，之后背景逐渐恢复 |
| 只保留一种颜色 | T08 局部留色 | 重看时观察目标周围的颜色。比较颜色时应保留原色 |

听辨练习的画面完全相同。两段声音各由提示音和模拟底噪混成。制作时根据两者的实际音量和动作前后可用时间调节背景。只有混合成品时无法单独压低背景。

## 生成与刷新

`demo` 和 `show` 默认选赛道，追加 `--material meter` 选夜景。要让[画廊](../guides/workbench-gallery.md)同时展示两种场景，在同一工作台依次生成两套练习，再刷新技法区。

```bash
./scripts/ocs workbench techniques demo --root "$root" --all
./scripts/ocs workbench techniques demo --root "$root" --all --material meter
./scripts/ocs workbench gallery build --root "$root" --kind technique --previews
```

练习按版本分目录存放。新版局部推近、脉冲角标、淡出再淡入和背景避让为第三版，其余为第二版。带旧版本的引用只读，例如 `show T07@2 --root "$root"` 可复查已有练习。生成新版请用不带版次的编号。重跑会核对版本和文件指纹，文件有变化时保留原目录，在新工作台重试。

## 用在本期之前

对已有[本期编排](../guides/direction.md)，可以只读核对视频登记。将 `root`、`project`、`base` 和两个素材引用换成本期实际值。

```bash
./scripts/ocs workbench techniques compare --root "$root" \
  --project "$project" --base "$base" --asset "$first" --asset "$second"
```

两段均获准、输入和展示条件匹配时才建议 `delay_reveal`。条件有缺口时看 `challenge`，保留原画。教学加 `--teaching`，允许单独介绍一个获准样本。登记一致仍需人核对公平性和是否提前泄题。命令不写项目。要实际改片，先核对本期许可、时点与手调，再走[局部返修](workbench-repairs.md)。

## 读取练习记录

独立运行 `python3 -B -m engines.workbench.techniques list`，或从 `engines.workbench.techniques` 导入 `list_cards()` 只读文字。传入已初始化的工作台目录时，按卡片的 `preferred_material` 取样。首选场景尚未生成时，读取另一种已生成的练习。显式查看其他版本可用 `show T04@2 --root "$root" --variant teaching`。

- 展示用 `name`、`summary`、`category`、`when` 和 `avoid`。`opening` 是原片开头的观察提示。检索合并 `intents` 与 `search_terms`，这些词仅用于筛选。完整意图优先于短词，例如“声音对比”优先返回背景避让。
- `id`、`revision` 和 `ref` 标识同一张卡，`copy` 用于传递带版次的引用。练习仅可预览，`use=preview`、`evidence=false`。两份视频都带预览标记，不能当操作录像登记。
- `original` 和 `effect` 分别列工作台相对文件名、SHA-256、时长与可预览区间。区间为左闭右开的整数毫秒。`events` 给出 `source_ms` 和 `effect_ms`。同一时钟可同步看，`sync=mapped` 要按 `mapping` 跳过 `removed`，播放器不支持映射时分开看。
- `preview_status=verified` 仅表示本地样例和记录吻合。`component_status=retained` 表示保留原片，原因见 `plan.reason`，缺失参照见 `plan.framing.missing`。`tested_example` 只覆盖记录中 `tools` 对应的本地渲染，外部候选与原生编辑器未验证。没有文件或工具时仍能查卡。

程序化试剪可参考[样例生成器](../../engines/video_editing/src/technique_examples.py)对[渲染函数](../../engines/video_editing/src/technique_effects.py)的调用。调用者先解析许可，仅给受控的本地预览副本和新输出位置。前后对照仍需独立看听。
