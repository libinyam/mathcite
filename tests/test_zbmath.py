"""Where an arXiv paper was published, looked up in zbMATH Open together with the source check (#45)."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from mathcite.adapters import THEOREMSEARCH, Query
from mathcite.cache import Cache
from mathcite.http import Fixture, HttpResponse, LiveTransport, ReplayTransport
from mathcite.pipeline import search
from mathcite.pipeline.merge import build_cards
from mathcite.render import render_card, render_checked
from mathcite.schema import Card, Publication, Source, Status
from mathcite.testing import load_fixture, replay
from mathcite.verify import verify_source, zbmath

FIXTURES = Path(__file__).parents[1] / "src" / "mathcite" / "verify" / "fixtures"
CARD_ID = "arxiv:2509.14676v1#thm-2.4"


def recorded(scenario: str) -> Fixture:
    return Fixture.load(FIXTURES / f"{scenario}.json")


def paper_card(arxiv_id: str | None = None) -> Card:
    """A real card; with `arxiv_id`, as if its paper were that one."""
    card = next(c for c in build_cards(replay(THEOREMSEARCH, "happy").records) if c.card_id == CARD_ID)
    return card if arxiv_id is None else card.model_copy(
        update={"source": card.source.model_copy(update={"id": arxiv_id, "title": "Its title on arXiv"})}
    )


def look_up(scenario: str) -> Card:
    fixture = recorded(f"zbmath-{scenario}")
    card = paper_card(fixture.query["card_id"].removeprefix("arxiv:"))
    found, problem = asyncio.run(zbmath.look_up(card, ReplayTransport({"zbmath": fixture})))
    assert problem is None
    return found


def publication(card: Card) -> Publication:
    assert card.publication is not None
    return card.publication


def published_lines(card: Card) -> list[str]:
    return [line for line in render_card(1, card).splitlines() if line.startswith("- published: ")]


def test_a_journal_version_is_added_and_the_source_stays_the_arxiv_one():
    card = look_up("journal")

    [version] = publication(card).versions
    assert version.citation == "J. Geom. Anal. 19, No. 2, 452-479 (2009)."
    assert (version.year, version.doi, version.zbmath_id) == (2009, "10.1007/s12220-008-9065-4", "1200.54013")
    assert publication(card).msc == ["54E25", "51F99", "49Q20", "90B18"]
    assert publication(card).license.spdx == "CC-BY-SA-4.0"
    before = paper_card("0807.3377")
    assert (card.source, card.license, card.verification) == (before.source, before.license, before.verification)
    [mark] = [p for p in card.provenance if p.field == "publication"]
    assert (mark.upstream, mark.fetched_at) == ("zbmath", recorded("zbmath-journal").recorded_at)
    assert published_lines(card) == [
        "- published: *The geodesic problem in quasimetric spaces*, J. Geom. Anal. 19, No. 2, 452-479 (2009), "
        "doi:10.1007/s12220-008-9065-4, https://zbmath.org/5600407 "
        "(from zbMATH Open, CC-BY-SA-4.0; theorem numbers there can differ)"
    ]


def test_a_title_is_shown_only_when_it_is_not_the_one_on_arxiv():
    card = look_up("journal")
    same = card.source.model_copy(update={"title": "The geodesic problem in Quasimetric Spaces."})

    [line] = published_lines(card.model_copy(update={"source": same}))
    assert line.startswith("- published: J. Geom. Anal. 19")


def test_the_journal_version_comes_before_the_conference_versions():
    card = look_up("two-versions")

    assert [v.year for v in publication(card).versions] == [2025, 2023, 2022]
    lines = published_lines(card)
    assert len(lines) == 2 and "Int. J. Found. Comput. Sci. 36" in lines[0]
    assert "[1 more, see get_card] (from zbMATH Open" in lines[1]


def test_what_the_publisher_withholds_is_left_empty():
    card = look_up("withheld")

    [version] = publication(card).versions
    assert version.title is None
    assert version.citation == "Linear Multilinear Algebra 68 (2020)"
    assert version.doi == "10.1080/03081087.2019.1582610"
    assert "unavailable" not in card.model_dump_json()


@pytest.mark.parametrize("scenario", ["collection", "preprint", "not-listed"])
def test_a_collection_a_preprint_or_no_hit_is_no_published_version(scenario):
    card = look_up(scenario)

    assert publication(card).versions == []
    assert publication(card).msc == (["47B90", "43A25", "47D08"] if scenario == "preprint" else [])
    assert published_lines(card) == ["- published: zbMATH Open lists no published version (asked 2026-12-19)"]


def test_an_answer_about_another_paper_is_not_used():
    body = recorded("zbmath-journal").calls[0]["res"]["body"]
    answer = HttpResponse(200, body, datetime(2026, 12, 19, tzinfo=UTC))

    assert zbmath.read(answer, Source(type="arxiv", id="0807.3377")).versions
    assert zbmath.read(answer, Source(type="arxiv", id="0807.33")).versions == []


class Answers:
    """arXiv answers from its fixture, zbMATH Open with whatever the test gives it."""

    def __init__(self, zbmath_answer) -> None:
        self.arxiv = ReplayTransport({"arxiv-html": recorded("happy")})
        self.zbmath_answer = zbmath_answer

    async def send(self, adapter, request):
        if adapter.name != "zbmath":
            return await self.arxiv.send(adapter, request)
        if isinstance(self.zbmath_answer, Exception):
            raise self.zbmath_answer
        status, body = self.zbmath_answer
        return HttpResponse(status, body, datetime(2026, 12, 19, tzinfo=UTC))


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (httpx.ReadTimeout("slow"), "zbMATH Open did not answer within 25 s"),
        (httpx.ConnectError("down"), "zbMATH Open unreachable (ConnectError)"),
        ((503, "busy"), "zbMATH Open answered HTTP 503"),
        ((404, "<html>not here</html>"), "zbMATH Open's answer is not in the expected format"),
        ((404, {"detail": "Not Found"}), "zbMATH Open's answer is not in the expected format"),
        ((200, {"result": None}), "zbMATH Open's answer is not in the expected format"),
        ((200, {"result": [{}]}), "zbMATH Open's answer is not in the expected format"),
    ],
)
def test_when_zbmath_fails_the_check_stands_and_the_card_does_not_say_unpublished(tmp_path, answer, says):
    cache = Cache(tmp_path / "cache.sqlite3")
    card, outcome = asyncio.run(verify_source(paper_card(), Answers(answer), cache=cache))

    assert card.verification.source == Status.passed and outcome.lasting
    assert card.publication is None and all(p.field != "publication" for p in card.provenance)
    assert outcome.note is not None and outcome.note.startswith(says)
    assert render_checked(card, outcome.note).splitlines()[-1].startswith(f"- published: not known now: {says}")
    assert cache.stats()["responses"] == {}  # a failure is not kept


def test_what_an_earlier_look_up_found_stands_when_a_later_one_fails():
    known = look_up("journal")
    card, problem = asyncio.run(zbmath.look_up(known, Answers((503, "busy"))))

    assert problem == "zbMATH Open answered HTTP 503" and card == known
    assert "not known now" not in render_checked(card, problem)


def test_arxiv_and_zbmath_are_asked_at_the_same_time():
    class Both(Answers):
        """Neither answers before the other has been asked."""

        def __init__(self) -> None:
            super().__init__((503, ""))
            self.asked: set[str] = set()
            self.both = asyncio.Event()

        async def send(self, adapter, request):
            self.asked.add(adapter.name)
            if len(self.asked) == 2:
                self.both.set()
            await asyncio.wait_for(self.both.wait(), 5)
            return await super().send(adapter, request)

    card, _ = asyncio.run(verify_source(paper_card(), Both()))
    assert card.verification.source == Status.passed


def search_again(cache: Cache) -> dict[str, Card]:
    fixture = load_fixture(THEOREMSEARCH, "happy")
    transport = ReplayTransport({"theoremsearch": fixture})
    found = asyncio.run(search([THEOREMSEARCH], Query(**fixture.query), transport, cache))
    return {card.card_id: card for card in found.cards}


def test_what_was_found_is_kept_a_month_for_every_card_of_the_paper(tmp_path):
    clock = [recorded("zbmath-preprint").recorded_at]
    cache = Cache(tmp_path / "cache.sqlite3", now=lambda: clock[0])
    both = ReplayTransport({"arxiv-html": recorded("happy"), "zbmath": recorded("zbmath-preprint")})
    checked, _ = asyncio.run(verify_source(paper_card(), both, cache=cache))
    assert checked.publication is not None

    # A later search shows it, on the cards of this paper only.
    cards = search_again(cache)
    assert cards[CARD_ID].publication == checked.publication
    assert cards["arxiv:1703.00771v2#thm-1.1"].publication is None

    # Another check, of any card of the paper, asks arXiv alone.
    arxiv_alone = ReplayTransport({"arxiv-html": recorded("happy")})
    again, _ = asyncio.run(verify_source(paper_card(), arxiv_alone, cache=cache))
    assert again.publication == checked.publication

    clock[0] += timedelta(days=31)
    assert search_again(Cache(cache.path, now=lambda: clock[0]))[CARD_ID].publication is None


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("zbmath-*.json")), ids=lambda path: path.stem)
def test_fixtures_hold_no_reviews_summaries_or_reference_lists(path):
    for document in recorded(path.stem).calls[0]["res"]["body"]["result"] or []:
        assert not {"editorial_contributions", "references", "keywords"} & set(document)


@pytest.mark.live
def test_live_zbmath_still_reads():
    card, problem = asyncio.run(zbmath.look_up(paper_card("0807.3377"), LiveTransport()))

    assert problem is None
    assert [v.doi for v in publication(card).versions] == ["10.1007/s12220-008-9065-4"]
