import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mathcite.adapters import THEOREMSEARCH, Query
from mathcite.adapters.stackexchange.adapter import MATHOVERFLOW
from mathcite.cache import Cache
from mathcite.http import Fixture, LiveTransport, ReplayTransport
from mathcite.pipeline import search
from mathcite.pipeline.merge import build_cards
from mathcite.render import render_card
from mathcite.schema import Card, Status
from mathcite.testing import load_fixture, replay
from mathcite.verify import METHOD_ARXIV, card_number, verify_source
from mathcite.verify.arxiv_html import theorem_blocks, trim
from mathcite.verify.compare import from_latex, math_tokens

FIXTURES = Path(__file__).parents[1] / "src" / "mathcite" / "verify" / "fixtures"
NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)
CARD_ID = "arxiv:2509.14676v1#thm-2.4"  # CC BY 4.0: its recorded HTML is in the repository


def arxiv(scenario: str) -> ReplayTransport:
    pages = {"arxiv-html": scenario, "zbmath": "zbmath-preprint"}  # both are asked: test_zbmath.py
    return ReplayTransport({name: Fixture.load(FIXTURES / f"{page}.json") for name, page in pages.items()})


def paper_card() -> Card:
    cards = build_cards(replay(THEOREMSEARCH, "happy").records)
    return next(c for c in cards if c.card_id == CARD_ID)


def variant(**changes) -> Card:
    """The paper card with its statement or source changed, as a faulty upstream might give it."""
    card = paper_card()
    statement = changes.pop("statement", card.statement_latex)
    source = card.source.model_copy(update=changes)
    return card.model_copy(update={"statement_latex": statement, "source": source})


def check(card: Card, scenario: str = "happy"):
    return asyncio.run(verify_source(card, arxiv(scenario), now=NOW))


def test_statement_and_number_found_passes():
    card, outcome = check(paper_card())

    assert card.verification.source == Status.passed
    found = card.verification.source_check
    assert found.method == METHOD_ARXIV
    assert found.checked_at == NOW
    assert found.url == "https://arxiv.org/html/2509.14676v1#S2.Thmtheorem4"
    assert "found as Theorem 2.4" in found.evidence
    assert outcome.lasting
    # Provenance says mathcite made this field.
    [mark] = [p for p in card.provenance if p.field == "verification.source"]
    assert mark.upstream == "mathcite" and mark.fetched_at == NOW
    rendered = render_card(1, card)
    assert "- verified: source passed" in rendered
    assert found.url in rendered


def test_a_dropped_word_is_reported_not_passed():
    card, _ = check(variant(statement=paper_card().statement_latex.replace("complete ", "")))

    assert card.verification.source == Status.unverified
    evidence = card.verification.source_check.evidence
    assert evidence.startswith("statement differs: Theorem 2.4 in the arXiv HTML of 2509.14676v1 reads differently")
    assert "the original has 'complete' where the card has nothing" in evidence


def test_a_changed_formula_is_reported_not_passed():
    statement = paper_card().statement_latex.replace(r"X \rightarrow X", r"X \rightarrow Y")
    card, _ = check(variant(statement=statement))

    assert card.verification.source == Status.unverified
    evidence = card.verification.source_check.evidence
    assert evidence.startswith("formulas may differ: Theorem 2.4 in the arXiv HTML of 2509.14676v1 has the same words")
    assert r"original $f:X\rightarrow X$ vs card $f : X \rightarrow Y$" in evidence


@pytest.mark.parametrize(
    ("label", "there"),
    [
        ("Theorem 3.2", "the HTML's Theorem 3.2 is a different statement"),
        ("Theorem 8.1", "the HTML has no Theorem 8.1"),
    ],
)
def test_the_statement_under_another_number_says_the_number_may_be_wrong(label, there):
    # The HTML's numbering can differ from the PDF's, so a different number is not proof.
    card, outcome = check(variant(label=label))

    assert card.verification.source == Status.unverified
    assert card.verification.source_check.evidence == (
        "number may be wrong: the statement is in the arXiv HTML of 2509.14676v1 word for word, "
        f"but as Theorem 2.4; {there}. The HTML can number differently from the PDF, so check "
        "the PDF before citing the number"
    )
    assert card.verification.source_check.url.endswith("#S2.Thmtheorem4")
    assert outcome.lasting


def test_a_label_with_the_theorem_s_own_name_is_matched_on_its_number():
    card, _ = check(variant(label="Theorem 2.4 (Banach fixed point theorem)"))

    assert card.verification.source == Status.passed


@pytest.mark.parametrize(
    ("label", "shown"),
    [
        ("Theorem", " ('Theorem')"),
        (None, ""),
    ],
)
def test_a_card_without_a_number_gets_the_number_found_but_does_not_pass(label, shown):
    card, _ = check(variant(label=label))

    assert card.verification.source == Status.unverified
    assert card.verification.source_check.evidence == (
        f"no number on the card{shown}: the statement is in the arXiv HTML of 2509.14676v1 "
        "word for word, as Theorem 2.4. The HTML can number differently from the PDF, so check "
        "the PDF before citing that number"
    )


def test_a_number_that_is_not_there_is_reported():
    card, _ = check(variant(label="Theorem 9.9", statement="Every compact space is complete."))

    assert card.verification.source == Status.unverified
    assert card.verification.source_check.evidence.startswith(
        "number not found: the arXiv HTML of 2509.14676v1 has no Theorem 9.9; the closest statement there is"
    )


@pytest.mark.parametrize(
    ("scenario", "changes", "says"),
    [
        ("synthetic-not-found", {"version": "v9"}, "arXiv has no HTML of 2509.14676v9"),
        ("synthetic-timeout", {}, "arXiv did not answer within 30 s"),
    ],
)
def test_an_unreadable_source_is_not_a_lasting_result(scenario, changes, says):
    card, outcome = check(variant(**changes), scenario)

    assert card.verification.source == Status.unverified
    assert card.verification.source_check.evidence.startswith("could not check: " + says)
    assert not outcome.lasting


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"version": None}, "names no arXiv version"),
        ({"label": None, "statement": "   "}, "no theorem number or statement"),
    ],
)
def test_nothing_to_look_for_asks_nothing(changes, says):
    card, outcome = asyncio.run(verify_source(variant(**changes), ReplayTransport({}), now=NOW))

    assert says in outcome.evidence
    assert card.verification.source_check is None and not outcome.lasting


def test_other_kinds_of_card_are_not_checked():
    forum_card = build_cards(replay(MATHOVERFLOW, "happy").records)[0]
    card, outcome = asyncio.run(verify_source(forum_card, ReplayTransport({}), now=NOW))

    assert outcome.method is None
    assert "only arXiv papers and Lean declarations" in outcome.evidence
    assert card == forum_card


def search_again(cache: Cache) -> dict[str, Card]:
    fixture = load_fixture(THEOREMSEARCH, "happy")
    transport = ReplayTransport({"theoremsearch": fixture})
    result = asyncio.run(search([THEOREMSEARCH], Query(**fixture.query), transport, cache))
    return {c.card_id: c for c in result.cards}


def test_a_later_search_shows_a_kept_check(tmp_path):
    cache = Cache(tmp_path / "cache.sqlite3")
    checked, _ = check(paper_card())
    cache.put_check(checked)

    cards = search_again(cache)
    assert cards[CARD_ID].verification == checked.verification
    assert cards["arxiv:1703.00771v2#thm-1.1"].verification.source_check is None


def test_a_kept_check_applies_only_to_the_same_statement(tmp_path):
    cache = Cache(tmp_path / "cache.sqlite3")
    checked, _ = check(paper_card())
    # Whitespace-only differences still match the checked statement.
    cache.put_check(checked.model_copy(update={"statement_latex": "  " + checked.statement_latex + "\n"}))
    assert search_again(cache)[CARD_ID].verification == checked.verification

    later = Cache(tmp_path / "other.sqlite3")
    later.put_check(checked.model_copy(update={"statement_latex": "what the upstream said before"}))
    assert search_again(later)[CARD_ID].verification.source_check is None


@pytest.mark.live
def test_live_arxiv_html_still_reads():
    card, _ = asyncio.run(verify_source(paper_card(), LiveTransport()))

    assert card.verification.source_check is not None
    assert card.verification.source == Status.passed, card.verification.source_check.evidence


# --- the pieces --------------------------------------------------------------------


def test_latex_side_drops_citations_and_keeps_words_and_formulas():
    content = from_latex(
        r"(see \cite[Theorem 2.1]{Latif}) Let \emph{$X$} be Poincar\'e~complete\footnote{a note}, "
        r"i.e.\ \begin{equation*} d(x,y) \le 1 \label{eq:1} \end{equation*}"
    )

    assert content.words == ("see", "let", "be", "poincare", "complete", "i", "e")
    assert content.formulas == ("X", r"d(x,y) \le 1")
    assert content.math == ("X", "d", "(", "x", ",", "y", ")", r"\leq", "1")


@pytest.mark.parametrize(
    ("label", "number"),
    [
        ("Theorem 1.1", "Theorem 1.1"),
        ("Theorem A.4 (Spectral theorem for compact operators)", "Theorem A.4"),
        (r"Lemma 2.3 (\cite{Tro01})", "Lemma 2.3"),
        ("Lemma", None),
        ("Theorem (Banach)", None),
        (None, None),
    ],
)
def test_card_number_drops_the_theorem_s_own_name(label, number):
    assert card_number(label) == number


def test_math_normalizing_removes_only_looks():
    assert math_tokens(r"h\in \lbrack 0,1)") == math_tokens(r"h\in[0,1)")
    assert math_tokens(r"\left| x \right|\, \le \tfrac{1}{2}") == math_tokens(r"|x| \leq \frac12")
    assert math_tokens(r"x \to y") != math_tokens(r"x \to z")


def test_html_side_reads_number_words_and_formulas():
    html = (
        '<div id="T1" class="ltx_theorem ltx_theorem_theorem"><h6 class="ltx_title">'
        '<span class="ltx_tag ltx_tag_theorem">Theorem 1.1</span> (Banach).</h6>'
        '<p>See <cite class="ltx_cite">[2]</cite>. Let <math alttext="X"><mi>X</mi></math> be '
        'complete<span class="ltx_note">footnote</span>, as in <a class="ltx_ref">Lemma 2</a>.</p>'
        '<table><tr><td><math alttext="d(x,y)"></math></td><td><span class="ltx_tag">(1)</span></td></tr></table>'
        "</div>"
    )
    [block] = theorem_blocks(html)

    assert (block.anchor, block.tag) == ("T1", "Theorem 1.1")
    assert block.content.words == ("see", "let", "be", "complete", "as", "in")
    assert block.content.formulas == ("X", "d(x,y)")


@pytest.mark.parametrize("odd", ["\u2028", "\x0c", "\x85"])
def test_trim_finds_the_block_after_a_character_only_python_calls_a_line_break(odd):
    block = '<div class="ltx_theorem">statement</div>'

    assert trim(f"<p>one{odd}two</p>\n<p>three</p>\n{block}\n<p>proof</p>") == (
        f"<html><head></head><body>\n{block}\n</body></html>\n"
    )


def test_trim_keeps_title_and_theorem_blocks_only():
    html = (
        "<html><head><title>T</title><script>x</script></head><body><p>intro</p>"
        '<div id="T1" class="a ltx_theorem"><math alttext="a<div(F)"></math>'
        "<div>inner</div>statement</div><p>proof</p></body></html>"
    )

    assert trim(html) == (
        '<html><head><title>T</title></head><body>\n<div id="T1" class="a ltx_theorem">'
        '<math alttext="a<div(F)"></math><div>inner</div>'
        "statement</div>\n</body></html>\n"
    )
