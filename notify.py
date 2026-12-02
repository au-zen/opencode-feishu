#!/usr/bin/env python3
"""把一段文本同步到飞书群（opencode 会话在关键节点调用）。

用法：python3 notify.py --text "<正文>" [--at AGENT ...] [--at-all] [--chat-id oc_xxx]

- 群内发消息可 @ 具体 agent：--at <别名>，别名 → open_id 映射见 agents.json；
  可重复，也可逗号分隔；--at-all 表示 @所有人。
- 源码与示例不包含任何真实 open_id。
- 凭据只从 ~/.config/feishu/opencode.env（600）读取，不打印、不写日志；
- 单次进程只发一条消息；正文 >1000 字截断并标注；
- rc=0 = delivered（stdout 一行含 message_id）；rc=2 = 失败（stdout 一行含错误码）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import requests

from bot import load_env_file

MAX_CHARS = 1000
TRUNCATED_MARK = "\n…（已截断）"
TIMEOUT = 15.0
DEFAULT_ENV = "~/.config/feishu/opencode.env"
DEFAULT_AGENTS = "~/.config/feishu/agents.json"

# 真实 open_id 与别名一律从 agents.json 读取，源码不含任何真实 ID 或 agent 名。
AT_ALL_TAG = '<at user_id="all">所有人</at>'


class NotifyError(RuntimeError):
    """对外只暴露错误码，不携带凭据。"""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail[:120]


def truncate(text: str) -> str:
    if len(text) <= MAX_CHARS:
        return text
    return text[:MAX_CHARS] + TRUNCATED_MARK


def agents_file() -> Path:
    return Path(os.environ.get("FEISHU_AGENTS_FILE", DEFAULT_AGENTS)).expanduser()


def load_agents() -> dict[str, dict[str, str]]:
    """读取 agents.json；格式见 agents.example.json。文件缺失时返回空表。

    支持两种写法：{"alias": "ou_xxx"} 或 {"alias": {"name": "...", "open_id": "ou_xxx"}}。
    """
    try:
        raw = json.loads(agents_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise NotifyError("agents_file_unreadable", type(exc).__name__) from None
    except ValueError:
        raise NotifyError("agents_file_invalid") from None
    out: dict[str, dict[str, str]] = {}
    if not isinstance(raw, dict):
        raise NotifyError("agents_file_invalid")
    for alias, value in raw.items():
        if isinstance(value, str):
            open_id, name = value.strip(), str(alias)
        elif isinstance(value, dict):
            open_id = str(value.get("open_id", "")).strip()
            name = str(value.get("name") or alias).strip()
        else:
            continue
        if open_id:
            out[str(alias)] = {"name": name, "open_id": open_id}
    return out


def resolve_agent(spec: str) -> tuple[str, str]:
    """把别名或裸 open_id 解析成 (显示名, open_id)。未知别名直接报错，避免 @ 错人。"""
    key = spec.strip()
    if not key:
        raise NotifyError("unknown_at empty")
    if key.startswith("ou_") and len(key) > 8:
        return (key, key)
    entry = load_agents().get(key)
    if not entry:
        raise NotifyError(f"unknown_at {key}")
    return (entry["name"], entry["open_id"])


def mention_prefix(at: list[str], at_all: bool) -> str:
    tags: list[str] = []
    if at_all:
        tags.append(AT_ALL_TAG)
    for spec in at:
        name, open_id = resolve_agent(spec)
        tags.append(f'<at user_id="{open_id}">{name}</at>')
    return (" ".join(tags) + " ") if tags else ""


def build_content(text: str, at: list[str], at_all: bool) -> str:
    """正文先截断，再在最前面拼 @ 标签，保证 @ 永远不会被截断。"""
    return mention_prefix(at, at_all) + truncate(text)


def api_base() -> str:
    return os.environ.get("FEISHU_BASE_URL", "https://open.feishu.cn").rstrip("/")


def get_token(app_id: str, app_secret: str) -> str:
    resp = requests.post(api_base() + "/open-apis/auth/v3/tenant_access_token/internal",
                         json={"app_id": app_id, "app_secret": app_secret}, timeout=TIMEOUT)
    data = resp.json()
    if resp.status_code != 200 or data.get("code") != 0:
        raise NotifyError(f"token_failed code={data.get('code')} http={resp.status_code}",
                          str(data.get("msg", "")))
    token = data.get("tenant_access_token")
    if not token:
        raise NotifyError("token_missing")
    return token


def send_text(token: str, chat_id: str, text: str) -> str:
    resp = requests.post(
        api_base() + "/open-apis/im/v1/messages",
        params={"receive_id_type": "chat_id"},
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json; charset=utf-8"},
        json={"receive_id": chat_id, "msg_type": "text",
              "content": json.dumps({"text": text}, ensure_ascii=False)},
        timeout=TIMEOUT,
    )
    data = resp.json()
    if resp.status_code != 200 or data.get("code") != 0:
        raise NotifyError(f"send_failed code={data.get('code')} http={resp.status_code}",
                          str(data.get("msg", "")))
    message_id = (data.get("data") or {}).get("message_id") or "-"
    return message_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步一条文本消息到飞书群（单条、不刷屏）")
    parser.add_argument("--text", required=True, help="消息正文（>1000 字截断）")
    parser.add_argument("--at", action="append", default=[], metavar="AGENT",
                        help="正文前 @ 的 agent（别名/ou_id；可重复或逗号分隔）")
    parser.add_argument("--at-all", action="store_true", help="正文前 @所有人")
    parser.add_argument("--chat-id", default=None, help="目标群 chat_id（缺省取 FEISHU_CHAT_ID）")
    args = parser.parse_args(argv)

    at: list[str] = []
    for chunk in args.at:
        at.extend(part.strip() for part in chunk.split(",") if part.strip())

    try:
        text = build_content(args.text.strip(), at, args.at_all)
    except NotifyError as exc:
        print(f"ERROR {exc.code}".rstrip())
        return 2
    if not args.text.strip():
        print("ERROR empty_text")
        return 2

    load_env_file(Path(os.environ.get("OPENCODE_FEISHU_ENV", DEFAULT_ENV)).expanduser())
    app_id = os.environ.get("FEISHU_APP_ID", "").strip()
    app_secret = os.environ.get("FEISHU_APP_SECRET", "").strip()
    chat_id = (args.chat_id or os.environ.get("FEISHU_CHAT_ID", "")).strip()
    missing = [name for name, value in (("FEISHU_APP_ID", app_id),
                                        ("FEISHU_APP_SECRET", app_secret),
                                        ("FEISHU_CHAT_ID", chat_id)) if not value]
    if missing:
        print(f"ERROR config_missing vars={','.join(missing)}")
        return 2

    try:
        token = get_token(app_id, app_secret)
        message_id = send_text(token, chat_id, text)
    except NotifyError as exc:
        print(f"ERROR {exc.code} {exc.detail}".rstrip())
        return 2
    except requests.RequestException as exc:
        print(f"ERROR network_error {type(exc).__name__}")
        return 2
    except (ValueError, OSError) as exc:  # 响应非 JSON 等
        print(f"ERROR bad_response {type(exc).__name__}")
        return 2

    print(f"OK delivered message_id={message_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
