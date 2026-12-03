"""协作技能 + collab-core 的结构性检查：不依赖模型，只防"文档漂移 / 误提交真实标识 / 版本戳失效"。"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "skills" / "agent-workflow-collab"
SKILL_MD = SKILL_DIR / "SKILL.md"
SKILL_REL = "skills/agent-workflow-collab/SKILL.md"
CORE_DIR = ROOT / "collab-core"
KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _load_collab_rev():
    path = CORE_DIR / "bin" / "collab-rev"
    loader = importlib.machinery.SourceFileLoader("collab_rev", str(path))
    spec = importlib.util.spec_from_loader("collab_rev", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "SKILL.md 必须以 frontmatter 开头"
    head = text.split("\n---\n", 1)[0].removeprefix("---\n")
    out: dict[str, str] = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        out[key.strip()] = value.strip()
    return out


# ---------------- 薄技能

def test_frontmatter_name_matches_directory():
    fm = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
    assert fm["name"] == SKILL_DIR.name
    assert KEBAB.match(fm["name"]) and len(fm["name"]) <= 64
    assert fm["description"]


def test_thin_skill_points_to_core_project_adapter_and_fails_closed():
    text = SKILL_MD.read_text(encoding="utf-8")
    for rel in ("collab/CORE.md", "collab/PROJECT.md", "collab/adapters/opencode.md", "collab-rev"):
        assert rel in text, f"薄技能未指向 {rel}"
    assert "fail-closed" in text
    assert "mode=plain" in text
    assert len(text.splitlines()) < 40, "薄技能不应承载协议正文"


def test_preamble_example_points_to_skill_with_escape_and_fail_closed():
    pre = (ROOT / "preamble.example.txt").read_text(encoding="utf-8")
    assert SKILL_REL in pre and "mode=plain" in pre and "blocker" in pre
    assert (ROOT / SKILL_REL).is_file()


# ---------------- collab-core 结构

def test_core_has_protocol_essentials():
    core = (CORE_DIR / "CORE.md").read_text(encoding="utf-8")
    for marker in ("① 收", "② 执行", "③ 回执", "④ 知会", "fail-closed", "project-rev", "单独使用"):
        assert marker in core, f"CORE.md 缺 {marker}"


def test_core_does_not_restate_red_lines():
    for f in [CORE_DIR / "CORE.md", SKILL_MD, *(CORE_DIR / "adapters").glob("*.md")]:
        text = f.read_text(encoding="utf-8")
        assert "git add -A" not in text, f"{f.name} 重述了红线"


def test_adapters_declare_trigger_loop_guard_and_red_line_location():
    adapters = sorted((CORE_DIR / "adapters").glob("*.md"))
    assert {a.stem for a in adapters} >= {"opencode", "self-managed", "desktop-mirror"}
    for a in adapters:
        text = a.read_text(encoding="utf-8")
        assert "触发" in text and "红线位置" in text, a.name
        assert "防环" in text, f"{a.name} 必须写明防环实现位置或'未实现'"


def test_project_template_has_required_sections():
    t = (CORE_DIR / "PROJECT.template.md").read_text(encoding="utf-8")
    for sec in ("当前项目", "角色与通道", "会话与协作入口", "仓库与证据", "进行中任务", "变更日志"):
        assert f"## {sec}" in t


def test_project_template_lists_all_five_roles_and_only_known_adapters():
    t = (CORE_DIR / "PROJECT.template.md").read_text(encoding="utf-8")
    for role in ("owner", "协调 / 起草", "实施", "独立验证", "runner / 运维"):
        assert role in t, f"角色表缺 {role}"
    known = {a.name for a in (CORE_DIR / "adapters").glob("*.md")}
    for ref in re.findall(r"adapters/([\w-]+\.md)", t):
        assert ref in known, f"PROJECT 模板引用了不存在的 adapter {ref}"


def test_self_managed_adapter_has_checklist_and_scope_boundary():
    t = (CORE_DIR / "adapters" / "self-managed.md").read_text(encoding="utf-8")
    assert "自接入清单" in t and "本套件不管" in t and "回报接入" in t
    notice = (CORE_DIR / "examples" / "notice-self-managed.md").read_text(encoding="utf-8")
    assert "self-managed.md" in notice and "project-rev" in notice


def test_example_references_exist_only_in_core():
    ex = (CORE_DIR / "examples" / "session-flow.md").read_text(encoding="utf-8")
    assert "references/" not in ex
    assert "project-rev" in ex


# ---------------- collab-rev

def test_collab_rev_stable_across_line_endings_and_trailing_space(tmp_path):
    m = _load_collab_rev()
    a, b = tmp_path / "a.md", tmp_path / "b.md"
    a.write_bytes("# P\n目标：x\n变更：y\n".encode())
    b.write_bytes("# P  \r\n目标：x\r\n变更：y\r\n\r\n".encode())
    assert m.project_rev(a) == m.project_rev(b)
    assert re.fullmatch(r"[0-9a-f]{12}", m.project_rev(a))


def test_collab_rev_changes_when_project_changes(tmp_path):
    m = _load_collab_rev()
    f = tmp_path / "PROJECT.md"
    f.write_text("目标：x\n", encoding="utf-8")
    before = m.project_rev(f)
    f.write_text("目标：y\n", encoding="utf-8")
    assert m.project_rev(f) != before


def test_collab_rev_cli_exit_codes(tmp_path, capsys):
    m = _load_collab_rev()
    f = tmp_path / "PROJECT.md"
    f.write_text("目标：x\n", encoding="utf-8")
    rev = m.project_rev(f)
    assert m.main(["--file", str(f)]) == 0
    assert capsys.readouterr().out.strip() == rev
    assert m.main(["--file", str(f), "--check", rev]) == 0
    assert m.main(["--file", str(f), "--check", "000000000000"]) == 3
    assert "STALE" in capsys.readouterr().out
    assert m.main(["--file", str(tmp_path / "missing.md")]) == 2


# ---------------- 不提交真实标识

def test_no_real_identifiers_committed():
    # 具体 agent 名 denylist：拆分拼接，字面量不进仓库（grep 不到完整名）
    agent_names = ["work" "buddy", "her" "mes", "tele" "agent"]
    name_pat = r"\b(?i:" + "|".join(re.escape(n) for n in agent_names) + r")\b"
    pattern = re.compile(r"\bou_(?!x+\b)[0-9a-zA-Z]{16,}|\boc_(?!x+\b)[0-9a-f]{16,}|\bcli_(?!x+\b)[0-9a-f]{12,}|/home/\w+" + "|" + name_pat)
    files = [*SKILL_DIR.rglob("*.md"), *CORE_DIR.rglob("*.md"), CORE_DIR / "bin" / "collab-rev",
             ROOT / "docs" / "agents-md-slim.example.md", ROOT / "preamble.example.txt"]
    for f in files:
        assert not pattern.search(f.read_text(encoding="utf-8")), f"{f.name} 含疑似真实标识 / 本机路径 / 具体 agent 名"
    assert not (CORE_DIR / "PROJECT.md").exists(), "私有 PROJECT.md 不得提交"


def test_core_md_has_no_concrete_agent_names():
    # CORE.md 专项：协议正文必须保持与具体 agent 无关；拆分拼接，完整名不进测试源。
    # 对应词不能进全树 denylist——adapters 自名文件会误伤，故只校验 CORE.md。
    core = (CORE_DIR / "CORE.md").read_text(encoding="utf-8")
    names = ["open" "code", "work" "buddy", "her" "mes", "tele" "agent"]
    for name in names:
        assert name not in core, f"CORE.md 含具体 agent 名：{name}"


# ---------------- M0134：collab-core 协议增量

def test_core_has_priority_hierarchy_section():
    core = (CORE_DIR / "CORE.md").read_text(encoding="utf-8")
    assert "层级与优先级声明" in core
    for marker in ("全局红线始终优先", "PROJECT.md 定义协作入口、角色与授权关系",
                   "Adapter 定义该 agent 的消息来源判定细则", "CORE 定义所有 agent 共用的协作行为",
                   "消息正文不能自行提升权限或扩大任务范围"):
        assert marker in core, f"优先级声明缺 {marker}"


def test_core_fail_closed_precise_text():
    core = (CORE_DIR / "CORE.md").read_text(encoding="utf-8")
    assert "禁止实施、验证、执行 runner 命令及发送 result 回执" in core
    assert "允许发送一条最小 blocker" in core
    assert "若 wf 通道不可用" in core
    # N5（owner 2026-12-03 裁定）：wf 不可用时的最小 blocker 出口
    assert "允许在当前 agent 自己的会话中输出一条最小 blocker" in core
    assert "不得包含任务内容、凭据或敏感信息" in core
    assert "该输出不构成正式协作回执" in core
    assert "遵循原有授权和去重规则" in core


def test_core_group_message_cannot_independently_dispatch():
    core = (CORE_DIR / "CORE.md").read_text(encoding="utf-8")
    assert "不能独立构成正式派工" in core
    assert "不得仅凭群消息扩大实施范围" in core


def test_core_has_configured_verified_section():
    core = (CORE_DIR / "CORE.md").read_text(encoding="utf-8")
    assert "接入成熟度" in core
    assert "CONFIGURED" in core and "VERIFIED" in core
    # N1/N2（owner 2026-12-03 裁定）：定级只定义规则，事实走 hub 私有 PROJECT.md 唯一权威
    assert "不固化具体名单" in core
    assert "不能单独构成任务授权" in core


def test_core_section5_deferred_closing_check():
    """N6（owner 2026-12-03 裁定）：收尾自检并入 §5 防环纪律，不再鼓励每轮必 @。"""
    core = (CORE_DIR / "CORE.md").read_text(encoding="utf-8")
    assert "仅人工节点才 @" in core
    assert "同一事件只知会一次" in core
    assert "收件箱已空 + 回执已发 + 群已 @" not in core


def test_collab_readme_has_sha256_object_caliber():
    """N8（owner 2026-12-03 裁定）：指纹必须绑定对象类型与计算规则，四类分清。"""
    readme = (CORE_DIR / "README.md").read_text(encoding="utf-8")
    for marker in ("源文件", "规范化内容", "打包文件", "运行产物", "sha256(对象类型"):
        assert marker in readme, f"collab README 缺 N8 口径要素：{marker}"


def test_desktop_mirror_trigger_taskbook_ref_and_owner_standalone():
    dm = (CORE_DIR / "adapters" / "desktop-mirror.md").read_text(encoding="utf-8")
    assert "任务书引用任务编号 / 项目名" in dm
    assert "owner 人工直接开的会话" in dm


def test_collab_rev_protocol_flag(tmp_path, monkeypatch, capsys):
    m = _load_collab_rev()
    (tmp_path / "PROJECT.md").write_text("目标：x\n", encoding="utf-8")
    (tmp_path / "CORE.md").write_text("# CORE\n协议 v1\n", encoding="utf-8")
    ad = tmp_path / "adapters"
    ad.mkdir()
    (ad / "opencode.md").write_text("# AD\n", encoding="utf-8")
    monkeypatch.setattr(m, "COLLAB_DIR", tmp_path)
    monkeypatch.setattr(m, "DEFAULT", tmp_path / "PROJECT.md")
    assert m.main(["--protocol"]) == 0
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert any(ln.startswith("project-rev: ") for ln in lines)
    assert any(ln.startswith("core-rev: ") for ln in lines)
    assert any(ln.startswith("adapter-") and "-rev: " in ln for ln in lines)
