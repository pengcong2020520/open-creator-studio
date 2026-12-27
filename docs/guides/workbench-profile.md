# 在工作台保留、迁移和撤回个人偏好

想让多数片尾采用暖白落版，又希望本期演示全屏呈现，可以只记住前一条。后者留在[本期记录](workbench.md)里。没有长期偏好也能直接剪片。

## 试一条偏好

从仓库根目录运行。以下示例在临时工作台里试用，不需要媒体或登录。已有工作台可直接用它的根目录，跳过工作台初始化。

```bash
root="$(mktemp -d "${TMPDIR:-/tmp}/ocs-profile.XXXXXXXX")"
./scripts/ocs workbench init --root "$root"
style='{"topic":"呈现","scope":["片尾","演示"],"value":"暖白落版","exceptions":["原图"]}'
./scripts/ocs workbench profile init --root "$root" --rule "$style"
```

先看 `diff.after` 的主题、场景和例外。此时 `status` 为 `needs_confirmation`，`writes` 为空。想建空白档案就省去 `--rule "$style"` 重新预览。想记录多项可以重复 `--rule`。只填作者选定的创作对象、讲法或边界。

决定采用示例偏好后，把下方尖括号连同内容替换为刚才的 `confirm`。之后每次写入都用同样的预览和确认步骤。

```bash
./scripts/ocs workbench profile init --root "$root" --rule "$style" --confirm '<本次指纹>'
./scripts/ocs workbench profile read --root "$root" --scene 片尾 --topic 呈现
./scripts/ocs workbench profile read --root "$root" --scene 片尾 --context 原图
```

首次建档得到修订 1。第一条查询的 `effective` 中有“暖白落版”，第二条命中例外，返回空列表。查询不改项目、许可或档案。未建档时直接查询也返回空列表，修订为 0。

## 只改本期的选择

沿用上面的工作台，下面新建一期。若已建好，直接使用已有项目的 `id` 和最新 `base`。先预览，核对 `diff` 和 `impact` 后再确认。未建长期档案也能这样做。

```bash
field() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
created="$(./scripts/ocs workbench create --root "$root" --title 画面练习 --platform youtube)"
episode="$(printf '%s' "$created" | field id)"
base="$(printf '%s' "$created" | field base)"
./scripts/ocs workbench profile read --root "$root" --id "$episode" --base "$base" --scene 演示 --topic 呈现
choice='{"topic":"呈现","scope":["演示"],"value":"全屏展示"}'
./scripts/ocs workbench decide --root "$root" --id "$episode" --base "$base" --rule "$choice"
```

```bash
./scripts/ocs workbench decide --root "$root" --id "$episode" --base "$base" --rule "$choice" --confirm '<本期确认指纹>'
base="$(./scripts/ocs workbench status --root "$root" --id "$episode" | field base)"
./scripts/ocs workbench profile read --root "$root" --id "$episode" --base "$base" --scene 演示 --topic 呈现
```

本期演示命中 `source=episode`。查询片尾仍为暖白，下一期不会继承本期全屏。调整本期选择时改用新的 `--rule` 预览和确认。撤销时将 `--rule "$choice"` 换成 `--withdraw '<本期 effective 条目的 sha256>'`，同样先预览再确认。每次改动后更新 `base`。

在[编排稿](direction.md)的 `compose` 上加 `--scene 演示 --topic 呈现` 即可按需查询，支持相同的 `--context` 和 `--dependency`。建议在 `advice.effective` 中，采用新稿时只记命中来源与版本。不传场景就跳过读取。偏好更新不会重写已确认的作品，需改片时另提编排或镜头改动。

有已独立确认的[试验参考](learning.md)时，可在 `profile read` 后加 `--reference` 和完整候选号。单条结果位于 `reference`，不加入 `effective` 或迁移包。

## 更新和撤回

以下各行都是独立的预览示例。需要写入时，核对 `diff.before`、`diff.after` 和受影响的场景 `impact`，再用原参数加 `--confirm` 和对应指纹。档案有变动时重新预览。

```bash
next_style='{"topic":"呈现","scope":["片尾","演示"],"value":"浅灰落版","exceptions":["原图"]}'
./scripts/ocs workbench profile set --root "$root" --rule "$next_style"
./scripts/ocs workbench profile withdraw --root "$root" --ref '<当前 effective 条目的 ref>'
./scripts/ocs workbench profile rollback --root "$root"
```

- 同类、同主题、同范围的更新会替换旧值。不同场景可以并存。遇到交叠冲突先看 `conflicts`，用 `--resolve local` 保留本地值，或用 `--resolve incoming` 采用新值，重新预览。选择对本次所有冲突生效，原范围中未交叠的场景仍保留。
- `withdraw` 移除指定修订的整条偏好，不会重新启用被替换的版本。想恢复上一次改动前的整组偏好，单独预览并确认 `rollback`。这会产生新修订，保留迁移记录。
- 现行偏好位于 `档案/个人DNA.json`。查询只返回相关建议，不读 `档案/历史/`、`档案/候选/` 或旧起点的偏好。项目原来的 `档案/起点.json` 引用保持不变。

## 换到另一工作台

在来源工作台预览 `export`，确认后只把生成的 JSON 文件复制到目标工作台的 `档案/迁移/`。目录不存在时先创建，重名时另取文件名。目标先按上面的步骤空白或自选建档，再预览 `import`。下例中 `other` 指向已建档的目标工作台。

```bash
./scripts/ocs workbench profile export --root "$root" --pack 风格.json
./scripts/ocs workbench profile import --root "$other" --pack 风格.json
```

默认导出全部通用偏好。要只带走选定条目，在导出时逐条加 `--ref`，包括希望带走的词典和平台偏好。校对 `rules` 中每句摘要，特别是自由文本里的专名。工具会拒绝额外字段、未约定的嵌套对象和常见凭据，无法识别所有私密表述。迁移文件只含格式、随机来源编号、修订、选定规则和校验指纹。校验指纹可检测改动，文件来源仍需自行核实。

导入不会清空本地档案。同范围值有差异也会要求选择。确认后登记来源修订和已处理的包指纹，阻止重复导入、从同一来源迁回较早版本或重新导入已撤回的值。若遇到未知版本、损坏、链接或缺失依赖，保留原件，在副本中检查后再试。旧版社区 ZIP 继续使用[原引擎](../usage.md)，工作台不会导入原对话、模型、私密授权或设备路径。

## 查询和接入约定

| 用途 | 参数或字段 |
| --- | --- |
| 场景与例外 | `scope` 是非空场景列表。主题和场景按规范化文本匹配。当前场景或任一 `--context` 命中 `exceptions` 时跳过此条。需要判断语义时由本地 Agent 选择场景 |
| 词典与平台 | 通用条目默认 `kind=preference`。读音条目用 `kind=pronunciation`，`topic` 为区分大小写的词，`value` 为读法。平台偏好用 `kind=platform` 并指定 `platform`，仅在本期目标平台匹配时优先于同主题通用值 |
| 本期优先 | `decide` 只写本期记录的 `profile_decisions` 和项目快照，`profile read` 只读。正文中的自由表达由作者和本地 Agent 判断 |
| 相对引用 | 选填 `refs` 列表，每项只含 `file` 与 `sha256`，例如相对档案目录的 `参考/版式@2.json` 和文件指纹。仅指定本次获准核验的 `--dependency 参考/版式@2.json`，可以重复。引用文件须在目标另行备好，内容不随包迁移。未选、缺失或变化的引用列在 `dependencies` 中 |
| 兼容入口 | `python3 -B -m engines.workbench.profile` 保留相同的长期偏好命令。声音、肖像和素材的实际许可须另行核实 |
| 候选 | 已获准保留的建议可用 `candidate --root … --rule …` 预览并确认暂存。需要转为长期偏好时用 `set --root … --candidate <候选指纹>` 重新预览和确认。档案修订改变后旧候选失效。没有自动学习、联网或扫描任务 |
