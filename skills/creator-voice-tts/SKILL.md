---
name: creator-voice-tts
description: 核对口播读音，按已确认的稳定句编号合成或导入获准句音，给出实测时长、审音点与局部返修范围。兼容旧项目的 normalize、pace-plan、stitch、audit 和 render-cmd。
---

# 单句配音与补录

只问读音时用 `./scripts/ocs workbench route pronunciation`，必要时用旧版 `normalize` 核对发音。保留原声、去噪、剪气口时跳过合成。作者自录时只列提词和缺句。

1. 从当前已确认编排取项目、修订、段句编号和本句发声文字。核对前后语境、语气、专名和读音例外，疑问先试听一句。只改本期目标句的发声层，保留显示文字。
2. 在仓库根目录运行 `./scripts/ocs workbench voice --help`。按[句音指南](../../docs/guides/workbench-voice.md)用 `sentence`，核对已有结果用 `check`。缺本机声音许可就交缺句，勿搜索私人声库。
3. 新句音通过项目服务留修订。核对实际 WAV、前句尾、目标读音与后句头。词戳缺失或置信度低时标明。只需补音就停，需要改片时再交局部返修。

旧项目单独使用 [voice_tts 工程命令](references/commands.md)。调用私人模型、参考音或训练前需相应用途的独立许可。
