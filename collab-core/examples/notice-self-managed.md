# 通知自管型 agent 接入规范（范例，已脱敏）

用途：`collab-core/` 部署到 hub 之后，通知 workbuddy 这类自管型 agent **自己**接入。发两样东西：一条 wf 任务书（正式），一条群知会（提醒）。

## 1. wf 任务书（正文）

```
主题：接入 agent-workflow 协作规范（自管型，自己动手）

背景：多 agent 协作的共性规范已放进 hub，项目变化只改一处，各 agent 下次协作会话自动同步。
单独使用你时，不需要也不应加载这些内容。

读（按顺序）：
  <WF_REPO>/collab/CORE.md
  <WF_REPO>/collab/PROJECT.md
  <WF_REPO>/collab/adapters/self-managed.md      ← 照其"自接入清单"做

你要做（自己动手）：
  1. 按你的平台建一份薄技能（照 adapters/self-managed.md §1）
  2. 写明触发规则、防环实现位置（没有就写"未实现"）
  3. 发一条 result 回执：首行 project-rev: <运行 collab-rev 得到的值>，
     正文 = 触发规则 + 防环实现位置

你不用做：
  - 不改你自己的飞书通道 / 平台配置
  - 不改红线，不改 PROJECT.md（有想法发 blocker 给 owner）

验收：owner 或验证方收到回执，且 collab-rev --check 通过。
```

## 2. 群知会（≤3 行，@ 对方）

```
【事项】agent-workflow 协作规范已落 hub（collab/），请自行接入
【状态】任务书已落你的收件箱，说明见 adapters/self-managed.md
【需求】@<对方别名> 接入后发 result 回执（首行 project-rev）
```

顺序：先落任务书，再发群知会。只发一次。
