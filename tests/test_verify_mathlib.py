"""Source check for Lean cards: the declaration in the Mathlib docs, its type against the card's."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mathcite.adapters import LEANSEARCH, THEOREMGRAPH, Query
from mathcite.cache import Cache
from mathcite.http import Fixture, LiveTransport, ReplayTransport
from mathcite.pipeline import search
from mathcite.pipeline.merge import build_cards
from mathcite.render import render_card
from mathcite.schema import Card, Deprecation, Status
from mathcite.testing import load_fixture, replay
from mathcite.verify import METHOD_MATHLIB, for_fixture, mathlib_docs, verify_source
from mathcite.verify.lean_types import compare, signature, telescope, tokens

FIXTURES = Path(__file__).parents[1] / "src" / "mathcite" / "verify" / "fixtures"
NOW = datetime(2026, 12, 10, 12, tzinfo=UTC)
DOCS = "https://leanprover-community.github.io/mathlib4_docs/"
SOURCE_AT = "https://github.com/leanprover-community/mathlib4/blob/58222e8614fcdb3cc8bb124d3be262fd9ea9ccb2/"

# Two more cards, with types as LeanSearch printed them on 2026-12-10.
EXTRA = {
    "Nat.exists_infinite_primes": ("Mathlib.Data.Nat.Prime.Infinite", "∀ (n : ℕ), ∃ p, n ≤ p ∧ Nat.Prime p"),
    "intermediate_value_Icc": (
        "Mathlib.Topology.Order.IntermediateValue",
        "∀ {α : Type u} [inst : ConditionallyCompleteLinearOrder α] [inst_1 : TopologicalSpace α]"
        " [OrderTopology α]\n  [DenselyOrdered α] {δ : Type u_1} [inst_4 : LinearOrder δ]"
        " [inst_5 : TopologicalSpace δ] [OrderClosedTopology δ]\n"
        "  {a b : α}, a ≤ b → ∀ {f : α → δ}, ContinuousOn f (Set.Icc a b) → Set.Icc (f a) (f b) ⊆ f '' Set.Icc a b",
    ),
    "MonoidHom.ker": (
        "Mathlib.Algebra.Group.Subgroup.Ker",
        "{G : Type u_1} → [inst : Group G] → {M : Type u_7} → [inst_1 : MulOneClass M] → (G →* M) → Subgroup G",
    ),
    "IsPrincipalIdealRing.principal": (
        "Mathlib.RingTheory.Ideal.Span",
        "∀ {R : Type u} {inst : Semiring R} [self : IsPrincipalIdealRing R] (S : Ideal R), Submodule.IsPrincipal S",
    ),
    # Names Mathlib has deprecated, with the types the docs gave them on 2026-12-19.
    "continuous_subtype_val": (
        "Mathlib.Topology.Constructions",
        "∀ {X : Type u} [inst : TopologicalSpace X] {p : X → Prop}, Continuous Subtype.val",
    ),
    "Finset.sum_nonneg'": (
        "Mathlib.Algebra.Order.BigOperators.Group.Finset",
        "∀ {ι : Type u_1} {N : Type u_5} [inst : AddCommMonoid N] [inst_1 : Preorder N] {f : ι → N} {s : Finset ι}"
        " [AddLeftMono N], (∀ (i : ι), 0 ≤ f i) → 0 ≤ ∑ i ∈ s, f i",
    ),
    "starLinearEquiv_symm_apply": (
        "Mathlib.Algebra.Star.Module",
        "∀ (R : Type u_1) {A : Type u_2} [inst : CommSemiring R] [inst_1 : StarRing R] [inst_2 : AddCommMonoid A]"
        " [inst_3 : StarAddMonoid A] [inst_4 : Module R A] [StarModule R A] (x : A),"
        " (starLinearEquiv R).symm x = starAddEquiv.invFun x",
    ),
}


def lean_card(name: str) -> Card:
    cards = {c.source.id.split("/", 1)[1]: c for c in build_cards(replay(LEANSEARCH, "happy").records)}
    if name in cards:
        return cards[name]
    module, type_ = EXTRA[name]
    template = next(iter(cards.values()))
    source = template.source.model_copy(
        update={"id": f"mathlib4/{name}", "title": module, "url": f"{DOCS}{module.replace('.', '/')}.html#{name}"}
    )
    return template.model_copy(update={"card_id": f"lean:mathlib4/{name}", "statement_latex": type_, "source": source})


def with_type(card: Card, old: str, new: str) -> Card:
    """The card with part of its type changed, as an upstream with an older Mathlib might give it."""
    assert old in card.statement_latex
    return card.model_copy(update={"statement_latex": card.statement_latex.replace(old, new)})


def check(card: Card, scenario: str):
    transport = ReplayTransport({"mathlib-docs": Fixture.load(FIXTURES / f"{scenario}.json")})
    return asyncio.run(verify_source(card, transport, now=NOW))


# --- found, same type ------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "scenario", "kind", "lines"),
    [
        # ∀-binders against binders before the colon; `inst` names; `(hx : P)` against `P →`
        ("ContractingWith.fixedPoint_unique", "mathlib-theorem", "theorem", "L283-L284"),
        # a definition: its type as arrows `{α} → [inst : C α] → … → α`
        ("ContractingWith.fixedPoint", "mathlib-definition", "noncomputable def", "L275-L277"),
        # `edist` on the card, shown `edist` and linked to `EDist.edist` in the docs;
        # `ContractingWith.fixedPoint`-style full names against short ones
        ("ContractingWith.efixedPoint'", "mathlib-short-names", "noncomputable def", "L169-L175"),
        # `Type u_7` on the card, `Type u_6` in the docs: universe variables Lean named itself
        ("MonoidHom.ker", "mathlib-universes", "def", "L237-L247"),
    ],
)
def test_a_declaration_with_the_same_type_passes(name, scenario, kind, lines):
    card, outcome = check(lean_card(name), scenario)

    assert card.verification.source == Status.passed
    found = card.verification.source_check
    assert found.method == METHOD_MATHLIB
    assert found.evidence == (
        f"found as {kind} {name} in the Mathlib docs (built from mathlib4 at 58222e8): the same type, "
        "binder by binder, once names nothing depends on, and the names of instances and universes, are set aside"
    )
    # The link names the commit the docs were built from, so it stays valid.
    assert found.url.startswith(SOURCE_AT) and found.url.endswith(lines)
    assert found.deprecated is None
    assert outcome.lasting
    assert "- verified: source passed" in render_card(1, card)


def test_universes_are_matched_by_position_not_ignored():
    # Two types in one universe on the card, in two universes in the docs.
    card = with_type(lean_card("MonoidHom.ker"), "{M : Type u_7}", "{M : Type u_1}")
    checked, _ = check(card, "mathlib-universes")

    assert checked.verification.source == Status.unverified
    assert "binder 3: the docs have `{M : Type u_6}` where the card has `{M : Type u_1}`" in (
        checked.verification.source_check.evidence
    )


def test_a_field_is_found_under_its_structure_but_not_compared():
    card, outcome = check(lean_card("IsPrincipalIdealRing.principal"), "mathlib-field")

    assert card.verification.source == Status.unverified
    assert card.verification.source_check.evidence == (
        "not compared: IsPrincipalIdealRing.principal is a field of class IsPrincipalIdealRing in the "
        "Mathlib docs (built from mathlib4 at 58222e8), shown as `principal (S : Ideal R) : "
        "Submodule.IsPrincipal S`; the check does not compare the types of fields yet, so compare by eye"
    )
    assert card.verification.source_check.url == SOURCE_AT + "Mathlib/RingTheory/Ideal/Span.lean#L34-L37"
    assert not outcome.lasting  # checked again once fields are compared


def test_a_type_leansearch_cut_is_not_compared_but_given_whole_from_the_docs():
    [card] = build_cards(replay(LEANSEARCH, "cut-type").records)
    checked, outcome = check(card, "mathlib-cut-type")

    assert checked.verification.source == Status.unverified
    assert checked.verification.source_check.evidence == (
        "not compared: LeanSearch cut the end off the card's type; quote the Mathlib docs (built from "
        "mathlib4 at 6b0789b) instead: `theorem MeasureTheory.eLpNorm_le_eLpNorm_fderiv_of_eq_inner "
        "{E : Type u_4} [NormedAddCommGroup E] [NormedSpace ℝ E] [MeasurableSpace E] [BorelSpace E] "
        "[FiniteDimensional ℝ E] (μ : Measure E) [μ.IsAddHaarMeasure] {F' : Type u_5} "
        "[NormedAddCommGroup F'] [InnerProductSpace ℝ F'] {u : E → F'} (hu : ContDiff ℝ 1 u) "
        "(h2u : HasCompactSupport u) {p p' : NNReal} (hp : 1 ≤ p) (hn : 0 < Module.finrank ℝ E) "
        "(hp' : (↑p')⁻¹ = ↑p⁻¹ - (↑(Module.finrank ℝ E))⁻¹) : "
        "eLpNorm u (↑p') μ ≤ ↑(eLpNormLESNormFDerivOfEqInnerConst μ ↑p) * eLpNorm (fderiv ℝ u) (↑p) μ`"
    )
    assert outcome.lasting
    # The card does not send the agent to verify_source again.
    assert "...` [incomplete: cut by LeanSearch, see the source check below]\n" in render_card(1, checked)


def test_types_the_docs_write_on_bound_variables_are_set_aside_and_named():
    card, _ = check(lean_card("Nat.exists_infinite_primes"), "mathlib-bound-types")

    assert card.verification.source == Status.passed
    assert card.verification.source_check.evidence.endswith(
        "; also set aside: types the docs write on bound variables and the card leaves out (`(p : ℕ)`)"
    )


def test_a_bound_variable_of_another_type_is_not_set_aside():
    card = with_type(lean_card("Nat.exists_infinite_primes"), "∃ p,", "∃ (p : ℤ),")
    checked, _ = check(card, "mathlib-bound-types")

    assert checked.verification.source == Status.unverified
    assert "conclusion: the docs have `∃ (p : ℕ), n ≤ p ∧ Prime p`" in checked.verification.source_check.evidence


def test_instance_arguments_in_another_order_are_set_aside_and_named():
    card, _ = check(lean_card("intermediate_value_Icc"), "mathlib-instance-order")

    assert card.verification.source == Status.passed
    assert card.verification.source_check.evidence.endswith(
        "; also set aside: instance arguments in another order in the docs (`[TopologicalSpace α]` "
        "`[ConditionallyCompleteLinearOrder α]` `[OrderTopology α]` `[DenselyOrdered α]`)"
    )


def test_reordered_instance_arguments_that_also_changed_are_reported():
    card = with_type(lean_card("intermediate_value_Icc"), "[OrderTopology α]", "[OrderClosedTopology α]")
    checked, _ = check(card, "mathlib-instance-order")

    assert checked.verification.source == Status.unverified
    assert "first difference at binder 2:" in checked.verification.source_check.evidence


# --- found, different type -----------------------------------------------------


def test_a_changed_conclusion_is_reported_with_both_versions():
    card = with_type(lean_card("ContractingWith.fixedPoint_unique"), "x = ContractingWith", "x ≠ ContractingWith")
    checked, outcome = check(card, "mathlib-theorem")

    assert checked.verification.source == Status.unverified
    evidence = checked.verification.source_check.evidence
    assert evidence.startswith(
        "type may differ: ContractingWith.fixedPoint_unique in the Mathlib docs (built from mathlib4 at "
        "58222e8) reads differently; first difference at conclusion: the docs have `x = fixedPoint f hf` "
        "where the card has `x ≠ ContractingWith.fixedPoint f hf`."
    )
    # The whole declaration, for an agent that cannot open the link.
    assert evidence.endswith(
        "compare by eye, and quote the docs' version: `theorem ContractingWith.fixedPoint_unique "
        "{α : Type u_1} [MetricSpace α] {K : NNReal} {f : α → α} (hf : ContractingWith K f) [Nonempty α] "
        "[CompleteSpace α] {x : α} (hx : Function.IsFixedPt f x) : x = fixedPoint f hf`"
    )
    assert outcome.lasting


def test_a_changed_binder_is_reported_by_position():
    card = with_type(lean_card("ContractingWith.fixedPoint_unique"), "{K : NNReal}", "{K : ℝ}")
    checked, _ = check(card, "mathlib-theorem")

    assert "first difference at binder 3: the docs have `{K : NNReal}` where the card has `{K : ℝ}`" in (
        checked.verification.source_check.evidence
    )


def test_an_explicit_argument_made_implicit_is_a_difference():
    card = with_type(lean_card("ContractingWith.fixedPoint"), "(f : α → α)", "{f : α → α}")
    checked, _ = check(card, "mathlib-definition")

    assert checked.verification.source == Status.unverified
    assert "binder 4: the docs have `(f : α → α)` where the card has `{f : α → α}`" in (
        checked.verification.source_check.evidence
    )


def test_a_missing_hypothesis_is_reported_where_it_is_missing():
    card = with_type(lean_card("ContractingWith.fixedPoint_unique"), "[inst_1 : Nonempty α]\n  ", "")
    checked, _ = check(card, "mathlib-theorem")

    assert "binder 6: the docs have `[Nonempty α]` where the card has `[inst_2 : CompleteSpace α]`" in (
        checked.verification.source_check.evidence
    )


def test_an_extra_binder_at_the_end_is_reported_as_a_count():
    card = with_type(
        lean_card("ContractingWith.fixedPoint"), "[CompleteSpace α] → α", "[CompleteSpace α] → (n : ℕ) → α"
    )
    checked, _ = check(card, "mathlib-definition")

    assert "the docs have 7 binders and the card 8; the first extra one, in the card: `(n : ℕ)`" in (
        checked.verification.source_check.evidence
    )


# --- a card that does not name the module (TheoremGraph) ----------------------------


def graph_card(name: str) -> Card:
    """TheoremGraph's card: the whole signature as the statement, and no module."""
    cards = {c.source.id.split("/", 1)[1]: c for c in build_cards(replay(THEOREMGRAPH, "happy").records)}
    assert cards[name].source.title is None
    return cards[name]


def check_with_index(card: Card, *scenarios: str, cache: Cache | None = None):
    endpoints = ("mathlib-docs-index", "mathlib-docs")
    fixtures = {e: Fixture.load(FIXTURES / f"{s}.json") for e, s in zip(endpoints, scenarios, strict=False)}
    return asyncio.run(verify_source(card, ReplayTransport(fixtures), now=NOW, cache=cache))


@pytest.mark.parametrize(
    ("name", "scenario"),
    [
        ("ContractingWith.fixedPoint_unique", "mathlib-theorem"),
        ("ContractingWith.fixedPoint", "mathlib-definition"),
    ],
)
def test_the_docs_index_gives_the_module_and_a_whole_signature_is_compared(name, scenario):
    card, _ = check_with_index(graph_card(name), "mathlib-index", scenario)

    assert card.verification.source == Status.passed
    assert "the same type, binder by binder" in card.verification.source_check.evidence
    assert card.source.title is None  # what the docs say is in the check, not passed off as the upstream's


def test_a_changed_signature_is_reported_by_position():
    card = with_type(graph_card("ContractingWith.fixedPoint"), "{K : NNReal}", "{K : ℝ}")
    checked, _ = check_with_index(card, "mathlib-index", "mathlib-definition")

    assert "first difference at binder 3: the docs have `{K : NNReal}` where the card has `{K : ℝ}`" in (
        checked.verification.source_check.evidence
    )


def test_a_name_the_index_does_not_have_is_not_found():
    card = graph_card("ContractingWith.fixedPoint")
    card = card.model_copy(update={"source": card.source.model_copy(update={"id": "mathlib4/No.such_name"})})
    checked, outcome = check_with_index(card, "mathlib-index")

    assert checked.verification.source == Status.unverified
    assert checked.verification.source_check.evidence == (
        "not found: the Mathlib docs have no No.such_name; it may have been renamed or removed since "
        "the card's upstream indexed it"
    )
    assert outcome.lasting


def test_the_index_is_asked_for_once_a_day_and_an_old_one_serves_when_the_docs_do_not(tmp_path):
    clock = [Fixture.load(FIXTURES / "mathlib-index.json").recorded_at]
    cache = Cache(tmp_path / "cache.sqlite3", now=lambda: clock[0])
    card = graph_card("ContractingWith.fixedPoint")
    check_with_index(card, "mathlib-index", "mathlib-definition", cache=cache)

    def again(index: dict[str, Fixture], card: Card = card):
        page = {"mathlib-docs": Fixture.load(FIXTURES / "mathlib-definition.json")}
        checked, _ = asyncio.run(verify_source(card, ReplayTransport(index | page), cache=cache))
        return checked.verification

    assert again({}).source == Status.passed  # no recorded call left for the index: it came from the cache

    clock[0] += timedelta(days=2)
    down = Fixture.load(FIXTURES / "mathlib-index.json")
    down.calls[0]["res"] = {"timeout": True}
    assert again({"mathlib-docs-index": down}).source == Status.passed

    # That a name is not in an old index does not mean that the docs do not have it now.
    new = card.model_copy(update={"source": card.source.model_copy(update={"id": "mathlib4/No.such_name"})})
    assert again({"mathlib-docs-index": down}, new).source_check.evidence.startswith("could not check:")


def test_an_index_that_does_not_answer_leaves_the_card_unchecked():
    index = Fixture.load(FIXTURES / "mathlib-index.json")
    for res in ({"timeout": True}, {"status": 503, "body": "busy"}, {"status": 200, "body": "not the index"}):
        index.calls[0]["res"] = res
        transport = ReplayTransport({"mathlib-docs-index": index})
        card, outcome = asyncio.run(verify_source(graph_card("ContractingWith.fixedPoint"), transport, now=NOW))

        assert card.verification.source == Status.unverified
        assert "could not check: the card does not say what module" in outcome.evidence
        assert not outcome.lasting


def test_a_signature_is_read_like_the_docs_header():
    read = signature("Foo.bar.{u, v} {α : Type u} [inst : C α] (h : P) : Q x → R", "Foo.bar")

    assert read is not None
    assert compare(read, telescope(tokens("∀ {α : Type u} [inst : C α], P → Q x → R"))).difference is None
    constant = signature("Foo.bar : Nat", "Foo.bar")
    assert constant is not None and compare(constant, telescope(tokens("Nat"))).difference is None
    assert signature("∀ (n : ℕ), P n", "Foo.bar") is None  # LeanSearch's form, read as before
    assert signature("Foo.bar {α : Type u}", "Foo.bar") is None


# --- not found, or not read --------------------------------------------------------


def test_a_declaration_missing_from_its_module_page_is_not_found():
    card, _ = check(lean_card("ContractingWith.fixedPoint_unique"), "synthetic-mathlib-missing")

    assert card.verification.source == Status.unverified
    assert card.verification.source_check.evidence == (
        "not found: the Mathlib docs page of Mathlib.Topology.MetricSpace.Contracting has no "
        "ContractingWith.fixedPoint_unique; it may have been renamed, moved or removed since the "
        "card's upstream indexed it"
    )
    assert card.verification.source_check.url == f"{DOCS}Mathlib/Topology/MetricSpace/Contracting.html"


def test_a_module_without_a_page_is_not_found_and_checked_again_later():
    card, outcome = check(lean_card("ContractingWith.fixedPoint_unique"), "synthetic-mathlib-no-module")

    assert card.verification.source_check.evidence.startswith(
        "not found: the Mathlib docs have no page for module Mathlib.Topology.MetricSpace.Contracting"
    )
    assert not outcome.lasting


def test_docs_that_do_not_answer_leave_the_card_unchecked():
    card, outcome = check(lean_card("ContractingWith.fixedPoint_unique"), "synthetic-mathlib-timeout")

    assert card.verification.source == Status.unverified
    assert card.verification.source_check.evidence.startswith("could not check: the Mathlib docs did not answer")
    assert not outcome.lasting


# --- the pieces ------------------------------------------------------------------


def test_a_hypothesis_and_its_named_binder_read_the_same():
    card = telescope(tokens("∀ {x : α} (h : P x), Q x → R"))
    docs = telescope(tokens("Q x → R"), telescope(tokens("∀ {x : α} (h : P x) (hq : Q x), True"))[0][:2])

    assert compare(card, telescope(tokens("∀ {x : α} (h : P x), Q x → R"))).difference is None
    assert compare(card, docs).difference is None


def test_an_arrow_inside_a_quantifier_is_not_a_binder():
    binders, body = telescope(tokens("∀ (n : ℕ), ∃ m, n < m → P m"))

    assert [b.name for b in binders] == ["n"]
    assert [t.text for t in body] == ["∃", "m", ",", "n", "<", "m", "→", "P", "m"]


def test_what_is_set_aside_is_shown_as_the_docs_print_it():
    # Compared with names replaced by positions, shown with the names the docs use.
    card = telescope(tokens("∀ {β : Type u_1} {f : β → ℝ}, ∃ x, f x = 0"))
    docs = telescope(tokens("∀ {β : Type u_2} {f : β → ℝ}, ∃ (x : β), f x = 0"))

    assert compare(card, docs).set_aside == (
        "types the docs write on bound variables and the card leaves out (`(x : β)`)",
    )


def test_a_name_used_later_keeps_its_place():
    # `(h : P)` is used by the conclusion, so it is not the same as `P →`.
    card = telescope(tokens("∀ (h : P), Q h"))
    docs = telescope(tokens("P → Q h"))

    assert compare(card, docs).difference == "binder 1: the docs have `P →` where the card has `(h : P)`"


def test_a_fixture_keeps_only_the_declaration():
    html = (
        '<html><body><div class="decl" id="A.b"><div class="theorem">B</div></div>'
        '<div id="A.c" class="decl extra"><div class="theorem">C</div></div></body></html>'
    )
    card = lean_card("ContractingWith.fixedPoint").model_copy(
        update={"source": lean_card("ContractingWith.fixedPoint").source.model_copy(update={"id": "mathlib4/A.c"})}
    )

    endpoint, body = for_fixture(card, html)

    assert endpoint == "mathlib-docs"
    assert body == '<html><body>\n<div id="A.c" class="decl extra"><div class="theorem">C</div></div>\n</body></html>\n'
    assert mathlib_docs.find_declaration(body, "A.c") is not None


def test_find_field_handles_unclosed_li_and_reordered_attributes():
    html = (
        '<html><body><div id="Foo" class="decl"><div class="decl_header">'
        '<span class="decl_kind">structure</span><div class="decl_type">Type</div></div>'
        '<ul><li class="structure_field" id="Foo.bar">bar : Nat</ul>'
        '<div class="decl" id="Other">trailing</div></div></body></html>'
    )
    field = mathlib_docs.find_field(html, "Foo.bar")

    assert field is not None
    assert field.structure.name == "Foo"
    assert field.shown == "bar : Nat"


# --- found, but Mathlib has deprecated the name -------------------------------------


@pytest.mark.parametrize(
    ("name", "scenario", "line"),
    [
        (
            "continuous_subtype_val",
            "mathlib-deprecated",
            "(since 2026-11-10): use `continuous_subtypeVal`, which has the same type",
        ),
        (
            "Finset.sum_nonneg'",
            "mathlib-deprecated-other-type",
            "(since 2026-09-01): use `Finset.sum_nonneg`, which has a different type, so quote that one: "
            "`theorem Finset.sum_nonneg {ι : Type u_1} {N : Type u_5} [AddCommMonoid N] [Preorder N] {f : ι → N} "
            "{s : Finset ι} [AddLeftMono N] (h : ∀ i ∈ s, 0 ≤ f i) : 0 ≤ ∑ i ∈ s, f i`",
        ),
        (
            "starLinearEquiv_symm_apply",
            "mathlib-deprecated-message",
            "(since 2026-06-03). Mathlib says: “Use `symm_starLinearEquiv` and `starLinearEquiv_apply` instead”",
        ),
    ],
)
def test_a_deprecated_name_passes_but_the_card_says_what_to_use(name, scenario, line):
    card, _ = check(lean_card(name), scenario)

    # The card quotes the declaration as it is, so the check passes: the name is another matter.
    assert card.verification.source == Status.passed, card.verification.source_check.evidence
    shown = render_card(1, card)
    assert f"- deprecated: Mathlib asks not to use this name any more {line}\n- verified: source passed" in shown


def test_what_is_deprecated_is_said_whatever_the_status():
    card, _ = check(with_type(lean_card("continuous_subtype_val"), "Continuous", "IsOpenMap"), "mathlib-deprecated")

    found = card.verification.source_check
    assert card.verification.source == Status.unverified
    assert found.evidence.startswith("type may differ:")
    assert found.deprecated.replacement == "continuous_subtypeVal"


def test_a_new_name_on_another_page_is_given_without_comparing():
    page = Fixture.load(FIXTURES / "mathlib-deprecated.json").calls[0]["res"]["body"]
    new = mathlib_docs.trim(page, "continuous_subtypeVal").split("\n", 1)[1].rsplit("\n</body>", 1)[0]
    assert new in page

    outcome = mathlib_docs.judge(
        lean_card("continuous_subtype_val"), "continuous_subtype_val", "Mathlib.Topology.Constructions",
        page.replace(new, ""),
    )

    assert outcome.deprecated == Deprecation(since="2026-11-10", replacement="continuous_subtypeVal")


@pytest.mark.parametrize(
    ("attributes", "said"),
    [
        ('@[deprecated Foo.new (since := "2026-10-31")]', Deprecation(since="2026-10-31", replacement="Foo.new")),
        # One of several attributes, as on CategoryOfElements.CreatesLimitsAux.liftedCone.
        ("@[implicit_reducible, deprecated A.b₁' (since := \"2026-08-30\")]",
         Deprecation(since="2026-08-30", replacement="A.b₁'")),
        ('@[deprecated Foo.new "its \\"h\\" is explicit" (since := "2026-10-31")]',
         Deprecation(since="2026-10-31", replacement="Foo.new", message='its "h" is explicit')),
        ("@[deprecated, simp]", Deprecation()),
        ("@[simp]", None),
        ("@[my_deprecated Foo.new]", None),
    ],
)
def test_the_parts_of_the_attribute_are_all_optional(attributes, said):
    assert mathlib_docs.read_deprecation(attributes) == said


# --- kept for later searches ------------------------------------------------------


def search_again(cache: Cache) -> dict[str, Card]:
    fixture = load_fixture(LEANSEARCH, "happy")
    transport = ReplayTransport({LEANSEARCH.name: fixture})
    result = asyncio.run(search([LEANSEARCH], Query(**fixture.query), transport, cache))
    return {c.card_id: c for c in result.cards}


@pytest.mark.parametrize(("days_ago", "shown"), [(6, True), (8, False)])
def test_a_kept_check_of_mathlib_holds_for_a_week(tmp_path, days_ago, shown):
    # The docs follow Mathlib, so what they said a while ago may no longer be true.
    cache = Cache(tmp_path / "cache.sqlite3")
    card = lean_card("ContractingWith.fixedPoint_unique")
    transport = ReplayTransport({"mathlib-docs": Fixture.load(FIXTURES / "mathlib-theorem.json")})
    checked, outcome = asyncio.run(
        verify_source(card, transport, now=datetime.now(UTC) - timedelta(days=days_ago))
    )
    assert outcome.lasting
    cache.put_check(checked)

    later = search_again(cache)[card.card_id].verification
    assert (later.source == Status.passed) is shown
    assert (later.source_check is not None) is shown


@pytest.mark.live
def test_live_mathlib_docs_still_read():
    card, _ = asyncio.run(verify_source(lean_card("ContractingWith.fixedPoint_unique"), LiveTransport()))

    assert card.verification.source_check is not None
    assert card.verification.source == Status.passed, card.verification.source_check.evidence
