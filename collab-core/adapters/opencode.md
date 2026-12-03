# adapter：opencode（relay + headless）

先读 `CORE.md`、`PROJECT.md`。本文件只写 opencode 特有的部分。

## 触发（确定性规则）
- relay 拉起的会话 → **默认协作**。正文含 `mode=plain` 才按单独使用处理。
- 人工直接开的 opencode 会话 → 单独使用；除非任务书引用任务编号 / 收件箱非空。

## 收
- 权威：`wf-inbox <self>`（工具路径见 PROJECT.md，不在 PATH）。
- relay 行为：owner 人类 @ → 开工；非 owner 人类 → 只落收件箱；bot @ → 先落收件箱再唤醒（同发送方 `BOT_WAKE_COOLDOWN` 内只知会不唤醒）；私聊同群语义。

## 执行环境
- 形态：headless `opencode run --session <SESSION_ID>`；工作目录由正文 `dir=/abs/path` 指定，必须在 `WORKDIR_WHITELIST` 内。
- 模型：`OPENCODE_MODEL=auto` 时 relay 动态挑选，额度耗尽自动换候选，会话内无需处理。
- relay 已从子进程环境剔除 `FEISHU_*`，会话内取不到 app secret 属正常。
- 产物：副本与中间产物放 `/tmp` 或证据目录；证据附 `SHA256SUMS`。

## 发
1. 回执：`wf-send <self> <收件人> result|blocker …`，首行 `project-rev: <值>`。relay 转投时形态为 `wf-send <from> <to> task - <file>`，回执的关联 ID 写法以本机 `wf-send` 实际语法为准。
2. 知会：`python3 notify.py --at <别名> --text "【事项】…【状态】…【需求】…"`。未知别名 rc=2 且不发送；正文 >1000 字截断。

## 防环
实现位置：relay 的 `BOT_WAKE_COOLDOWN`（默认 30s）与"relay 自动回执不带 @"。会话内仍遵守"同一事件只知会一次"。

## 红线位置
relay 注入的 `preamble.txt` + 全局 `AGENTS.md`。
