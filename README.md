# opencode-feishu

> 社区项目：由 OpenCode 用户自行维护，**不是** OpenCode 官方项目，与 OpenCode 团队无隶属关系。
> Community project. Not built by or affiliated with the OpenCode team.

专属飞书机器人 + WebSocket 长连接，内网无需公网回调。消息 @ 机器人时：

| 条件 | 行为 |
|---|---|
| 人类 @ 机器人：发送方 == `OWNER_OPEN_ID`，且正文 ≤ `MAX_TEXT_CHARS`（默认 2000），且工作目录命中白名单 | headless 执行 `opencode run --session <SESSION_ID> <preamble + 正文>`，结束后回发 ≤500 字摘要 + 日志路径 |
| 人类私聊（p2p） | 同上判定（私聊无需 @） |
| 人类 @（非 owner） | 通过 `wf-send` 落到工作流收件箱，群内回执「已落收件箱，待派工」，**不**开工 |
| **agent(bot) @ 机器人** | 先落收件箱（知会，from 由 `SENDER_WF_MAP` 解析）**再唤醒执行**；同一发送方 `BOT_WAKE_COOLDOWN`（默认 30s）内只知会不唤醒——bot 互发的回环在第二跳自动降级；bot 触发的回执一律纯文本不带 @ |
| 富文本（post） | 抽取文字段后走同一过滤链；纯图片/表情等无可读文本则丢弃（owner 会收到提示） |
| owner 发不支持的消息类型（图片/文件/语音等） | 回纯文本提示「该消息类型暂不支持」 |
| 正文超过 `MAX_TEXT_CHARS` | 只落收件箱，不开工 |
| 同一发送方 `RATE_SECONDS`（默认 60s）内第 2 次 @（owner，人类路径） | 只回执限流，不开工 |
| 工作目录不在 `WORKDIR_WHITELIST` | 只回执拒绝 |
| 群里未 @ 机器人 / 非本群 | 忽略 |

所有被丢弃的事件都会在 `logs/bot.log` 留一行带原因的脱敏日志（`non_text` / `duplicate` / `sender_not_user` / `foreign_chat` / `no_mention` / `empty_text` / `empty_post`）——「为什么没反应」可直接查日志定位。

## 启用步骤

```bash
git clone https://github.com/au-zen/opencode-feishu.git ~/opencode-feishu
cd ~/opencode-feishu
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

mkdir -p ~/.config/feishu
cp env.example ~/.config/feishu/opencode.env && chmod 600 ~/.config/feishu/opencode.env
cp agents.example.json ~/.config/feishu/agents.json && chmod 600 ~/.config/feishu/agents.json
cp preamble.example.txt preamble.txt

$EDITOR ~/.config/feishu/opencode.env   # 填 6 个必填项
$EDITOR ~/.config/feishu/agents.json    # 填群内 agent 的 open_id
./self-check.sh                         # 必须 rc=0

systemctl --user daemon-reload
systemctl --user enable --now opencode-feishu
```

凭据未就位时**不要** enable/启动：`self-check.sh` 会以 rc=2/3/4 明确失败。

## 配置项

必填：`FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_CHAT_ID`、`OWNER_OPEN_ID`、
`WORKDIR_WHITELIST`（绝对路径、逗号分隔）、`SESSION_ID`。

可选：`OPENCODE_BIN`、`OPENCODE_MODEL`（`auto` = 每次任务实时拉取可用免费清单、按 `OPENCODE_MODEL_PRIORITY` 质量优先序挑选，推荐；也可写死具体模型）、`OPENCODE_MODEL_PRIORITY`（auto 模式的免费模型质量优先序，逗号分隔；不在可用清单的自动跳过，未列入的按 CLI 返回序兜底）、`MODEL_MAX_TRIES`（单次任务最多试几个候选，默认 3）、`PREAMBLE_PATH`、`FEISHU_BASE_URL`、`FEISHU_AGENTS_FILE`（默认 `~/.config/feishu/agents.json`）、`SENDER_WF_MAP`（`open_id=收件人`）、`WF_FALLBACK_FROM`（默认 `owner`）、`WF_REPO`、`WF_SEND`、`MAX_TEXT_CHARS`、`RATE_SECONDS`、`BOT_WAKE_COOLDOWN`（agent 通知唤醒冷却，默认 30s）、`SUMMARY_MAX`。

指定工作目录：正文中写 `dir=/abs/path`（也接受 `工作目录: /abs/path`、`cd=/abs/path`），缺省用白名单第一项。

收件箱落盘依赖工作流工具的 `wf-send`；只给 owner 用时可省略 `WF_REPO` / `WF_SEND`。

## 安全

- `APP_SECRET` 只在进程内使用，不打印、不写日志；headless 子进程环境剔除全部 `FEISHU_*` 变量。
- 源码不包含真实 app_id、chat_id、open_id：`@` 名册单独放 `~/.config/feishu/agents.json`（600）。
- 日志：`logs/bot.log` 滚动（5MB×3）；每次 run 单独落 `logs/run-*.log`，单文件硬上限 5MB，仅保留最近 30 份。
- 群消息去重（`message_id`，保留最近 2000 条）。
- 长连接事件处理 3s 内返回（重活丢线程池），避免飞书重推。
- 日志中的 chat_id / message_id / open_id 只保留前缀（脱敏）。

## 设计要点

1. relay 只负责调度：通过 `opencode run --session` 执行本地 agent，不内置模型 SDK。
2. owner / 非 owner 分流、白名单、限流、超长正文落收件箱。
3. 权限与工作目录由白名单约束；子进程环境剔除飞书凭据。
4. preamble 硬边界前置与 run 级日志上限/滚动。
5. 自检不依赖模型：配置 → 依赖 → token → ws 握手，且不发群消息。

## 群内同步（notify.py）

关键节点同步到群时，建议 @ 具体 agent：

```bash
python3 notify.py --at reviewer --text "【事项】…【状态】…【需求】…"
python3 notify.py --at owner,writer --text "…"   # 多个目标
python3 notify.py --at-all --text "…"                # 全员通告
```

- 别名 → open_id 的映射在 `~/.config/feishu/agents.json`；别名可自行命名，键名即 `--at` 的取值
  （示例：`owner` / `reviewer` / `writer`）；
- 也可直接传 `ou_` 开头的 open_id；
- 未知别名直接 rc=2 且**不发送**，避免 @ 错人；
- @ 标签拼在正文最前，长文本截断不会截掉 @；
- 新增 agent 入群后，从群消息 `mentions` 实测 open_id，更新 `agents.json`。
- **注意**：relay 的自动回执（「已收到，开始执行…」「✅ 完成」）**刻意不带 @**——@ 会唤醒对方 agent 造成互相触发；只有人工节点同步才 @。

`agents.json` 格式（也支持 `"别名": "ou_xxx"` 简写）：

```json
{
  "reviewer": {"name": "Reviewer", "open_id": "ou_xxx"}
}
```

## 协作技能与共性层（可选）

多个 agent 用 agent-workflow 做同一个项目时，需要同一份认知、一处改动全员同步，而单独使用某个 agent 时不应带入任何协作功能。分三层：

| 层 | 位置 | 变化频率 |
|---|---|---|
| 协议 `CORE.md` | `collab-core/` | 很少 |
| 项目事实 `PROJECT.md`（目标、角色、路径、进行中任务） | hub 里的私有副本，模板见 `collab-core/PROJECT.template.md` | 随项目变 |
| 各 agent 适配器 `adapters/<x>.md` + 一份薄技能 | `collab-core/adapters/`、`skills/agent-workflow-collab/` | 随 agent 变 |

- **项目变了只改 `PROJECT.md`**：每次协作会话都重新读它；回执首行带 `project-rev`（`collab-core/bin/collab-rev`），验证方用 `--check` 发现基于旧上下文的回执。
- **relay 会话确定性加载**：`preamble.txt` 末尾的指路行要求先读薄技能；正文含 `mode=plain` 才跳过；读不到就只发 blocker 并停止（fail-closed）。relay 代码不需要改动。
- **不加载 = 普通 opencode**：无 wf / notify 调用、无回执义务；红线始终由 `preamble.txt` / `AGENTS.md` 提供。
- **协议增量与版本戳**：CORE 层级与优先级声明、fail-closed 精确化、接入成熟度（CONFIGURED / VERIFIED）随协议演进；`collab-core/bin/collab-rev --protocol` 输出 `project-rev` / `core-rev` / `adapter-<x>-rev` 等指纹（CRLF/LF 归一化，exit 0/2/3）。
- 部署与其他 agent（自管型、桌面镜像型；通知自管型 agent 的范例见 `collab-core/examples/notice-self-managed.md`）的接入见 `collab-core/README.md`；瘦身全局 `AGENTS.md` 见 `docs/agents-md-slim.example.md`。
- 升级已有部署：`preamble.txt` 被 `.gitignore` 忽略，需手工把 `preamble.example.txt` 末尾的指路段合并进去。`collab-core/PROJECT.md` 含真实 ID，同样被忽略，不要提交。

## 测试

```bash
.venv/bin/python -m pytest -q tests
```

- `tests/test_bot.py`：owner 自动开工、非 owner 落箱、限流、超长、白名单拒绝/命中、群内未 @ 忽略、
  去重、失败回执、配置校验不泄漏 secret、headless 参数/cwd/日志、日志截断与滚动。
- `tests/test_self_check.py`：本地假服务验证 token 成功/失败分支，错误信息不含 secret。
- `tests/test_notify.py`：成功/失败/截断/`--chat-id`，以及 `--at`/`--at-all` 的 @ 标签、未知别名不发送。
- `tests/test_skill.py`：薄技能 frontmatter 与指路、CORE 要素齐全、红线不重述、各 adapter 写明触发 / 防环 / 红线位置、`collab-rev` 稳定性与退出码、preamble 指路行、未提交真实标识与私有 PROJECT.md。
