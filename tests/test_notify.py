"""notify.py 单元测试（不发真实消息、不读真实凭据）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notify  # noqa: E402

SECRET = "secret-should-never-leak"
TOKEN = "t-token-should-never-leak"
AGENTS = {
    "reviewer": {"name": "Reviewer", "open_id": "ou_test_reviewer"},
    "owner": {"name": "Owner", "open_id": "ou_test_owner"},
    "writer": {"name": "Writer", "open_id": "ou_test_writer"},
    "planner": {"name": "Planner", "open_id": "ou_test_planner"},
}


class Resp:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status_code = status
        self.text = json.dumps(payload)

    def json(self):
        return self.payload


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENCODE_FEISHU_ENV", str(tmp_path / "absent.env"))
    monkeypatch.setenv("FEISHU_APP_ID", "cli_test")
    monkeypatch.setenv("FEISHU_APP_SECRET", SECRET)
    monkeypatch.setenv("FEISHU_CHAT_ID", "oc_chat_test")
    monkeypatch.delenv("FEISHU_BASE_URL", raising=False)
    agents = tmp_path / "agents.json"
    agents.write_text(json.dumps(AGENTS, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("FEISHU_AGENTS_FILE", str(agents))
    return monkeypatch


def fake_post(monkeypatch, calls, *, token_ok=True, send_ok=True, raise_on=None):
    def _post(url, **kwargs):
        calls.append((url, kwargs))
        if raise_on and raise_on in url:
            import requests
            raise requests.exceptions.Timeout("timeout")
        if "tenant_access_token" in url:
            if not token_ok:
                return Resp({"code": 10003, "msg": "invalid param"}, status=200)
            return Resp({"code": 0, "tenant_access_token": TOKEN})
        if not send_ok:
            return Resp({"code": 230002, "msg": "chat not found"}, status=200)
        return Resp({"code": 0, "data": {"message_id": "om_delivered"}})
    monkeypatch.setattr(notify.requests, "post", _post)


def test_success_prints_single_line_with_message_id(env, monkeypatch, capsys):
    calls: list = []
    fake_post(monkeypatch, calls)
    rc = notify.main(["--text", "M0080 完成"])
    out = capsys.readouterr().out.strip()
    assert rc == 0
    assert len(out.splitlines()) == 1
    assert "om_delivered" in out
    assert SECRET not in out and TOKEN not in out
    assert len(calls) == 2  # token + 一次发送，不循环
    send = calls[1][1]
    assert send["params"] == {"receive_id_type": "chat_id"}
    body = send["json"]
    assert body["receive_id"] == "oc_chat_test"
    assert json.loads(body["content"])["text"] == "M0080 完成"
    assert send["timeout"] == notify.TIMEOUT


def test_token_failure_returns_2_without_leaking(env, monkeypatch, capsys):
    fake_post(monkeypatch, [], token_ok=False)
    rc = notify.main(["--text", "x"])
    out = capsys.readouterr().out
    assert rc == 2
    assert "10003" in out
    assert SECRET not in out and TOKEN not in out


def test_send_failure_returns_2(env, monkeypatch, capsys):
    fake_post(monkeypatch, [], send_ok=False)
    rc = notify.main(["--text", "x"])
    out = capsys.readouterr().out
    assert rc == 2
    assert "230002" in out


def test_network_error_returns_2(env, monkeypatch, capsys):
    fake_post(monkeypatch, [], raise_on="tenant_access_token")
    rc = notify.main(["--text", "x"])
    out = capsys.readouterr().out
    assert rc == 2
    assert "Timeout" in out or "timeout" in out.lower()
    assert SECRET not in out


def test_missing_env_returns_2_without_leaking(env, monkeypatch, capsys):
    env.delenv("FEISHU_APP_SECRET")
    rc = notify.main(["--text", "x"])
    out = capsys.readouterr().out
    assert rc == 2
    assert "FEISHU_APP_SECRET" in out
    assert SECRET not in out


def test_long_text_is_truncated_and_marked(env, monkeypatch, capsys):
    calls: list = []
    fake_post(monkeypatch, calls)
    rc = notify.main(["--text", "长" * 1500])
    assert rc == 0
    sent = json.loads(calls[1][1]["json"]["content"])["text"]
    assert len(sent) <= notify.MAX_CHARS + len(notify.TRUNCATED_MARK)
    assert sent.endswith(notify.TRUNCATED_MARK)


def test_chat_id_flag_overrides_env(env, monkeypatch, capsys):
    calls: list = []
    fake_post(monkeypatch, calls)
    rc = notify.main(["--text", "x", "--chat-id", "oc_explicit"])
    assert rc == 0
    assert calls[1][1]["json"]["receive_id"] == "oc_explicit"


# ------------------------- 群内 @ 具体 agent（2026-12-02 规则）
def test_at_alias_adds_mention_tag(env, monkeypatch, capsys):
    calls: list = []
    fake_post(monkeypatch, calls)
    rc = notify.main(["--text", "任务完成", "--at", "reviewer"])
    assert rc == 0
    sent = json.loads(calls[1][1]["json"]["content"])["text"]
    assert sent.startswith('<at user_id="ou_test_reviewer">Reviewer</at> ')
    assert sent.endswith("任务完成")


def test_at_multiple_and_at_all(env, monkeypatch, capsys):
    calls: list = []
    fake_post(monkeypatch, calls)
    rc = notify.main(["--text", "x", "--at", "owner,writer", "--at-all"])
    assert rc == 0
    sent = json.loads(calls[1][1]["json"]["content"])["text"]
    assert notify.AT_ALL_TAG in sent
    assert "ou_test_owner" in sent
    assert "ou_test_writer" in sent


def test_at_raw_open_id_accepted(env, monkeypatch, capsys):
    calls: list = []
    fake_post(monkeypatch, calls)
    rc = notify.main(["--text", "x", "--at", "ou_abcdef123456"])
    assert rc == 0
    sent = json.loads(calls[1][1]["json"]["content"])["text"]
    assert 'user_id="ou_abcdef123456"' in sent


def test_unknown_at_fails_without_sending(env, monkeypatch, capsys):
    calls: list = []
    fake_post(monkeypatch, calls)
    rc = notify.main(["--text", "x", "--at", "nobody"])
    out = capsys.readouterr().out
    assert rc == 2
    assert "unknown_at" in out
    assert calls == []  # 解析失败不调用任何 API


def test_mention_not_truncated(env, monkeypatch, capsys):
    calls: list = []
    fake_post(monkeypatch, calls)
    rc = notify.main(["--text", "长" * 1500, "--at", "reviewer"])
    assert rc == 0
    sent = json.loads(calls[1][1]["json"]["content"])["text"]
    assert sent.startswith("<at user_id=")
    assert sent.endswith(notify.TRUNCATED_MARK)
