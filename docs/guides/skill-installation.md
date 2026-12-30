# 安装可选的剪辑 Skill · Optional editing Skill

[中文首页](../../README.md) · [English home](../../README_EN.md) · [直剪命令](direct-editing.md) · [旧项目](workbench.md)

从仓库根目录运行 `./scripts/ocs peek --help` 或 `./scripts/ocs render --help` 即可在同一会话直剪，无需建期。只希望给助手一份可跳过的短提示时，安装 [creator-video-editing](../../skills/creator-video-editing/SKILL.md)。`./scripts/ocs --list` 只列这一项。`--engines` 可查[兼容引擎](../usage.md)。
Run the two commands directly from the checkout without a project. Installation adds one optional Skill. Check discovery in your own client separately from the command-line tests below.

**已验证范围 · Tested scope**

隔离的临时主目录中验证了下表四个预设、自选目录、软链与复制模式、重复安装、跨目录启动和保留手改的卸载。客户端自动发现仍需另行确认。
Tests use temporary home directories and cover all four presets, custom paths, links, copies, repeat installs, cross-directory launch and removal that preserves edits. Automatic discovery in host apps remains unverified.

## 选择宿主目录 · Choose one host location

下表是本地安装预设。先确认当前客户端实际读取的目录。只选一处，共用目录可能被多个工具发现。
These are local presets. Check which folder your client reads. A shared folder can expose Skills to several tools.

| `--agent` | 安装目标 · Target | 官方说明 · Host documentation |
| --- | --- | --- |
| `antigravity` | `~/.gemini/config/skills` | [Antigravity](https://antigravity.google/docs/skills/) 的 App、CLI、IDE 均列出该位置。App 和 CLI 也读 `~/.agents/skills`，同名时优先使用前者 · Shared by App, CLI and IDE |
| `codex` | `~/.agents/skills` | [Codex](https://developers.openai.com/codex/skills/) 用户级位置，也支持项目内的 `.agents/skills` · User and repository scopes |
| `claude` | `~/.claude/skills` | [Claude Code](https://code.claude.com/docs/en/skills) 个人目录 · Personal Skills |
| `agents` | `~/.agents/skills` | 共用目录，与本安装器的 `codex` 指向同一处。[Pi](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md) 和 [OpenCode](https://opencode.ai/docs/skills/) 也列出此目录 · Shared location |

旧版安装器的 `~/.codex/skills` 和 `~/.gemini/antigravity/skills` 不会自动迁移。[Antigravity IDE](https://antigravity.google/docs/skills/) 仍列出后一旧路径。按需用 `--target` 指定已有位置或项目目录，它优先于 `--agent`。自定义路径需要宿主能读到，脚本不会改写其他宿主配置。
Old installs stay in place. Use `--target` to override a preset with the exact directory your client reads. The installer leaves host settings alone.

## 预览与验证 · Preview and verify

在仓库根目录运行。下面以 Codex 为例，先检查 `[target]`，确认目录后再执行最后一行。
Run from the checkout. This example uses Codex. Review `[target]` before running the last line.

```bash
./scripts/install_skills.sh --list
./scripts/install_skills.sh --agent codex --dry-run
./scripts/install_skills.sh --agent codex
```

也可预览显式目录，例如 `./scripts/install_skills.sh --agent antigravity --target "$HOME/创作项目/.agents/skills" --dry-run`。预设路径经过软链或目标目录本身是软链时，请核对并用 `--target` 指定实际目录。
For a custom folder, use the same `--target` for installation and removal. If a preset passes through a symlink or the target is a link, check its destination and specify the real directory.

1. 在另一个工作目录执行输出的 `[verify]` 命令，看到 `ocs peek` 的参数即可确认启动器可用。相对输入路径从当前目录计算。`"<安装目录>/ocs" --help` 列出的文档路径从仓库根目录查找。
   Run the printed `[verify]` command from your project. It checks the launcher. Relative paths start in the current directory.
2. 另开本地会话，只检查技能列表。用 [Codex CLI 或 IDE](https://developers.openai.com/codex/skills/) 的 `/skills` 或 `$` 搜索 `creator-video-editing`。在 [Antigravity](https://antigravity.google/docs/skills/) 输入 `/creator-video-editing` 查看建议，CLI 可先运行 `/skills reload`。无需提交创作请求。
   Check the Skill picker separately in a new local session. Search for `creator-video-editing` without sending a prompt. Host discovery has not been tested here.
3. 找不到时先核对版本、目录、重名和软链支持。可直接读开头的 Skill 链接，或换空目标加 `--copy` 重试。这里只验证了临时目录安装和命令调用，未实测宿主加载。
   If missing, check the client version, path, duplicate names and symlink support. Read the linked Skill directly or retry with `--copy` in an empty supported location.

## 重装与卸载 · Reinstall and remove

默认软链跟随仓库中的 Skill 更新，编辑链接内文件也会改动仓库。`--copy` 复制文档。两种模式都需要保留仓库，启动器 `ocs` 和本地记录 `.ocs-source.json` 放在目标目录。
Edits through a link change the original Skill in the checkout. Copies are snapshots. Both modes need the checkout for the engines.

同一目录重装会跳过未变项。已有同名文件且无法核对归属、切换复制模式或发现内容变化时，安装器会停止。检查后如确需替换，先预览 `--replace --dry-run`，再用 `--replace` 把冲突原件移到输出的 `.ocs-backup-*` 后安装。如果冲突中有链接、子目录或 Skill 说明，整组备份放到安装目录外，避免重复加载。仅含普通笔记或启动器时仍在安装目录内备份。
Reinstall with the same options. Review conflicts before using `--replace`. Backups with links, subdirectories or Skill instructions go outside the target. Plain notes and launchers alone stay in a backup folder inside it.

```bash
./scripts/install_skills.sh --agent codex --uninstall --dry-run
./scripts/install_skills.sh --agent codex --uninstall
```

用原仓库和原目标卸载。脚本只撤销本次安装记录中仍匹配的挂载、复制件和启动文件，保留改动项、其他文件、备份和工作台。记录缺失、损坏或属于其他仓库时不会猜测归属。普通替换备份需要手动恢复。
Use the same checkout and target. Removal skips changed files and requires a matching installation record. Other Skills, backups and workbench projects stay in place. Review legacy installations and restore backups manually.

## 旧版八项或十项安装迁移 · Upgrade or restore

迁移只适用于原仓库路径、原目标和完整可核验的安装记录。旧项目不需要改名或重新创建。只剩源码位置、目录已换检出或记录损坏时，保留原安装并用隔离目录试用。请勿用 `--replace` 绕过归属检查。
Use the original checkout path and target. A location alone cannot establish ownership. Keep the old install if the receipt cannot be verified.

先暂停宿主加载，保留旧源码版本。下面以软链为例，复制模式加 `--copy`。先看 `--dry-run` 输出。
Pause host discovery and keep the previous source version available. For copies add `--copy`.

```bash
./scripts/install_skills.sh --agent codex --upgrade --dry-run
./scripts/install_skills.sh --agent codex --upgrade
```

核对 `[preserved]`。改过的旧角色留在原位，宿主可能仍能发现它们。未登记的冲突、手改的启动器或正在使用的剪辑 Skill 会阻止迁移。其余原安装项和记录移到目标旁的 `.ocs-rollback-*`，再安装一个 Skill。重复迁移不额外创建备份。
Edited retired entries stay in place and may remain visible. The installer moves unchanged entries and the receipt outside the discovery directory, then installs one Skill. Conflicting unmanaged entries and edits to the launcher or active Skill stop migration.

保留输出的 `[restore]` 路径。回滚时在同一检出下运行 `./scripts/install_skills.sh --agent codex --restore "<备份目录>" --dry-run`，核对后去掉 `--dry-run`。新安装有手改、备份不完整或目标有冲突会停止。恢复后，旧软链需要原版本源码。请在卸载前完成回滚。
Use the printed backup path with `--restore` on the same target before uninstalling. Preview first. Keep the old source version for restored links. A changed installation or conflicting destination blocks restoration.
