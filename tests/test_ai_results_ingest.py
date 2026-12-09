"""The ingestion readers, on tiny hand-made trees shaped like each repository's layout."""

import json
from pathlib import Path

import pytest

from mathcite.ai_results.check import sorry_outside_challenges
from mathcite.ai_results.ingest import Pin, build_catalog, lean_signature, read_formal_math, read_gemini, read_openai
from mathcite.schema import ClaimStatus, Kind

COMMIT = "0" * 40


def pin(name: str, layout: str, producer: str) -> Pin:
    return Pin(name=name, url=f"https://github.com/example/{name}", commit=COMMIT,
               license="Apache-2.0", producer=producer, layout=layout)


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


CHALLENGE = """namespace Foo

/-- The statement. -/
theorem bar (n : Nat) (h : 0 < n) :
    n ≠ 0 := by
  sorry

end Foo
"""


def openai_tree(root: Path) -> Path:
    return write(root, {
        "CONTENTS.md": (
            "**001. Example <i>family</i>.** Proves a thing. Then more.\n"
            "<table><tr><td>\n"
            "&emsp;[Formal paper](preprints/Formal-Paper/formal.pdf)\n"
            "We prove that every positive $n$ is nonzero.\n"
            "</td></tr></table>\n"
            "&emsp;[Sibling](preprints/Sibling/s.pdf)\n"
            "A sibling abstract.\n"
            "</td>\n"
            "**002. Lone result.** Says one thing. More.\n"
            "&emsp;[Paper only](preprints/Paper-Only/paper.pdf)\n"
            "An abstract with 2<sup>n</sup> &gt; $`n`$.\n"
            "</td>\n"
        ),
        "preprints/Formal-Paper/README.md": "# [Formal Paper](formal.pdf)\n\nMay 2026\n",
        "preprints/Sibling/README.md": "# [Sibling](s.pdf)\n",
        "preprints/Paper-Only/README.md": "# [Paper Only](paper.pdf)\n\nJune 2026\n",
        "preprints/Not-Listed/README.md": "# [Not Listed](x.pdf)\n",
        "lean/lean-toolchain": "leanprover/lean4:v4.34.1\n",
        "lean/formalization.yaml": "sources:\n  - id: ../preprints/Formal-Paper/formal.pdf\n",
        "lean/docs/001.md": (
            "[paper](../../preprints/Formal-Paper/formal.pdf) [sibling](../../preprints/Sibling/s.pdf)\n"
            "[c](../ComparatorChallenges/Bar.lean)\n"
        ),
        "lean/ComparatorChallenges/Bar.json": json.dumps(
            {"challenge_module": "ComparatorChallenges.Bar", "solution_module": "Solutions.Bar",
             "theorem_names": ["Foo.bar"]}),
        "lean/ComparatorChallenges/Bar.lean": CHALLENGE,
    })


def test_openai_reader_tiers_and_statements(tmp_path):
    entries = {e["source"].id: e for e in read_openai(pin("openai-math", "openai", "OpenAI"), openai_tree(tmp_path))}

    formal = entries["openai-math/Formal-Paper"]
    assert formal["ai_origin"].claim_status == ClaimStatus.formal
    assert formal["ai_origin"].toolchain == "leanprover/lean4:v4.34.1"
    assert formal["ai_origin"].checker_configs == ["lean/ComparatorChallenges/Bar.json"]
    assert formal["statement_latex"] == "We prove that every positive $n$ is nonzero."
    # The family has two papers: its title and summary are not put on either one, and the
    # card says the note does not tell which paper the Lean statement belongs to.
    assert formal["title"] is None and formal["statement_text"] is None
    assert formal["formal_scope"] == {"note": "lean/docs/001.md", "papers": 2}
    assert entries["openai-math/Sibling"]["ai_origin"].claim_status == ClaimStatus.formal
    assert formal["source"].year == 2026
    assert formal["formal"] == [{
        "name": "Foo.bar", "package": "openai-math",
        "type_signature": "theorem bar (n : Nat) (h : 0 < n) : n ≠ 0",
        "file": "lean/ComparatorChallenges/Bar.lean",
    }]

    paper = entries["openai-math/Paper-Only"]
    assert paper["ai_origin"].claim_status == ClaimStatus.paper
    assert paper["ai_origin"].toolchain is None
    assert paper["statement_latex"] == "An abstract with 2^(n) > $n$."
    assert paper["title"] == "Lone result"
    assert paper["statement_text"] == "Says one thing."
    assert paper["formal_scope"] is None

    # Not in CONTENTS.md yet: only the title, and nothing invented.
    unlisted = entries["openai-math/Not-Listed"]
    assert unlisted["statement_latex"] == "Not Listed"
    assert unlisted["title"] is None and unlisted["statement_text"] is None


def test_formal_math_reader_marks_formalizations_of_human_papers(tmp_path):
    root = write(tmp_path, {
        "README.md": (
            "| Project | Statement | Pins |\n|---|---|---|\n"
            "| [`zeta/`](zeta/) | Zeros of zeta, from arXiv:2608.13637. | Lean 4.30 |\n"
            "| [`own/`](own/) | A result Claude proved; [paper](own/paper.pdf) in the folder. | Lean 4.30 |\n"
        ),
        "zeta/README.md": "# Zeta <i>zeros</i>\n",
        "zeta/lean-toolchain": "leanprover/lean4:v4.30.0\n",
        "zeta/comparator.json": json.dumps({"challenge_module": "Zeta.Challenge", "theorem_names": ["Foo.bar"]}),
        "zeta/Zeta/Challenge.lean": CHALLENGE,
        "own/README.md": "# Own\n",
    })
    entries = {e["source"].id: e for e in read_formal_math(pin("fm", "formal-math", "Anthropic"), root)}

    zeta = entries["fm/zeta"]
    assert zeta["kind"] == Kind.theorem
    assert zeta["title"] == "Zeta zeros"
    assert zeta["ai_origin"].contribution == "formalization"
    assert zeta["ai_origin"].paper == "arXiv:2608.13637"
    assert zeta["ai_origin"].claim_status == ClaimStatus.formal
    assert zeta["formal"][0]["package"] == "fm/zeta"

    own = entries["fm/own"]
    assert own["statement_latex"] == "A result Claude proved; paper in the folder."
    assert own["ai_origin"].contribution == "result"
    assert own["ai_origin"].claim_status == ClaimStatus.paper
    assert own["formal"] == []


def test_gemini_reader_takes_the_first_theorem_and_guesses_no_lean_name(tmp_path):
    root = write(tmp_path, {
        "with-lean/latex/paper.tex": (
            "\\title{A {\\em nice} title\\\\ on two lines}\n"
            "\\begin{theorem}[Main]\\label{thm:main} Every $x$ is $x$. \\end{theorem}\n"
            "\\begin{theorem} Second. \\end{theorem}\n"
        ),
        "with-lean/lean/Main.lean": "theorem main : True := trivial\n",
        "with-lean/lean/lean-toolchain": "leanprover/lean4:v4.33.1\n",
        "paper-only/latex/paper.tex": "\\title{Only a paper}\nNo theorem environment.\n",
    })
    entries = {e["source"].id: e for e in read_gemini(pin("gm", "gemini", "Google DeepMind"), root)}

    lean = entries["gm/with-lean"]
    assert lean["statement_latex"] == "Every $x$ is $x$."
    assert lean["source"].label == "Main"
    assert lean["source"].title == "A {\\em nice} title on two lines"
    assert lean["ai_origin"].claim_status == ClaimStatus.formal
    assert lean["ai_origin"].path == "with-lean/lean"
    assert lean["formal"] == []

    paper = entries["gm/paper-only"]
    assert paper["kind"] == Kind.other
    assert paper["statement_latex"] == "Only a paper"
    assert paper["ai_origin"].claim_status == ClaimStatus.paper


def test_build_catalog_needs_every_pin_and_the_pinned_commit(tmp_path):
    pins = [pin("openai-math", "openai", "OpenAI")]
    with pytest.raises(ValueError, match="no checkout"):
        build_catalog({}, pins)
    root = openai_tree(tmp_path)
    with pytest.raises(ValueError, match="manifest pins"):
        build_catalog({"openai-math": root}, pins)  # not a git checkout
    catalog = build_catalog({"openai-math": root}, pins, verify_commit=False)
    assert catalog["sources"] == [{"name": "openai-math", "url": "https://github.com/example/openai-math",
                                   "commit": COMMIT, "entries": 4}]
    # Empty fields are left out of the stored entry, and defaults are not written.
    stored = next(e for e in catalog["entries"] if e["source"]["id"] == "openai-math/Not-Listed")
    assert "formal" not in stored and "title" not in stored
    assert "mathcite_build" not in stored["ai_origin"]


def test_lean_signature_tries_shorter_names():
    assert lean_signature(CHALLENGE, "Foo.bar") == "theorem bar (n : Nat) (h : 0 < n) : n ≠ 0"
    assert lean_signature(CHALLENGE, "Foo.baz") is None


def test_sorry_is_allowed_only_in_challenge_statements():
    log = (
        "Zeta/Challenge.lean:3:8: warning: declaration uses 'sorry'\n"
        "ComparatorChallenges/Bar.lean:4:8: warning: declaration uses 'sorry'\n"
        "Zeta/Proof.lean:10:8: warning: declaration uses 'sorry'\n"
    )
    assert sorry_outside_challenges(log) == ["Zeta/Proof.lean"]
