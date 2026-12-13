"""The ways to start the server that the README, .mcp.json and the skill give agree with each other.

That the command itself works is checked by hand (uvx from GitHub, cold and warm, 2026-12-09)
and, for the installed package started as `python -m mathcite.mcp_server`, by
scripts/smoke_wheel.py in CI.
"""

import json
import shlex
from pathlib import Path

ROOT = Path(__file__).parents[1]
# `python -m`, not the `mathcite-mcp` launcher: on Windows that is an unsigned .exe, which
# Smart App Control refuses to run.
UVX = ["uvx", "--from", "git+https://github.com/libinyam/mathcite", "python", "-m", "mathcite.mcp_server"]


def test_mcp_json_starts_the_server_through_uvx():
    servers = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]

    assert list(servers) == ["mathcite"]
    assert servers["mathcite"]["type"] == "stdio"
    assert [servers["mathcite"]["command"], *servers["mathcite"]["args"]] == UVX


def test_the_readme_and_the_skill_give_the_same_command():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    skill = (ROOT / "skills" / "mathcite" / "SKILL.md").read_text(encoding="utf-8")

    for text in (readme, skill):
        assert f"claude mcp add --scope user mathcite -- {shlex.join(UVX)}\n" in text
        assert f"codex mcp add mathcite -- {shlex.join(UVX)}\n" in text
    # The CLI and the warm-up line use the same source.
    assert f"{shlex.join(UVX[:4])} -m mathcite search" in readme
    assert f"{shlex.join(UVX[:4])} -m mathcite upstreams" in readme
