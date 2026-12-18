import asyncio
from datetime import UTC, datetime

import pytest

from mathcite.adapters.base import Query, RateLimit, run_adapter
from mathcite.adapters.loogle.adapter import ADAPTER
from mathcite.cache import Cache
from mathcite.http import HttpResponse
from mathcite.schema import Kind, SourceType, UpstreamState
from mathcite.testing import live, load_fixture, replay

AT = datetime(2026, 12, 18, tzinfo=UTC)
HAPPY = load_fixture(ADAPTER, "happy")


class Stub:
    """Answers with `status` and `body`, and keeps what it was asked."""

    def __init__(self, body, status=200):
        self.body, self.status, self.asked = body, status, []

    async def send(self, adapter, request):
        self.asked.append((request.url, request.params, adapter.rate_limit))
        return HttpResponse(self.status, self.body, AT)


def test_happy_maps_mathlib_declarations():
    result = replay(ADAPTER, "happy")

    assert result.status.state == UpstreamState.ok
    assert [r.upstream_id for r in result.records] == [
        "Real.sin_two_pi",
        "Real.sin_add_two_pi",
        "Real.sin_sub_two_pi",
    ]
    first = result.records[0]
    assert first.kind == Kind.other  # Loogle does not say, so neither do we
    assert first.statement_latex == "Real.sin_two_pi : Real.sin (2 * Real.pi) = 0"
    assert first.statement_text is None
    assert first.source.type == SourceType.lean
    assert first.source.id == "mathlib4/Real.sin_two_pi"
    assert first.source.url is not None and first.source.url.endswith(".html#Real.sin_two_pi")
    assert first.license.spdx == "Apache-2.0"


def test_only_the_number_asked_for_is_kept_and_the_total_is_said():
    body = HAPPY.calls[0]["res"]["body"]
    assert len(body["hits"]) == body["count"] == 10  # it cannot be told how many to send

    result = replay(ADAPTER, "happy")

    assert len(result.records) == 3
    assert result.status.detail == "10 match in all"


def test_lean_s_own_declarations_are_not_called_mathlib_s():
    [first, _] = replay(ADAPTER, "core").records

    assert first.source.id.startswith("Init/")
    assert first.statement_text is not None  # the docstring


def test_an_unusable_pattern_is_an_answer_with_the_reason():
    result = replay(ADAPTER, "not-a-pattern")

    assert result.records == []
    assert result.status.state == UpstreamState.ok  # Loogle works; the pattern does not
    detail = result.status.detail
    assert detail is not None
    assert detail.startswith("it could not use the pattern: Unknown identifier `a`; it suggests: ")
    assert detail.count(" | ") == 2 and "_private" not in detail


def test_a_crash_of_its_backend_is_a_failure_though_it_comes_with_http_200(tmp_path):
    # As server.py writes it; not seen live.
    crash = {"error": "The backend process died with code 1. Restarting..."}
    cache = Cache(tmp_path / "cache.sqlite3")
    query = Query(**HAPPY.query)

    for _ in range(2):  # and it is not kept as the answer to this pattern
        transport = Stub(crash)
        result = asyncio.run(run_adapter(ADAPTER, query, transport, cache))
        assert len(transport.asked) == 1
        assert result.status.state == UpstreamState.error
        assert result.status.detail is not None and result.status.detail.startswith(crash["error"])


def test_being_too_busy_is_a_failure_with_its_reason():
    busy = {"error": "Loogle is currently under load, please try again later."}  # server.py, return503

    result = asyncio.run(run_adapter(ADAPTER, Query(text="Real.sin"), Stub(busy, status=503)))

    assert result.status.state == UpstreamState.error
    assert result.status.detail == f"HTTP 503: {busy['error']}"


def test_one_s_own_loogle_is_asked_instead_without_waiting(monkeypatch, tmp_path):
    cache = Cache(tmp_path / "cache.sqlite3")
    transport = Stub(HAPPY.calls[0]["res"]["body"])
    query = Query(text="Real.sin", limit=2)

    asyncio.run(run_adapter(ADAPTER, query, transport, cache))
    monkeypatch.setenv("MATHCITE_LOOGLE_URL", "http://localhost:8088/")
    asyncio.run(run_adapter(ADAPTER, query, transport, cache))  # not answered from the public one's cache

    assert transport.asked == [
        ("https://loogle.lean-lang.org/json", {"q": "Real.sin"}, ADAPTER.rate_limit),
        ("http://localhost:8088/json", {"q": "Real.sin"}, RateLimit()),
    ]


@pytest.mark.live
def test_live_response_still_maps():
    result = live(ADAPTER, Query(text='Real.sin, "two_pi"', limit=2))

    assert result.status.state == UpstreamState.ok, result.status.detail
    assert len(result.records) == 2
    assert "left out" not in (result.status.detail or "")  # not one result left out for its format


@pytest.mark.live
def test_live_unusable_pattern_still_says_why():
    result = live(ADAPTER, Query(text="Nat.notaname", limit=2))

    assert result.status.state == UpstreamState.ok, result.status.detail
    assert "could not use the pattern" in (result.status.detail or "")
