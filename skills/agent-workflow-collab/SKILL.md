---
name: agent-workflow-collab
description: 协作任务专用：任务来自 relay 飞书 @ 触发、工作流收件箱派工，或任务书引用任务编号 / 项目名时加载。读取共性层 CORE 与项目层 PROJECT，按 opencode 适配器收发与回执。普通编码任务不要加载。
---

# agent-workflow-collab（opencode 薄技能）

协议、项目事实、收发细节都不在本文件。本文件只做三件事：判定是否协作、指路、fail-closed。

## 1. 何时加载

- 加载：relay 触发的会话（默认）、收件箱非空、任务书含任务编号 / 项目名。
- 不加载：直接给的普通编码指令；正文含 `mode=plain` 的 relay 触发。
- 不加载 = 普通 opencode：无 wf 调用、无群知会、无回执义务。红线（`preamble.txt` / `AGENTS.md`）始终有效，不随本技能存亡。

## 2. 读什么（按顺序，每次协作会话都读）

hub 目录记为 `<WF_REPO>`（relay 配置项 `WF_REPO`）：

1. `<WF_REPO>/collab/CORE.md`：协议、四步、消息语义、版本戳
2. `<WF_REPO>/collab/PROJECT.md`：当前项目、角色、路径、进行中任务
3. `<WF_REPO>/collab/adapters/opencode.md`：opencode 怎么收发、防环、红线位置

> 分层纪律：§4/§5 通用协议语义（四步、@ 决策、防环、三要素）唯一来源 = `<WF_REPO>/collab/CORE.md`；冷却秒数 / 别名映射以 relay 实配为准，不在本技能、`preamble.txt` 或 `AGENTS.md` 写死。

读完运行 `python3 <WF_REPO>/collab/bin/collab-rev`，之后每份回执首行写 `project-rev: <值>`。

## 3. fail-closed

任一文件读不到：不做任何实施、验证、runner 类操作，不回执，只发 blocker（含最小说明）并停止；wf 不可用时可在本会话输出一条最小 blocker，按 CORE §8。拿不准是不是协作任务：按协作处理，不静默裸跑。
