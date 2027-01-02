"""Conversions must not silently drop the end of long sources."""
from services.source_budget import GAP_MARKER, excerpt_evenly, fit_sources, prompt_note


def test_sources_that_fit_are_kept_whole():
    text, coverage = fit_sources(["# A\nalpha", "# B\nbeta"], budget=1_000)

    assert text == "# A\nalpha\n\n# B\nbeta"
    assert coverage == {"truncated": False, "included_chars": 17, "total_chars": 17,
                        "percent": 100, "warning": None}
    assert prompt_note(coverage) == ""


def test_the_end_of_a_long_source_reaches_the_model():
    body = "".join(f"[section {i:03d}] " + "x" * 200 for i in range(200))

    text, coverage = fit_sources([body], budget=12_000)

    assert len(text) <= 12_000
    assert "[section 000]" in text
    assert "[section 199]" in text[-400:]
    assert GAP_MARKER in text
    assert coverage["truncated"] is True
    assert 1 <= coverage["percent"] < 100
    assert "sampled evenly" in coverage["warning"]
    assert "every source" in prompt_note(coverage)


def test_short_sources_stay_whole_when_another_source_is_huge():
    short = "# Short note\nKeep every word of this."
    huge = "# Huge note\n" + "y" * 50_000

    text, coverage = fit_sources([huge, short], budget=10_000)

    assert short in text
    assert len(text) <= 10_000
    assert coverage["included_chars"] <= 10_000


def test_every_source_gets_a_share():
    sources = [f"# Source {i}\n" + str(i) * 20_000 for i in range(5)]

    text, _ = fit_sources(sources, budget=20_000)

    for i in range(5):
        assert f"# Source {i}" in text
        assert str(i) * 1_000 in text


def test_empty_sources_are_skipped():
    text, coverage = fit_sources(["", None, "  ", "# Real\ncontent"], budget=1_000)

    assert text == "# Real\ncontent"
    assert coverage["total_chars"] == len("# Real\ncontent")


def test_excerpt_respects_its_limit():
    text = "abcdefghij" * 5_000
    for limit in (10, 1_499, 1_500, 7_777, 20_000):
        assert len(excerpt_evenly(text, limit)) <= limit
