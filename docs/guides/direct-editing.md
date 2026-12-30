# 单会话直剪 · Direct editing

在仓库根目录用 Python 3.11+、FFmpeg（含 libx264）和 ffprobe。也可用[已安装的启动器](skill-installation.md)替换 `./scripts/ocs`。相对路径从当前目录计算。只用本轮明确允许的本地文件、时段和用途。声像另核许可，命令不会替你授权。已登记的项目副本继续用[项目模式](workbench.md)核对版本与许可。
Use explicitly authorized local files. Paths are relative to the working directory. For a runnable test without personal media, follow the [quick start](../../README_EN.md).

## 看清一个动作 · Peek

```bash
./scripts/ocs peek --source recording.mp4 --start 7 --end 12.5 --out check --frames 3
```

打开 `check/peek.mp4`。左下角从源片的 00:00:07.000 开始计时，默认保留原声。`--mute` 去掉音轨。省略 `--frames` 只出视频，单独加它取三张 PNG，给出数量则在片段内等距取样（最多 64 张，不能超过帧数）。静帧仅供定位。预览带标记，正式剪辑要回到原片。
The clip carries a running source clock and keeps source audio by default. Add `--mute` to remove the audio track. Optional `--frames N` saves N evenly spaced stills.

## 按播放顺序选段 · Render

示例中先看结果再看起因，最后重放结果。同一源片重复传 `--segment`，不同源片重复传 `--clip`。二者选一种。每段自带开始和结束秒数，起点包含在内，终点不包含，精确到毫秒。
Repeat `--segment START END` with one source or `--clip FILE START END` for multiple sources. Use seconds and playback order. Repeats and overlaps in the source are allowed.

```bash
./scripts/ocs render --source recording.mp4 \
  --segment 7 12.5 --segment 0 3 --segment 7 12.5 --out replay.mp4
./scripts/ocs render --clip result.mov 2 5 --clip setup.mp4 0 4 --out sequence.mp4
```

剪好的视频可只给 `--source`。以下三项均可单独省略，也能和上面的选段组合。时间从成片开头算。
Use `--source` alone for an existing edit. All three additions below are optional and use the output clock.

```bash
./scripts/ocs render --source cut.mp4 --voice voice.wav --bed room.wav --srt lines.srt --out review.mp4
```

- `--voice` 从零秒混入获准 WAV，人声文件覆盖期间压低其余声音。长于成片时停止，避免截断尾音。前面有留白时请在 WAV 中保留。
- `--bed` 从零秒加入一条底音，支持 WAV、M4A、MP3、AAC、FLAC 或 Ogg。短则补静音，长则按成片截取。`--mute` 只去掉源视频原声。
- `--srt` 接收 UTF-8 SRT，嵌入可开关的 `mov_text` 字幕轨。单字停顿可以保留。时间重叠、倒置、越界或封装后回读不一致时停止。
- `render` 对至少 400 毫秒的音频按 −16 LUFS 目标调整响度并限峰。更短的片段和 `peek` 只限峰。静音和动态较大的素材不保证达到目标值。

## 输出和排查 · Output and troubleshooting

- 支持单视频轨、至多一条原声音轨的 MP4、MOV、M4V、MKV、WebM、AVI。以第一段画幅和平均帧率为准，后续画面等比适配。变帧率片段转换为固定帧率，切点按帧取整。macOS 优先尝试 VideoToolbox，失败时回退 libx264。
- 成功返回 JSON，`output` 指向新 MP4，`source_ms` 为源区间，`video_ms`、`audio_ms` 为实测时长，无音轨时后者为空。输出经解码、时长和音频峰值检查。请实际看听接缝，重放要向观众说明。
- `INVALID_RANGE` 时检查每段是否落在源片内。`USE_WORKBENCH` 表示路径属于工作台。文件须为普通本地文件，避免链接和 `..`。输出同名时改用新路径，原件和既有结果均保留。
- Check the returned `output` path, stream durations and audio peak. Use a fresh output name. Project files, links, previews, invalid ranges and overlapping subtitle cues are rejected. Review the actual cut before sharing it.
