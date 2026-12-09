"""Build a producer's Lean proof ourselves and record the outcome in checks.json.

This is the only code that may set `ai_origin.mathcite_build` to 'passed'. It
runs `lake build` on the solution modules at the pinned commit, with the
toolchain the producer pins (elan picks it up from `lean-toolchain`), and fails
on any `sorry` outside the challenge statements. If `comparator` is on PATH and
`--comparator` is given, it also runs the producer's comparator configurations.

Needs elan, network access to fetch Mathlib, and time: run it on your own
machine, not in CI.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .ingest import HERE, Pin, checkout_commit

CHECKS_PATH = HERE / "checks.json"
_SORRY = re.compile(r"^(?P<file>[^\s:]+\.lean):\d+:\d+: (?:warning|error): declaration uses 'sorry'", re.MULTILINE)
_CHALLENGE = re.compile(r"(^|/)(Challenge|ComparatorChallenges)(/|\.lean$)")


def load_checks(path: Path = CHECKS_PATH) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))["checks"]


def save_checks(checks: list[dict[str, Any]], path: Path = CHECKS_PATH) -> None:
    text = json.dumps({"checks": checks}, ensure_ascii=False, indent=1) + "\n"
    path.write_text(text, encoding="utf-8")


def sorry_outside_challenges(build_log: str) -> list[str]:
    """Files that use sorry, other than the trusted challenge statements."""
    files = {m["file"] for m in _SORRY.finditer(build_log)}
    return sorted(f for f in files if not _CHALLENGE.search(f))


def _project_and_targets(root: Path, entry: dict[str, Any]) -> tuple[Path, list[str]]:
    """Where to run lake, and which modules to build, for one catalog entry."""
    origin = entry["ai_origin"]
    configs = [root / c for c in origin.get("checker_configs", [])]
    if configs:
        project = configs[0].parent
        while not (project / "lean-toolchain").exists() and project != root:
            project = project.parent
        targets = []
        for config in configs:
            solution = json.loads(config.read_text(encoding="utf-8")).get("solution_module")
            if solution and solution not in targets:
                targets.append(solution)
        return project, targets
    return root / origin["path"], []  # no comparator: build the package's default targets


def run_check(pin: Pin, checkout: Path, entry: dict[str, Any], comparator: bool = False) -> dict[str, Any]:
    head = checkout_commit(checkout)
    if head != pin.commit:
        raise ValueError(f"{pin.name}: checkout is at {head}, manifest pins {pin.commit}")
    if shutil.which("lake") is None:
        raise RuntimeError("lake not found: install elan first (https://github.com/leanprover/elan)")
    project, targets = _project_and_targets(checkout, entry)
    steps: list[str] = []

    def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        steps.append(" ".join(cmd))
        return subprocess.run(cmd, cwd=project, capture_output=True, text=True)

    manifest = project / "lake-manifest.json"
    if manifest.exists() and "mathlib" in manifest.read_text(encoding="utf-8"):
        run(["lake", "exe", "cache", "get"])
    build = run(["lake", "build", *targets])
    log = build.stdout + build.stderr
    sorry_files = sorry_outside_challenges(log)
    if build.returncode != 0:
        status, detail = "failed", f"lake build exited {build.returncode}: {log.strip()[-500:]}"
    elif sorry_files:
        status, detail = "failed", "sorry outside the challenge statements in: " + ", ".join(sorry_files)
    else:
        status, detail = "passed", "lake build succeeded with no sorry outside the challenge statements"
    if status == "passed" and comparator:
        if shutil.which("comparator") is None:
            detail += "; comparator not on PATH, not run"
        else:
            for config in entry["ai_origin"].get("checker_configs", []):
                result = run(["lake", "env", "comparator", str(checkout / config)])
                if "Your solution is okay!" not in result.stdout + result.stderr:
                    status, detail = "failed", f"comparator rejected {config}"
                    break
            else:
                detail += "; comparator accepted every configuration"
    toolchain = (project / "lean-toolchain").read_text(encoding="utf-8").strip()
    return {
        "repo": pin.repo,
        "commit": pin.commit,
        "path": entry["ai_origin"]["path"],
        "status": status,
        "detail": detail,
        "toolchain": toolchain,
        "commands": steps,
        "checked_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
    }
