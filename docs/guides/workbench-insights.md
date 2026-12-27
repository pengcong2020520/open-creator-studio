# 从一个疑问找选题，或单独复盘已发布作品

在仓库根目录运行。选题由作者或本地 Agent 撰写，复盘只读你点名的副本。两者都可以单独结束，不开项目、不渲染、不推广，也不更新偏好或安排学习。

## 先试一次复盘

以下命令只用[虚构样本生成器](../../tests/workbench_insights.py)和临时工作台。看一条时省略 `--against`。完全没有数据时直接运行 `./scripts/ocs workbench insights retro`，得到 `missing_input`。

```bash
root="$(mktemp -d "${TMPDIR:-/tmp}/ocs-insights.XXXXXXXX")"
./scripts/ocs workbench init --root "$root"
mkdir -p "$root/数据与复盘/待核"
for item in a b short live unknown preview; do
  python3 -B -m tests.workbench_insights "$item" > "$root/数据与复盘/待核/$item.json"
done
./scripts/ocs workbench insights retro --root "$root" --permit example --input a.json --against b.json
./scripts/ocs workbench insights retro --root "$root" --permit example --input a.json --against live.json
```

### 单页示范 · 纸盒折角的次日回看

| 观察 | A | B |
| --- | --- | --- |
| 发布版本 | sample · post-a · cut-a | sample · post-b · cut-b |
| 发布 → 观察，均为东八区 | 5 月 3 日 09:00 → 5 日 09:00 | 5 月 10 日 09:00 → 12 日 09:00 |
| 样本量 / 分母 | 200 / 200 | 200 / 200 |
| 次日留存率 | 26% | 30% |

两条都是 90 秒的 16:9 俯拍教程。站内搜索、无推广、期间没改标题。窗口从发布到次日结束，共 39 小时，分母是发布当日首次观看的去重人数。B 的次日回看比例高 **4 个百分点**。两次观众构成、标题措辞与抽样波动都可能影响差异，无法据此归功于某个剪法。

**下一次只改一处。** 在同一条视频片尾标出值得回看的位置，另一版不加。保持其余画面、声音、片长、标题和封面一致。先定样本量，若能随机分组，就按同一来源与窗口复核两组原值、人数和分母。没有提高就不支持这个设想，无法分流就保留未知。

**不可判。** 第二条命令读到的 17 人是发布五分钟时的在线人数，无法当成次日留存率。把第二个文件换成 `short.json` 会遇到不同窗口，`unknown.json` 缺发布版本。两者都不给差值。`preview.json` 的 99 分只在 `creative_feedback` 出现。

## 没有运营数据也能选题

```bash
echo '{"question":"刚折好的盒角为什么又翘起来？"}' | ./scripts/ocs workbench insights topic
python3 -B -m tests.workbench_insights topic | ./scripts/ocs workbench insights topic
```

第一条返回 `needs_agent` 和待补材料。第二条提交本地写好的提案，返回 `proposal`。作者怀疑先压短边更有效，但旧纸上的折痕也能解释结果。最低成本的验证是用同批新纸各试一次，只交换压边顺序。若先压长边反而更平，就放弃原判断。

用 `python3 -B -m tests.workbench_insights topic` 查看输入字段。根据实际经历写切口、可争论的观点、替代解释、标题和开场设想、怎么试、什么结果会推翻它。每条证据带来源编号和能说明的内容，缺材料可省略。工具只核对结构和缺口，事实与是否值得制作由作者决定。

## 换成自己的副本

取得本次许可后，将单条导出、截图或本地监测记录中的必要信息转录到仓库外[工作台](workbench.md)的 `数据与复盘/待核/`。只读脱敏 JSON，每份一个观察点，最多 64 KiB。用 `python3 -B -m tests.workbench_insights a` 查看完整示例。保留原件及其与采集编号的对应关系。不要放入账号、密钥、链接、路径或截图原件。

- `format` 为 1，`capture` 是唯一采集编号，`source` 取 `export`、`screenshot` 或 `monitor`。每次用 `--permit` 指定与副本 `permit` 一致的本地许可编号。第二份另有许可时加 `--against-permit`。编号用于核对，实际权限由提供者确认。
- `work` 为作品编号。发布版用 `stage=published` 和 `release` 记录平台帖子编号、实际版本、发布时标题及时间。时间精确到秒并带时区。可另附 `delivery`，只含工作台当时的 `base` 和交付 `sha256`。用 `--project` 指定获准核对的项目编号，查看当时的交付记录及当前修订。工作台交付不能证明已发布。
- 未发布用 `source=feedback` 和 `stage=draft`、`preview` 或 `delivered`，可带 `score` 与 `note`。发布数据和内部评分分开提供。
- 指标按平台原定义填写，缺项留空或用 `null`。`live_viewers`、`views` 用人数或次数，`day1_retention`、`completion`、`retention` 用百分数，片段留存另填 `at_ms`。`window_s` 是距发布时刻的起止秒数。样本量、分母人数和分母口径分别记录，不从百分率倒算。
- 只对照同平台、题材、形式、画幅、流量来源、定义、时点及窗口的两件作品。默认采用保守口径，时长差超过较短作品的 10% 时只列观察。此假设用于挑选可比样本，不限制创作、作品推广或发布。观察期内须确认未改标题且无推广（`organic`）。付费、混合或推广不明分别用 `paid`、`mixed` 或 `null`。核对 `limitations` 和各条记录的缺口。

## 留存和恢复

以下继续用上面的虚构副本。先核对 `retro` 返回的内容和指纹，再按需执行 `import`。关联本地交付时给导入命令加 `--project`。

```bash
sha="$(./scripts/ocs workbench insights retro --root "$root" --permit example --input a.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["inputs"][0]["sha256"])')"
./scripts/ocs workbench insights import --root "$root" --permit example --input a.json --sha256 "$sha"
./scripts/ocs workbench insights cards --root "$root" --permit example --snapshot "$sha"
./scripts/ocs workbench insights recover --root "$root" --permit example --snapshot "$sha" --copy recovered.json
```

原始字节留在 `数据与复盘/快照`。重复导入返回 `reused`。同一采集编号不得换内容，同一平台帖子不得换作品或发布版本。新观察用新采集编号。可将指纹作为 `--input` 复查。`recover` 只另存新文件。中断后可用相同副本和指纹重试，若登记或快照损坏，保留现场并在隔离副本中核对完整备份。

获准分享本地摘要时才运行 `cards`。作品卡和 `candidate_ref` 只供回查，不包含标题、指标数值、许可或原文件位置。证据不全时不发引用。旧版选题及增长命令仍可按[命令指南](../usage.md)独立使用。

## 引用与撤回

`cards` 从指定的单份有效快照返回作品摘要和待验证假设。卡片只供阅读，`preview` 为空。`insights/` 开头的 `ref` 用来核对版本，不可作为文件地址。试片评分、发布版本未知或缺少必要观察时没有卡片或假设。

要在[独立实验](learning.md)中讨论一个假设，请另行确认 `history` 的许可。把这一份 `candidate_ref` 原样放入 `sources` 元素的 `candidate`，同级 `permit` 为该快照的读取许可。外层实验许可只允许指定角色在时限内记录独立判断。运行时用 `kind=work` 和假设的完整 `ref`。返回的 `hypothesis_only` 不含原始数据，不能用作媒体或真实效果证明。

只撤回实验范围可用 `learn revoke --mode history`。要停止读取整份快照，在确认编号后运行 `./scripts/ocs workbench insights revoke --root "$root" --permit example --snapshot "$sha"`。快照字节仍在，复盘、作品卡、恢复和关联的实验引用均无法再读取该版本。此前导出的静态页面需要重建，另存副本不能远程收回。独立模块命令 `python3 -B -m engines.workbench.insights` 也可用。
