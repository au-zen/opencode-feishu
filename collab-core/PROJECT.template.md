# PROJECT（模板：复制为 PROJECT.md 后填写；真实 ID / 路径只出现在你的私有副本）

> 这是 agent 回答"我现在在做什么、我是谁、别人是谁"的唯一来源。保持短（一屏半以内）。变更先记到文末"变更日志"。

## 当前项目
- 名称：`<project>`
- 目标：`<一句话>`
- 阶段：`<phase>`　完成标准：`<可验证的>`

## 角色与通道
| 别名 | 角色 | 适配器 | 触发通道 |
|---|---|---|---|
| `<owner>` | owner | — | 群 / 私聊 |
| `<coord>` | 协调 / 起草 | `adapters/self-managed.md` | 自己的通道 + 群 @ |
| `<impl>` | 实施 | `adapters/opencode.md` | relay |
| `<verifier>` | 独立验证 | `adapters/desktop-mirror.md` | 本地镜像 + 群 |
| `<runner>` | runner / 运维 | `adapters/self-managed.md` | 自己的通道 |

## 会话与协作入口
- 协作群 chat_id：`<oc_xxx>`　（来自该群的消息 = 协作；其他会话 = 单独使用）
- hub：`<WF_REPO>`；工具：`<WF_REPO>/bin/{wf-inbox,wf-send,wf-task,wf-sweep}`（不在 PATH）
- 群知会命令：`<notify 命令，各 agent 实际所用>`

## 仓库与证据
- 仓库：`<repo-a>`、`<repo-b>`
- 证据目录：`docs/evidence/` 或 `evidence/`，含 `SHA256SUMS`
- 保护路径（索引，细节以各仓 CONTRIBUTING / AGENTS 为准）：`<paths>`

## 进行中任务（索引）
> 任务状态唯一来源 = `tasks/Txxx.md` 头部（单一状态源纪律）；本节只作活跃任务号索引，不复制状态。
| 活跃任务 | 负责 | 依赖 |
|---|---|---|
| `<T-0001>` | `<alias>` | — |

## 变更日志（最新在上）
- `<YYYY-MM-DD>`　`<改了什么>`　影响：`<角色>`
