# 项目环境

> 本文件是**模板**：仓库不含任何真实路径 / ID。复制到本机后把 `<…>` 换成实测值，并保持"实测一致"。

- **协作枢纽**：`<WF_REPO>`（relay 配置项 `WF_REPO`，默认 `~/workflow`）。消息根 `messages/<role>/`，是唯一权威派工入口。
- **wf 工具**：`<WF_REPO>/bin/{wf-inbox,wf-send,wf-task,wf-sweep}`，**不在 PATH**。一律 `cd <WF_REPO> && ./bin/<工具>`。`wf-send` 的位置同 relay 配置项 `WF_SEND`。
- **业务仓库**：`<repo-a>`、`<repo-b>`（各自的部署目录、测试命令写在这里）。
- **证据目录约定**：各仓 `docs/evidence/` 或 `evidence/`，含 `SHA256SUMS`（本仓 `.gitignore` 已忽略 `evidence/`）。
- **角色**（别名与 `agents.json` / `SENDER_WF_MAP` 一致）：
  - owner：方向决策，唯一能让 relay 自动开工的发送方
  - 起草 / 协调方：`<alias>`
  - 独立验证方：`<alias>`
  - runner / 运维：`<alias>`
- **保护路径**：以各项目 `CONTRIBUTING.md` / `AGENTS.md` 为准；此处只列索引，不复制内容。
