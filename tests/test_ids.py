"""card_id is a promise to everyone who has cited a card. These values are pinned on purpose:
if one changes, existing citations break. Change a value here only with a schema version bump."""

import pytest

from mathcite.ids import dedupe_key, label_slug, make_card_id
from mathcite.schema import Source

PINNED = [
    (Source(type="arxiv", id="1703.00771", version="v2", label="Theorem 1.1"), "…", "arxiv:1703.00771v2#thm-1.1"),
    (
        Source(type="arxiv", id="math/0501001", version="v1", label="Lemma 2.3 (b)"),
        "…",
        "arxiv:math/0501001v1#lem-2.3-b",
    ),
    (Source(type="textbook", id="rudin-pma-3e", label="Theorem 9.23"), "…", "textbook:rudin-pma-3e#thm-9.23"),
    (
        Source(type="lean", id="mathlib4/ContractingWith.fixedPoint_unique"),
        "…",
        "lean:mathlib4/ContractingWith.fixedPoint_unique",
    ),
    (Source(type="forum", id="mathoverflow/89670"), "…", "forum:mathoverflow/89670"),
    (
        Source(type="wiki", id="proofwiki/Banach_Fixed-Point_Theorem"),
        "…",
        "wiki:proofwiki/Banach_Fixed-Point_Theorem",
    ),
    # Preprints from AI-result sources: one card per manuscript unless a label is given.
    (Source(type="preprint", id="hexagon/2611.00891", version="v1"), "…", "preprint:hexagon/2611.00891v1"),
    (
        Source(type="preprint", id="openai-math/A-C1-Counterexample-to-the-Entropy-Conjecture-September-25-2026"),
        "…",
        "preprint:openai-math/A-C1-Counterexample-to-the-Entropy-Conjecture-September-25-2026",
    ),
    (
        Source(type="preprint", id="gemini-math/exponential-psd-rank-lifting", label="Main Theorem"),
        "…",
        "preprint:gemini-math/exponential-psd-rank-lifting#main-theorem",
    ),
    (
        Source(type="arxiv", id="2401.01234", version="v1"),
        "Every compact metric space is complete.",
        "arxiv:2401.01234v1#h-b4d6add319",
    ),
]


@pytest.mark.parametrize(("source", "statement", "expected"), PINNED, ids=[p[2] for p in PINNED])
def test_card_id_is_pinned(source, statement, expected):
    assert make_card_id(source, statement) == expected


def test_versions_of_one_source_share_a_dedupe_key():
    v1 = Source(type="arxiv", id="1703.00771", version="v1", label="Theorem 1.1")
    v2 = Source(type="arxiv", id="1703.00771", version="v2", label="Theorem 1.1")
    assert dedupe_key(v1, "…") == dedupe_key(v2, "…")
    assert make_card_id(v1, "…") != make_card_id(v2, "…")


def test_unnumbered_statement_hash_ignores_whitespace():
    source = Source(type="arxiv", id="2401.01234", version="v1")
    assert make_card_id(source, "Every compact  metric\nspace is complete.") == PINNED[-1][2]


@pytest.mark.parametrize(
    ("label", "slug"),
    [("Theorem 3.2", "thm-3.2"), ("Corollary 3.6", "cor-3.6"), ("Theorem A", "thm-a"), ("Lemma 2.3 (b)", "lem-2.3-b")],
)
def test_label_slug(label, slug):
    assert label_slug(label) == slug
