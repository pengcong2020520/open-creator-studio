# 专项操作与许可

只在明确要求配音、出镜、复盘或建档时查相应一节。日常直剪可直接使用[两个本地命令](../guides/direct-editing.md)。以下项目命令从仓库根目录运行，以 `./scripts/ocs workbench` 开头。

## 配音

只问读音时用 `route pronunciation`，剪原声气口可跳过合成。补音时核对已确认句、专名、语气和本机声音许可，保留显示文字。用 [`voice sentence` 和 `voice check`](../guides/workbench-voice.md) 处理获准的 WAV 或本机发声，试听前句尾、目标读音和后句头。缺许可时列出缺句，不搜索私人声库。

另用[离线语音引擎](engines/voice-tts.md)时，在启动沙箱前将 `NUMBA_CACHE_DIR`、`TMPDIR`、`MPLCONFIGDIR` 指向本次输出目录内各自可写的子目录，退出后清理本轮临时缓存。私人参考音、合成和训练分别核准。

## 出镜

先核准身份、句子、用途、时效和处理环境，再读取获准片段。用 [`voice portrait` 和 `voice check-portrait`](../guides/workbench-voice.md) 适配已有本机片段，按最终音轨复核口型、遮挡和动作。换音、到期或撤权后重新核对。声音、肖像、封面、外发与训练各有独立许可，[旧引擎的云端打包](engines/digital-human.md)需要另行授权。

## 复盘

[只查指定记录](../guides/workbench-insights.md)用 `insights retro`。说明发布版本、平台、可比窗口、分母和推广条件。缺证据就标未知，列出替代解释和下次能验证的假设。明确要留档才用 `insights import`。审片时分别记录实际观看、听审与抽帧范围，按目标版本[复查接缝和证据](../guides/workbench.md)。

## 建档

只用[百字卡](preferences.md)即可表达口味。明确要保存长期偏好时，用 [`profile read --scene`](../guides/workbench-profile.md) 按场景读取，展示变化、例外和冲突，经确认后再使用对应的 `--confirm`，保留撤回引用。单期选择、收藏与复盘均不自动写入。旧档案可在[副本](../usage.md)上核对。
