# Open Creator Studio 2.0

[验证流程](./.github/workflows/ci.yml) · [MIT](./LICENSE)

[English](./README_EN.md) · [直剪命令](./docs/guides/direct-editing.md) · [可选安装](./docs/guides/skill-installation.md)

在同一个会话里看原片、听原声、改剪法。只需指定获准使用的文件、时段和用途，就能试剪一版。无需建期、填写修订指纹或安装 Skill。

## 先看一刀怎么剪

> 只用这段录屏。先放 7 到 12.5 秒的结果，再接开头 3 秒的操作，最后重放一次结果。保留原声。

| 想核对什么 | 可以直接拿到什么 |
| --- | --- |
| 点击前有没有停顿？ | `ocs peek` 输出一段带源时码和原声的 MP4，可另取静帧 |
| 把结果放到开头好不好懂？ | `ocs render` 按指定顺序拼接、重放，也能给剪好的视频混音、加字幕 |

助手能直接看听和剪辑时，两条命令都可以跳过。需要多留半秒，就接着在同一个会话里说。

## 用合成录屏试一次

在 macOS 或 Linux 上准备 Python 3.11+、FFmpeg（含 libx264）和 ffprobe。下载源码，在终端进入仓库根目录（如 `cd open-creator-studio`）。
下面只使用临时目录里的测试图与单音信号。

```bash
./scripts/ocs --list
sample="$(mktemp -d)"
ffmpeg -nostdin -v error -f lavfi -i testsrc2=s=320x180:r=24:d=13 \
  -f lavfi -i sine=frequency=440:duration=13 -c:v libx264 -c:a aac "$sample/source.mp4"
./scripts/ocs peek --source "$sample/source.mp4" --start 7 --end 12.5 --out "$sample/check"
./scripts/ocs render --source "$sample/source.mp4" \
  --segment 7 12.5 --segment 0 3 --segment 7 12.5 --out "$sample/cut.mp4"
```

打开输出中 `output` 指向的文件。先看 `check/peek.mp4` 左下角从第 7 秒开始的时码，再看 14 秒的 `cut.mp4`。成片没有预览时码，最后 5.5 秒是重放。示例文件保存在本次临时目录中。

## 按需查阅

| 要做的事 | 去哪里看 |
| --- | --- |
| 换自己的素材、配人声和底音、加 SRT | [直剪参数与常见问题](./docs/guides/direct-editing.md) |
| 给本地助手一份剪辑提示 | [安装、升级和回滚唯一的可选 Skill](./docs/guides/skill-installation.md) · [百字偏好卡](./docs/reference/preferences.md) |
| 明确需要配音、出镜、复盘或建档 | [专项操作与许可](./docs/reference/on-demand.md) |
| 继续旧项目或保留授权、版本和审片记录 | [可选项目模式 `ocs workbench`](./docs/guides/workbench.md) · [离线画廊](./docs/guides/workbench-gallery.md) · [旧引擎和社区档案](./docs/usage.md) |
| 查阅设计和实现 | [原声剪辑接口](./docs/reference/workbench-media.md) · [编辑器探测](./docs/reference/editor-probe.md) · [早期设计](./docs/MASTER_PLAN.md) |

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
