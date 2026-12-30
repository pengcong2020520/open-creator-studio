# 贡献指南（Contributing）

感谢你关注并参与 `open-creator-studio`！无论你想分享一套新的公开风格包，还是改进某个确定性引擎或 Skill 文档，都可以按以下轻量流程提交 Pull Request。

## 一、贡献新的社区公开风格包（`community-profiles/`）

1. 使用 `profile_coach` 引擎 初始化并调整好你的 `public/` 六份 JSON（可附可选 `public/growth_roadmap.md`）：
   ```bash
   ./engines/profile_coach/coach.sh init --target ./my-style --preset tech-warm-paper
   ./engines/profile_coach/coach.sh validate --profile ./my-style
   ```
2. 仅将六份公开 JSON 和可选的成长路线图复制到 `community-profiles/<your-style-id>/public/`。请排除本地复盘记录 `.growth-applied.json`、个人照片、音视频、权重、本机路径和真实账号标识。
3. 导出前可用 `export-pack` 做快速脱敏自检：
   ```bash
   ./engines/profile_coach/coach.sh export-pack --profile ./my-style --out /tmp/check.zip
   ```

## 二、提交引擎代码或 Skill 文档 PR

1. 从最新 `main` 切出清晰的功能分支（例如 `feat/<scope>` 或 `fix/<scope>`）。
2. 引擎保持 **纯 Python 标准库优先、宿主 Agent 原生、0 外部付费 API Key、0 自动化平台爬虫**。
3. 新增或修改 CLI 参数时，同步更新[直剪指南](docs/guides/direct-editing.md)或对应的[引擎参考](docs/usage.md)，确保文档与 `--help` 保持一致。

## 三、提 PR 前本地自检清单

请在 macOS 或 Linux 使用 Python 3.11+、FFmpeg（含 ffprobe）和 Node.js 22+。Node.js 仅用于在隔离环境执行离线看板脚本测试。宿主安装与跨目录自检见[命令指南](./docs/usage.md)。

```bash
# 1. 运行完整的 15 个阶段，包含全部 10 套引擎和端到端测试
./scripts/run_all_tests.sh

# 2. （推荐）如果你有本地个人敏感词表，可用外部文件额外核验
python3 scripts/privacy_release_gate.py --root . --strict \
  --extra-blocklist-file ./my_local.blocklist.local
```

[总检脚本](./scripts/run_all_tests.sh)先执行严格隐私与反硬编码检查，再运行根目录、各引擎和复盘安全测试。最后自动发现 `community-profiles/` 的每个子目录，要求存在可校验的 `public/`，独立完成严格隐私检查、导出、导入和文件逐字节比对。可用 `python3 -B scripts/check_community_profiles.py` 单独运行这一阶段。

请在 PR 描述中简述变更目的、涉及的模块和上述检查结果。
