"""What the Markdown shows of a statement: the whole of it, or words that say it is cut."""

from datetime import UTC, datetime

import pytest

from mathcite.adapters import LEANSEARCH
from mathcite.pipeline.merge import build_cards
from mathcite.render import EXCERPT_SHOWN, STATEMENT_SHOWN, render_card, render_formal
from mathcite.schema import (
    Card,
    Formal,
    FormalMatch,
    Kind,
    License,
    Source,
    SourceCheck,
    SourceType,
    Verification,
)
from mathcite.testing import replay

CONDITION = "where $X$ is a compact Hausdorff space."


def shown(statement: str, source: SourceType = SourceType.arxiv, kind: Kind = Kind.theorem) -> str:
    """The rendered card's statement line, without the quote mark."""
    card = Card(
        card_id="some:card",
        kind=kind,
        statement_latex=statement,
        source=Source(type=source, id="some"),
        license=License(),
        provenance=[],
    )
    return render_card(1, card).splitlines()[1].removeprefix("> ")


def test_a_long_theorem_keeps_its_last_condition():
    statement = r"$\mathcal{F}$ " * 90 + CONDITION
    assert EXCERPT_SHOWN < len(statement) < STATEMENT_SHOWN

    assert shown(statement) == statement


def test_a_cut_statement_says_so_and_how_much_is_missing():
    statement = r"$\mathcal{F}$ " * 200 + CONDITION

    start, marker = shown(statement).split(" … ")
    assert start.endswith(r" $\mathcal{F}$")  # cut between words, not inside a macro
    assert marker == f"[incomplete: {len(statement) - len(start)} more characters, see get_card]"


@pytest.mark.parametrize(
    ("source", "kind", "excerpt"),
    [
        (SourceType.forum, Kind.discussion, True),  # a post
        (SourceType.preprint, Kind.other, True),  # a manuscript, shown by its abstract
        (SourceType.preprint, Kind.theorem, False),
        (SourceType.arxiv, Kind.other, False),  # a theorem-like result the upstream calls otherwise
    ],
)
def test_only_posts_and_abstracts_are_cut_to_an_excerpt(source, kind, excerpt):
    assert ("[incomplete: " in shown("word " * 200, source, kind)) == excerpt


def test_dots_of_the_statement_s_own_are_not_taken_for_a_cut():
    statement = "Let $a_1, a_2, …$ be a sequence with $a_{n+1} = a_n + a_{n-1}$ for $n = 2, 3, …"

    assert shown(statement) == statement


def test_a_lean_type_is_shown_whole_unless_leansearch_cut_it():
    whole = build_cards(replay(LEANSEARCH, "happy").records)[0]
    assert f"`{' '.join(whole.statement_latex.split())}`\n" in render_card(1, whole)

    [cut] = build_cards(replay(LEANSEARCH, "cut-type").records)
    assert len(cut.statement_latex) == 500  # the conclusion, an inequality, is missing
    cut_by = "...` [incomplete: cut by LeanSearch, "
    assert f"{cut_by}verify_source looks up the rest]\n" in render_card(1, cut)
    candidate = Formal(
        name="MeasureTheory.eLpNorm_le_eLpNorm_fderiv_of_eq_inner",
        package="mathlib4",
        type_signature=cut.statement_latex,
        url=cut.source.url,
        match=FormalMatch.candidate,
    )
    assert f"{cut_by}see the docs]\n" in render_formal([candidate], [])  # no card to verify


@pytest.mark.parametrize(
    ("finding", "pointer"),
    [
        ("not compared", "see the source check below"),
        ("not found", "see the source check below"),
        ("could not check", "verify_source looks up the rest"),
        ("type may differ", "verify_source looks up the rest"),  # kept from before cut types were set apart
    ],
)
def test_a_cut_type_points_to_the_source_check_only_if_that_has_the_answer(finding, pointer):
    [cut] = build_cards(replay(LEANSEARCH, "cut-type").records)
    check = SourceCheck(evidence=f"{finding}: the details", method="mathlib-docs", checked_at=datetime.now(UTC))
    card = cut.model_copy(update={"verification": Verification(source_check=check)})

    assert f"[incomplete: cut by LeanSearch, {pointer}]\n" in render_card(1, card)
