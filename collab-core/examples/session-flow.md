# 一次完整四步会话（示意，已脱敏）

触发：owner 在协作群里 @ 机器人，正文 `dir=<repo-a> 按 T-0042 任务书修复 xxx 的单测`。relay 已注入 preamble（含红线 + 技能指路）。

```
开头：读 CORE → PROJECT → adapters/opencode；
$ python3 <WF_REPO>/collab/bin/collab-rev
→ 3f9a1c0d2b7e        （记为 project-rev）

① 收
$ cd <WF_REPO> && ./bin/wf-inbox <self>
T-0042  from=owner  任务书：修复 xxx 单测；证据放 docs/evidence/T-0042/；禁动 <保护路径>
→ 收件箱以任务书为准；群消息只是触发提醒。

② 执行
- 按 adapters/opencode.md 的执行环境一节：确认工作目录在白名单内。
- 修改 <文件1>、<文件2>（git 只按显式文件名 add）。
- 验证：`pytest -q tests/test_xxx.py` → 12 passed；输出存 docs/evidence/T-0042/pytest.txt；
  `sha256sum * > SHA256SUMS`。
- 不写"已验证 / PASS"，只陈述命令、结果、路径。

③ 回执（一条）
$ cd <WF_REPO> && ./bin/wf-send <self> <验证方> result …
首行：project-rev: 3f9a1c0d2b7e
内容：改动清单 + 验证命令与结果 + 证据路径 + 未决项（无则写"无"）。
验证方复核前：collab-rev --check 3f9a1c0d2b7e → OK（STALE 则先让实施方同步 PROJECT）。

④ 知会（≤3 行）
$ python3 ~/opencode-feishu/notify.py --at <验证方别名> \
    --text "【事项】T-0042 单测修复【状态】已回执，证据在 docs/evidence/T-0042/【需求】请独立复核"

收尾自检：wf-inbox 已空 ✔  回执已发 ✔  群已 @ ✔
```

阻塞时第 ③ 步改发 `blocker`，写清缺什么、需要谁裁定，第 ④ 步 @ owner。
