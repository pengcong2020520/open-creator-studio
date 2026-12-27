---
name: creator-profile-coach
description: 为工作台建立或维护个人 DNA，按场景查询、迁移或撤回已确认的长期偏好。兼容已有 creator-dna/v1 档案与社区公开包。
---

# 个人档案

在仓库根目录用 `./scripts/ocs workbench profile --help`。操作步骤和字段见[个人 DNA](../../docs/guides/workbench-profile.md)。

- **何时用**　明确要求长期改变、建档、迁移或处理冲突时启用。默认可跳过建档。讨论、单期决定、收藏和复盘不产生长期偏好。
- **最少输入**　获准的工作台根和本次场景。只需建议时用 `read --scene`，有本期记录时附 `--id` 与 `--base`。按需补 `--topic` 和 `--context`。本期明确决定优先，事实与授权另查。
- **变更**　由当前 Agent 把作者选择概括成主题、适用场景、偏好和例外。单期使用 `ocs workbench decide`，长期维护用 `ocs workbench profile`。先展示差异、冲突及影响范围，经作者明确确认才传回该次 `--confirm`。交付修订与撤回引用。
- **副作用**　确认后可写工作台本地档案、快照、候选或迁移文件。未经确认的推断最多提出候选。不要加载历史、扫描私有目录、把偏好复制进宿主记忆，或凭迁移文件开启学习、声音与肖像能力。
- **旧档案**　已有六份公开文件的工作流继续走[原引擎](../../docs/usage.md)和 `./scripts/ocs profile_coach --help`。在副本中核对作者仍采用的选择，逐条预览后再迁入。保留原档案和独立的许可记录。
