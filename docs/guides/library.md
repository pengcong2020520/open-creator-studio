# 从一条本期素材找到跨期参考

打开「总索引」中的「共享分库」，选择一个类别，把名称和所需时段告诉助手。需要按画面或声音挑选时，可从同一批引用构建[七库离线画廊](workbench-gallery.md)。原文件和项目许可留在原处，跨期使用需另行核实。

## 建立一条本地引用

按[原声工作台指南](workbench.md)运行到 `grant`。下例沿用同一终端的 `ocs_workbench`、`root`、`episode` 及 `asset`。把尖括号换成当前查询结果。示例只登记原件第 3 到 6 秒。

```bash
ocs_workbench status --root "$root" --id "$episode"
ocs_workbench library list --root "$root" --kind video
ocs_workbench library link --root "$root" --kind video --catalog '<本分区 catalog>' \
  --id "$episode" --base '<本期 base>' --asset "$asset" --source-ms '[3000,6000]' \
  --name 筛选示范 --summary 选中条件后的列表变化
```

在 `素材库/视频/目录.md` 中按名称找到这一条。程序通过 `library list` 获取编号和版本，用 `link` 返回的 `card.ref` 检查当前素材版本、所属项目及许可。已有工作台可重跑 `init` 补齐索引。

```bash
ocs_workbench library show --root "$root" --kind video --ref '<card.ref>'
```

| 分区 | `--kind` | 输入 |
| --- | --- | --- |
| 视频 | `video` | 视频登记和时段 |
| 图片 | `image` | 图片登记，省略时段 |
| 配乐 | `music` | 声音登记和时段 |
| 音效 | `sfx` | 声音登记和时段 |
| 历史作品 | `work` | 已登记的历史视频和时段，不能据此认定已经发布 |
| 审美参考 | `reference` | 本地素材另加 `--category`，或只给公开出处 |
| 技法 | `technique` | 获准的本地引用，另加 `--category video` 等来源分区。内置[技法卡](../reference/workbench-techniques.md)用 `workbench techniques list` 查，无需复制到分库 |

外部出处用 `--url` 和 `--source-ms`，不附项目、素材或文件名。只登记已获准引用的公开 HTTPS 地址，去掉凭据、查询参数和片段标识。结果 `citation_only` 仅供核对出处，没有下载或试听功能。

`list` 仅读本分区的引用目录，`verified: false` 表示尚未核对原件。移动原件后刷新所属项目分区。唯一匹配的改名保留身份。换源、改许可或改变说明时，重新核实后用最新 `catalog` 关联，旧引用不可继续使用。撤下引用用 `library drop --root "$root" --kind video --catalog '<当前 catalog>' --ref '<card.ref>'`。删除引用不会删除原素材或改变原许可。

目录为派生视图。手改冲突时先另存目录，再移开手改文件并用 `init` 重建。其他分区不会因本次关联被重扫。需要比较一种做法时，另见[受控试剪](learning.md)。
