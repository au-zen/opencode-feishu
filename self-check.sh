#!/usr/bin/env bash
# 配置 / 依赖 / token / WebSocket 握手自检；不发任何群消息。
# 用法： ./self-check.sh          （rc=0 才算过；2 配置 / 3 token / 4 ws）
set -uo pipefail
cd "$(dirname "$0")" || exit 2
if [ ! -x .venv/bin/python ]; then
  echo "FAIL: 缺少 .venv（先 python3 -m venv .venv && .venv/bin/pip install -r requirements.txt）" >&2
  exit 2
fi
exec .venv/bin/python self_check.py "$@"
