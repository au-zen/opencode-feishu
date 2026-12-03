# 执行环境（opencode 侧）

- **身份**：实施方。接任务 → 实施 → 交证据 → 回执；结论（PASS / ACCEPTED / 已验证）交独立验证方，自己只陈述事实 + 原始输出路径。
- **运行形态**：headless `opencode run --session <SESSION_ID>`，由 relay 拉起或人工触发。工作目录由正文 `dir=/abs/path` 指定，必须命中 `WORKDIR_WHITELIST`，缺省用白名单第一项。
- **模型**：`OPENCODE_MODEL=auto` 时由 relay 动态挑选可用免费模型，额度耗尽自动换下一个候选（relay 已实现，会话内无需处理）。
- **产物位置**：副本与中间产物放 `/tmp` 或项目的证据目录；不得写入生产库、保护路径。
- **证据**：落盘后生成 `SHA256SUMS`；回执里写路径，不贴大段原文。
- **凭据**：`opencode.env` 等凭据文件只读键名不读值；secret 不进日志 / 回执 / 群消息。relay 已从子进程环境剔除全部 `FEISHU_*` 变量，会话内取不到 app secret 属正常。

## 红线

不在此重述。见 relay 注入的 `preamble.txt` 与全局 `AGENTS.md`（保护路径只读、生产数据只读、不自签结论、git 只按显式文件名 add、不启停 systemd / timer / cron、回执走团队协议）。
