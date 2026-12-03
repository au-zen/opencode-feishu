# collab-core：多 agent 协作的共性层

目标：用 agent-workflow 做项目时，所有 agent 对"我在做什么、我是谁、别人是谁"有同一份认知；项目变了只改一处；单独使用某个 agent 时完全不引入协作功能。

```
CORE.md            协议（稳定，所有 agent 共用）
PROJECT.md         项目事实（易变，唯一来源；由 PROJECT.template.md 复制而来，私有）
adapters/<x>.md    各 agent 怎么收发、怎么防环、红线在哪（每个 agent 一份薄文件）
bin/collab-rev     PROJECT.md 的版本戳 / 漂移检测
```

读取顺序：CORE → PROJECT → 自己的 adapter。每次协作会话重新读，不跨会话缓存。

| adapter | 适用形态 | 例 |
|---|---|---|
| `opencode.md` | relay 拉起的 headless 会话 | opencode |
| `self-managed.md` | 自己的通道已成熟、自己接入（不管其通道细节） | workbuddy、hermes |
| `desktop-mirror.md` | hub 不在本机的桌面 agent | Windows 桌面 agent |

## 部署

1. 复制到 hub：`cp -r collab-core <WF_REPO>/collab`；`cp collab/PROJECT.template.md collab/PROJECT.md` 并填写（`PROJECT.md` 含真实 ID，不要提交到公开仓库；hub 仓库自己的 `.gitignore` 也要加 `collab/PROJECT.md`）。
2. 每个 agent 只需要一份**薄技能**，内容只有"何时进入协作 + 读 `<WF_REPO>/collab/` 的 CORE / PROJECT / 自己的 adapter + fail-closed"。opencode 的现成版本是 `skills/agent-workflow-collab/SKILL.md`，其他 agent 照抄，改 adapter 名即可，按各自平台的技能 / 提示词机制加载。
3. 本地镜像型 agent 把 `collab/` 同步到本机；用 `bin/collab-rev` 对比两端版本号。
4. 自管型 agent（workbuddy 等）：按 `examples/notice-self-managed.md` 发一条任务书 + 一次群知会，由它**自己**接入；通道细节不归本套件管。

## 项目变化时

只改 `PROJECT.md`，在变更日志最上方记一行；需要立刻对齐就群里 @ 一次。各 agent 下次协作会话自动同步。回执首行带 `project-rev`，验证方用 `bin/collab-rev --check` 发现基于旧上下文的回执。

## 单独使用

不加载薄技能（或触发规则判定为非协作）即可。红线始终由各 agent 自己的全局上下文提供，不依赖本套件。
