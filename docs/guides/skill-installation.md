# 按任务找入口与安装 Skill · Skill directory and installation

[建第一期](../../README.md) · [First episode](../../README_EN.md) · [工作台操作](workbench.md) · [引擎命令与档案](../usage.md)

## 先选要做的事 · Pick a task

从仓库根目录运行 `./scripts/ocs --list`，用 `./scripts/ocs workbench --help` 查看项目命令。没有宿主也可以直接阅读下表的说明。
From the checkout, run `./scripts/ocs --list`. Open the linked instructions directly if your host cannot find a Skill.

| 任务 · Task | 入口与停止位置 · Skill and scope |
| --- | --- |
| 素材准备 · Materials | [creator-materials](../../skills/creator-materials/SKILL.md) 确认检查范围，登记来源，用 `brief` 交接可用时段 |
| 内容编导 · Direction | [creator-video-director](../../skills/creator-video-director/SKILL.md) [编排、试写与分句确认](direction.md)，按需做口播检查 |
| 配音 · Voice | [creator-voice-tts](../../skills/creator-voice-tts/SKILL.md) [选一句试听](workbench-voice.md)，咨询读音可跳过合成 |
| 数字人 · Avatar | [creator-digital-human](../../skills/creator-digital-human/SKILL.md) 仅适配指定句的已许可片段 |
| 视频剪辑师 · Editing | [creator-video-editing](../../skills/creator-video-editing/SKILL.md) [原声直剪](workbench.md)、[局部返修](../reference/workbench-repairs.md)与单平台待审件 |
| 选题与复盘 · Topics and retrospective | [creator-insights](../../skills/creator-insights/SKILL.md) [提出切口或分析已有数据](workbench-insights.md)，分别停止，不自动立项 |
| 独立审片 · Review | [creator-qa-reviewer](../../skills/creator-qa-reviewer/SKILL.md) 核实看听覆盖，交还问题时点 |
| 个人档案 · Profiles | [creator-profile-coach](../../skills/creator-profile-coach/SKILL.md) 处理[长期偏好与迁移](workbench-profile.md)，单期选择留在本期 |

只讨论用 `./scripts/ocs workbench route discuss`，只问读音用 `route pronunciation`。均可不建项目。导航与安装器共用这八个入口。原写稿、选题、复盘和专用录制准备的[引擎命令](../usage.md)仍可独立调用。
Use `./scripts/ocs --engines` for compatibility commands. The shared workbench CLI also runs without installing a Skill.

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

1. 在另一个工作目录执行输出的 `[verify]` 命令，看到 `workbench` 的子命令即可确认启动器可用。相对输入路径从当前目录计算。`"<安装目录>/ocs" --help` 列出的文档路径从仓库根目录查找。
   Run the printed `[verify]` command from your project. It checks the launcher. Relative paths start in the current directory.
2. 另开本地会话，只检查技能列表。用 [Codex CLI 或 IDE](https://developers.openai.com/codex/skills/) 的 `/skills` 或 `$` 搜索 `creator-video-editing`。在 [Antigravity](https://antigravity.google/docs/skills/) 输入 `/creator-video-editing` 查看建议，CLI 可先运行 `/skills reload`。无需提交创作请求。
   Check the Skill picker separately in a new local session. Search for `creator-video-editing` without sending a prompt. Host discovery has not been tested here.
3. 找不到时先核对版本、目录、重名和软链支持。可直接读上表，或换空目标加 `--copy` 重试。这里只验证了临时目录安装和命令调用，未实测宿主加载。
   If missing, check the client version, path, duplicate names and symlink support. Use the table above or retry with `--copy` in an empty supported location.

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

## 从十项安装迁入 · Upgrade a recorded legacy installation

先用 `./scripts/ocs --version` 核对源码版本，安装后也可用安装目录的 `ocs --version` 复查。工作台 2.0 的八个日常入口仍可调用[十个兼容引擎](../usage.md)。已有项目无需安装或改名，见[继续制作或恢复](workbench.md#继续制作或恢复)。

最早的安装只记录源码位置，不能证明各项归属。保留旧仓库和旧安装，先在隔离目录试用新版本。需要切换时，先把旧入口完整备份到宿主发现范围外，再安装新版本。无法核对的入口不会自动迁移。较新格式的记录请用相应版本打开。

Older installations may record only a source location. Keep the original checkout and installation. Try 2.0 in a separate directory first. Move the original entries outside the host's discovery paths before switching. The installer cannot infer ownership from a location alone.

仅适用于同一仓库路径、同一目标、记录可核实的旧版。保留可还原的旧仓库版本，先停止宿主加载，核对预览。示例沿用复制模式，链接模式省去 `--copy`。

```bash
./scripts/install_skills.sh --agent codex --copy --upgrade --dry-run
./scripts/install_skills.sh --agent codex --copy --upgrade
```

安装器将原入口、手改副本、启动器与原记录整组移至目标旁的 `.ocs-rollback-*`，再安装八项。重复运行不会多备份一套。遇到未登记的旧入口会停下，请先核对归属，避免宿主同时发现两版。

要退回，使用同一目标加输出的 `--restore` 参数，先带 `--dry-run` 核对，再去掉预览参数。新安装有手改时会停止。恢复返回原安装项及记录，旧软链和启动器还需对应的旧版仓库。普通卸载后不能直接执行此恢复操作。
A recorded upgrade keeps the previous entries outside the discovery directory. Check the printed restore path before switching back. Restore the matching checkout for old links and launcher commands.
