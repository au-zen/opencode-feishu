"""飞书 (Lark) × OpenCode 机器人（方案 b：@ 即自动开工）。

长连接（WebSocket）模式，内网无需公网回调地址。
- 群聊：仅当消息 @ 本机器人时处理；
- 发送方 == OWNER_OPEN_ID：自动 headless 执行 `opencode run --session <SESSION_ID>`，结束后回发摘要；
- 其他发送方：只落工作流收件箱（wf-send）+ 回执，不自动开工；
- 同一发送方 60s 内最多自动开工 1 次；正文 > 2000 字只落收件箱；
- 工作目录必须命中 WORKDIR_WHITELIST，否则只回执拒绝。

凭据只从环境读取，不打印、不写日志、不传入 headless 子进程环境。
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

import requests

APP_DIR = Path(__file__).resolve().parent
LOG_DIR = APP_DIR / "logs"
CFG_FILE = Path(os.environ.get("OPENCODE_FEISHU_ENV", "~/.config/feishu/opencode.env")).expanduser()

REQUIRED_KEYS = ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_CHAT_ID", "OWNER_OPEN_ID",
                 "WORKDIR_WHITELIST", "SESSION_ID")
MAX_TEXT_CHARS = 2000
RATE_SECONDS = 60.0
BOT_WAKE_COOLDOWN = 30.0
SUMMARY_MAX = 500
RUN_LOG_LIMIT = 5 * 1024 * 1024       # 单文件 ≤ 5MB
RUN_LOG_KEEP = 30
RUN_TIMEOUT = 1800

# ---- 模型选择：免费模型名单随时会变，故一律运行时发现，不写死具体名字 ----
MODEL_AUTO = "auto"                  # OPENCODE_MODEL=auto → 动态挑选可用免费模型
FREE_MODEL_HINTS = ("free",)         # 模型名包含这些词即视为免费候选
MODEL_CACHE_TTL = 600                # 模型清单进程内缓存秒数
MODEL_MAX_TRIES = 3                  # 单次任务最多尝试几个候选（含当前）
QUOTA_MARKERS = ("free usage limit", "insufficient balance", "model unavailable", "quota exceeded")
_MODEL_CACHE: dict[str, tuple[float, list[str]]] = {}

log = logging.getLogger("feishu-opencode")


# --------------------------------------------------------------------- config
class ConfigError(RuntimeError):
    pass


def load_env_file(path: Path) -> None:
    """把 env 文件的 KEY=VALUE 合并进 os.environ（不覆盖已存在变量）。"""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def _csv(value: str) -> list[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


@dataclass
class Config:
    app_id: str
    app_secret: str
    chat_id: str
    owner_open_id: str
    whitelist: list[Path]
    session_id: str
    opencode_bin: str = "opencode"
    model: str = ""
    model_max_tries: int = MODEL_MAX_TRIES
    model_priority: list[str] = field(default_factory=list)   # auto 模式质量优先序（缺项自动跳过，未列入的按 CLI 原序兑底）
    preamble_path: Path = APP_DIR / "preamble.txt"
    base_url: str = "https://open.feishu.cn"
    wf_repo: Path = Path("~/workflow").expanduser()
    wf_wf_send: Path = Path("~/workflow/bin/wf-send").expanduser()
    wf_fallback_from: str = "owner"
    sender_map: dict[str, str] = field(default_factory=dict)   # open_id -> 工作流收件人
    log_dir: Path = LOG_DIR
    dry_run: bool = False
    max_text: int = MAX_TEXT_CHARS
    rate_seconds: float = RATE_SECONDS
    bot_wake_cooldown: float = BOT_WAKE_COOLDOWN
    summary_max: int = SUMMARY_MAX

    @property
    def preamble(self) -> str:
        try:
            return self.preamble_path.read_text(encoding="utf-8").strip()
        except OSError:
            return ""


def parse_sender_map(raw: str) -> dict[str, str]:
    out = {}
    for pair in _csv(raw):
        if "=" in pair:
            key, _, value = pair.partition("=")
            if key.strip() and value.strip():
                out[key.strip()] = value.strip()
    return out


def load_config(env: dict[str, str] | None = None) -> Config:
    e = os.environ if env is None else env
    missing = [k for k in REQUIRED_KEYS if not str(e.get(k, "")).strip()]
    if missing:
        raise ConfigError("缺少环境变量：" + ", ".join(missing))
    roots = []
    for item in _csv(e["WORKDIR_WHITELIST"]):
        p = Path(item).expanduser()
        if not p.is_absolute():
            raise ConfigError(f"WORKDIR_WHITELIST 必须是绝对路径：{item}")
        if not p.is_dir():
            raise ConfigError(f"WORKDIR_WHITELIST 目录不存在：{p}")
        roots.append(p.resolve())
    if not roots:
        raise ConfigError("WORKDIR_WHITELIST 为空")
    return Config(
        app_id=e["FEISHU_APP_ID"].strip(),
        app_secret=e["FEISHU_APP_SECRET"].strip(),
        chat_id=e["FEISHU_CHAT_ID"].strip(),
        owner_open_id=e["OWNER_OPEN_ID"].strip(),
        whitelist=roots,
        session_id=e["SESSION_ID"].strip(),
        opencode_bin=e.get("OPENCODE_BIN", "opencode"),
        model=e.get("OPENCODE_MODEL", "").strip(),
        model_max_tries=int(e.get("MODEL_MAX_TRIES", MODEL_MAX_TRIES)),
        model_priority=[m.strip() for m in e.get("OPENCODE_MODEL_PRIORITY", "").split(",") if m.strip()],
        preamble_path=Path(e.get("PREAMBLE_PATH", APP_DIR / "preamble.txt")).expanduser(),
        base_url=e.get("FEISHU_BASE_URL", "https://open.feishu.cn").rstrip("/"),
        wf_repo=Path(e.get("WF_REPO", "~/workflow")).expanduser(),
        wf_wf_send=Path(e.get("WF_SEND", "~/workflow/bin/wf-send")).expanduser(),
        wf_fallback_from=e.get("WF_FALLBACK_FROM", "owner"),
        sender_map=parse_sender_map(e.get("SENDER_WF_MAP", "")),
        log_dir=Path(e.get("LOG_DIR", LOG_DIR)).expanduser(),
        dry_run=str(e.get("RELAY_DRY_RUN", "")).strip() in ("1", "true", "yes"),
        max_text=int(e.get("MAX_TEXT_CHARS", MAX_TEXT_CHARS)),
        rate_seconds=float(e.get("RATE_SECONDS", RATE_SECONDS)),
        bot_wake_cooldown=float(e.get("BOT_WAKE_COOLDOWN", BOT_WAKE_COOLDOWN)),
        summary_max=int(e.get("SUMMARY_MAX", SUMMARY_MAX)),
    )


# ------------------------------------------------------------------- helpers
_MENTION_KEY = re.compile(r"@_user_\d+")
_DIR_DECL = re.compile(r"(?:工作目录|dir|cd)\s*[:=]\s*(\S+)")


def _json_keys(content: str) -> list:
    """诊断用:只取 content 顶层键名,不含正文(脱敏)。"""
    try:
        c = json.loads(content)
        return list(c.keys()) if isinstance(c, dict) else []
    except Exception:
        return []


def extract_post_text(content: str) -> str:
    """B4: post(富文本)正文抽取。text/a 段取 text 字段;at 段渲染 @显示名;其余 tag(图片/表情等)跳过。"""
    try:
        c = json.loads(content)
    except Exception:
        return ""
    if not isinstance(c, dict):
        return ""
    # 事件推送为平铺格式(直接含 content 键);发送 API 格式带语言键(zh_cn 等)——两种都兼容
    lang = c if isinstance(c.get("content"), list) else c.get("zh_cn")
    if not isinstance(lang, dict):
        lang = next((v for v in c.values() if isinstance(v, dict)), {})
    out_lines = []
    for para in lang.get("content") or []:
        buf = []
        for seg in para or []:
            tag = seg.get("tag")
            if tag in ("text", "a"):
                buf.append(str(seg.get("text", "")))
            elif tag == "at":
                buf.append("@" + str(seg.get("user_name") or seg.get("user_id", "user")))
        out_lines.append("".join(buf).strip())
    body = "\n".join(x for x in out_lines if x)
    title = str(lang.get("title") or "").strip()
    return (title + "\n" + body).strip() if title else body


def strip_mentions(text: str, keys: Iterable[str] = ()) -> str:
    for key in keys:
        text = text.replace(key, " ")
    text = _MENTION_KEY.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def mentioned_bot(mentions: Iterable, bot_open_id: str) -> bool:
    for m in mentions or []:
        ident = getattr(m, "id", None)
        open_id = getattr(ident, "open_id", None) or (ident.get("open_id") if isinstance(ident, dict) else None)
        if open_id and open_id == bot_open_id:
            return True
    return False


def extract_workdir(text: str, whitelist: list[Path]) -> tuple[Path | None, str | None, str]:
    """返回 (目录, 拒绝原因, 去掉目录声明后的正文)。"""
    match = _DIR_DECL.search(text)
    raw = match.group(1).strip("\"'，。；;、") if match else ""
    body = (text[: match.start()] + " " + text[match.end():]).strip() if match else text
    if not raw:
        return whitelist[0], None, body
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        return None, f"工作目录必须是绝对路径：{raw}", body
    resolved = candidate.resolve()
    for root in whitelist:
        if resolved == root or str(resolved).startswith(str(root) + os.sep):
            if not resolved.is_dir():
                return None, f"工作目录不存在：{resolved}", body
            return resolved, None, body
    return None, f"工作目录不在白名单内：{resolved}", body


def summarize(text: str, limit: int = SUMMARY_MAX) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return "（无输出）"
    return text[-limit:] if len(text) > limit else text


def _clean_env() -> dict[str, str]:
    """headless 子进程环境：剔除全部 FEISHU_* 凭据变量。"""
    return {k: v for k, v in os.environ.items() if not k.startswith("FEISHU_") and k != "OWNER_OPEN_ID"}


class RunLog:
    """把一次 headless run 的输出写到 logs/，单文件硬上限 5MB，并只保留最近 N 份。"""

    def __init__(self, log_dir: Path, tag: str):
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        self.path = log_dir / f"run-{stamp}-{tag}.log"
        self._fh = open(self.path, "w", encoding="utf-8")
        self._written = 0
        self._truncated = False

    def write(self, text: str) -> None:
        if self._truncated or not text:
            return
        raw = text.encode("utf-8")
        remain = RUN_LOG_LIMIT - self._written
        if len(raw) > remain:
            self._fh.write(raw[: max(0, remain)].decode("utf-8", "replace"))
            self._fh.write("\n[truncated: 单文件已达 5MB 上限]\n")
            self._truncated = True
        else:
            self._fh.write(text)
        self._written += len(raw)
        self._fh.flush()

    def close(self) -> None:
        try:
            self._fh.close()
        except OSError:
            pass
        _prune(self.path.parent, RUN_LOG_KEEP)


def _prune(log_dir: Path, keep: int) -> None:
    try:
        files = sorted(log_dir.glob("run-*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    for old in files[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def setup_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        log_dir / "bot.log", maxBytes=RUN_LOG_LIMIT, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    stream = logging.StreamHandler()
    stream.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    log.addHandler(stream)


# ---------------------------------------------------------------- feishu API
def fetch_tenant_token(cfg: Config, timeout: float = 10.0) -> str:
    resp = requests.post(
        cfg.base_url + "/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": cfg.app_id, "app_secret": cfg.app_secret}, timeout=timeout)
    data = resp.json()
    if resp.status_code != 200 or data.get("code") != 0:
        raise RuntimeError(f"tenant_access_token 获取失败：http={resp.status_code} code={data.get('code')} "
                           f"msg={data.get('msg')}")
    return data["tenant_access_token"]


def fetch_bot_open_id(cfg: Config, token: str | None = None, timeout: float = 10.0) -> str:
    token = token or fetch_tenant_token(cfg, timeout)
    resp = requests.get(cfg.base_url + "/open-apis/bot/v3/info",
                        headers={"Authorization": f"Bearer {token}"}, timeout=timeout)
    data = resp.json()
    if resp.status_code != 200 or data.get("code") != 0:
        raise RuntimeError(f"bot/v3/info 获取失败：http={resp.status_code} code={data.get('code')} "
                           f"msg={data.get('msg')}")
    open_id = (data.get("bot") or {}).get("open_id")
    if not open_id:
        raise RuntimeError("bot/v3/info 未返回 open_id")
    return open_id


# --------------------------------------------------------------------- relay
ReplyFn = Callable[[str], None]
Runner = Callable[[str, Path, str], "RunResult"]


@dataclass
class RunResult:
    ok: bool
    summary: str
    log_path: Path


class Relay:
    """纯逻辑层：不依赖 lark SDK，便于单元测试。"""

    def __init__(self, cfg: Config, bot_open_id: str, *, runner: Runner,
                 deliver: Callable[[str, str], str | None], clock: Callable[[], float] = time.monotonic):
        self.cfg = cfg
        self.bot_open_id = bot_open_id
        self._runner = runner
        self._deliver = deliver
        self._clock = clock
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._last_start: dict[str, float] = {}
        self._bot_wake: dict[str, float] = {}
        self._lock = threading.Lock()

    # ---- dedupe
    def _first_sight(self, message_id: str) -> bool:
        with self._lock:
            if message_id in self._seen:
                return False
            self._seen[message_id] = None
            while len(self._seen) > 2000:
                self._seen.popitem(last=False)
            return True

    def _rate_ok(self, sender: str) -> bool:
        now = self._clock()
        with self._lock:
            last = self._last_start.get(sender)
            if last is not None and now - last < self.cfg.rate_seconds:
                return False
            self._last_start[sender] = now
            return True

    def _hint_owner_drop(self, reply: ReplyFn, data, kind: str) -> None:
        """B5: owner 的消息被类型过滤丢弃时,回一条提示。提示失败不影响丢弃本身。"""
        try:
            if getattr(data.event.sender, "sender_type", "user") != "user":
                return
            sid = getattr(getattr(data.event.sender, "sender_id", None), "open_id", "") or ""
            if sid != self.cfg.owner_open_id:
                return
            reply(f"该消息类型({kind})暂不支持自动处理：请发文字消息，或直接私聊我。")
        except Exception:
            log.exception("hint_owner_drop failed")

    def _bot_wake_ok(self, sender: str) -> bool:
        """B7-v2: agent 通知唤醒冷却。窗口内只落箱不唤醒——回环第二跳自动降级,防环。"""
        now = self._clock()
        with self._lock:
            last = self._bot_wake.get(sender)
            if last is not None and now - last < self.cfg.bot_wake_cooldown:
                return False
            self._bot_wake[sender] = now
            return True

    # ---- 事件入口
    def on_event(self, data, reply: ReplyFn) -> None:
        """data 形如 P2ImMessageReceiveV1；本函数很快返回，重活丢线程池。

        过滤掉的消息一律留一行 INFO（只记元数据、脱敏），否则"为什么没反应"无从排查。
        """
        try:
            m = data.event.message
            sender_type = getattr(data.event.sender, "sender_type", "user")
            dropped = f"chat={_mask(m.chat_id)} uuid={_mask(m.message_id)} type={m.message_type}"
            if m.message_type == "post":  # B4: 富文本抽取后走原过滤链(去重/sender/群/@ 检查不变)
                if not extract_post_text(m.content):
                    self._hint_owner_drop(reply, data, "post(无可读文本)")
                    _keys = list(_json_keys(m.content))
                    log.info("event dropped reason=empty_post content_keys=%s %s chat_type=%s",
                             _keys, dropped, m.chat_type)
                    return
            elif m.message_type != "text":
                self._hint_owner_drop(reply, data, m.message_type)
                log.info("event dropped reason=non_text %s chat_type=%s", dropped, m.chat_type)
                return
            if not self._first_sight(m.message_id):
                log.info("event dropped reason=duplicate %s", dropped)
                return
            # 群：只认配置的那一个群；私聊（p2p）：任何私聊都收（是否开工由 handle 按 owner 判定）
            if (self.cfg.chat_id and m.chat_id != self.cfg.chat_id
                    and m.chat_type != "p2p"):
                log.info("event dropped reason=foreign_chat %s chat_type=%s", dropped, m.chat_type)
                return
            if m.chat_type == "group" and not mentioned_bot(getattr(m, "mentions", None), self.bot_open_id):
                log.info("event dropped reason=no_mention %s", dropped)
                return
            sender = getattr(getattr(data.event.sender, "sender_id", None), "open_id", "") or ""
            keys = [getattr(x, "key", "") for x in (getattr(m, "mentions", None) or [])]
            raw = (extract_post_text(m.content) if m.message_type == "post"
                   else json.loads(m.content).get("text", ""))
            text = strip_mentions(raw, keys)
            if not text:
                self._hint_owner_drop(reply, data, "纯@无正文")
                log.info("event dropped reason=empty_text %s", dropped)
                return
            if sender_type != "user":
                # B7-v2: agent 互发群通知 = 知会(必落箱) + 条件唤醒(冷却窗口内只知会)。
                inbox_path = self._deliver(sender, text)
                role = self.cfg.sender_map.get(sender, self.cfg.wf_fallback_from)
                if len(text) > self.cfg.max_text:
                    log.info("event received(bot-notify) → inbox=%s no-wake=too_long %s sender=%s",
                             "ok" if inbox_path else "failed", dropped, _mask(sender))
                    return
                if not self._bot_wake_ok(sender):
                    log.info("event received(bot-notify) → inbox=%s wake-suppressed(cooldown) from=%s %s",
                             "ok" if inbox_path else "failed", role, dropped)
                    return
                workdir, refuse, body = extract_workdir(text, self.cfg.whitelist)
                if refuse:
                    log.info("event received(bot-notify) → inbox=%s no-wake=%s", "ok" if inbox_path else "failed", refuse)
                    return
                log.info("event received(bot-notify) → inbox=%s wake from=%s dir=%s %s",
                         "ok" if inbox_path else "failed", role, workdir, dropped)
                guard = ("[系统] 本条由 agent 群通知触发"
                         f"(来自 {role})。跨 agent 正式回执一律走 wf-send;群知会只发关键节点,同一事件一条;"
                         "可 @ 需要看见或行动的那一个 agent(按角色分工:请复核 @ 验证方,请裁定 @ owner);"
                         "自动回执(已收到/完成)不带 @。")
                reply("已收到(agent 通知)，通道正常，开始执行…")
                # B7-v3 唤醒同样注入 preamble:红线与协作技能指路对 agent 触发的会话必须可见。
                prompt = f"{guard}\n\n{self.cfg.preamble}\n\n---\n\n{body}" if self.cfg.preamble else f"{guard}\n\n{body}"
                result = self._runner(prompt, workdir, (m.message_id or "bot")[:8])
                reply(("✅ 完成" if result.ok else "❌ 失败") + f"（{workdir}）\n" +
                      summarize(result.summary, self.cfg.summary_max) + f"\n日志：{result.log_path}")
                return
            log.info("event received %s chat_type=%s sender=%s", dropped, m.chat_type, _mask(sender))
            self.handle(sender=sender, text=text, chat_id=m.chat_id,
                        message_id=m.message_id, reply=reply)
        except Exception:  # noqa: BLE001 - 事件处理异常不得打断长连接
            log.exception("on_event failed")

    def handle(self, *, sender: str, text: str, chat_id: str, message_id: str, reply: ReplyFn) -> None:
        cfg = self.cfg
        if len(text) > cfg.max_text:
            self._deliver(sender, text)
            reply(f"正文 {len(text)} 字超过 {cfg.max_text} 上限：已落收件箱，未自动开工。")
            return
        if sender != cfg.owner_open_id:
            self._deliver(sender, text)
            reply("已落收件箱，待派工。")
            return
        workdir, refuse, body = extract_workdir(text, cfg.whitelist)
        if refuse:
            reply(f"未执行：{refuse}")
            return
        if not self._rate_ok(sender):
            reply(f"限流：同一发送方 {int(cfg.rate_seconds)}s 内只自动开工 1 次，本条未执行。")
            return
        prompt = f"{cfg.preamble}\n\n---\n\n{body}" if cfg.preamble else body
        reply("已收到，开始执行…")
        result = self._runner(prompt, workdir, (message_id or "run")[:8])
        reply(("✅ 完成" if result.ok else "❌ 失败") + f"（{workdir}）\n" +
              summarize(result.summary, cfg.summary_max) + f"\n日志：{result.log_path}")

    # ---- 收件箱
    def _default_deliver(self, sender: str, text: str) -> str | None:
        return deliver_to_inbox(self.cfg, sender, text)


def deliver_to_inbox(cfg: Config, sender: str, text: str, *, extra: str = "") -> str | None:
    """非 owner / 超长正文：落工作流收件箱（不自动开工）。"""
    body = "\n".join([
        f"来源：飞书群消息（relay 转投）",
        f"发送方 open_id：{sender}",
        f"时间：{datetime.now().isoformat(timespec='seconds')}",
        extra.strip(),
        "",
        text,
    ])
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as fh:
        fh.write(body)
        tmp = fh.name
    from_dir = cfg.sender_map.get(sender, cfg.wf_fallback_from)
    try:
        proc = subprocess.run([str(cfg.wf_wf_send), from_dir, "opencode", "task", "-", tmp],
                              cwd=str(cfg.wf_repo), capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            log.error("wf-send failed rc=%s stderr=%s", proc.returncode, proc.stderr.strip()[:500])
            return None
        return proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else None
    except (OSError, subprocess.SubprocessError) as exc:
        log.error("wf-send error: %s", type(exc).__name__)
        return None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# ------------------------------------------------- 非消息事件（只记录，不动作）
def _mask(value) -> str:
    """日志脱敏：只保留前缀便于关联，不落完整 ID。"""
    text = str(value or "")
    return (text[:6] + "…") if len(text) > 6 else "…"


def _operator_open_id(event) -> str:
    operator = getattr(event, "operator_id", None)
    for attr in ("open_id", "user_id", "union_id"):
        value = getattr(operator, attr, None)
        if value:
            return value
    return ""


def on_bot_added(data) -> None:
    """机器人被拉入群：仅 INFO 记录（脱敏），不自动开工、不回消息、不落收件箱。"""
    event = getattr(data, "event", None)
    log.info("bot added to chat chat_id=%s operator_id=%s",
             _mask(getattr(event, "chat_id", None)), _mask(_operator_open_id(event)))


def on_bot_deleted(data) -> None:
    """机器人被移出群：仅 INFO 记录（脱敏），不做任何动作。"""
    event = getattr(data, "event", None)
    log.info("bot removed from chat chat_id=%s operator_id=%s",
             _mask(getattr(event, "chat_id", None)), _mask(_operator_open_id(event)))


def make_dispatcher(lark, relay: "Relay", reply_factory: ReplyFn, pool) -> object:
    """构造事件分发器：消息事件 + 已订阅的非消息事件都必须有处理器。

    未注册的事件会被 SDK 抛 ``processor not found``（ERROR），且不 ACK，
    飞书据此按小时重投，形成噪声环。故入群/出群事件一律注册为只记录。
    """

    def on_message(data) -> None:
        # 长连接要求 3s 内返回：重活交线程池。
        pool.submit(lambda d=data: relay.on_event(d, reply_factory(d.event.message.message_id)))

    return (lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(on_message)
            .register_p2_im_chat_member_bot_added_v1(on_bot_added)
            .register_p2_im_chat_member_bot_deleted_v1(on_bot_deleted)
            .build())


def dry_run(cfg: Config, prompt: str, workdir: Path, tag: str) -> RunResult:
    """只验证链路（收事件 / 解析 / 回执），不调用 opencode，不消耗模型额度。"""
    run_log = RunLog(cfg.log_dir, f"dry-{tag}")
    run_log.write("\n".join([
        "[dry-run] 未调用 opencode",
        f"workdir={workdir}",
        f"model={cfg.model or '(默认)'}",
        f"session={cfg.session_id}",
        "", "--- prompt ---", prompt,
    ]))
    run_log.close()
    log.info("dry-run prompt captured dir=%s tag=%s", workdir, tag)
    return RunResult(True, f"[dry-run] workdir={workdir}\n" + summarize(prompt, 160), run_log.path)


# ------------------------------------------------------- 模型选择（动态）
def _is_quota_error(text: str) -> bool:
    """判断失败原因是否是"模型不可用/额度不可用"这类可换模型重试的错误。"""
    low = (text or "").lower()
    return any(m in low for m in QUOTA_MARKERS)


def list_free_models(opencode_bin: str, ttl: float = MODEL_CACHE_TTL) -> list[str]:
    """枚举当前可用的免费模型（`opencode models` 输出里名字含 free 的项）。

    名单由 CLI 实时给出，因此免费模型增删/改名都不会导致配置失效。
    """
    now = time.monotonic()
    hit = _MODEL_CACHE.get(opencode_bin)
    if hit and now - hit[0] < ttl:
        return list(hit[1])
    try:
        proc = subprocess.run([opencode_bin, "models"], capture_output=True, text=True,
                              timeout=90, env=_clean_env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.warning("list models failed: %s: %s", type(exc).__name__, exc)
        return []
    found: list[str] = []
    for line in ((proc.stdout or "") + "\n" + (proc.stderr or "")).splitlines():
        item = line.strip()
        if not item or "/" in item and item.startswith(("http", "Error")):
            continue
        if "/" not in item or any(ch.isspace() for ch in item):
            continue
        if any(h in item.lower() for h in FREE_MODEL_HINTS) and item not in found:
            found.append(item)
    _MODEL_CACHE[opencode_bin] = (now, found)
    log.info("free model candidates: %s", ", ".join(found) or "(none)")
    return list(found)


def _model_state_path(cfg: "Config") -> Path:
    return cfg.log_dir / "model.state"


def read_last_model(cfg: "Config") -> str:
    try:
        return _model_state_path(cfg).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def write_last_model(cfg: "Config", model: str) -> None:
    try:
        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        _model_state_path(cfg).write_text(model + "\n", encoding="utf-8")
    except OSError as exc:
        log.warning("write model state failed: %s", exc)


def model_plan(cfg: "Config") -> list[str]:
    """本次任务要尝试的模型序列。

    - 显式配置（非 auto）→ 只用它；
    - auto/空 → 实时拉取当前可用免费清单（ttl=0 不走缓存），按
      `OPENCODE_MODEL_PRIORITY` 质量优先序排前，其余按 CLI 返回序兑底；
      历史粘性（model.state）不再参与排序，仅作观测记录；
    - 一个候选都发现不了 → [""]（不传 --model，退回 CLI 默认模型）。
    """
    configured = (cfg.model or "").strip()
    if configured and configured != MODEL_AUTO:
        return [configured]
    if not configured:
        return [""]
    free = list_free_models(cfg.opencode_bin, ttl=0.0)   # 实时清单，不用缓存
    ordered: list[str] = []
    for m in cfg.model_priority:               # 质量优先序（不在可用清单/已下架的自动跳过）
        if m in free and m not in ordered:
            ordered.append(m)
    for m in free:                              # 未列入优先序的按 CLI 原序兑底
        if m not in ordered:
            ordered.append(m)
    return ordered[:max(1, cfg.model_max_tries)] or [""]


def _run_once(cfg: "Config", prompt: str, workdir: Path, title_tag: str,
              log_tag: str, model: str) -> "RunResult":
    run_log = RunLog(cfg.log_dir, log_tag)
    cmd = [cfg.opencode_bin, "run", "--session", cfg.session_id,
           "--title", f"feishu-{title_tag}"]
    if model:
        cmd += ["--model", model]
    cmd.append(prompt)
    run_log.write(f"[model] {model or '(CLI 默认)'}\n")
    log.info("headless run start dir=%s tag=%s model=%s", workdir, log_tag, model or "(default)")
    try:
        proc = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True,
                              timeout=RUN_TIMEOUT, env=_clean_env())
        run_log.write("$ " + " ".join(cmd[:-1]) + " <prompt>\n\n--- stdout ---\n" + (proc.stdout or ""))
        run_log.write("\n--- stderr ---\n" + (proc.stderr or ""))
        ok = proc.returncode == 0
        summary = (proc.stdout or "").strip() or (proc.stderr or "").strip()
    except subprocess.TimeoutExpired as exc:
        run_log.write(f"[timeout] > {RUN_TIMEOUT}s，已终止\n")
        run_log.write(str(exc.stdout or "") + "\n" + str(exc.stderr or ""))
        ok, summary = False, f"执行超时（>{RUN_TIMEOUT}s）"
    except OSError as exc:
        run_log.write(f"[oserror] {type(exc).__name__}: {exc}\n")
        ok, summary = False, f"启动失败：{type(exc).__name__}"
    finally:
        run_log.close()
    log.info("headless run end ok=%s log=%s", ok, run_log.path)
    return RunResult(ok=ok, summary=summary, log_path=run_log.path)


# ------------------------------------------------------------ opencode runner
def run_opencode(cfg: Config, prompt: str, workdir: Path, tag: str) -> RunResult:
    """按模型计划执行；当前模型因额度/不可用失败时自动换下一个候选。"""
    plan = model_plan(cfg)
    result = None
    for idx, model in enumerate(plan):
        suffix = "" if idx == 0 else f"-r{idx + 1}"
        result = _run_once(cfg, prompt, workdir, tag, f"{tag}{suffix}", model)
        if result.ok:
            if model:
                write_last_model(cfg, model)
            return result
        if not _is_quota_error(result.summary or "") or idx == len(plan) - 1:
            if _is_quota_error(result.summary or "") and idx == len(plan) - 1:
                # 候选全废：清缓存，下一条消息重新枚举（免费名单可能已变）
                _MODEL_CACHE.pop(cfg.opencode_bin, None)
            return result
        log.warning("model %s 不可用，换下一个候选（%d/%d）", model or "(默认)", idx + 1, len(plan))
    assert result is not None
    return result



# ---------------------------------------------------------------------- main
def make_lark_client(cfg: Config):
    import lark_oapi as lark
    return lark.Client.builder().app_id(cfg.app_id).app_secret(cfg.app_secret).build()


def make_reply(client) -> ReplyFn:
    from lark_oapi.api.im.v1 import ReplyMessageRequest, ReplyMessageRequestBody

    def reply_to(message_id: str):
        def _send(text: str) -> None:
            for i in range(0, len(text), 3500):
                body = (ReplyMessageRequestBody.builder().msg_type("text")
                        .content(json.dumps({"text": text[i:i + 3500]}, ensure_ascii=False)).build())
                resp = client.im.v1.message.reply(
                    ReplyMessageRequest.builder().message_id(message_id).request_body(body).build())
                if not resp.success():
                    log.error("reply failed: code=%s msg=%s", resp.code, resp.msg)
                    return
        return _send
    return reply_to


def main() -> int:
    load_env_file(CFG_FILE)
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    setup_logging(cfg.log_dir)
    import lark_oapi as lark
    from lark_oapi.api.im.v1 import P2ImMessageReceiveV1

    try:
        bot_open_id = fetch_bot_open_id(cfg)
    except Exception as exc:  # noqa: BLE001 - 启动期凭据/网络失败必须显式退出
        log.error("启动失败：%s: %s", type(exc).__name__, exc)
        return 3
    client = make_lark_client(cfg)
    reply_factory = make_reply(client)
    runner = (lambda prompt, workdir, tag: dry_run(cfg, prompt, workdir, tag)) if cfg.dry_run else (
        lambda prompt, workdir, tag: run_opencode(cfg, prompt, workdir, tag))
    relay = Relay(cfg, bot_open_id,
                  runner=runner,
                  deliver=lambda sender, text: deliver_to_inbox(cfg, sender, text))
    pool = ThreadPoolExecutor(max_workers=4)

    handler = make_dispatcher(lark, relay, reply_factory, pool)
    log.info("relay starting app_id=%s… (secret not logged)", cfg.app_id[:8])
    lark.ws.Client(cfg.app_id, cfg.app_secret, event_handler=handler,
                   domain=cfg.base_url, log_level=lark.LogLevel.INFO).start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
