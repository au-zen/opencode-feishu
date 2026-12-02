"""self-check 的 token 步骤：用本地假服务验证解析与错误分支（不连飞书）。"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bot  # noqa: E402
import self_check  # noqa: E402


class _Handler(BaseHTTPRequestHandler):
    code = 0
    token = "t-fake-123"

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        assert body["app_id"] == "cli_test"
        payload = ({"code": 0, "tenant_access_token": self.token}
                   if self.code == 0 else {"code": 99991, "msg": "invalid app_secret"})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def log_message(self, *a):  # 静音
        pass


@pytest.fixture()
def fake_server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def _cfg(base_url: str) -> bot.Config:
    return bot.Config(app_id="cli_test", app_secret="secret", chat_id="oc",
                      owner_open_id="ou", whitelist=[Path("/tmp")], session_id="ses",
                      base_url=base_url)


def test_token_success(fake_server):
    _Handler.code = 0
    cfg = _cfg(fake_server)
    assert bot.fetch_tenant_token(cfg, timeout=5) == "t-fake-123"
    assert self_check.step_token(cfg) is True


def test_token_failure_is_reported(fake_server):
    _Handler.code = 1
    cfg = _cfg(fake_server)
    with pytest.raises(RuntimeError) as ei:
        bot.fetch_tenant_token(cfg, timeout=5)
    assert "99991" in str(ei.value)
    assert self_check.step_token(cfg) is False


def test_token_error_message_never_contains_secret(fake_server):
    _Handler.code = 1
    cfg = _cfg(fake_server)
    try:
        bot.fetch_tenant_token(cfg, timeout=5)
    except RuntimeError as exc:
        assert "secret" not in str(exc).replace("app_secret", "")
