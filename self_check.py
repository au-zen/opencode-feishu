#!/usr/bin/env python3
"""配置与连通性自检：配置完整性 → 依赖 → tenant_access_token → WebSocket 握手。

不发任何群消息、不启动业务处理；失败即非 0 退出。
    rc=0 全通过 / 2 配置 / 3 token / 4 ws
测试用开关（生产勿用）：SELF_CHECK_SKIP_WS=1 + SELF_CHECK_ALLOW_SKIP=1
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bot  # noqa: E402

PLACEHOLDERS = {"cli_xxxxxxxxxxxx", "xxxxxxxxxxxxxxxx", "oc_xxx", "ou_xxx", "/path/to/repo"}
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str) -> bool:
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    return ok


def step_config() -> bool:
    env_file = bot.CFG_FILE
    ok = True
    if not env_file.exists():
        ok = check("config.file", False, f"缺少凭据文件 {env_file}") and ok
    else:
        mode = env_file.stat().st_mode & 0o777
        ok = check("config.file", mode == 0o600, f"{env_file} mode={oct(mode)}（要求 600）") and ok
    try:
        cfg = bot.load_config()
    except bot.ConfigError as exc:
        return check("config.keys", False, str(exc)) and ok
    bad = [k for k in bot.REQUIRED_KEYS if os.environ.get(k, "").strip() in PLACEHOLDERS]
    placeholders = [k for k in bad]
    ok = check("config.keys", not placeholders,
               "全部必填项已配置" if not placeholders else f"仍为占位值：{', '.join(placeholders)}") and ok
    ok = check("config.whitelist", bool(cfg.whitelist),
               ", ".join(str(p) for p in cfg.whitelist)) and ok
    return ok


def step_deps() -> bool:
    ok = True
    for mod in ("requests", "lark_oapi", "websockets"):
        try:
            __import__(mod)
            ok = check(f"deps.{mod}", True, "import ok") and ok
        except Exception as exc:  # noqa: BLE001
            ok = check(f"deps.{mod}", False, f"{type(exc).__name__}: {exc}") and ok
    return ok


def step_token(cfg) -> bool:
    try:
        token = bot.fetch_tenant_token(cfg, timeout=10)
        ok = bool(token)
        return check("token", ok, f"tenant_access_token len={len(token)}（值不打印）")
    except Exception as exc:  # noqa: BLE001
        return check("token", False, f"{type(exc).__name__}: {exc}")


class _Catcher(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.connected = threading.Event()
        self.last = ""

    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        self.last = msg
        if "connected to" in msg:
            self.connected.set()


def step_ws(cfg) -> bool:
    if os.environ.get("SELF_CHECK_SKIP_WS") == "1":
        allow = os.environ.get("SELF_CHECK_ALLOW_SKIP") == "1"
        return check("ws.handshake", allow, "SKIPPED（SELF_CHECK_SKIP_WS=1，仅限测试）")
    import lark_oapi as lark
    from lark_oapi.core.log import logger as sdk_logger

    catcher = _Catcher()
    sdk_logger.addHandler(catcher)
    client = lark.ws.Client(cfg.app_id, cfg.app_secret, domain=cfg.base_url,
                            log_level=lark.LogLevel.INFO, auto_reconnect=False)
    thread = threading.Thread(target=_safe_start, args=(client,), daemon=True)
    thread.start()
    ok = catcher.connected.wait(float(os.environ.get("SELF_CHECK_WS_TIMEOUT", "20")))
    sdk_logger.removeHandler(catcher)
    return check("ws.handshake", ok,
                 "connected（未发送任何消息）" if ok else f"未在超时内连上：{catcher.last[-160:]}")


def _safe_start(client) -> None:
    try:
        client.start()
    except BaseException:  # noqa: BLE001 - 自检只关心是否连上
        pass


def main() -> int:
    bot.load_env_file(bot.CFG_FILE)
    print(f"self-check @ {time.strftime('%Y-%m-%dT%H:%M:%S%z')}  env={bot.CFG_FILE}（不发群消息）")
    if not step_config():
        _summary()
        return 2
    cfg = bot.load_config()
    if not step_deps():
        _summary()
        return 2
    if not step_token(cfg):
        _summary()
        return 3
    if not step_ws(cfg):
        _summary()
        return 4
    _summary()
    return 0


def _summary() -> None:
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"---- {passed}/{len(RESULTS)} PASS ----")


if __name__ == "__main__":
    sys.exit(main())
