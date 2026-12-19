"""The ways to start the server that the docs, .mcp.json, the plugin and the skill give agree with each other.

That the command itself works is checked by hand (uvx from PyPI, cold and warm, 2026-12-18)
and, for the installed package started as `python -m mathcite.mcp_server`, by
scripts/smoke_wheel.py in CI.
"""

import json
import shlex
from pathlib import Path

ROOT = Path(__file__).parents[1]
# `python -m`, not the `mathcite-mcp` launcher: on Windows that is an unsigned .exe, which
# Smart App Control refuses to run.
UVX = ["uvx", "--from", "mathcite", "python", "-m", "mathcite.mcp_server"]


def test_mcp_json_starts_the_server_through_uvx():
    servers = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]

    assert list(servers) == ["mathcite"]
    assert servers["mathcite"]["type"] == "stdio"
    assert [servers["mathcite"]["command"], *servers["mathcite"]["args"]] == UVX


def test_the_docs_and_the_skill_give_the_same_command():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    usage = (ROOT / "docs" / "usage.md").read_text(encoding="utf-8")
    skill = (ROOT / "skills" / "mathcite" / "SKILL.md").read_text(encoding="utf-8")

    for text in (usage, skill):
        assert f"claude mcp add --scope user mathcite -- {shlex.join(UVX)}\n" in text
        assert f"codex mcp add mathcite -- {shlex.join(UVX)}\n" in text
    for text in (readme, skill):
        # What to run once before that: the first start can take longer than the clients wait.
        assert f"{shlex.join(UVX[:4])} -m mathcite search" in text


def test_the_readme_installs_the_plugin_this_repository_is():
    # Both Claude Code and Codex read these two files; the plugin is the repository itself, so
    # it has the server in .mcp.json and the skill in skills/ without another copy of either.
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    [entry] = marketplace["plugins"]
    assert (entry["name"], entry["source"]) == (plugin["name"], "./")
    assert not {"mcpServers", "skills"} & plugin.keys()
    repository = plugin["repository"].removeprefix("https://github.com/")
    assert f"claude plugin install {plugin['name']} --marketplace {repository}\n" in readme
    assert f"codex plugin marketplace add {repository}\n" in readme
    assert f"codex plugin add {plugin['name']}@{marketplace['name']}\n" in readme
