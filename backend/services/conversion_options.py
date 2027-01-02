"""Validated conversion settings shared by the import/export routes and service.

The conversion dialog offers a count, difficulty, depth and note format. Before this
module several paths accepted them and then ignored them. Every path now reads the same
normalised values, and the AI prompts spell out what each one means.
"""
from typing import Optional

DIFFICULTIES = ("easy", "medium", "hard")
DEPTHS = ("surface", "standard", "deep")
NOTE_FORMATS = ("structured", "qa", "summary")

_DIFFICULTY_ALIASES = {"beginner": "easy", "intermediate": "medium", "advanced": "hard"}
_FORMAT_ALIASES = {"study_guide": "structured", "outline": "structured", "q&a": "qa", "list": "summary"}

_DIFFICULTY_RULES = {
    "easy": "Easy: direct recall of facts, terms and definitions, in plain wording.",
    "medium": "Medium: applied understanding, such as comparisons, cause and effect, and one-step application.",
    "hard": "Hard: analysis and multi-step reasoning, with plausible distractors and no simple one-fact recall.",
}
_DEPTH_RULES = {
    "surface": "Depth: surface. Keep each item to the core fact or definition.",
    "standard": "Depth: standard. Pair each key fact with the reason or context that explains it.",
    "deep": "Depth: deep. Connect ideas across the material, include edge cases and why they matter.",
}


def normalize_difficulty(value, default: str = "medium") -> str:
    text = str(value or "").strip().lower()
    text = _DIFFICULTY_ALIASES.get(text, text)
    return text if text in DIFFICULTIES else default


def normalize_depth(value) -> Optional[str]:
    text = str(value or "").strip().lower()
    return text if text in DEPTHS else None


def normalize_note_format(value, default: str = "structured") -> str:
    text = str(value or "").strip().lower()
    text = _FORMAT_ALIASES.get(text, text)
    return text if text in NOTE_FORMATS else default


def clamp_count(value, default: Optional[int], low: int = 1, high: int = 50) -> Optional[int]:
    """A whole number within [low, high]; `default` when missing or not a number."""
    if value is None or value == "":
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def generation_rules(difficulty: Optional[str] = None, depth: Optional[str] = None) -> str:
    """Prompt lines describing the requested difficulty and depth."""
    lines = []
    if difficulty:
        lines.append(_DIFFICULTY_RULES[normalize_difficulty(difficulty)])
    if depth and normalize_depth(depth):
        lines.append(_DEPTH_RULES[normalize_depth(depth)])
    return "\n".join(lines)


def note_format_rules(note_format: str) -> str:
    """Prompt lines for AI-written notes in the chosen format."""
    return {
        "structured": "Format: structured study notes with <h1>/<h2>/<h3> headings and short paragraphs.",
        "qa": "Format: a question-and-answer study guide. Each item is a <p><strong>Q:</strong> …</p> "
              "followed by <p><strong>A:</strong> …</p>.",
        "summary": "Format: a concise summary. Use a short intro paragraph, then <ul><li> bullet points "
                   "with the key ideas; no long sections.",
    }[normalize_note_format(note_format)]
