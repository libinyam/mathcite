"""Compare a Lean type as an upstream printed it with a declaration in the Mathlib docs.

The same type is printed differently in the two places:

- LeanSearch gives the whole type, binders included: `∀ {α : Type u_1} [inst : MetricSpace α] …,
  P → Q` for a theorem, `{α : Type u_1} → … → α` for a definition. The docs (doc-gen4) put the
  binders before the colon, as the source declares them: `{α : Type u_1} [MetricSpace α] …
  (hx : P) : Q`. TheoremGraph does too, after the name: `Foo.bar.{u_1} {α : Type u_1} … : Q`.
- Instance binders are named `inst`, `inst_1` in one and anonymous in the other.
- A hypothesis nothing depends on is named in the docs (`(hx : P)`) and an arrow in the type
  (`P →`).
- The docs print a constant short (`fixedPoint`) and link it to its full name
  (`ContractingWith.fixedPoint`); the type prints it with more or less of its namespace
  (`ContractingWith.fixedPoint`, or `edist` for `EDist.edist`).

- Universe variables made up by Lean are numbered differently (`Type u_6` against `Type u_7`).
- The docs write the types of variables bound inside the statement (`∃ (p : ℕ), …`,
  `{p : ℕ | …}`); the type often leaves them out (`∃ p, …`).

So both sides are read into a telescope: the binders in order, then the conclusion. A binder
keeps its name only when something after it uses the name, and the name is then replaced by
the binder's position: names that do not matter drop out, the others compare by position.
Universe variables (after `Type` or `Sort`) are renamed in order of first appearance. One pair of
parentheses around a whole binder type is dropped. A constant on the card matches one in the docs
when it is a tail of the docs' full name and the docs' short text is a tail of it. None of this
changes the type.

Two more differences are set aside, and named in the result when they were: a type the
docs write on a bound variable where the card writes none (never one where the card writes
another), and instance arguments in a run of them (`[A α] [B α]`) in another order, which
Lean fills in by itself. Anything else that differs is reported, never passed, even when it
is only a difference in printing (`f.prodMap f'` against `LinearMap.prodMap f f'`).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

_TOKEN = re.compile(r"[\w']+(?:\.[\w']+)*|=>|\S")
_IDENT = re.compile(r"[\w']+")
_OPEN = {"(": ")", "{": "}", "[": "]", "⦃": "⦄"}
_CLOSE = frozenset(_OPEN.values())
# After one of these at the top level, the rest is a quantifier's or a lambda's body,
# so an arrow there is not between binders.
_BODY_STARTS = frozenset({",", "fun", "λ", "↦", "=>"})
# Notations whose bound variables the docs may annotate with a type: `∃ (p : ℕ),`, `{p : ℕ | …}`.
_BINDS = frozenset({"∃", "!", "∀", "fun", "λ", "∑", "∏", "⋃", "⋂", "⨆", "⨅", "∫", "{"})
_BINDER_ENDS = frozenset({",", "|", "=>", "↦"})
_SORTS = frozenset({"Type", "Sort"})


@dataclass(frozen=True)
class Token:
    text: str
    full: str | None = None  # in the docs: the full name of the declaration the token links to
    gap: bool = False  # printed after a space; only for showing it again
    printed: str | None = field(default=None, compare=False)  # the text before it was renamed

    @property
    def shown(self) -> str:
        return self.printed or self.text


@dataclass(frozen=True)
class Binder:
    bracket: str  # "(", "{", "[" or "⦃"; an arrow's domain counts as "("
    name: str | None
    type: tuple[Token, ...]
    shown: str  # as printed, for messages


Telescope = tuple[list[Binder], list[Token]]


def _tail(short: str, full: str) -> bool:
    return full == short or full.endswith("." + short)


def tokens(text: str, links: Sequence[tuple[int, int, str]] = ()) -> list[Token]:
    """Split printed Lean into tokens. `links`: (start, end, full name) of the names linked in `text`."""
    spans = {(start, end): full for start, end, full in links}
    out = []
    for match in _TOKEN.finditer(text):
        full = spans.get(match.span())
        gap = match.start() > 0 and text[match.start() - 1].isspace()
        out.append(Token(match.group(), full if full and _tail(match.group(), full) else None, gap))
    return out


def show(toks: Sequence[Token], limit: int | None = 240) -> str:
    """The tokens as printed, spaces normalized."""
    text = "".join((" " if t.gap and k else "") + t.shown for k, t in enumerate(toks))
    return text if limit is None or len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _group_end(toks: Sequence[Token], start: int) -> int | None:
    """The index just after the bracketed group that opens at `start`, if one does."""
    if start >= len(toks) or toks[start].text not in _OPEN:
        return None
    depth = 0
    for k in range(start, len(toks)):
        if toks[k].text in _OPEN:
            depth += 1
        elif toks[k].text in _CLOSE:
            depth -= 1
            if depth == 0:
                return k + 1
    return None


def _unwrap(toks: Sequence[Token]) -> tuple[Token, ...]:
    """Drop one pair of parentheses around the whole of `toks`."""
    if toks and toks[0].text == "(" and _group_end(toks, 0) == len(toks):
        return tuple(toks[1:-1])
    return tuple(toks)


def _top_level(toks: Sequence[Token], wanted: str) -> int | None:
    depth = 0
    for k, token in enumerate(toks):
        if token.text in _OPEN:
            depth += 1
        elif token.text in _CLOSE:
            depth -= 1
        elif depth == 0 and token.text == wanted:
            return k
    return None


def binder_group(group: Sequence[Token]) -> list[Binder] | None:
    """The binders of `(x y : α)`, `{α : Type u_1}`, `⦃x : α⦄`, `[inst : C α]` or `[C α]`.
    None when the group is not a binder group, e.g. a parenthesized term."""
    bracket, inner, shown = group[0].text, group[1:-1], show(group)
    colon = _top_level(inner, ":")
    if colon and all(_IDENT.fullmatch(t.text) and t.full is None for t in inner[:colon]):
        kind = _unwrap(inner[colon + 1 :])
        return [Binder(bracket, t.text, kind, shown) for t in inner[:colon]]
    if bracket == "[":
        return [Binder("[", None, _unwrap(inner), shown)]
    return None


def _forall(toks: Sequence[Token]) -> Telescope | None:
    """The binders of `∀ <binders>, rest` (toks starts after ∀) and the rest; None if not plain binders."""
    binders: list[Binder] = []
    k = 0
    while k < len(toks) and toks[k].text != ",":
        end = _group_end(toks, k)
        if end is not None:
            group = binder_group(toks[k:end])
            if group is None:
                return None
            binders += group
            k = end
        elif _IDENT.fullmatch(toks[k].text):
            binders.append(Binder("(", toks[k].text, (), toks[k].text))
            k += 1
        else:  # e.g. `∀ x ∈ s, P`
            return None
    if k == len(toks) or not binders:
        return None
    return binders, list(toks[k + 1 :])


def _arrow(toks: Sequence[Token]) -> int | None:
    """The first arrow between binders, if any: at the top level, before any quantifier body."""
    depth = 0
    for k, token in enumerate(toks):
        if token.text in _OPEN:
            depth += 1
        elif token.text in _CLOSE:
            depth -= 1
        elif depth == 0 and token.text == "→":
            return k
        elif depth == 0 and token.text in _BODY_STARTS:
            return None
    return None


def telescope(toks: Sequence[Token], binders: Sequence[Binder] = ()) -> Telescope:
    """Open ∀s and arrows into binders, after the ones given; what is left is the conclusion."""
    out = list(binders)
    rest = list(toks)
    while rest:
        if rest[0].text == "∀":
            opened = _forall(rest[1:])
            if opened is None:
                break
            out += opened[0]
            rest = opened[1]
            continue
        end = _group_end(rest, 0)
        if end is not None and end < len(rest) and rest[end].text == "→":
            group = binder_group(rest[:end])
            if group is not None:
                out += group
                rest = rest[end + 1 :]
                continue
        arrow = _arrow(rest)
        if arrow is None:
            break
        out.append(Binder("(", None, _unwrap(rest[:arrow]), show(rest[:arrow]) + " →"))
        rest = rest[arrow + 1 :]
    return out, rest


def signature(text: str, name: str) -> Telescope | None:
    """Read `Foo.bar.{u} {α : Type u} (h : P) : Q`, a declaration as `#check` prints it, where the
    binders come before the colon as in the docs. None when `text` is not that."""
    if not text.startswith(name):
        return None
    toks = tokens(re.sub(r"\A\.\{[^}]*\}", "", text[len(name) :]))
    binders: list[Binder] = []
    k = 0
    while k < len(toks) and toks[k].text != ":":
        end = _group_end(toks, k)
        group = binder_group(toks[k:end]) if end is not None else None
        if end is None or group is None:
            return None
        binders += group
        k = end
    return telescope(toks[k + 1 :], binders) if k < len(toks) else None


def _uses(token: Token, name: str) -> bool:
    return token.full is None and (token.text == name or token.text.startswith(name + "."))


def _renamed(toks: Sequence[Token], names: dict[str, str]) -> tuple[Token, ...]:
    out = []
    for token in toks:
        head = token.text.split(".", 1)[0]
        if token.full is None and head in names:
            token = Token(names[head] + token.text[len(head) :], gap=token.gap, printed=token.shown)
        out.append(token)
    return tuple(out)


def _universes(toks: Sequence[Token], seen: dict[str, str]) -> tuple[Token, ...]:
    """Universe variables after `Type`/`Sort` (`Type u_1`, `Sort (max u v)`) renamed in order of
    first appearance, `seen` carrying the names given so far."""
    out = list(toks)
    for k, token in enumerate(toks):
        if token.text not in _SORTS or k + 1 == len(toks):
            continue
        end = _group_end(toks, k + 1)
        for m in range(k + 1, end or k + 2):
            level = toks[m]
            if (
                level.full is None
                and _IDENT.fullmatch(level.text)
                and level.text not in ("max", "imax")
                and not level.text.isdigit()
            ):
                out[m] = Token(seen.setdefault(level.text, f"𝓊{len(seen)}"), gap=level.gap, printed=level.shown)
    return tuple(out)


def _canonical(binders: Sequence[Binder], body: Sequence[Token]) -> Telescope:
    """Names nothing depends on dropped; the others replaced by the binder's position;
    universe variables numbered."""
    levels: dict[str, str] = {}
    binders = [Binder(b.bracket, b.name, _universes(b.type, levels), b.shown) for b in binders]
    body = _universes(body, levels)
    names: dict[str, str] = {}
    out = []
    for k, binder in enumerate(binders):
        kind = _renamed(binder.type, names)
        later = [t for b in binders[k + 1 :] for t in b.type] + list(body)
        name = None
        if binder.name is not None:
            if any(_uses(t, binder.name) for t in later):
                name = names[binder.name] = f"#{k}"
            else:
                names.pop(binder.name, None)  # it shadows an earlier binder of that name
        out.append(Binder(binder.bracket, name, kind, binder.shown))
    return out, list(_renamed(body, names))


def _same_token(card: Token, docs: Token) -> bool:
    if docs.full is None:
        return card.text == docs.text
    return _tail(card.text, docs.full) and _tail(docs.text, card.text)


def _same(card: Sequence[Token], docs: Sequence[Token], set_aside: list[str]) -> bool:
    """Token by token, except a type the docs write on a bound variable where the card has none.
    Each one passed over is added to `set_aside`."""
    i = j = 0
    binding = False  # just after `∃`, `{`, …, among the names it binds
    passed_over: list[str] = []
    while i < len(card) and j < len(docs):
        if _same_token(card[i], docs[j]):
            binding = docs[j].text in _BINDS or (binding and bool(_IDENT.fullmatch(docs[j].text)))
            i, j = i + 1, j + 1
            continue
        if binding and docs[j].text == "(":  # `∃ (p : ℕ),` where the card has `∃ p,`
            end = _group_end(docs, j)
            inner = docs[j + 1 : end - 1] if end else []
            colon = _top_level(inner, ":")
            names = inner[:colon] if colon else []
            after = i + len(names)
            if (
                end is not None
                and names
                and after <= len(card)
                and all(_same_token(c, d) for c, d in zip(card[i:after], names, strict=True))
                and (after == len(card) or card[after].text != ":")
            ):
                passed_over.append(show(docs[j:end]))
                i, j = after, end
                continue
        if binding and docs[j].text == ":":  # `{p : ℕ | …}` where the card has `{p | …}`
            k = j
            depth = 0
            while k < len(docs) and not (depth == 0 and docs[k].text in _BINDER_ENDS):
                depth += (docs[k].text in _OPEN) - (docs[k].text in _CLOSE)
                k += 1
            if k < len(docs) and docs[k].text == card[i].text:
                passed_over.append(show(docs[j - 1 : k]))
                j = k
                binding = False
                continue
        return False
    if i == len(card) and j == len(docs):
        set_aside += passed_over
        return True
    return False


def _instance_run(binders: Sequence[Binder], start: int) -> int:
    """The end of the run of anonymous instance binders starting at `start`."""
    end = start
    while end < len(binders) and binders[end].bracket == "[" and binders[end].name is None:
        end += 1
    return end


def _same_binder(card: Binder, docs: Binder, set_aside: list[str]) -> bool:
    return card.bracket == docs.bracket and card.name == docs.name and _same(card.type, docs.type, set_aside)


def _reordered(card: Sequence[Binder], docs: Sequence[Binder], set_aside: list[str]) -> bool:
    """The same instance binders, in another order."""
    if len(card) != len(docs):
        return False
    left = list(docs)
    notes: list[str] = []
    for binder in card:
        for candidate in left:
            trial: list[str] = []
            if _same_binder(binder, candidate, trial):
                notes += trial
                left.remove(candidate)
                break
        else:
            return False
    set_aside += notes
    return True


@dataclass(frozen=True)
class Comparison:
    difference: str | None  # where the two first differ, in words; None when they are the same
    set_aside: tuple[str, ...] = ()  # differences passed over, in words


def compare(card: Telescope, docs: Telescope) -> Comparison:
    """Compare the card's type with the docs', binder by binder, then the conclusion."""
    card_binders, card_body = _canonical(*card)
    docs_binders, docs_body = _canonical(*docs)
    bound_types: list[str] = []
    reordered: list[str] = []
    k = 0
    while k < min(len(card_binders), len(docs_binders)):
        c, d = card_binders[k], docs_binders[k]
        if _same_binder(c, d, bound_types):
            k += 1
            continue
        end = _instance_run(card_binders, k)
        if end > k and end == _instance_run(docs_binders, k) and _reordered(
            card_binders[k:end], docs_binders[k:end], bound_types
        ):
            reordered += [b.shown for b in docs_binders[k:end]]
            k = end
            continue
        return Comparison(f"binder {k + 1}: the docs have `{d.shown}` where the card has `{c.shown}`")
    if len(card_binders) != len(docs_binders):
        more, side = (docs_binders, "docs") if len(docs_binders) > len(card_binders) else (card_binders, "card")
        extra = more[min(len(card_binders), len(docs_binders))]
        return Comparison(
            f"the docs have {len(docs_binders)} binders and the card {len(card_binders)}; "
            f"the first extra one, in the {side}: `{extra.shown}`"
        )
    if not _same(card_body, docs_body, bound_types):
        return Comparison(f"conclusion: the docs have `{show(docs[1])}` where the card has `{show(card[1])}`")
    notes = []
    if bound_types:
        notes.append("types the docs write on bound variables and the card leaves out (" + ", ".join(
            f"`{x}`" for x in dict.fromkeys(bound_types)) + ")")
    if reordered:
        notes.append("instance arguments in another order in the docs (" + " ".join(f"`{x}`" for x in reordered) + ")")
    return Comparison(None, tuple(notes))
