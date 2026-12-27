# Open Creator Studio 2.0

[验证流程](./.github/workflows/ci.yml) · [MIT](./LICENSE)

[English](./README_EN.md) · [工作台指南](./docs/guides/workbench.md) · [按任务找 Skill](./docs/guides/skill-installation.md)

Open Creator Studio 是给视频创作者用的本地工作台。已有一段录屏，可以保留原声、剪掉等待时间，先看剪辑单，再决定是否做预览。只想改稿、核对读音或复盘数据，也可以单独选用对应的工具。

## 先看看工作台

[七个离线分库](./docs/guides/workbench-gallery.md)可以搜索、试听，也可以切换原画和效果进行对比。试着搜“先别告诉我答案”，看看赛道上的两次变化。选好后可把备选清单交给助手。

把这句话发给能访问本地源码的助手即可试用。

> 请在我选定的仓库外新文件夹里，按画廊指南建一份七库试用工作台，打开中文导航给我看。只用自带练习，不读我的素材，也不开启学习。

正式项目按中文标题分期。双击“工作台导航”，能直接复制任务给助手。打开“本期”写备注，查看素材放在哪里、下一步可以做什么。

## 建立第一期

在 macOS 或 Linux 上使用 Python 3.11+。下载代码后进入仓库根目录（例如从上一级运行 `cd open-creator-studio`）。
为工作台选择仓库外的新目录。下列命令只创建本地记录，无需宿主、账号、媒体素材或 FFmpeg。

```bash
./scripts/ocs --list
root="$HOME/创作工作台"
./scripts/ocs workbench init --root "$root" &&
  ./scripts/ocs workbench create --root "$root" --series 练习 --title 日期筛选 --platform youtube
```

建好后，双击「创作工作台」中的 **00-工作台导航.html**，选「素材准备」。把获准的副本放到「日期筛选」的素材文件夹，用「本期」记下想法。复制的句子可先改再发，页面不会自动发送或读取素材。

重复建期会另开文件夹。以后可请助手按需整理[离线画廊](./docs/guides/workbench-gallery.md)，再从同一张导航页打开。

## 接下来做什么

| 目标 | 从哪里开始 |
| --- | --- |
| 用原声剪一段录屏 | [工作台指南](./docs/guides/workbench.md)讲解如何登记许可、看剪辑单、预览和复核。处理媒体时再检查 FFmpeg 和 ffprobe |
| 推敲讲法或锁稿换画面 | [内容编导](./docs/guides/direction.md)介绍如何核对素材、按句确认、交接镜头选择和回退 |
| 只提选题或核对发布记录 | [选题与复盘](./docs/guides/workbench-insights.md)可先看一份记录，按需留存 |
| 找跨期材料或试一种做法 | [按分区查引用](./docs/guides/library.md) · [浏览离线画廊](./docs/guides/workbench-gallery.md) · [查技法与对照](./docs/reference/workbench-techniques.md) · [用独立样本试剪](./docs/guides/learning.md) |
| 接入 Codex、Antigravity 等宿主 | `./scripts/install_skills.sh --list` 列出八个 Skill。[按任务查找、安装与卸载](./docs/guides/skill-installation.md) |
| 延续原有项目 | [引擎命令与档案切换](./docs/usage.md)保留 `profile_coach` 等原有入口，可继续使用[社区风格包](./community-profiles/) |
| 核对输入和输出 | [录屏媒体接口](./docs/reference/workbench-media.md) · [编辑器探测范围](./docs/reference/editor-probe.md) · [档案规范](./spec/creator-dna-v1/SPEC.md) |
| 了解设计沿革 | [原有 Skill 架构图](./docs/assets/architecture.svg) · [早期设计](./docs/MASTER_PLAN.md) · [工作台迁移基线](./docs/reviews/workbench-p0-baseline.md) |

日常可选素材准备、内容编导、配音、数字人、视频剪辑师、选题与复盘、独立审片、个人档案。每期选一个平台。用声和出镜需单独授权，学习默认关闭。示例只使用测试信号。

[安装迁移指南](./docs/guides/skill-installation.md)说明如何保留旧项目。原有十个引擎仍可通过命令调用。脚本可生成本地文件。宿主自动发现和原生编辑器写入需另行验证。

## 共建与许可

欢迎[贡献风格包、改进引擎或运行测试](./CONTRIBUTING.md)。项目采用 [MIT 许可证](./LICENSE)。

## 致谢与参考出处

以下开源项目、开放规范与公开方法为工作流设计、镜头动效和本地音视频处理提供了参考。

- [`video-shotcraft`](https://github.com/Vincentwei1021/video-shotcraft)（镜头配方卡库与动效画廊 [`library.html`](https://vincentwei1021.github.io/video-shotcraft/library.html)）
- [`HyperFrames`](https://github.com/heygen-com/hyperframes)
- [`herk-edit-kit`](https://github.com/nateherkai/herk-edit-kit)
- [`Remotion`](https://github.com/remotion-dev/remotion)
- [`Agent Skills`](https://github.com/agentskills/agentskills)
- [`AIHOT`](https://aihot.news/)
- [`Qwen3-TTS`](https://github.com/QwenLM/Qwen3-TTS)
- [`MuseTalk 1.5`](https://github.com/TMElyralab/MuseTalk)
- [`InfiniteTalk`](https://github.com/MeiGen-AI/InfiniteTalk)
- [`FunASR`](https://github.com/modelscope/FunASR)

同时致谢广大开源创作者与知识讲解创作者在叙事结构、镜头节奏与画面编排上的启发。
