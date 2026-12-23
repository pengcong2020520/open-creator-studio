# 贡献指南（Contributing）

感谢你关注并参与 `open-creator-studio`！无论你想分享一套新的公开风格包，还是改进某个确定性引擎或 Skill 文档，都可以按以下轻量流程提交 Pull Request。

## 一、贡献新的社区公开风格包（`community-profiles/`）

1. 使用 `creator-profile-coach` 初始化并调整好你的 `public/` 六份 JSON（可附可选 `public/growth_roadmap.md`）：
   ```bash
   ./engines/profile_coach/coach.sh init --target ./my-style --preset tech-warm-paper
   ./engines/profile_coach/coach.sh validate --profile ./my-style
   ```
2. 仅将 `public/` 目录复制到 `community-profiles/<your-style-id>/public/`（保持纯结构化方法论与视觉语法，不包含个人照片、音视频、权重、本机路径或真实账号标识）。
3. 导出前可用 `export-pack` 做快速脱敏自检：
   ```bash
   ./engines/profile_coach/coach.sh export-pack --profile ./my-style --out /tmp/check.zip
   ```

## 二、提交引擎代码或 Skill 文档 PR

1. 从最新 `main` 切出清晰的功能分支（例如 `feat/<scope>` 或 `fix/<scope>`）。
2. 引擎保持 **纯 Python 标准库优先、宿主 Agent 原生、0 外部付费 API Key、0 自动化平台爬虫**。
3. 新增或修改 CLI 参数时，同步更新对应的 `skills/creator-*/SKILL.md`，确保文档与 `--help` 保持一致。

## 三、提 PR 前本地自检清单

```bash
# 1. 运行全仓严格门禁 + 全部 9 套引擎与端到端测试
./scripts/run_all_tests.sh

# 2. （推荐）如果你有本地个人敏感词表，可用外部文件额外核验
python3 scripts/privacy_release_gate.py --root . --strict \
  --extra-blocklist-file ./my_local.blocklist.local
```

欢迎在 PR 描述中简要说明：变更目的、涉及的 Skill/模块、以及上述自检命令的输出摘要。祝创作愉快！
