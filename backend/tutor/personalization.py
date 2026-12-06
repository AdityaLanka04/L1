"""Keep account-wide learning history subordinate to the current request."""
from __future__ import annotations

import re
from dataclasses import replace

from tutor.state import StudentState


# A mention in a correction is not a request for remedial teaching. Be
# conservative: missing one personalization opportunity is better than
# doubling down on an unwanted topic.
_CORRECTION = re.compile(
    r"\b(?:irrelevant|unrelated|off[- ]topic|not relevant|stop|wrong topic)\b"
    r"|\b(?:why|how)\b.{0,100}\b(?:relevant|related|relate|help|helpful|connection)\b"
    r"|\b(?:is|are)\b.{0,100}\b(?:even relevant|relevant here|related to (?:this|that))\b"
    r"|\bwhy\b.{0,40}\b(?:bringing up|talking about|mentioning|discussing)\b"
    r"|\bwhat\b.{0,80}\b(?:have to do|has to do)\b"
    r"|\b(?:didn['’]?t|did not|don['’]?t|do not|never)\s+(?:ask|want|mention|include)\b"
    r"|\b(?:i asked|i['’]?m asking|i am asking|stick to|focus (?:on|only))\b",
    re.I,
)
_PROFILE_OVERVIEW = re.compile(
    r"\s*(?:(?:please|can you|could you)\s+)*"
    r"(?:what are|show(?: me)?|list|review|summarize|help me (?:review|practice|improve))\s+"
    r"my\s+(?:weaknesses|weak (?:areas|spots|topics)|strengths(?: and weaknesses)?)"
    r"(?:\s+(?:overall|across (?:all )?subjects|please))?[?.!]*\s*",
    re.I,
)

_TOPIC_CORRECTION = re.compile(
    r"\b(?:irrelevant|unrelated|off[- ]topic|wrong topic)\b"
    r"|\b(?:why|how|is|are)\b.{0,100}\brelevant\b"
    r"|\bwhy\b.{0,40}\b(?:bringing up|talking about|mentioning|discussing)\b"
    r"|\bwhat\b.{0,80}\b(?:have to do|has to do)\b"
    r"|\bi (?:asked|was asking)\b.{0,100}\b(?:not|instead|about)\b"
    r"|\b(?:didn['’]?t|did not|never)\s+ask\b"
    r"|[,;]\s*not\s+(?:about\s+)?\w",
    re.I,
)


def is_topic_correction(text: str) -> bool:
    """Recognize feedback about the assistant's topic, not a learning attempt."""
    return bool(_TOPIC_CORRECTION.search(text or ""))


def scope_student_state(student: StudentState | None, user_input: str) -> StudentState | None:
    """Return a copy containing only explicitly relevant subject information.

    Never infer the new question's subject from profile data or an earlier
    assistant answer (which may itself have introduced an irrelevant topic).
    """
    if student is None:
        return None
    from services.weakness_model import matches_message

    topics = [*student.weaknesses, *student.strengths, student.current_subject,
              *(item["label"] for item in student.matched_weaknesses)]
    explicitly_excludes_topic = any(
        label and re.search(r"\bnot\s+(?:about\s+)?" + re.escape(label) + r"\b", user_input or "", re.I)
        for label in topics
    )
    correction = bool(_CORRECTION.search(user_input or "")) or explicitly_excludes_topic
    overview = not correction and bool(_PROFILE_OVERVIEW.fullmatch(user_input or ""))

    def relevant(label: str) -> bool:
        return not correction and (overview or matches_message(label, user_input))

    return replace(
        student,
        strengths=[label for label in student.strengths if relevant(label)],
        weaknesses=[label for label in student.weaknesses if relevant(label)],
        weakness_scores=[item for item in student.weakness_scores if relevant(item["label"])],
        matched_weaknesses=[item for item in student.matched_weaknesses if relevant(item["label"])],
        current_subject=student.current_subject if relevant(student.current_subject) else "",
    )
