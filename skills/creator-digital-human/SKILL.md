---
name: creator-digital-human
description: 逐段核对独立肖像许可和最终音轨版本，适配已有本地出镜片段并标注复核点。兼容旧项目的 plan、pack、verify 和 compose-overlay。
---

# 按段核对出镜

作者明确选段且声画脚本已确认时才启用。无出镜需求时跳过。声音、出镜、封面、外发和训练分别核准。

1. 只取项目、修订、段句编号、最终句音引用、呈现意图、构图和本机许可引用。先查范围、身份、时效和环境，缺许可不读身份文件、不调用生成器。
2. 在仓库根目录运行 `./scripts/ocs workbench voice --help`。按[句音指南](../../docs/guides/workbench-voice.md)用 `portrait` 适配已许可片段，复用前用 `check-portrait`。本地适配输出可替换的 MOV 和项目修订，不生成人脸。
3. 按实测音轨和抽看点复核口型、脸形、遮挡及动作连续性。撤权、过期、换音时列出受影响的片段。保留可用素材，核心出镜无法完成时暂停该段。

旧项目的规划、打包和质检见 [digital_human 工程命令](references/commands.md)。本地许可不覆盖云端打包、付费推理或训练。
