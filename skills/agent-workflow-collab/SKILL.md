---
name: agent-workflow-collab
description: 协作任务专用：任务来自 relay 飞书 @ 触发、工作流收件箱派工，或任务书引用任务编号时加载。规定四步：收件箱收信 → 按任务书执行并落证据 → wf-send 回执 → notify.py @ 知会。普通编码任务不要加载。
---

# agent-workflow-collab

你是**实施方**：接任务 → 实施 → 交证据 → 回执。不自签 PASS / ACCEPTED，结论交独立验证方复核。

## 何时加载

- 加载：relay 触发的会话（默认）、`wf-inbox` 非空、任务书含任务编号、群内 bot 知会落箱。
- 不加载：直接给的普通编码指令；正文含 `mode=plain` 的 relay 触发。
- 不加载 = 裸 opencode：无 wf 调用、无 notify 调用、无回执义务。红线（见下）不随技能存亡。

## 红线（本技能不放宽、不重述）

唯一来源：relay 注入的 `preamble.txt` 与全局 `AGENTS.md`。本技能只补充协作流程，与红线冲突时红线优先。

## 四步

```
① 收    wf-inbox <self>               唯一权威消息源；群 @ / 私聊只是触发，正文仅提醒
② 执行  按任务书干活                   证据落盘并附 sha256；先读 references/env-exec.md
③ 回执  wf-send <self> <收件人> result|blocker …   一条、及时、勿拆发
④ 知会  python3 notify.py --at <目标> --text "<事项/状态/需求>"   ≤3 行
```

收尾自检：收件箱已空 + 回执已发 + 群已 @。同一事件只知会一次；凭据与生产数据永不外发。

@ 谁由"谁需要看见/行动"决定：请复核 @ 验证方，请裁定 @ owner。relay 的自动回执刻意不带 @，只有本步骤的人工节点才 @（防互相唤醒）。

## 三环境（按需读取，不要全读）

| 环境 | 文件 | 何时读 |
|---|---|---|
| 执行环境 | `references/env-exec.md` | 开工前（必读） |
| 项目环境 | `references/env-project.md` | 需要路径 / 仓库 / 工具位置时 |
| 收发环境 | `references/env-messaging.md` | 回执与知会前（必读） |

完整样例：`examples/session-flow.md`。

## fail-closed

- 任一必读 reference 读不到：不做任何协作动作（不实施、不回执），只发 blocker 并停止。
- 无法确定任务是否协作任务：按协作处理，不静默裸跑。
- `wf-send` / `notify.py` 失败：如实写进最终输出，不重试刷屏，不改走其他通道。
