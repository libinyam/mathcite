import os

import pytest


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("MATHCITE_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="calls the real upstream; set MATHCITE_LIVE=1")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
