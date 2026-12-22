"""The drift check skips a live test whose upstream was down, and fails one whose
upstream answered in a shape we no longer read."""

import asyncio
import contextlib
from pathlib import Path

import httpx
import pytest

from mathcite.adapters.leansearch.adapter import ADAPTER
from mathcite.http import HttpRequest, LiveTransport
from mathcite.testing import watching_outages

ROOT = Path(__file__).resolve().parents[1]


def answer(handler) -> list[str]:
    async def go() -> None:
        async with LiveTransport() as transport:
            transport._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            with contextlib.suppress(httpx.HTTPError):
                await transport.send(ADAPTER, HttpRequest("GET", "https://leansearch.net/search"))

    with watching_outages() as seen:
        asyncio.run(go())
    return seen


def test_timeouts_dropped_connections_and_5xx_are_outages():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request):
        raise httpx.ConnectError("refused", request=request)

    assert answer(timeout) == [f"leansearch: no answer within {ADAPTER.timeout_s:g} s"]
    assert answer(refused) == ["leansearch: ConnectError"]
    assert answer(lambda r: httpx.Response(500, text="Internal Server Error")) == ["leansearch: HTTP 500"]


@pytest.mark.parametrize("status", [200, 404, 429])
def test_an_answer_is_not_an_outage(status):
    assert answer(lambda r: httpx.Response(status, json={})) == []


def test_watching_ends_with_the_block():
    send = LiveTransport._send
    with watching_outages():
        assert LiveTransport._send is not send
    assert LiveTransport._send is send


def run_live(pytester: pytest.Pytester, send: str) -> pytest.RunResult:
    pytester.makeconftest((ROOT / "conftest.py").read_text(encoding="utf-8"))
    pytester.makepyfile(
        f"""
        import httpx
        import pytest

        from mathcite.adapters.base import Query
        from mathcite.adapters.leansearch.adapter import ADAPTER
        from mathcite.schema import UpstreamState
        from mathcite.testing import live


        async def request(self, method, url, **kwargs):
            {send}


        @pytest.mark.live
        def test_live(monkeypatch):
            monkeypatch.setattr(httpx.AsyncClient, "request", request)
            result = live(ADAPTER, Query(text="contraction", limit=2))
            assert result.status.state == UpstreamState.ok, result.status.detail
        """
    )
    pytester.makeini("[pytest]\nmarkers =\n    live: real upstream\n")
    return pytester.runpytest_inprocess("-rs", "-p", "no:cacheprovider")


def test_a_live_test_whose_upstream_is_down_is_skipped(pytester, monkeypatch):
    monkeypatch.setenv("MATHCITE_LIVE", "1")
    result = run_live(pytester, 'raise httpx.ReadTimeout("slow")')
    result.assert_outcomes(skipped=1)
    result.stdout.fnmatch_lines(["*upstream down, not drift: leansearch: no answer within*"])


def test_a_live_test_whose_upstream_is_out_of_service_is_skipped(pytester, monkeypatch):
    monkeypatch.setenv("MATHCITE_LIVE", "1")
    result = run_live(pytester, 'return httpx.Response(500, text="Internal Server Error")')
    result.assert_outcomes(skipped=1)
    result.stdout.fnmatch_lines(["*upstream down, not drift: leansearch: HTTP 500*"])


def test_a_live_test_whose_upstream_changed_shape_still_fails(pytester, monkeypatch):
    monkeypatch.setenv("MATHCITE_LIVE", "1")
    result = run_live(pytester, 'return httpx.Response(200, json={"what": "changed"})')
    result.assert_outcomes(failed=1)
