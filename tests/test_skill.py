"""协作技能文档的结构性检查：不依赖模型，只防"文档漂移 / 误提交真实标识"。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "skills" / "agent-workflow-collab"
SKILL_MD = SKILL_DIR / "SKILL.md"
SKILL_REL = "skills/agent-workflow-collab/SKILL.md"
KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _frontmatter(text: str) -> dict[str, str]:
    assert text.startswith("---\n"), "SKILL.md 必须以 frontmatter 开头"
    head = text.split("\n---\n", 1)[0].removeprefix("---\n")
    out: dict[str, str] = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        out[key.strip()] = value.strip()
    return out


def test_frontmatter_name_matches_directory():
    fm = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
    assert fm["name"] == SKILL_DIR.name
    assert KEBAB.match(fm["name"]) and len(fm["name"]) <= 64
    assert fm["description"]


def test_skill_links_every_reference_and_example():
    text = SKILL_MD.read_text(encoding="utf-8")
    for f in sorted((SKILL_DIR / "references").glob("*.md")) + sorted((SKILL_DIR / "examples").glob("*.md")):
        rel = f.relative_to(SKILL_DIR).as_posix()
        assert rel in text, f"SKILL.md 未引用 {rel}"


def test_skill_has_fail_closed_and_four_steps():
    text = SKILL_MD.read_text(encoding="utf-8")
    assert "fail-closed" in text
    for marker in ("① 收", "② 执行", "③ 回执", "④ 知会"):
        assert marker in text


def test_skill_does_not_restate_red_lines():
    """红线只有一个来源（preamble / AGENTS.md），技能里不得出现副本。"""
    text = SKILL_MD.read_text(encoding="utf-8") + (SKILL_DIR / "references" / "env-exec.md").read_text(encoding="utf-8")
    assert "git add -A" not in text.replace("禁 `git add -A`", "")


def test_preamble_example_points_to_skill_with_escape_and_fail_closed():
    pre = (ROOT / "preamble.example.txt").read_text(encoding="utf-8")
    assert SKILL_REL in pre
    assert "mode=plain" in pre
    assert "blocker" in pre
    assert (ROOT / SKILL_REL).is_file()


def test_no_real_identifiers_committed():
    pattern = re.compile(r"\bou_(?!x+\b)[0-9a-zA-Z]{16,}|\boc_(?!x+\b)[0-9a-f]{16,}|\bcli_(?!x+\b)[0-9a-f]{12,}|/home/\w+")
    files = list(SKILL_DIR.rglob("*.md")) + [ROOT / "docs" / "agents-md-slim.example.md", ROOT / "preamble.example.txt"]
    for f in files:
        assert not pattern.search(f.read_text(encoding="utf-8")), f"{f.name} 含疑似真实标识 / 本机路径"
