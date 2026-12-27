---
name: creator-insights
description: 选题与复盘。围绕一个观众问题准备切口，或核对已有作品的上线证据和可比数据。可单独使用任一动作。
---

# 选题与复盘

先问清本次要决定什么。只讨论或只问进度时不导入数据，不立项。

- 选题时结合目标观众、作者经历和可展示的证据，说明缺口与最低成本的验证办法。先用 `./scripts/ocs workbench insights topic` 从标准输入接收问题或提案。无需项目。
- 复盘只读本次提供且获准的资料，记录平台、发布版、观察窗口、分母与推广条件。缺证保留未知，内部分数不代表线上表现。给出替代解释和下一次可检验的假设。
- 在仓库里用 `./scripts/ocs workbench route retro` 查看停止范围。用 `workbench insights retro` 只查指定记录，作者明确要存档才用 `insights import`。停止在观察或提案，写入项目与长期偏好分别征得同意。

操作步骤见仓库的 `docs/guides/workbench-insights.md`。旧引擎参数见 `docs/reference/engines/topic-scout.md` 和 `growth-retro.md`。
