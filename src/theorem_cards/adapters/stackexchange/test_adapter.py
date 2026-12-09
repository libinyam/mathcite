import pytest

from theorem_cards.adapters.base import Query
from theorem_cards.adapters.stackexchange.adapter import MATH_SE, MATHOVERFLOW, html_to_text
from theorem_cards.schema import Kind, SourceType, UpstreamState
from theorem_cards.testing import live, replay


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
        assert record.license.spdx.startswith("CC-BY-SA-")
        # Attribution names the author, the site and the post.
        assert record.source.authors[0] in record.license.attribution
        assert record.source.url in record.license.attribution
        assert "<p>" not in record.statement_latex


def test_throttle_is_data_not_an_exception():
    result = replay(MATHOVERFLOW, "synthetic-throttled")

    assert result.status.state == UpstreamState.rate_limited
    assert "too many requests" in result.status.detail


def test_html_to_text_keeps_math():
    html = '<p>Let <span class="math-container">$X$</span> be &lt;compact&gt;.</p>\n<ul><li>a</li><li>b</li></ul>'
    assert html_to_text(html) == "Let $X$ be <compact>.\n\n- a\n- b"


@pytest.mark.live
@pytest.mark.parametrize("adapter", [MATHOVERFLOW, MATH_SE], ids=lambda a: a.name)
def test_live_response_still_maps(adapter):
    result = live(adapter, Query(text="contraction mapping fixed point", limit=1))

    assert result.status.state == UpstreamState.ok, result.status.detail
    assert result.records
