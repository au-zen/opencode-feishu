# 瘦身版全局 AGENTS.md（示例）

放到 `~/.config/opencode/AGENTS.md`。协作流程已迁入 `collab-core/`（由 `skills/agent-workflow-collab/` 薄技能指路），这里只保留**两类任务（协作 / 普通）都需要**的执行环境与红线。红线不随技能加载与否而变化。

```markdown
# 全局约定（opencode）

## 红线（始终有效）
- 保护路径只读：以各项目 CONTRIBUTING.md / AGENTS.md 为准；确需修改只发 blocker。
- 生产数据只读：写入前先复制副本，产物放 /tmp 或证据目录。
- 不自签 PASS / ACCEPTED / 已验证，只陈述事实 + 原始输出路径。
- git 只按显式文件名 add；禁 `git add -A` / `git add .` / `git commit -a`。
- 不启停 systemd unit / timer / cron，不触发生产 run，不改生产配置。

## 环境速查
- 凭据文件：`~/.config/feishu/opencode.env`（600），只读键名不读值；secret 不进日志 / 回执 / 群消息。
- relay 判活：`systemctl --user is-active opencode-feishu`
- wf 工具不在 PATH：`cd <WF_REPO> && ./bin/{wf-inbox,wf-send,wf-task,wf-sweep}`（fail-closed 上报 blocker 要用到 wf-send，必须留在这里）

## 协作任务
来自 agent-workflow / wf 收件箱 / 飞书群协作触发时，先读
`~/opencode-feishu/skills/agent-workflow-collab/SKILL.md` 并严格按其执行；否则按普通任务处理。
四步 / 消息语义 / @ 决策 / 防环的通用协议语义唯一来源 = hub `collab/CORE.md` §4/§5（经薄技能指路）；冷却秒数 / 别名映射以 relay 实配为准，不写死。
读取失败：只发 blocker 并停止。
```

## 说明

- 若 opencode 原生 skills 机制可用，优先走原生加载，路由段可保留作兜底：
  - 目录名即 skill ID，建议 `name` 与目录名一致且为 kebab-case（`agent-workflow-collab`）；
  - 在 `opencode.json` 的 `skills` 数组加入 `~/opencode-feishu/skills`，无需复制目录；
  - 具体字段与权限写法随 opencode 版本而异，见官方文档 <https://opencode.ai/docs/skills>，以本机 `opencode --version` 对应文档为准。
- headless `opencode run` 下原生 skill 工具是否可用，文档未明示，需本机实测；**relay 会话的确定性加载由 `preamble.txt` 的指路行保证**，不依赖模型自主判断。
- 红线在 `preamble.txt`（relay 会话）与本文件（人工会话）各有一份，修改时同步两处；协作流程只存在于技能里。
