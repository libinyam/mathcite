import pytest

from mathcite.adapters.base import Query
from mathcite.adapters.stackexchange.adapter import MATH_SE, MATHOVERFLOW, html_to_text, top_answers
from mathcite.schema import Kind, SourceType, UpstreamState
from mathcite.testing import live, replay


@pytest.mark.parametrize("adapter", [MATHOVERFLOW, MATH_SE], ids=lambda a: a.name)
def test_happy_maps_questions_with_attribution(adapter):
    result = replay(adapter, "happy")

    assert result.status.state == UpstreamState.ok
    assert result.status.quota_remaining is not None
    for record in result.records:
        assert record.kind == Kind.discussion
        assert record.source.type == SourceType.forum
        assert record.source.id == f"{adapter.name}/{record.upstream_id}"
        assert record.source.url and record.source.authors
        # The search endpoint sometimes leaves out a question's content_license; the
        # license then stays empty rather than guessed from the posting date.
        assert record.license.spdx is None or record.license.spdx.startswith("CC-BY-SA-")
        # Attribution names the author, the site and the post.
        assert record.license.attribution is not None
        assert record.source.authors[0] in record.license.attribution
        assert record.source.url in record.license.attribution
        assert "<p>" not in record.statement_latex
        for answer in record.answers:
            assert answer.id.startswith(f"{adapter.name}/")
            assert answer.url is not None and answer.license.attribution is not None
            assert answer.url.startswith(record.source.url)
            assert answer.authors and answer.authors[0] in answer.license.attribution
            assert answer.url in answer.license.attribution
            assert "<p>" not in answer.text


@pytest.mark.parametrize(
    ("adapter", "question", "answer", "author"),
    [
        (MATHOVERFLOW, "89670", "89716", "Bill Johnson"),
        (MATH_SE, "1852587", "1852630", "Tsemo Aristide"),
    ],
    ids=["mathoverflow", "math-se"],
)
def test_happy_answer_has_its_own_author_and_license(adapter, question, answer, author):
    records = {r.upstream_id: r for r in replay(adapter, "happy").records}
    record = records[question]

    # Recorded without the question's content_license (see the adapter notes),
    # while its answer carries one.
    assert record.license.spdx is None
    [kept] = record.answers
    assert kept.id == f"{adapter.name}/{answer}"
    assert kept.accepted
    assert kept.authors == [author]
    assert kept.license.spdx == "CC-BY-SA-3.0"
    assert kept.license.attribution is not None
    assert kept.license.attribution.startswith("Answer to ")
    assert kept.text


def test_unanswered_question_has_no_answers():
    records = {r.upstream_id: r for r in replay(MATHOVERFLOW, "happy").records}

    assert records["359824"].answers == []


def test_top_answers_puts_accepted_first_then_score_and_drops_downvoted():
    answers = [
        {"answer_id": 1, "score": 3},
        {"answer_id": 2, "score": 10},
        {"answer_id": 3, "score": -2, "is_accepted": True},
        {"answer_id": 4, "score": -1},
        {"answer_id": 5, "score": 0},
    ]

    assert [a["answer_id"] for a in top_answers(answers, keep=5)] == [3, 2, 1, 5]
    assert [a["answer_id"] for a in top_answers(answers)] == [3, 2]
    assert top_answers([]) == []


def test_throttle_is_data_not_an_exception():
    result = replay(MATHOVERFLOW, "synthetic-throttled")

    assert result.status.state == UpstreamState.rate_limited
    assert result.status.detail is not None
    assert "too many requests" in result.status.detail


def test_html_to_text_keeps_math():
    html = '<p>Let <span class="math-container">$X$</span> be &lt;compact&gt;.</p>\n<ul><li>a</li><li>b</li></ul>'
    assert html_to_text(html) == "Let $X$ be <compact>.\n\n- a\n- b"


@pytest.mark.live
@pytest.mark.parametrize("adapter", [MATHOVERFLOW, MATH_SE], ids=lambda a: a.name)
def test_live_response_still_maps(adapter):
    result = live(adapter, Query(text="contraction mapping fixed point", limit=1))

    assert result.status.state == UpstreamState.ok, result.status.detail
    assert result.status.detail is None  # not one result left out for its format
    assert result.records
