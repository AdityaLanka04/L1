"""Apply a class assignment's AI policy inside the student's personal AI tools.

When a student's message to personal AI Chat substantially matches one of their own open class
assignments (for example a pasted question), the teacher's policy for that assignment applies:
  restricted -> the server answers with a fixed notice and never calls the model
  guided     -> the model is instructed to coach with hints, not give answers or drafts
  open       -> no change
Matching uses overlapping word sequences, so a short topic question ("what is osmosis?") is not
blocked just because an assignment mentions osmosis.
"""
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import models

logger = logging.getLogger(__name__)

WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?")
SHINGLE = 4            # words per overlapping sequence
MIN_SHARED = 3         # sequences that must match
MIN_SHARE_OF_MESSAGE = 0.35
GRACE = timedelta(days=2)  # late work still counts as the assignment
STOP = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "for", "is", "are", "be", "with", "by", "as", "at", "it", "this", "that"}


@dataclass
class Match:
    policy: str
    assignment_id: int
    title: str
    course_code: str
    teacher: str
    score: float


def _shingles(text: str) -> set[tuple]:
    words = [w for w in WORD.findall((text or "").lower()) if w not in STOP]
    return {tuple(words[i:i + SHINGLE]) for i in range(len(words) - SHINGLE + 1)}


def open_assignments(db, user):
    """Published, not-yet-finished assignments with a non-open policy in the student's active classes."""
    if getattr(user, "account_role", None) != "student":
        return []
    from routes.institution.helpers import _active_section_ids, _display_name
    section_ids = _active_section_ids(db, user)
    if not section_ids:
        return []
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = db.query(models.Assignment).filter(
        models.Assignment.section_id.in_(section_ids),
        models.Assignment.status == "published",
        models.Assignment.ai_policy.in_(("restricted", "guided")),
    ).all()
    done = {s.assignment_id for s in db.query(models.Submission).filter(
        models.Submission.student_id == user.id,
        models.Submission.assignment_id.in_([a.id for a in rows] or [0]),
        models.Submission.status.in_(("submitted", "graded")),
    )} if rows else set()
    out = []
    for a in rows:
        due = a.due_at.replace(tzinfo=None) if a.due_at and a.due_at.tzinfo else a.due_at
        if a.id in done or (due and due + GRACE < now):
            continue
        out.append((a, _display_name(a.section.instructor) if a.section and a.section.instructor else "your teacher"))
    return out


def check(db, user, message: str):
    """Return the strongest matching assignment policy for this message, or None."""
    try:
        message_shingles = _shingles(message)
        if len(message_shingles) < MIN_SHARED:
            return None
        best = None
        for assignment, teacher in open_assignments(db, user):
            text = "\n".join(filter(None, [assignment.title, assignment.description]))
            source = _shingles(text)
            shared = len(message_shingles & source)
            score = shared / len(message_shingles)
            # Require substantial overlap on both sides for reordered questions.
            # Complete pasted prompts also count when surrounded by unrelated text.
            terms = {word for phrase in message_shingles for word in phrase}
            target = {word for phrase in source for word in phrase}
            common = len(terms & target)
            reordered = common >= 8 and common >= .7 * len(terms) and common >= .6 * len(target)
            pasted = shared >= MIN_SHARED and (score >= MIN_SHARE_OF_MESSAGE or shared >= .75 * len(source))
            if reordered or pasted:
                score = max(score, common / len(terms) if reordered else 0)
                candidate = Match(assignment.ai_policy, assignment.id, assignment.title,
                                  assignment.section.course.code if assignment.section and assignment.section.course else "", teacher, score)
                rank = (candidate.policy == "restricted", score)
                if not best or rank > (best.policy == "restricted", best.score):
                    best = candidate
        return best
    except Exception:  # never break personal chat because of a policy lookup
        logger.warning("Class AI policy check failed", exc_info=True)
        return None


def restricted_reply(match: Match) -> str:
    return (f"This looks like **{match.title}**{f' for {match.course_code}' if match.course_code else ''}. "
            f"{match.teacher} set this assignment to **no AI help**, so I can't answer, solve, draft or check it.\n\n"
            "You can still:\n- reread your class lessons and materials for this topic,\n"
            "- message your teacher from **Ask my teacher**,\n"
            "- ask me about a different example once you've submitted.")


def guided_instructions(match: Match | None) -> str:
    if not match or match.policy != "guided":
        return ""
    return ("[Class AI policy: GUIDED] The student is working on a graded class assignment "
            f"(\"{match.title}\") whose teacher allows guided help only. Coach them: ask what they have tried, "
            "explain the underlying idea with a different example, and give one hint at a time. Do not give the final answer, "
            "complete calculations, or write any part of the submission for them, even if asked directly.\n\n")


def public(match: Match | None):
    if not match:
        return None
    return {"policy": match.policy, "assignment_id": match.assignment_id, "title": match.title, "course_code": match.course_code}
