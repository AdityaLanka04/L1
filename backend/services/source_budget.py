"""Fit several source texts into one prompt without silently dropping the end of them.

Conversions used to keep only the first 4,000 characters of the combined sources, so
material later in a long note, transcript or playlist never reached the model. This
module keeps everything when it fits. When it doesn't, it shares the budget fairly
between sources (short ones stay whole) and samples each long source evenly from start
to end, marking every gap. The returned coverage tells the caller, and the user, how
much of the material the model actually saw.
"""
import os

DEFAULT_SOURCE_CHAR_BUDGET = 40_000
MAX_EXCERPT_WINDOWS = 8
MIN_WINDOW_CHARS = 1_500
GAP_MARKER = "\n[… part of this source omitted …]\n"


def source_char_budget() -> int:
    try:
        return max(2_000, int(os.getenv("IMPORT_SOURCE_CHAR_BUDGET", DEFAULT_SOURCE_CHAR_BUDGET)))
    except ValueError:
        return DEFAULT_SOURCE_CHAR_BUDGET


def excerpt_evenly(text: str, limit: int) -> str:
    """Up to `limit` characters taken from evenly spaced windows across the whole text."""
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    windows = max(1, min(MAX_EXCERPT_WINDOWS, limit // MIN_WINDOW_CHARS))
    size = max(1, (limit - len(GAP_MARKER) * (windows - 1)) // windows)
    if windows == 1:
        return text[:limit]
    step = (len(text) - size) / (windows - 1)
    pieces = [text[round(i * step): round(i * step) + size] for i in range(windows)]
    return GAP_MARKER.join(pieces)


def fit_sources(blocks, budget: int | None = None, separator: str = "\n\n"):
    """Join source blocks within `budget` characters.

    Returns (text, coverage). coverage = {"truncated", "included_chars", "total_chars",
    "percent", "warning"}; warning is None when everything fit.
    """
    budget = budget or source_char_budget()
    blocks = [block for block in (str(b or "").strip() for b in blocks) if block]
    total = sum(len(block) for block in blocks)
    if total <= budget:
        text = separator.join(blocks)
        return text, {"truncated": False, "included_chars": total, "total_chars": total,
                      "percent": 100, "warning": None}

    # Water-filling: give each source an equal share, let short sources keep all of
    # theirs and pass what they don't need on to the longer ones.
    allocation = {}
    remaining = budget - len(separator) * (len(blocks) - 1)
    order = sorted(range(len(blocks)), key=lambda i: len(blocks[i]))
    for position, index in enumerate(order):
        share = remaining // (len(order) - position)
        allocation[index] = min(len(blocks[index]), share)
        remaining -= allocation[index]

    parts = [excerpt_evenly(block, allocation[i]) for i, block in enumerate(blocks)]
    included = sum(min(len(block), allocation[i]) for i, block in enumerate(blocks))
    percent = max(1, min(99, round(included * 100 / total)))
    warning = (
        f"Your sources were longer than one request can read, so the AI used about {percent}% "
        "of the text, sampled evenly from every source. Convert fewer or shorter sources "
        "at a time for full coverage."
    )
    return separator.join(parts), {"truncated": True, "included_chars": included,
                                   "total_chars": total, "percent": percent, "warning": warning}


def prompt_note(coverage: dict) -> str:
    """Tells the model the text has gaps so it spreads questions across what it was given."""
    if not coverage.get("truncated"):
        return ""
    return ("\nThe sources below are evenly spaced excerpts; gaps are marked. Cover material "
            "from every source and every excerpt, not only the beginning.\n")
