"""One result an adapter cannot read costs that result, not the upstream's whole answer (#39)."""

import asyncio
import copy
import dataclasses
from datetime import UTC, datetime

import pytest

from mathcite.adapters import ADAPTERS, THEOREMSEARCH, Query, run_adapter
from mathcite.cache import RESPONSE_MAX_AGE, Cache
from mathcite.http import HttpResponse
from mathcite.render import render_upstreams
from mathcite.schema import UpstreamState
from mathcite.testing import load_fixture

AT = datetime(2026, 12, 18, tzinfo=UTC)
AI_QUERY = Query(text="Riemann zeta function zeros", limit=3)


def without(*keys, inside=None):
    def damage(item):
        for key in keys:
            del (item[inside] if inside else item)[key]

    return damage


def null(key):
    def damage(item):
        item[key] = None

    return damage


# For each adapter: what goes wrong with one of its results, and how the status puts it.
DAMAGE = {
    "theoremsearch": (null("body"), "statement_latex: Input should be a valid string"),
    "leansearch": (without("type", inside="result"), "KeyError: 'type'"),
    "theoremgraph": (without("body"), "KeyError: 'body'"),
    "loogle": (without("type"), "KeyError: 'type'"),
    "mathoverflow": (without("link"), "KeyError: 'link'"),
    "math-se": (without("link"), "KeyError: 'link'"),
    "ai_results": (without("license"), "KeyError: 'license'"),
    "hexagon": (without("id", "identifier"), "ValueError: a work without an id"),
}


def happy_body(adapter):
    if adapter.local_search is not None:
        return copy.deepcopy(adapter.local_search(AI_QUERY).body)
    return copy.deepcopy(load_fixture(adapter, "happy").calls[0]["res"]["body"])


class Answers:
    """A transport that always gives this body."""

    def __init__(self, body) -> None:
        self.body = body

    async def send(self, adapter, request):
        return HttpResponse(200, self.body, AT)


def ask(adapter, body, cache=None):
    if adapter.local_search is not None:
        adapter = dataclasses.replace(adapter, local_search=lambda query: HttpResponse(200, body, AT))
    return asyncio.run(run_adapter(adapter, AI_QUERY, Answers(body), cache))


def test_every_adapter_is_covered_here():
    assert set(DAMAGE) == set(ADAPTERS)


@pytest.mark.parametrize("name", DAMAGE)
def test_a_result_that_cannot_be_read_is_left_out_and_counted(name):
    adapter = ADAPTERS[name]
    damage, problem = DAMAGE[name]
    body = happy_body(adapter)
    good = ask(adapter, body).records
    assert good
    broken = copy.deepcopy(adapter.items(body)[0])
    damage(broken)
    adapter.items(body).insert(0, broken)

    result = ask(adapter, body)

    assert result.records == good
    assert result.status.state == UpstreamState.ok
    assert result.status.results == len(good)
    said = f"1 more left out, not in the expected format ({problem})"
    remark = result.status.detail.removeprefix(said)  # what the answer says besides, as Loogle's total
    assert result.status.detail.startswith(said) and (adapter.read_remark is not None or not remark)


@pytest.mark.parametrize("name", DAMAGE)
def test_an_answer_with_nothing_readable_is_a_failure(name):
    adapter = ADAPTERS[name]
    damage, problem = DAMAGE[name]
    body = happy_body(adapter)
    for item in adapter.items(body):
        damage(item)

    result = ask(adapter, body)

    assert result.records == []
    assert result.status.state == UpstreamState.error
    assert result.status.detail == f"unexpected response shape ({problem})"


def test_the_upstreams_line_says_so():
    body = happy_body(THEOREMSEARCH)
    body["theorems"][0]["body"] = None

    line = render_upstreams([ask(THEOREMSEARCH, body).status])

    assert line.startswith("upstreams: theoremsearch ok (2 results, ")
    assert line.endswith(
        "; 1 more left out, not in the expected format (statement_latex: Input should be a valid string))"
    )


def test_a_cached_answer_still_says_what_is_left_out(tmp_path):
    clock = [AT]
    cache = Cache(tmp_path / "cache.sqlite3", now=lambda: clock[0])
    body = happy_body(THEOREMSEARCH)
    body["theorems"][0]["body"] = None
    said = ask(THEOREMSEARCH, body, cache).status.detail

    reused = ask(THEOREMSEARCH, body, cache)
    assert reused.status.cached_at == AT
    assert (reused.status.state, reused.status.detail) == (UpstreamState.ok, said)

    # An expired answer, shown because the upstream now fails: the failure first, then what is left out.
    clock[0] = AT + RESPONSE_MAX_AGE
    fallback = ask(THEOREMSEARCH, {"unexpected": "shape"}, cache)
    assert fallback.status.state == UpstreamState.error
    assert len(fallback.records) == 2
    assert fallback.status.detail == f"unexpected response shape (KeyError: 'theorems'); {said}"
