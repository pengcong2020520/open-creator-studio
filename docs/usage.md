# 安装与跨项目调用 · Installation and project commands

[简体中文首页](../README.md) · [English home](../README_EN.md) · [贡献与测试](../CONTRIBUTING.md)

## 安装技能 · Install skills

请在仓库根目录安装，保留这份仓库供引擎使用。软链模式会跟随仓库更新，`--copy` 复制 Skill 文档。两种方式都在安装目录提供 `ocs` 和本机位置配置 `.ocs-source.json`。
Run the installer from the repository root. Keep the checkout available to the engines. Both symlink and copy installs add an `ocs` launcher and a local `.ocs-source.json` file. Copy mode takes a snapshot of the skill documents.

```bash
./scripts/install_skills.sh --list
./scripts/install_skills.sh --agent claude --dry-run
./scripts/install_skills.sh --agent claude
```

也可选 `codex`、`antigravity`、`agents`，或用 `--target` 指定目录。遇到自定义内容时安装会停止。请先检查差异，确认需要替换后加 `--replace`，原件会保存在安装目录的 `.ocs-backup-*`。移动仓库或更新复制安装时请重跑安装器。
Other targets include `codex`, `antigravity`, `agents`, and custom folders selected with `--target`. Review conflicts before using `--replace`, which preserves existing entries under `.ocs-backup-*`. Reinstall after moving the checkout or updating a copied skill.

## 在创作目录运行 · Work from a project

安装器的 `[verify]` 行会显示验证命令。下面示例使用 Claude 目标。相对输入和输出路径均基于当前工作目录。
Use the path printed on the installer's `[verify]` line. This example uses the Claude target. Relative inputs and outputs stay in your current project.

```bash
OCS="$HOME/.claude/skills/ocs"
"$OCS" --list
"$OCS" profile_coach --help
"$OCS" profile_coach init --target ./my-profile --preset tech-warm-paper
"$OCS" profile_coach validate --profile ./my-profile
```

## 切换风格 · Switch styles

请使用上一步初始化的档案。下例从同一项目导出公开包。导入另一个已检查的包时，目标 `public/` 会被替换，`private/` 留在原处。请先保存需要保留的公开配置。
Use the profile created above. Export your current public settings before switching. Importing a reviewed pack replaces `public/` and preserves `private/`.

```bash
"$OCS" profile_coach export-pack --profile ./my-profile --out ./previous-style.zip
# Use an existing reviewed pack in the project directory.
"$OCS" profile_coach import-pack --pack ./new-style.zip --target ./my-profile
"$OCS" video_editing theme-tokens --profile ./my-profile
```

## 命令对照 · Engine reference

在仓库根目录可直接运行以下脚本。在任意创作目录可将脚本路径替换为 `"$OCS" <Skill ID>`，保留其余参数。也可用 `"$OCS" --list` 查看短名称。
Use these scripts from the repository root or replace the script path with `"$OCS" <Skill ID>` in a project. All remaining arguments stay the same.

| 模块 | Skill ID | Repository command |
| --- | --- | --- |
| 风格建档 · Profile Coach | `creator-profile-coach` | `./engines/profile_coach/coach.sh` |
| 克隆指导 · Clone Mentor | `creator-clone-mentor` | `./engines/clone_mentor/mentor.sh` |
| 数据复盘 · Growth Retro | `creator-growth-retro` | `./engines/growth_retro/retro.sh` |
| 热点选题 · Topic Scout | `creator-topic-scout` | `./engines/topic_scout/scout.sh` |
| 风格写稿 · Script Style | `creator-script-style` | `./engines/script_style/script.sh` |
| 声音合成 · Voice Synthesis | `creator-voice-tts` | `./engines/voice_tts/voice.sh` |
| 分镜导演 · Video Director | `creator-video-director` | `./engines/video_director/director.sh` |
| 数字人出镜 · Digital Avatar | `creator-digital-human` | `./engines/digital_human/avatar.sh` |
| 自动剪辑动效 · Video Editing | `creator-video-editing` | `./engines/video_editing/edit.sh` |
| 独立质检 · QA Reviewer | `creator-qa-reviewer` | `./engines/qa_reviewer/review.sh` |
