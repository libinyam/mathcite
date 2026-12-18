"""Card ids and hard identity.

card_id is a promise: once a card has been cited by an id, the same source must
keep producing it. tests/test_ids.py pins the output; a change there is a
breaking change, not a refactor.
"""

from __future__ import annotations

import hashlib
import re
from urllib.parse import quote

from .schema import Source, SourceType

_ABBREV = {
    "theorem": "thm",
    "lemma": "lem",
    "proposition": "prop",
    "corollary": "cor",
    "definition": "def",
    "conjecture": "conj",
    "remark": "rem",
    "example": "ex",
}

# Sources whose id already names a single statement (a declaration, a thread,
# a ProofWiki page or a Stacks tag) need no anchor unless they carry a label.
# A preprint without a label stands for the whole manuscript (an AI-result
# repository entry, a Hexagon work), so its id needs no anchor either.
_ONE_STATEMENT_PER_ID = {SourceType.lean, SourceType.forum, SourceType.wiki, SourceType.preprint}


def label_slug(label: str) -> str:
    """'Theorem 3.2' -> 'thm-3.2'; 'Lemma 2.3 (b)' -> 'lem-2.3-b'."""
    words = label.strip().split()
    if words and words[0].lower() in _ABBREV:
        words[0] = _ABBREV[words[0].lower()]
    slug = re.sub(r"[^a-z0-9.]+", "-", "-".join(words).lower())
    return slug.strip("-.")


def _statement_hash(statement: str) -> str:
    normalized = " ".join(statement.split())
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:10]


def _anchor(source: Source, statement: str) -> str:
    if source.label:
        return "#" + label_slug(source.label)
    if source.type in _ONE_STATEMENT_PER_ID:
        return ""
    # No numbering: fall back to the statement itself, so the id is still stable.
    return "#h-" + _statement_hash(statement)


def mathlib_find_url(name: str) -> str:
    """The Mathlib docs' own redirect to a declaration, for when its module is not known."""
    return f"https://leanprover-community.github.io/mathlib4_docs/find/?pattern={quote(name)}#doc"


def make_card_id(source: Source, statement: str) -> str:
    """'arxiv:1703.00771v2#thm-1.1', 'lean:mathlib4/Foo.bar', 'forum:mathoverflow/89670'."""
    return f"{source.type}:{source.id}{source.version or ''}{_anchor(source, statement)}"


def dedupe_key(source: Source, statement: str) -> str:
    """Hard identity used for merging: like card_id, but versions of one source collapse."""
    return f"{source.type}:{source.id}{_anchor(source, statement)}"
