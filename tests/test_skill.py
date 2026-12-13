"""skills/mathcite/SKILL.md keeps up with the code: the tools it names and the findings it explains.

Nothing loads the skill at run time, so without these a renamed tool or a new
kind of finding would leave agents with advice that no longer fits.
"""

import ast
import asyncio
import re
from pathlib import Path

from mathcite.adapters import ADAPTERS
from mathcite.http import ReplayTransport
from mathcite.mcp_server import build_server
from mathcite.schema import SourceType

ROOT = Path(__file__).parents[1]
SKILL = ROOT / "skills" / "mathcite" / "SKILL.md"
TEXT = SKILL.read_text(encoding="utf-8")
VERIFY = ROOT / "src" / "mathcite" / "verify"


def frontmatter() -> dict[str, str]:
    start, block, _ = TEXT.split("---\n", 2)
    assert start == "", "the frontmatter has to start on the first line"
    return dict(line.split(": ", 1) for line in block.splitlines())


def test_the_frontmatter_follows_the_agent_skills_format():
    # Limits from https://agentskills.io/specification (read 2026-12-12).
    fields = frontmatter()

    assert fields["name"] == SKILL.parent.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", fields["name"]) and len(fields["name"]) <= 64
    assert 0 < len(fields["description"]) <= 1024
    for value in fields.values():  # unquoted, so YAML would read these as a mapping or a comment
        assert ": " not in value and " #" not in value


def test_the_skill_names_every_tool_and_none_that_does_not_exist():
    tools = asyncio.run(build_server(ReplayTransport({}), None).list_tools())
    names = {tool.name for tool in tools}
    parameters = {parameter for tool in tools for parameter in tool.input_schema["properties"]}
    mentioned = set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", TEXT))  # `search_theorems`, `card_id`

    assert names - mentioned == set()
    assert mentioned - names - parameters == set()


def findings() -> set[str]:
    """How the evidence of a source check can open, e.g. 'number may be wrong', read from the code."""
    found = set()
    for path in VERIFY.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.update(re.findall(r"\A([a-z]+(?: [a-z]+)+):(?: |\Z)", node.value))
    return found


def test_the_skill_explains_every_finding_of_a_source_check():
    kinds = findings()
    assert {"number may be wrong", "type may differ", "could not check"} <= kinds  # the search works

    table = TEXT.split("| It opens with |")[1].split("\n\n")[0]
    assert {kind for kind in kinds if f"`{kind}:`" not in table} == set()
    assert "`no number on the card`" in table  # followed by the card's label, so not found above


def test_journals_and_textbooks_are_still_not_covered():
    # The skill tells agents so; this fails once an upstream covers one of them.
    assert "Journals and textbooks are not covered." in TEXT
    covered = {kind for adapter in ADAPTERS.values() for kind in adapter.covers}
    assert not covered & {SourceType.journal, SourceType.textbook}
