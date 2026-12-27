# 录屏原声直剪

[文件接口](../../engines/video_editing/src/workbench_media.py)从一份本地视频保留指定区间，按同一时间线处理画面与原声。它生成可播放的 MP4 和剪辑记录，不写入剪辑软件工程。正式模式表示从原件编码，成片仍待独立审片。

## 用测试信号试剪

从仓库根目录运行。需要 Python 3.11+，以及带 `libx264`、AAC、`setts` 和 `-fps_mode` 的 FFmpeg 与 ffprobe。

```sh
work=$(mktemp -d)
python3 -B engines/video_editing/tests/workbench_media_sample.py --output-dir "$work/demo"
python3 -B engines/video_editing/src/workbench_media.py \
  --request "$work/demo/final.json" --output-dir "$work/demo/renders"
```

[样例生成器](../../engines/video_editing/tests/workbench_media_sample.py)创建 30 秒变帧率信号监视器和短音，依次运行低清预览和原件导出。打开第二条 Python 命令返回的 `output` 查看 28.5 秒成片。重复执行同一请求时，`reused` 应为真。查看 `$work/demo/events.json` 中独立测得的 5 次闪光和短音。长样可用新的输出目录，给生成器加 `--seconds 270`，预期成片 256.5 秒、45 次同步事件。测试音仅用于定位。

## 准备请求

以下 JSON 对应短样的保留区间。把文件放在已获准处理的 `signal.mp4` 旁，使用上面的文件接口并将 `--request` 指向它。

```json
{
  "source": "signal.mp4",
  "segments": [[0, 10000], [11500, 30000]],
  "mode": "preview",
  "preview_max_edge": 640,
  "action_points_ms": [500, 6500, 13500, 22500, 29000]
}
```

| 字段 | 约定 |
| --- | --- |
| `source` | 必填。单个本地普通文件。相对路径从请求文件所在目录解析，不能越出该目录。绝对路径仅用于本机临时请求 |
| `segments` | 必填。1 至 128 个按源时间排列且不重叠的区间。首个显示帧为零点，使用整数毫秒，包含起点、不含终点 |
| `mode` | 必填。`preview` 只在超出预览尺寸时缩小画面，`final` 从原件读取并保留显示尺寸 |
| `source_sha256` | 可选。重连时填上预览结果里的同名值。无此字段时只能核对本次读取期间的原件一致性 |
| `action_points_ms` | 可选。最多 64 个需额外抽检的源时间点。删除区内的点会阻止剪切。省略时只抽检首尾 |
| `preview_max_edge` | 仅预览可选。长边默认 960 像素，可指定 64 至 1920 的整数 |

传入 `final` 时移除 `preview_max_edge`，继续引用原始文件，并绑定原件指纹。带本工具预览标记的文件即使改名也会被拒绝。第三方转封装可能丢失标记，应以可信的原件指纹为准。

输入限本地 MOV/MP4、Matroska/WebM 或 AVI，需各一条画面和声音轨，方形像素、直角旋转、每边最多 8192 像素。禁用网络与播放列表。自动校正旋转，奇数边补齐至偶数。保留变帧率的显示顺序，切点落在帧内时从正在显示的画面开始。声音以 48 kHz 采样点切分，成片为 H.264 和 AAC。

## 读结果和处理失败

标准输出为单个 JSON。退出码 0 且 `ok=true` 时，`output` 是本机路径。每个结果目录有 `clip.mp4` 和不含机器路径的 `report.json`。持久项目仅保存相对引用、指纹和所需检查结果。

- `duration_ms` 表示成片时长。`mapping` 逐段给出 `source_ms` 和 `output_ms`。`removed` 列出删去的源区间和对应的成片接缝 `at_ms`。样例删去 1,500 毫秒等待，源片 13,500 毫秒的动作移到成片 12,000 毫秒。说明实际操作用时应使用源时间。
- `source_sha256`、`output_sha256` 标识文件内容。`source_pinned` 标明本次是否核对指定原件。`elapsed_ms` 是本次处理时间，`render_ms` 是编码时间。重试时重新核验文件和记录，匹配则跳过编码。
- `checks.source` 和 `checks.output` 给出流、几何、起点和时间基准。`max_frame_drift_us` 对比所有输出帧与预期时间戳。`anchors` 比较首尾及指定点的缩略画面和局部单声道波形，安静窗口的相关性为 `null`。
- `checks.scan` 来自全片解码。`black_ms`、`silence_ms` 标出约 0.3 秒以上黑场和 0.5 秒以上低声区。`sample_peak_dbfs` 是采样峰值，`clipping_risk` 提示接近满幅。是否属于有意留白、遮挡或证据错误，仍须独立视听复核。`independent_review` 保持 `pending`。

用工作台重复预览或导出同一版原声直剪时，`validation=verified_files` 表示本次核对了素材、许可、剪辑单、输出文件和上次的完整检测报告。工具版本、成片内的标记也要吻合。满足这些条件后才省去整片重解码，原有审片状态保持不变。首次生成、局部返修和单独调用媒体脚本不走这条捷径。

失败返回非零退出码和 `{"ok": false, "error": "..."}`。遇到 `SOURCE_OFFLINE` 或 `SOURCE_VERSION_MISMATCH`，先找回正确版本。遇到 `ACTION_REMOVED`，修正保留区间。发现音画或时间不匹配时停止使用该结果。工具只在检查完成后一次性放入新结果目录，旧版保留。若已有文件损坏或报告不匹配，保留现场并换新目录重试。
