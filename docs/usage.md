# 引擎命令与风格档案 · Engine commands and style profiles

[简体中文首页](../README.md) · [English home](../README_EN.md) · [可选 Skill 安装与卸载](guides/skill-installation.md) · [贡献与测试](../CONTRIBUTING.md)

只剪一段原声录屏时，可以使用[直剪命令](guides/direct-editing.md)，无需安装宿主插件或建立完整档案。本页介绍需要完整风格档案的原有引擎。工作台的 `档案/起点.json` 仅记录起点。
For a recording with original sound, use [direct editing](guides/direct-editing.md). The engine examples below use a separate style profile.

## 在创作目录运行 · Work from a project

下例沿用[安装指南](guides/skill-installation.md)的 Codex 示例。使用其他目标时，把 `OCS` 换成安装器 `[verify]` 行里的启动器路径。也可直接使用仓库里的 `scripts/ocs`。从准备存放档案的目录执行，输入和输出路径相对于当前工作目录。
This example uses the Codex preset in the [installation guide](guides/skill-installation.md). For another target, use the launcher path from the installer's `[verify]` line. You can also point `OCS` at the repository’s `scripts/ocs`. Run the commands from your working directory.

```bash
OCS="$HOME/.agents/skills/ocs"
"$OCS" --engines
"$OCS" profile_coach --help
"$OCS" profile_coach init --target ./my-profile --preset blank-neutral
"$OCS" profile_coach validate --profile ./my-profile
```

列表首行是 `workbench`，后面是下表的 10 个引擎。最后一条命令应返回 `"ok": true`。如需使用其他风格，可在新目录选择[社区预设](../community-profiles/)。
The first entry is `workbench`, followed by the 10 engines below. The last command should return `"ok": true`. Choose a [community preset](../community-profiles/) in a new directory to try a different style.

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

在仓库根目录可直接运行以下脚本。在任意创作目录可将脚本路径替换为 `"$OCS" <engine ID>`，保留其余参数。也可用 `"$OCS" --engines` 查看短名称。
Use these scripts from the repository root or replace the script path with `"$OCS" <engine ID>` in a project. All remaining arguments stay the same.

| 模块 | Engine ID | Repository command |
| --- | --- | --- |
| 风格建档 · Profile Coach | `creator-profile-coach` | `./engines/profile_coach/coach.sh` |
| 克隆指导 · Clone Mentor | [`creator-clone-mentor`](reference/engines/clone-mentor.md) | `./engines/clone_mentor/mentor.sh` |
| 数据复盘 · Growth Retro | [`creator-growth-retro`](reference/engines/growth-retro.md) | `./engines/growth_retro/retro.sh` |
| 热点选题 · Topic Scout | [`creator-topic-scout`](reference/engines/topic-scout.md) | `./engines/topic_scout/scout.sh` |
| 风格写稿 · Script Style | [`creator-script-style`](reference/engines/script-style.md) | `./engines/script_style/script.sh` |
| 声音合成 · Voice Synthesis | [`creator-voice-tts`](reference/engines/voice-tts.md) | `./engines/voice_tts/voice.sh` |
| 分镜导演 · Video Director | [`creator-video-director`](reference/engines/video-director.md) | `./engines/video_director/director.sh` |
| 数字人出镜 · Digital Avatar | [`creator-digital-human`](reference/engines/digital-human.md) | `./engines/digital_human/avatar.sh` |
| 自动剪辑动效 · Video Editing | [`creator-video-editing`](reference/engines/video-editing.md) | `./engines/video_editing/edit.sh` |
| 独立质检 · QA Reviewer | [`creator-qa-reviewer`](reference/engines/qa-reviewer.md) | `./engines/qa_reviewer/review.sh` |
