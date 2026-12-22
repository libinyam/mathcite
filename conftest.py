import os

import pytest

from mathcite.testing import watching_outages

pytest_plugins = ["pytester"]

OUTAGES = pytest.StashKey[list[str]]()
DOWN = pytest.StashKey[list[str]]()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("MATHCITE_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="calls the real upstream; set MATHCITE_LIVE=1")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item):
    if "live" not in item.keywords:
        return (yield)
    with watching_outages() as seen:
        item.stash[OUTAGES] = seen
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):
    """A live test that failed because its upstream was down is skipped, not failed:
    the drift check is red only when a response changed shape (or a limit changed)."""
    report: pytest.TestReport = yield
    seen = item.stash.get(OUTAGES, [])
    if report.when == "call" and report.failed and seen:
        _, line, _ = item.location
        reason = "upstream down, not drift: " + "; ".join(dict.fromkeys(seen))
        report.outcome = "skipped"
        report.longrepr = (str(item.path), (line or 0) + 1, f"Skipped: {reason}")
        item.config.stash.setdefault(DOWN, []).append(f"{item.nodeid}: {reason}")
    return report


def pytest_terminal_summary(terminalreporter, config: pytest.Config) -> None:
    """On GitHub, a skipped outage still shows on the run's page, as a warning."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        for line in config.stash.get(DOWN, []):
            terminalreporter.write_line(f"::warning title=upstream down::{line}")
