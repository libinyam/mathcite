"""Smoke-test an installed mathcite, the way a user gets it: from the wheel, over MCP stdio.

Run it with the Python of a fresh virtual environment that has the wheel installed:

    python -m pip wheel --no-deps -w dist .
    python -m venv /tmp/smoke && /tmp/smoke/bin/pip install dist/mathcite-*.whl
    /tmp/smoke/bin/python -I scripts/smoke_wheel.py

It checks what the tests on the source tree cannot: that the wheel carries what
the package reads at run time (the AI-results catalog) and leaves out fixtures
and tests; that the installed server speaks MCP over stdio; that the
`mathcite` and `mathcite-mcp` commands point at the right functions; and that
the version the package reports is the one it was built with. It needs no
network and writes no cache.

The server is started as `python -m mathcite.mcp_server`, as the README tells
Claude Code users, and not through the `mathcite-mcp` launcher: on Windows that
launcher is an unsigned .exe, which application control (Smart App Control)
may refuse to run.
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

import mathcite

TOOLS = {
    "search_theorems", "get_card", "verify_source", "find_formal", "search_forums", "search_ai_results",
    "search_lean", "list_upstreams",
}


def check(ok: bool, what: str) -> None:
    if not ok:
        raise SystemExit(f"FAIL: {what}")
    print(f"ok: {what}")


def check_files(package: Path) -> None:
    check(package.parent.name == "site-packages", f"mathcite is imported from an installed wheel ({package})")
    check((package / "ai_results" / "catalog.json").is_file(), "the AI-results catalog is in the wheel")
    shipped_tests = [
        p.relative_to(package)
        for p in package.rglob("*")
        if p.name == "fixtures" or p.name.startswith("test_")
    ]
    detail = f": {shipped_tests}" if shipped_tests else ""
    check(not shipped_tests, f"fixtures and tests are left out of the wheel{detail}")
    licenses = {p.name for p in importlib.metadata.files("mathcite") or () if "licenses" in p.parts}
    check({"LICENSE", "THIRD_PARTY_NOTICES.md"} <= licenses, "the license and third-party notices are in the wheel")
    built = importlib.metadata.version("mathcite")
    check(built == mathcite.__version__, f"version {built} from pyproject.toml matches mathcite.__version__")


def check_commands() -> None:
    commands = {
        ep.name: ep
        for ep in importlib.metadata.entry_points(group="console_scripts")
        if ep.dist and ep.dist.name == "mathcite"
    }
    for name, target in (("mathcite", "mathcite.cli:main"), ("mathcite-mcp", "mathcite.mcp_server:main")):
        ep = commands.get(name)
        check(ep is not None and ep.value == target and callable(ep.load()), f"the {name} command runs {target}")


async def check_server() -> None:
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mathcite.mcp_server"],
        env={
            "MATHCITE_CACHE": "off",
            # Hexagon is the one upstream search_ai_results calls over HTTP. A proxy on a
            # closed local port makes that call fail at once, so the check stays offline
            # and the packaged catalog has to answer on its own.
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "HTTP_PROXY": "http://127.0.0.1:9",
        },
    )
    async with Client(server, read_timeout_seconds=60) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        diff = f": differs in {sorted(tools ^ TOOLS)}" if tools != TOOLS else ""
        check(tools == TOOLS, f"the server lists its {len(TOOLS)} tools over stdio{diff}")

        result = await client.call_tool("search_ai_results", {"query": "Hirsch conjecture", "limit": 3})
        out = "\n".join(block.text for block in result.content if block.type == "text")
        found = not result.is_error and "ai_results ok (" in out and "ai_results ok (0 results" not in out
        check(found, "search_ai_results answers from the packaged catalog")
        check("hexagon ok" not in out, "the check made no network call (Hexagon is reported as failed)")

        result = await client.call_tool("get_card", {"card_id": "arxiv:0000.00000v1#thm-1"})
        check(result.is_error, "get_card on an unknown id comes back as a tool error")


def main() -> None:
    check_files(Path(mathcite.__file__).parent)
    check_commands()
    asyncio.run(check_server())
    print("smoke test passed")


if __name__ == "__main__":
    main()
