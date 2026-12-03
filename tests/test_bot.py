"""Relay 纯逻辑单元测试（不连飞书、不跑 opencode）。"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bot  # noqa: E402

OWNER = "ou_owner"
OTHER = "ou_other"
BOT = "ou_bot"


def cfg(tmp_path: Path, **kw) -> bot.Config:
    root = tmp_path / "repo"
    root.mkdir(exist_ok=True)
    base = dict(app_id="cli_x", app_secret="s", chat_id="oc_group", owner_open_id=OWNER,
                whitelist=[root], session_id="ses_x", preamble_path=tmp_path / "none.txt",
                wf_repo=tmp_path, wf_wf_send=tmp_path / "wf-send", log_dir=tmp_path / "logs")
    base.update(kw)
    return bot.Config(**base)


class Harness:
    def __init__(self, cfg: bot.Config, clock=None):
        self.cfg = cfg
        self.replies: list[str] = []
        self.inbox: list[tuple[str, str]] = []
        self.runs: list[tuple[str, Path, str]] = []
        self.next_result = bot.RunResult(True, "done", Path("/tmp/x.log"))
        now = [1000.0]
        self.clock = clock or (lambda: now[0])

        def runner(prompt, workdir, tag):
            self.runs.append((prompt, workdir, tag))
            return self.next_result

        def deliver(sender, text):
            self.inbox.append((sender, text))
            return "messages/opencode/M0001-x-task.md"

        self.relay = bot.Relay(cfg, BOT, runner=runner, deliver=deliver, clock=self.clock)

    def send(self, text, *, sender=OWNER, chat_type="group", mentions=True, message_id="m1",
             chat_id=None, message_type="text"):
        keys = ["@_user_1"] if mentions else []
        m = SimpleNamespace(message_id=message_id, chat_id=chat_id or self.cfg.chat_id, chat_type=chat_type,
                            message_type=message_type, content='{"text": "%s"}' % text.replace('"', '\\"'),
                            mentions=[SimpleNamespace(key="@_user_1", id=SimpleNamespace(open_id=BOT))] if mentions else [])
        data = SimpleNamespace(event=SimpleNamespace(
            message=m, sender=SimpleNamespace(sender_type="user",
                                              sender_id=SimpleNamespace(open_id=sender))))
        self.relay.on_event(data, self.replies.append)


def test_owner_message_auto_starts_with_preamble(tmp_path):
    c = cfg(tmp_path)
    (tmp_path / "preamble.txt").write_text("边界A", encoding="utf-8")
    c.preamble_path = tmp_path / "preamble.txt"
    h = Harness(c)
    h.send("修复构建 @_user_1")
    assert len(h.runs) == 1
    prompt, workdir, _ = h.runs[0]
    assert prompt.startswith("边界A")
    assert "修复构建" in prompt and "@_user_1" not in prompt
    assert workdir == (tmp_path / "repo").resolve()
    assert h.replies[0].startswith("已收到")
    assert h.replies[-1].startswith("✅ 完成")
    assert len(h.replies[-1]) < 700 and "日志：" in h.replies[-1]


def test_non_owner_lands_in_inbox_without_run(tmp_path):
    h = Harness(cfg(tmp_path))
    h.send("帮我改个东西", sender=OTHER)
    assert h.runs == []
    assert h.inbox and h.inbox[0][0] == OTHER
    assert h.replies == ["已落收件箱，待派工。"]


def test_rate_limit_allows_one_start_per_window(tmp_path):
    now = [100.0]
    h = Harness(cfg(tmp_path), clock=lambda: now[0])
    h.send("第一条", message_id="m1")
    h.send("第二条", message_id="m2")
    assert len(h.runs) == 1
    assert "限流" in h.replies[-1]
    now[0] += 61
    h.send("第三条", message_id="m3")
    assert len(h.runs) == 2


def test_too_long_text_inbox_only(tmp_path):
    h = Harness(cfg(tmp_path, max_text=50))
    h.send("x" * 80)
    assert h.runs == []
    assert h.inbox and "超过" in h.replies[-1]


def test_workdir_outside_whitelist_rejected(tmp_path):
    h = Harness(cfg(tmp_path))
    h.send("工作目录: /etc 做点什么")
    assert h.runs == []
    assert "白名单" in h.replies[-1]
    assert h.inbox == []


def test_declared_workdir_inside_whitelist_used(tmp_path):
    c = cfg(tmp_path)
    sub = c.whitelist[0] / "sub"
    sub.mkdir()
    h = Harness(c)
    h.send(f"dir={sub} 执行任务")
    assert h.runs[0][1] == sub.resolve()
    assert "dir=" not in h.runs[0][0]


def test_group_message_without_bot_mention_ignored(tmp_path):
    h = Harness(cfg(tmp_path))
    h.send("随便聊聊", mentions=False)
    assert h.runs == [] and h.inbox == [] and h.replies == []


def test_direct_message_needs_no_mention(tmp_path):
    h = Harness(cfg(tmp_path))
    h.send("直接说", chat_type="p2p", mentions=False)
    assert len(h.runs) == 1


def test_duplicate_message_id_processed_once(tmp_path):
    h = Harness(cfg(tmp_path))
    h.send("一次", message_id="same")
    h.send("一次", message_id="same")
    assert len(h.runs) == 1


def test_failed_run_reports_failure(tmp_path):
    h = Harness(cfg(tmp_path))
    h.next_result = bot.RunResult(False, "boom", Path("/tmp/y.log"))
    h.send("会失败")
    assert h.replies[-1].startswith("❌ 失败")


def test_extract_workdir_relative_and_missing(tmp_path):
    root = (tmp_path / "repo")
    root.mkdir()
    _, refuse, _ = bot.extract_workdir("dir=relative/path 干活", [root])
    assert refuse and "绝对路径" in refuse
    _, refuse2, _ = bot.extract_workdir("dir=/nope/nope 干活", [root])
    assert refuse2 and "白名单" in refuse2
    wd, refuse3, body = bot.extract_workdir("普通消息", [root])
    assert wd == root and refuse3 is None and body == "普通消息"


def test_config_rejects_relative_or_missing_whitelist(tmp_path):
    base = dict(FEISHU_APP_ID="a", FEISHU_APP_SECRET="b", FEISHU_CHAT_ID="c",
                OWNER_OPEN_ID="d", SESSION_ID="e")
    with pytest.raises(bot.ConfigError):
        bot.load_config({**base, "WORKDIR_WHITELIST": "relative/path"})
    with pytest.raises(bot.ConfigError):
        bot.load_config({**base, "WORKDIR_WHITELIST": str(tmp_path / "missing")})


def test_config_error_does_not_leak_secret(tmp_path):
    env = {"FEISHU_APP_ID": "a", "FEISHU_APP_SECRET": "SUPER_SECRET", "FEISHU_CHAT_ID": "c",
           "OWNER_OPEN_ID": "d", "SESSION_ID": "e", "WORKDIR_WHITELIST": "relative"}
    with pytest.raises(bot.ConfigError) as ei:
        bot.load_config(env)
    assert "SUPER_SECRET" not in str(ei.value)


def test_env_file_not_overriding_existing(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("A=1\nB=2\n# c\n", encoding="utf-8")
    monkeypatch.setenv("A", "keep")
    monkeypatch.delenv("B", raising=False)
    bot.load_env_file(f)
    import os
    assert os.environ["A"] == "keep"
    assert os.environ["B"] == "2"


def test_run_opencode_wires_args_cwd_and_log(tmp_path):
    """用桩程序验证 headless 调用：参数、cwd、日志落盘、凭据不进入子进程环境。"""
    stub = tmp_path / "opencode-stub"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        "echo \"args:$*\"\n"
        "echo \"cwd:$(pwd)\"\n"
        "echo \"secret_seen:${FEISHU_APP_SECRET:-none}\"\n"
        "exit 0\n", encoding="utf-8")
    stub.chmod(0o755)
    work = tmp_path / "wd"
    work.mkdir()
    c = cfg(tmp_path, opencode_bin=str(stub))
    import os
    os.environ["FEISHU_APP_SECRET"] = "TOPSECRET"
    try:
        result = bot.run_opencode(c, "提示词", work, "tag1")
    finally:
        os.environ.pop("FEISHU_APP_SECRET", None)
    text = result.log_path.read_text(encoding="utf-8")
    assert "run --session ses_x" in text
    assert f"cwd:{work}" in text
    assert "secret_seen:none" in text
    assert "TOPSECRET" not in text
    assert result.ok and result.summary


def test_run_log_is_capped_and_pruned(tmp_path):
    d = tmp_path / "logs"
    rl = bot.RunLog(d, "cap")
    rl.write("x" * (bot.RUN_LOG_LIMIT + 100))
    rl.close()
    body = rl.path.read_text(encoding="utf-8")
    assert "[truncated" in body
    assert rl.path.stat().st_size <= bot.RUN_LOG_LIMIT + 200
    for i in range(bot.RUN_LOG_KEEP + 5):
        p = d / f"run-20260101T0000{i:02d}-old.log"
        p.write_text("old", encoding="utf-8")
        os_utime(p, 1_600_000_000 + i)
    bot._prune(d, bot.RUN_LOG_KEEP)
    assert len(list(d.glob("run-*.log"))) <= bot.RUN_LOG_KEEP


def os_utime(p, ts):
    import os
    os.utime(p, (ts, ts))

def test_model_flag_only_when_configured(tmp_path):
    stub = tmp_path / "opencode-stub"
    stub.write_text("#!/usr/bin/env bash\necho \"args:$*\"\nexit 0\n", encoding="utf-8")
    stub.chmod(0o755)
    work = tmp_path / "wd"; work.mkdir()
    plain = bot.run_opencode(cfg(tmp_path, opencode_bin=str(stub)), "PROMPT_TOKEN", work, "t")
    assert "--model" not in plain.log_path.read_text(encoding="utf-8")
    pinned = bot.run_opencode(cfg(tmp_path, opencode_bin=str(stub), model="opencode/x-free"),
                              "PROMPT_TOKEN", work, "t2")
    text = pinned.log_path.read_text(encoding="utf-8")
    assert "--model opencode/x-free" in text
    assert text.index("--model") < text.index("PROMPT_TOKEN")  # 模型参数在正文之前


# --------------------------------------------- 非消息事件处理器（M0080 噪声修复）
class _InlinePool:
    """把 pool.submit 变成同步执行，便于断言 handler 行为。"""

    def submit(self, fn):
        fn()


def _membership_payload(chat_id="oc_group_123", open_id=OWNER):
    return SimpleNamespace(event=SimpleNamespace(
        chat_id=chat_id, external=False,
        operator_id=SimpleNamespace(open_id=open_id, user_id="on_user_1", union_id="on_union_1")))


def _dispatcher(tmp_path):
    import lark_oapi as lark
    h = Harness(cfg(tmp_path))
    handler = bot.make_dispatcher(lark, h.relay, lambda mid: h.replies.append, _InlinePool())
    return h, handler


def test_dispatcher_registers_bot_membership_events(tmp_path):
    _, handler = _dispatcher(tmp_path)
    keys = set(handler._processorMap)
    assert "p2.im.message.receive_v1" in keys          # 既有消息处理不得丢
    assert "p2.im.chat.member.bot.added_v1" in keys    # 噪声根因：未注册 → processor not found
    assert "p2.im.chat.member.bot.deleted_v1" in keys


@pytest.mark.parametrize("key,word", [
    ("p2.im.chat.member.bot.added_v1", "added"),
    ("p2.im.chat.member.bot.deleted_v1", "removed"),
])
def test_membership_handlers_log_only_and_never_act(tmp_path, key, word, caplog):
    h, handler = _dispatcher(tmp_path)
    with caplog.at_level("INFO", logger="feishu-opencode"):
        handler._processorMap[key].do(_membership_payload())
    assert h.replies == [] and h.inbox == [] and h.runs == []   # 不回消息/不落收件箱/不开工
    text = caplog.text
    assert word in text
    assert "oc_group_123" not in text and OWNER not in text      # 脱敏：不落完整 ID


# -------------------------------------------- 免费模型动态发现 / 自动换模型
@pytest.fixture(autouse=True)
def _clear_model_cache():
    bot._MODEL_CACHE.clear()
    yield
    bot._MODEL_CACHE.clear()


def _models_stub(tmp_path, output):
    stub = tmp_path / "models-stub"
    stub.write_text("#!/usr/bin/env bash\ncat <<'EOF'\n" + output + "\nEOF\n", encoding="utf-8")
    stub.chmod(0o755)
    return stub


def test_is_quota_error_markers():
    assert bot._is_quota_error("Error: Free usage limit reached.")
    assert bot._is_quota_error("Insufficient balance. This request is pay-as-you-go")
    assert bot._is_quota_error("Model unavailable: opencode/x")
    assert not bot._is_quota_error("普通报错：语法错误")
    assert not bot._is_quota_error("")


def test_list_free_models_filters_by_name(tmp_path):
    stub = _models_stub(tmp_path, "\n".join([
        "opencode/deepseek-v4.1-flash-free",
        "opencode/deepseek-v4-pro",
        "opencode/seaglass-alpha-free",
        "some noise line",
        "Error: something",
    ]))
    got = bot.list_free_models(str(stub))
    assert got == ["opencode/deepseek-v4.1-flash-free", "opencode/seaglass-alpha-free"]


def test_list_free_models_caches(tmp_path):
    stub = _models_stub(tmp_path, "opencode/a-free")
    assert bot.list_free_models(str(stub)) == ["opencode/a-free"]
    stub.unlink()                                    # 缓存命中则不再调用二进制
    assert bot.list_free_models(str(stub)) == ["opencode/a-free"]


def test_model_plan_explicit_model_wins(tmp_path):
    c = cfg(tmp_path, opencode_bin=str(tmp_path / "missing"), model="opencode/x-free")
    assert bot.model_plan(c) == ["opencode/x-free"]


def test_model_plan_empty_means_no_model_flag(tmp_path):
    c = cfg(tmp_path, opencode_bin=str(tmp_path / "missing"), model="")
    assert bot.model_plan(c) == [""]


def test_model_plan_auto_orders_by_priority_and_caps(tmp_path, monkeypatch):
    """auto：优先序排前 + 未列入的按 CLI 原序兜底 + 受 max_tries 截断（取代旧粘性优先，2026-12-03 owner 指令：免费模型质量优先）。"""
    stub = _models_stub(tmp_path, "\n".join(
        [f"opencode/m{i}-free" for i in range(1, 6)]))
    c = cfg(tmp_path, opencode_bin=str(stub), model="auto", model_max_tries=3,
            model_priority=["opencode/m4-free", "opencode/gone-free", "opencode/m2-free"])
    bot.write_last_model(c, "opencode/m5-free")   # 粘性历史不再参与排序
    seen_ttls = []
    orig = bot.list_free_models
    monkeypatch.setattr(bot, "list_free_models",
                         lambda bin_, ttl=600.0: (seen_ttls.append(ttl), orig(bin_, ttl))[1])
    assert bot.model_plan(c) == ["opencode/m4-free", "opencode/m2-free", "opencode/m1-free"]
    assert seen_ttls == [0.0]                    # 实时拉取：不走缓存
    # 优先序里的模型已下架（gone-free）自动跳过；全下架时退回 CLI 原序
    c2 = cfg(tmp_path, opencode_bin=str(stub), model="auto", model_max_tries=3,
             model_priority=["opencode/gone-free"])
    assert bot.model_plan(c2) == ["opencode/m1-free", "opencode/m2-free", "opencode/m3-free"]


def test_run_opencode_switches_model_on_quota_error(tmp_path, monkeypatch):
    stub = _models_stub(tmp_path, "\n".join(["opencode/a-free", "opencode/b-free"]))
    c = cfg(tmp_path, opencode_bin=str(stub), model="auto")
    work = tmp_path / "wd"; work.mkdir()
    calls = []

    def fake_run_once(cfg_, prompt, workdir, title_tag, log_tag, model):
        calls.append(model)
        ok = model == "opencode/b-free"
        return bot.RunResult(ok, "Free usage limit reached." if not ok else "done",
                             tmp_path / "logs" / "x.log")

    monkeypatch.setattr(bot, "_run_once", fake_run_once)
    r = bot.run_opencode(c, "P", work, "tag")
    assert r.ok and r.summary == "done"
    assert calls == ["opencode/a-free", "opencode/b-free"]
    assert bot.read_last_model(c) == "opencode/b-free"          # 记住可用的那个


def test_run_opencode_no_retry_on_plain_failure(tmp_path, monkeypatch):
    stub = _models_stub(tmp_path, "\n".join(["opencode/a-free", "opencode/b-free"]))
    c = cfg(tmp_path, opencode_bin=str(stub), model="auto")
    work = tmp_path / "wd"; work.mkdir()
    calls = []

    def fake_run_once(cfg_, prompt, workdir, title_tag, log_tag, model):
        calls.append(model)
        return bot.RunResult(False, "脚本语法错误", tmp_path / "logs" / "x.log")

    monkeypatch.setattr(bot, "_run_once", fake_run_once)
    r = bot.run_opencode(c, "P", work, "tag")
    assert not r.ok and calls == ["opencode/a-free"]            # 非额度问题不重试


def test_run_opencode_gives_up_after_all_candidates(tmp_path, monkeypatch):
    stub = _models_stub(tmp_path, "\n".join(["opencode/a-free", "opencode/b-free"]))
    c = cfg(tmp_path, opencode_bin=str(stub), model="auto")
    work = tmp_path / "wd"; work.mkdir()
    calls = []

    def fake_run_once(cfg_, prompt, workdir, title_tag, log_tag, model):
        calls.append(model)
        return bot.RunResult(False, "Free usage limit reached.", tmp_path / "logs" / "x.log")

    monkeypatch.setattr(bot, "_run_once", fake_run_once)
    r = bot.run_opencode(c, "P", work, "tag")
    assert not r.ok and calls == ["opencode/a-free", "opencode/b-free"]


def test_run_opencode_clears_cache_when_all_candidates_fail(tmp_path, monkeypatch):
    stub = _models_stub(tmp_path, "opencode/a-free")
    c = cfg(tmp_path, opencode_bin=str(stub), model="auto")
    work = tmp_path / "wd"; work.mkdir()
    monkeypatch.setattr(bot, "_run_once", lambda *a, **k: bot.RunResult(False, "Free usage limit reached.", tmp_path / "x.log"))
    assert bot.list_free_models(c.opencode_bin) == ["opencode/a-free"]
    bot.run_opencode(c, "P", work, "tag")
    assert c.opencode_bin not in bot._MODEL_CACHE        # 缓存已失效，下次重新枚举


# ------------------------------------- 私聊直连 + 丢弃原因日志（2026-12-02）
def test_p2p_foreign_chat_is_accepted(tmp_path):
    """私聊的 chat_id 不是配置群，也应开工（owner）。"""
    h = Harness(cfg(tmp_path))
    h.send("私聊任务", chat_type="p2p", mentions=False, chat_id="oc_dm_xyz")
    assert len(h.runs) == 1 and h.runs[0][0] == "私聊任务"


def test_p2p_non_owner_goes_to_inbox(tmp_path):
    h = Harness(cfg(tmp_path))
    h.send("私聊任务", sender=OTHER, chat_type="p2p", mentions=False, chat_id="oc_dm_xyz")
    assert h.runs == [] and h.inbox and h.inbox[0][0] == OTHER


def test_foreign_group_still_ignored_with_log(tmp_path, caplog):
    h = Harness(cfg(tmp_path))
    with caplog.at_level("INFO", logger="feishu-opencode"):
        h.send("别的群", chat_type="group", mentions=True, chat_id="oc_other_group")
    assert h.runs == [] and h.replies == []
    assert "reason=foreign_chat" in caplog.text


def test_drop_reasons_are_logged(tmp_path, caplog):
    h = Harness(cfg(tmp_path))
    with caplog.at_level("INFO", logger="feishu-opencode"):
        h.send("图片", message_type="image", message_id="i1")
        h.send("没@", mentions=False, message_id="n1")
        h.send("ok", message_id="d1")
        h.send("ok", message_id="d1")
    text = caplog.text
    assert "reason=non_text" in text
    assert "reason=no_mention" in text
    assert "reason=duplicate" in text
    assert "event received" in text


# ---------------- B4: post(富文本)支持 ----------------
import json as _json


def _send_post(h, paras, *, title="", sender=OWNER, chat_type="group", mentions=True,
               message_id="p1", chat_id=None):
    content = _json.dumps({"zh_cn": {"title": title, "content": paras}})
    m = SimpleNamespace(message_id=message_id, chat_id=chat_id or h.cfg.chat_id, chat_type=chat_type,
                        message_type="post", content=content,
                        mentions=[SimpleNamespace(key="@_user_1", id=SimpleNamespace(open_id=BOT))] if mentions else [])
    data = SimpleNamespace(event=SimpleNamespace(
        message=m, sender=SimpleNamespace(sender_type="user", sender_id=SimpleNamespace(open_id=sender))))
    h.relay.on_event(data, h.replies.append)


def test_post_owner_message_starts_run(tmp_path):
    h = Harness(cfg(tmp_path))
    _send_post(h, [[{"tag": "text", "text": "富文本任务：跑一下测试"}]])
    assert len(h.runs) == 1 and "富文本任务" in h.runs[0][0]


def test_post_link_and_at_extracted(tmp_path):
    h = Harness(cfg(tmp_path))
    _send_post(h, [[{"tag": "text", "text": "看 "},
                    {"tag": "a", "text": "这个链接", "href": "https://x"},
                    {"tag": "text", "text": " 和"},
                    {"tag": "at", "user_id": BOT, "user_name": "opencode"}]])
    assert len(h.runs) == 1
    assert "这个链接" in h.runs[0][0] and "https" not in h.runs[0][0]


def test_post_title_included(tmp_path):
    h = Harness(cfg(tmp_path))
    _send_post(h, [[{"tag": "text", "text": "正文"}]], title="标题A")
    assert "标题A" in h.runs[0][0] and "正文" in h.runs[0][0]


def test_post_empty_dropped_with_log(tmp_path, caplog):
    h = Harness(cfg(tmp_path))
    with caplog.at_level("INFO", logger="feishu-opencode"):
        _send_post(h, [[{"tag": "img", "image_key": "img_v2_x"}]])
        _send_post(h, [[]])
    assert h.runs == [] and "reason=empty_post" in caplog.text


def test_post_group_without_mention_ignored(tmp_path, caplog):
    h = Harness(cfg(tmp_path))
    with caplog.at_level("INFO", logger="feishu-opencode"):
        _send_post(h, [[{"tag": "text", "text": "没@"}]], mentions=False)
    assert h.runs == [] and "reason=no_mention" in caplog.text


def test_post_p2p_owner_starts(tmp_path):
    h = Harness(cfg(tmp_path))
    _send_post(h, [[{"tag": "text", "text": "私聊富文本"}]], chat_type="p2p", mentions=False, chat_id="oc_dm")
    assert len(h.runs) == 1 and "私聊富文本" in h.runs[0][0]


def test_extract_post_text_malformed():
    assert bot.extract_post_text("") == ""
    assert bot.extract_post_text("not-json") == ""
    assert bot.extract_post_text('[]') == ""
    assert bot.extract_post_text('{}') == ""


def _send_post_flat(h, paras, *, title="", sender=OWNER, chat_type="group", mentions=True,
                    message_id="pf1", chat_id=None):
    """事件推送的平铺格式(无语言键)"""
    content = _json.dumps({"title": title, "content": paras})
    m = SimpleNamespace(message_id=message_id, chat_id=chat_id or h.cfg.chat_id, chat_type=chat_type,
                        message_type="post", content=content,
                        mentions=[SimpleNamespace(key="@_user_1", id=SimpleNamespace(open_id=BOT))] if mentions else [])
    data = SimpleNamespace(event=SimpleNamespace(
        message=m, sender=SimpleNamespace(sender_type="user", sender_id=SimpleNamespace(open_id=sender))))
    h.relay.on_event(data, h.replies.append)


def test_extract_post_event_flat_format(tmp_path):
    """B4修复2:事件推送平铺格式(直接含 content 键)必须可抽取。"""
    h = Harness(cfg(tmp_path))
    _send_post_flat(h, [[{"tag": "text", "text": "平铺格式富文本"}]])
    assert len(h.runs) == 1 and "平铺格式富文本" in h.runs[0][0]


def test_extract_post_both_formats_unit():
    assert "甲" in bot.extract_post_text('{"content": [[{"tag":"text","text":"甲"}]]}')
    assert "乙" in bot.extract_post_text('{"zh_cn": {"content": [[{"tag":"text","text":"乙"}]]}}')
    assert bot.extract_post_text('{"title":"x"}') == ""


def test_json_keys_diag():
    assert bot._json_keys('{"a":1,"b":2}') == ["a", "b"]
    assert bot._json_keys("bad") == []


# ---------------- B7: bot 互发群通知(知会不唤醒) ----------------
def _send_as(h, paras_or_text, *, sender, message_type="text", chat_type="group",
             mentions=True, message_id="b1", chat_id=None, sender_type="bot"):
    if message_type == "post":
        content = _json.dumps({"zh_cn": {"title": "", "content": paras_or_text}})
    else:
        content = _json.dumps({"text": paras_or_text})
    m = SimpleNamespace(message_id=message_id, chat_id=chat_id or h.cfg.chat_id, chat_type=chat_type,
                        message_type=message_type, content=content,
                        mentions=[SimpleNamespace(key="@_user_1", id=SimpleNamespace(open_id=BOT))] if mentions else [])
    data = SimpleNamespace(event=SimpleNamespace(
        message=m, sender=SimpleNamespace(sender_type=sender_type,
                                          sender_id=SimpleNamespace(open_id=sender))))
    h.relay.on_event(data, h.replies.append)


def test_b7_bot_text_notification_lands_inbox_no_run(tmp_path, caplog):
    """bot 发 text @本bot:落箱知会+唤醒(B7-v2 语义;旧的"不唤醒"已被 owner 要求覆盖)。"""
    h = Harness(cfg(tmp_path))
    with caplog.at_level("INFO", logger="feishu-opencode"):
        _send_as(h, "通知:任务已完成", sender="ou_bot_peer")
    assert len(h.inbox) == 1 and h.inbox[0][0] == "ou_bot_peer"
    assert len(h.runs) == 1
    assert "bot-notify" in caplog.text


def test_b7_bot_notification_prompt_includes_preamble(tmp_path):
    """bot-notify 唤醒也要注入 preamble:红线/技能指路对 agent 触发的会话同样可见(B7-v3)。"""
    c = cfg(tmp_path)
    (tmp_path / "preamble.txt").write_text("边界A", encoding="utf-8")
    c.preamble_path = tmp_path / "preamble.txt"
    h = Harness(c)
    _send_as(h, "通知:任务已完成", sender="ou_bot_peer")
    assert len(h.runs) == 1
    prompt, _, _ = h.runs[0]
    assert "边界A" in prompt
    assert "[系统] 本条由 agent 群通知触发" in prompt and "通知:任务已完成" in prompt
    # guard 在前、preamble 居中、正文在后
    assert prompt.index("[系统]") < prompt.index("边界A") < prompt.index("通知:任务已完成")


def test_b7_bot_notify_guard_role_scoped_mention_allowed(tmp_path):
    """B7-v4: guard 与 CORE §5 收敛——允许 @ 需要看见/行动的那一个 agent,自动回执不带 @(owner 复核 #3)。"""
    c = cfg(tmp_path)
    h = Harness(c)
    _send_as(h, "通知:请复核", sender="ou_bot_peer")
    prompt, _, _ = h.runs[0]
    assert "绝不 @ 其他 agent" not in prompt
    assert "跨 agent 正式回执一律走 wf-send" in prompt
    assert "可 @ 需要看见或行动的那一个 agent" in prompt
    assert "自动回执" in prompt and "不带 @" in prompt


def test_b7_bot_post_notification_lands_inbox(tmp_path):
    """bot 发富文本 @本bot:落箱+唤醒(与 B4 组合,B7-v2)。"""
    h = Harness(cfg(tmp_path))
    _send_as(h, [[{"tag": "text", "text": "富文本通知"}]], sender="ou_bot_peer", message_type="post")
    assert len(h.inbox) == 1 and h.inbox[0][0] == "ou_bot_peer"
    assert len(h.runs) == 1


def test_b7_bot_without_mention_still_dropped(tmp_path, caplog):
    """bot 消息没@本bot:仍丢弃,不落箱(不灌垃圾)。"""
    h = Harness(cfg(tmp_path))
    with caplog.at_level("INFO", logger="feishu-opencode"):
        _send_as(h, "闲聊", sender="ou_bot_peer", mentions=False)
    assert h.runs == [] and h.inbox == []
    assert "no_mention" in caplog.text and "bot-notify" not in caplog.text


def test_b7_duplicate_bot_notification_dropped(tmp_path):
    """同 message_id 的 bot 通知只落一次(去重对 bot 同样生效)。"""
    h = Harness(cfg(tmp_path))
    _send_as(h, "通知A", sender="ou_bot_peer", message_id="dup1")
    _send_as(h, "通知A", sender="ou_bot_peer", message_id="dup1")
    assert len(h.inbox) == 1


def test_b7_human_flow_unchanged(tmp_path):
    """回归:人类消息路径不受 B7 影响。"""
    h = Harness(cfg(tmp_path))
    _send_as(h, "人类任务", sender=OWNER, sender_type="user", mentions=True, message_id="h1")
    assert len(h.runs) == 1 and h.runs[0][0] == "人类任务"


# ---------------- B7-v2: bot 通知 = 知会 + 唤醒(冷却防环) ----------------
def test_b7v2_bot_notify_wakes_run(tmp_path):
    """bot @本bot:落箱(知会)且唤醒开工(新需求)。"""
    h = Harness(cfg(tmp_path))
    _send_as(h, "通知:请处理收件箱", sender="ou_bot_peer")
    assert h.inbox and h.inbox[0][0] == "ou_bot_peer"      # 知会
    assert len(h.runs) == 1                                 # 唤醒
    assert "agent 群通知触发" in h.runs[0][0]                # 链路纪律注入
    assert h.replies                                           # 有开工/完成回执


def test_b7v2_cooldown_suppresses_second_wake(tmp_path):
    """冷却窗口内同 sender 第二条:只落箱不唤醒(回环第二跳降级)。"""
    h = Harness(cfg(tmp_path))
    _send_as(h, "第一条", sender="ou_bot_peer", message_id="c1")
    _send_as(h, "第二条", sender="ou_bot_peer", message_id="c2")
    assert len(h.inbox) == 2 and len(h.runs) == 1


def test_b7v2_cooldown_expires_and_wakes_again(tmp_path):
    """冷却期过后再次唤醒。"""
    box = {"t": 1000.0}
    h = Harness(cfg(tmp_path), clock=lambda: box["t"])
    _send_as(h, "第一条", sender="ou_bot_peer", message_id="e1")
    box["t"] += 31
    _send_as(h, "第二条", sender="ou_bot_peer", message_id="e2")
    assert len(h.runs) == 2


def test_b7v2_human_wake_not_affected_by_bot_cooldown(tmp_path):
    """人类唤醒不受 bot 冷却影响。"""
    h = Harness(cfg(tmp_path))
    _send_as(h, "bot 通知", sender="ou_bot_peer", message_id="h1")
    _send_as(h, "人类任务", sender=OWNER, sender_type="user", mentions=True, message_id="h2")
    assert len(h.runs) == 2


def test_b7v2_workdir_outside_whitelist_no_wake(tmp_path):
    """bot 通知声明白名单外目录:落箱但不唤醒。"""
    h = Harness(cfg(tmp_path))
    _send_as(h, "工作目录: /etc 干活", sender="ou_bot_peer")
    assert h.inbox and h.runs == []


def test_b7v2_too_long_only_inbox(tmp_path):
    """bot 通知超长:只落箱不唤醒。"""
    h = Harness(cfg(tmp_path))
    _send_as(h, "x" * (h.cfg.max_text + 10), sender="ou_bot_peer")
    assert h.inbox and h.runs == []


# ---------------- B5: owner 丢弃可见性提示 ----------------
def test_b5_owner_image_gets_hint(tmp_path):
    h = Harness(cfg(tmp_path))
    h.send("图片", message_type="image", message_id="i9")
    assert h.runs == []
    assert h.replies and "暂不支持" in h.replies[0]


def test_b5_other_user_image_no_hint(tmp_path):
    h = Harness(cfg(tmp_path))
    h.send("图片", sender=OTHER, message_type="image", message_id="i8")
    assert h.runs == [] and h.replies == []


def test_b5_owner_empty_post_gets_hint(tmp_path):
    h = Harness(cfg(tmp_path))
    _send_post(h, [[{"tag": "img", "image_key": "img_v2_x"}]], message_id="p9")
    assert h.runs == []
    assert h.replies and "暂不支持" in h.replies[0]


def test_b5_owner_bare_mention_gets_hint(tmp_path):
    h = Harness(cfg(tmp_path))
    m = SimpleNamespace(message_id="m9", chat_id=h.cfg.chat_id, chat_type="group",
                        message_type="text", content='{"text": "@_user_1"}',
                        mentions=[SimpleNamespace(key="@_user_1", id=SimpleNamespace(open_id=BOT))])
    data = SimpleNamespace(event=SimpleNamespace(
        message=m, sender=SimpleNamespace(sender_type="user", sender_id=SimpleNamespace(open_id=OWNER))))
    h.relay.on_event(data, h.replies.append)
    assert h.runs == []
    assert h.replies and "暂不支持" in h.replies[0]


def test_b5_bot_drop_no_hint(tmp_path):
    """bot 的被丢消息不提示(bot 不看回复,避免无意义外发)。"""
    h = Harness(cfg(tmp_path))
    _send_as(h, "x", sender="ou_bot_peer", sender_type="bot", message_type="image", message_id="i7")
    assert h.replies == []
