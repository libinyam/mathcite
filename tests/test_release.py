"""What a release publishes agrees with itself: the version, and the name the MCP Registry checks.

The registry lists a PyPI package only when the README on PyPI names the server (server.json).
"""

import json
import re
import tomllib
from pathlib import Path

import mathcite
from mathcite import cli, mcp_server

ROOT = Path(__file__).parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
SERVER = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
PLUGIN = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))


def test_one_version_everywhere():
    versions = {PROJECT["project"]["version"], SERVER["version"], *(p["version"] for p in SERVER["packages"])}
    versions.add(PLUGIN["version"])  # clients give out a new copy of the plugin only when this changes

    assert versions == {mathcite.__version__}


def test_the_readme_names_the_server_for_the_registry():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert f"\n<!-- mcp-name: {SERVER['name']} -->\n" in readme
    assert len(SERVER["description"]) <= 100  # the registry refuses a longer one


def test_the_command_in_server_json_starts_the_server(monkeypatch):
    started = []
    monkeypatch.setattr(mcp_server, "main", lambda: started.append(True))
    [package] = SERVER["packages"]
    arguments = [argument["value"] for argument in package["packageArguments"]]

    assert PROJECT["project"]["scripts"][package["identifier"]] == "mathcite.cli:main"  # what `uvx mathcite` runs
    assert cli.main(arguments) == 0 and started


def test_links_in_the_readme_work_on_pypi():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for rule in PROJECT["tool"]["hatch"]["metadata"]["hooks"]["fancy-pypi-readme"]["substitutions"]:
        readme = re.sub(rule["pattern"], rule["replacement"], readme)
    targets = re.findall(r"\]\(([^)]+)\)", readme)

    assert "https://raw.githubusercontent.com/libinyam/mathcite/main/docs/demo.gif" in targets
    assert [t for t in targets if not t.startswith(("https://", "#"))] == []
