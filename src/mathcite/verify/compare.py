"""Turn a statement into something comparable: its words, and its formulas as tokens.

Both sides go through the same steps: the card's LaTeX, as the upstream copied
it, and the original's text, where each formula keeps its TeX (arXiv's HTML puts
it in `alttext`). Words outside formulas must match exactly. Formulas are
compared after removing what only changes how they look, because the converter
that made the HTML rewrites some TeX (`\\lbrack` becomes `[`); a formula that
still differs is reported, never silently accepted.

Citations, labels, cross-references and footnotes are left out on both sides:
the original shows them as numbers ("[2]", "Lemma 2.3") that the card's LaTeX
does not have.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass

# --- formulas ----------------------------------------------------------------

_MATH_TOKEN = re.compile(r"\\[A-Za-z]+\*?|\\.|\S")

# Tokens that change only spacing, sizing or grouping.
_LOOK_ONLY = frozenset(
    [
        r"\displaystyle", r"\textstyle", r"\scriptstyle", r"\scriptscriptstyle",
        r"\left", r"\right", r"\middle",
        r"\big", r"\Big", r"\bigg", r"\Bigg", r"\bigl", r"\bigr", r"\Bigl", r"\Bigr",
        r"\biggl", r"\biggr", r"\Biggl", r"\Biggr", r"\bigm", r"\Bigm",
        r"\,", r"\;", r"\:", r"\!", r"\quad", r"\qquad",
        r"\nonumber", r"\notag", r"\limits", r"\nolimits", r"\allowbreak",
        r"\mathstrut", r"\strut", r"\hfill", r"\nobreak", r"\relax", r"\ignorespaces",
        "{", "}", "&", r"\\", "~", r"\ ",
    ]
)

# Different spellings of the same symbol.
_SAME = {
    r"\le": r"\leq",
    r"\leqslant": r"\leq",
    r"\ge": r"\geq",
    r"\geqslant": r"\geq",
    r"\ne": r"\neq",
    r"\to": r"\rightarrow",
    r"\gets": r"\leftarrow",
    r"\lbrack": "[",
    r"\rbrack": "]",
    r"\lbrace": r"\{",
    r"\rbrace": r"\}",
    r"\vert": "|",
    r"\lvert": "|",
    r"\rvert": "|",
    r"\mid": "|",
    r"\Vert": r"\|",
    r"\lVert": r"\|",
    r"\rVert": r"\|",
    r"\colon": ":",
    r"\land": r"\wedge",
    r"\lor": r"\vee",
    r"\lnot": r"\neg",
    r"\dfrac": r"\frac",
    r"\tfrac": r"\frac",
    r"\varnothing": r"\emptyset",
    r"\textrm": r"\text",
    r"\mbox": r"\text",
    r"\hbox": r"\text",
    r"\mathrm": r"\text",
}

# A label or tag inside a formula is not part of what it says.
_MATH_DROP_WITH_ARG = re.compile(r"\\(?:label|tag\*?|eqref|ref|cite)\s*\{[^{}]*\}")


def math_tokens(tex: str) -> list[str]:
    tex = _MATH_DROP_WITH_ARG.sub(" ", tex)
    tokens = []
    for token in _MATH_TOKEN.findall(tex):
        token = _SAME.get(token, token)
        if token not in _LOOK_ONLY:
            tokens.append(token)
    return tokens


# --- words -------------------------------------------------------------------


def words(text: str) -> list[str]:
    """Lower-case words and numbers, accents removed: 'Poincaré' and 'Poincar\\'e' both give 'poincare'."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", plain.lower())


@dataclass(frozen=True)
class Comparable:
    words: tuple[str, ...]
    formulas: tuple[str, ...]  # each formula's TeX, as given, for reporting differences

    @property
    def math(self) -> tuple[str, ...]:
        """All formulas' tokens in order. Joined, so a display split into cells compares equal."""
        return tuple(t for f in self.formulas for t in math_tokens(f))


# --- the card's LaTeX ----------------------------------------------------------

_MATH_ENVS = (
    "equation", "align", "alignat", "gather", "multline", "flalign", "eqnarray",
    "displaymath", "math", "dmath",
)
_MATH_ENV = "|".join(re.escape(e) + r"\*?" for e in _MATH_ENVS)
_MATH_SPAN = re.compile(
    r"\$\$(?P<dd>.+?)\$\$"
    r"|(?<!\\)\$(?P<d>.+?)(?<!\\)\$"
    r"|\\\((?P<p>.+?)\\\)"
    r"|\\\[(?P<b>.+?)\\\]"
    rf"|\\begin\{{(?P<env>{_MATH_ENV})\}}(?P<e>.+?)\\end\{{(?P=env)\}}",
    re.DOTALL,
)
# Commands whose argument is not text of the statement: citations, labels, references,
# footnotes. Their optional [...] arguments go with them.
_DROP_WITH_ARG = (
    "cite", "citep", "citet", "citealp", "citealt", "citeauthor", "citeyear", "nocite",
    "label", "ref", "eqref", "cref", "Cref", "autoref", "pageref", "footnote", "index",
    "hspace", "vspace",
)
_ITEM_LABEL = re.compile(r"\\item\s*\[[^\]]*\]")
_ENV_MARK = re.compile(r"\\(?:begin|end)\s*\{[^}]*\}(?:\s*\[[^\]]*\])?")
# Accents sit on a letter: Poincar\'e, \"{o}, \c c. Removed with no space, so the word stays whole.
_ACCENT = re.compile(r"\\['\"^`~=.]|\\[uvHckrbd](?![A-Za-z])\s*")
_COMMAND = re.compile(r"\\[A-Za-z]+\*?|\\.")
_COMMENT = re.compile(r"(?<!\\)%[^\n]*")


def _drop_command_with_arg(tex: str, name: str) -> str:
    """Remove every \\name[opt]...{arg}, with a balanced {arg}."""
    pattern = re.compile(r"\\" + re.escape(name) + r"\*?\s*(?:\[[^\]]*\]\s*)*\{")
    out, pos = [], 0
    while match := pattern.search(tex, pos):
        out.append(tex[pos : match.start()])
        depth, i = 1, match.end()
        while i < len(tex) and depth:
            depth += {"{": 1, "}": -1}.get(tex[i], 0)
            i += 1
        pos = i
    out.append(tex[pos:])
    return "".join(out)


def from_latex(tex: str) -> Comparable:
    tex = _COMMENT.sub("", tex)
    for name in _DROP_WITH_ARG:
        tex = _drop_command_with_arg(tex, name)
    formulas, text = [], []
    pos = 0
    for match in _MATH_SPAN.finditer(tex):
        text.append(tex[pos : match.start()])
        formulas.append(next(g for g in (match["dd"], match["d"], match["p"], match["b"], match["e"]) if g is not None))
        text.append(" ")
        pos = match.end()
    text.append(tex[pos:])
    prose = "".join(text)
    prose = _ITEM_LABEL.sub(" ", prose)
    prose = _ENV_MARK.sub(" ", prose)
    prose = _ACCENT.sub("", prose)
    prose = _COMMAND.sub(" ", prose)  # \emph{word} keeps 'word'
    prose = prose.replace("{", "").replace("}", "")  # grouping only: x{y} reads 'xy'
    return Comparable(tuple(words(prose)), tuple(f.strip() for f in formulas))


# --- comparing ---------------------------------------------------------------


def similarity(a: Comparable, b: Comparable) -> float:
    return difflib.SequenceMatcher(None, a.words, b.words, autojunk=False).ratio()


def _quote(items: list[str], limit: int = 6) -> str:
    shown = " ".join(items[:limit])
    return f"'{shown}{' …' if len(items) > limit else ''}'"


def word_differences(original: Comparable, card: Comparable, limit: int = 3) -> list[str]:
    """Where the card's words differ from the original's, as short phrases."""
    out = []
    matcher = difflib.SequenceMatcher(None, original.words, card.words, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            continue
        theirs, ours = list(original.words[i1:i2]), list(card.words[j1:j2])
        if op == "delete":
            out.append(f"the original has {_quote(theirs)} where the card has nothing")
        elif op == "insert":
            out.append(f"the card has {_quote(ours)} that the original does not")
        else:
            out.append(f"the original has {_quote(theirs)} where the card has {_quote(ours)}")
        if len(out) == limit:
            break
    return out


def formula_differences(original: Comparable, card: Comparable, limit: int = 2) -> list[str]:
    """Formulas that differ even after normalizing, original first."""
    theirs = ["".join(math_tokens(f)) for f in original.formulas]
    ours = ["".join(math_tokens(f)) for f in card.formulas]
    out = []
    matcher = difflib.SequenceMatcher(None, theirs, ours, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            continue
        a = "; ".join(f"${f}$" for f in original.formulas[i1:i2]) or "nothing"
        b = "; ".join(f"${f}$" for f in card.formulas[j1:j2]) or "nothing"
        out.append(f"original {a} vs card {b}")
        if len(out) == limit:
            break
    return out
