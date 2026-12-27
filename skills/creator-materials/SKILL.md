---
name: creator-materials
description: 素材准备。按本期许可查找视频、图片或声音，核实来源、操作证据和可比较区间。
---

# 素材准备

已有可靠素材编号和时间点时，可直接交剪辑。只讨论拍摄办法时不扫描文件。

1. 核对项目、目标用途、分区和本机允许读取的范围。仓库中运行 `./scripts/ocs workbench`，安装后使用同级启动器 `../ocs workbench`。用 `status --root … --id …` 查看本期。仅在得到检查该分区的许可后用 `scan`，未核实权利时不要调用 `grant`。
2. 已登记的材料用 `brief --root … --id … --category video --assets …` 按版本检查，盲测加 `--blind`。遇到缺口只暂停有关主张。区分可见结果、完整操作和示意，不能从静图推断操作耗时。
3. 交出素材版本、分区、源毫秒区间、可支持的判断与局限。两段登记条件相同时仍需人核实是否泄露答案。授权不足时交缺口或降为明确标识的讲解。

跨期引用从 `总索引.md` 找到分区，用 `library list` 只查编号，`library show` 核验当期权限。需要离线浏览时用 `gallery build` 读同一分区，核对许可和预览范围。收藏或试验许可不授予剪辑权。操作见仓库 `docs/guides/workbench-gallery.md`。
