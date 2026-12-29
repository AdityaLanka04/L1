"""Turn a teacher's personal study material into reviewable class drafts.

Nothing is saved here. Each converter returns drafts (checkpoint, lesson, written assignment)
that the teacher reviews in the normal editors, so the class always gets a fixed copy.
"""
import hashlib
import json
import re

from fastapi import HTTPException

import models
from services.answer_validation import answers_equivalent

MAX_QUESTIONS = 20
DIAGRAM_BLOCK = re.compile(r"```\s*(mermaid|diagram|mindmap)\s*\n(.*?)```", re.IGNORECASE | re.DOTALL)
MARKDOWN_IMAGE = re.compile(r"!\[([^\]]{0,300})\]\((https://[^\s)]{1,1500})\)")
FIGURE_WORDS = re.compile(r"\b(figure|fig\.|diagram|graph|chart|image|picture|shown (?:above|below)|the (?:circuit|map) below)\b", re.IGNORECASE)
WRITTEN_TYPES = {"short_answer", "essay", "long_answer", "fill_in_blank", "fill_blank", "numerical", "explain", "written"}


def _options(raw):
    try:
        values = json.loads(raw) if isinstance(raw, str) else (raw or [])
    except (TypeError, ValueError):
        return []
    out = []
    for v in values if isinstance(values, list) else []:
        text = (v.get("text") or v.get("label") or "") if isinstance(v, dict) else str(v)
        text = re.sub(r"^\s*[A-Fa-f][\).:]\s+", "", text.strip())
        if text:
            out.append(text[:1000])
    return out


def split_figure(text: str):
    """Separate a diagram or image from question text. Returns (prompt, figure | None)."""
    text = text or ""
    match = DIAGRAM_BLOCK.search(text)
    if match:
        return (text[:match.start()] + text[match.end():]).strip(), {"kind": "diagram", "content": match.group(2).strip()[:8000], "alt": ""}
    match = MARKDOWN_IMAGE.search(text)
    if match:
        return (text[:match.start()] + text[match.end():]).strip(), {"kind": "image", "content": match.group(2), "alt": match.group(1).strip()}
    return text.strip(), None


def _explanation(q, correct):
    text = (q.explanation or "").strip()
    return text[:3000] if len(text) >= 10 else f"The correct answer is {correct}."[:3000]


def from_question_set(qset) -> dict:
    source = f"Question Bank · {qset.title or 'Untitled set'}"[:1000]
    checkpoint, written, skipped = [], [], []
    for q in sorted(qset.questions, key=lambda x: (x.order_index or 0, x.id)):
        prompt, figure = split_figure(q.question_text)
        kind = (q.question_type or "").lower()
        if kind in {"multiple_choice", "true_false"}:
            options = _options(q.options) if kind == "multiple_choice" else ["True", "False"]
            matches = [i for i, o in enumerate(options) if answers_equivalent(o, q.correct_answer, options)]
            if len(options) < 2 or len(set(o.lower() for o in options)) != len(options) or len(matches) != 1:
                skipped.append({"prompt": prompt[:200], "reason": "The answer key does not match exactly one option."})
                continue
            if not figure and FIGURE_WORDS.search(prompt) and not re.search(r"\bdraw\b", prompt, re.IGNORECASE):
                skipped.append({"prompt": prompt[:200], "reason": "It refers to a figure that was not saved with the question. Add the image in the editor if you have it."})
                continue
            if len(prompt) < 5:
                skipped.append({"prompt": prompt[:200], "reason": "The question text is too short."})
                continue
            if len(checkpoint) >= MAX_QUESTIONS:
                skipped.append({"prompt": prompt[:200], "reason": f"A checkpoint holds at most {MAX_QUESTIONS} questions."})
                continue
            item = {"prompt": prompt[:2000], "options": options[:6], "correct_index": matches[0],
                    "explanation": _explanation(q, options[matches[0]]), "source": source}
            if figure:
                item["figure"] = figure
            checkpoint.append(item)
        elif len(prompt) >= 5:
            written.append({"prompt": prompt, "model_answer": (q.correct_answer or "").strip(), "figure": figure,
                            "points": max(1, int(q.points or 1))})
        else:
            skipped.append({"prompt": prompt[:200], "reason": "The question text is too short."})
    drafts = {"skipped": skipped}
    if checkpoint:
        drafts["checkpoint"] = {"title": (qset.title or "Imported checkpoint")[:180], "concept": ((qset.questions[0].topic if qset.questions else "") or qset.title or "Imported questions")[:120], "questions": checkpoint}
    if written:
        drafts["assignment"] = written_assignment(qset.title or "Written questions", written, source)
    return drafts


def _figure_text(figure):
    if not figure:
        return ""
    if figure["kind"] == "image":
        return f"\n   Figure: {figure['alt'] or 'image'} ({figure['content']})"
    return "\n   Diagram:\n```mermaid\n" + figure["content"] + "\n```"


def written_assignment(title, items, source):
    lines = [f"{i}. {it['prompt']}{_figure_text(it.get('figure'))}" for i, it in enumerate(items, 1)]
    rubric = [f"{i}. ({it['points']} pt{'s' if it['points'] != 1 else ''}) {it['model_answer'] or 'No model answer saved. Mark on reasoning.'}" for i, it in enumerate(items, 1)]
    return {"title": f"{title} · written answers"[:180], "assignment_type": "practice",
            "description": ("Answer each question in full sentences.\n\n" + "\n\n".join(lines) + f"\n\nSource: {source}")[:5000],
            "rubric_text": ("Model answers\n" + "\n".join(rubric))[:10000],
            "points_possible": float(min(1000, sum(it["points"] for it in items))), "status": "draft"}


def from_flashcards(fset) -> dict:
    source = f"Flashcards · {fset.title or 'Untitled set'}"[:1000]
    questions, plain = [], []
    for card in sorted(fset.flashcards, key=lambda c: c.id):
        q, a = (card.question or "").strip(), (card.answer or "").strip()
        wrong = [w for w in _options(card.wrong_options) if w.lower() != a.lower()][:3]
        if len(q) >= 5 and a and len(wrong) >= 1 and len(questions) < MAX_QUESTIONS and len(a) <= 1000:
            options = [a] + wrong
            # Deterministic position so re-imports match but the key is not always A.
            shift = int(hashlib.sha256(q.encode()).hexdigest(), 16) % len(options)
            options = options[shift:] + options[:shift]
            if len(set(o.lower() for o in options)) == len(options):
                questions.append({"prompt": q[:2000], "options": options, "correct_index": options.index(a), "explanation": f"The answer is {a}."[:3000] if len(a) >= 2 else f"The correct answer is {a}.", "source": source})
                continue
        if q and a:
            plain.append(f"Q: {q}\nA: {a}")
    drafts = {"skipped": []}
    if questions:
        drafts["checkpoint"] = {"title": (fset.title or "Flashcard check")[:180], "concept": (fset.title or "Flashcards")[:120], "questions": questions}
    if plain:
        drafts["lesson"] = lesson_draft(f"{fset.title or 'Flashcards'} · review", "Recall each answer before reading it.", "\n\n".join(plain), source)
    return drafts


def lesson_draft(title, objective, content, source):
    content = (content or "").strip()
    if len(content) < 20:
        raise HTTPException(422, "There is not enough text in this item to make a lesson.")
    return {"title": title[:180] or "Imported lesson", "objective": objective[:500], "content": (content[:29900] + f"\n\nSource: {source}")[:30000],
            "position": 1, "minutes": max(5, min(60, len(content.split()) // 200 or 5)), "status": "draft"}


def from_note(note) -> dict:
    from services.document_processor import extract_text_from_html
    raw = note.content or ""
    text = extract_text_from_html(raw.encode("utf-8"))[0] if "<" in raw else raw
    title = (note.title or "Notes").strip()
    return {"skipped": [], "lesson": lesson_draft(title, f"Understand the key ideas in {title}.", text, f"Notes · {title}")}


def from_context_document(doc, chunks) -> dict:
    text = "\n\n".join(c["text"] for c in chunks)
    title = (doc.filename or "Document").rsplit(".", 1)[0]
    return {"skipped": [], "lesson": lesson_draft(title, f"Read and understand {title}.", text, f"ContextHub · {doc.filename}")}


def library(db, user) -> dict:
    sets = db.query(models.QuestionSet).filter_by(user_id=user.id).order_by(models.QuestionSet.updated_at.desc()).limit(100).all()
    return {
        "question_sets": [{"id": s.id, "title": s.title or "Untitled set", "questions": len(s.questions),
                           "choice": sum((q.question_type or "") in {"multiple_choice", "true_false"} for q in s.questions),
                           "written": sum((q.question_type or "") not in {"multiple_choice", "true_false"} for q in s.questions)} for s in sets],
        "flashcard_sets": [{"id": f.id, "title": f.title, "cards": len(f.flashcards)} for f in db.query(models.FlashcardSet).filter_by(user_id=user.id).order_by(models.FlashcardSet.updated_at.desc()).limit(100)],
        "notes": [{"id": n.id, "title": n.title or "Untitled note"} for n in db.query(models.Note).filter(models.Note.user_id == user.id, models.Note.is_deleted.isnot(True)).order_by(models.Note.updated_at.desc()).limit(100)],
        "documents": [{"id": d.doc_id, "title": d.filename} for d in db.query(models.ContextDocument).filter_by(user_id=user.id, status="ready").order_by(models.ContextDocument.id.desc()).limit(100)],
    }


def build_drafts(db, user, source_type: str, source_id: str) -> dict:
    if source_type == "question_set":
        row = db.query(models.QuestionSet).filter_by(id=_int(source_id), user_id=user.id).first()
        if row: return from_question_set(row)
    elif source_type == "flashcard_set":
        row = db.query(models.FlashcardSet).filter_by(id=_int(source_id), user_id=user.id).first()
        if row: return from_flashcards(row)
    elif source_type == "note":
        row = db.query(models.Note).filter(models.Note.id == _int(source_id), models.Note.user_id == user.id, models.Note.is_deleted.isnot(True)).first()
        if row: return from_note(row)
    elif source_type == "document":
        from services import context_store
        row = db.query(models.ContextDocument).filter_by(doc_id=str(source_id), user_id=user.id, status="ready").first()
        if row:
            chunks = context_store.get_document_chunks(str(user.id), [row.doc_id], max_chunks_per_doc=40, max_chars_per_chunk=4000)
            return from_context_document(row, chunks)
    else:
        raise HTTPException(422, "Choose a Question Bank set, flashcard set, note or ContextHub document.")
    raise HTTPException(404, "That item is not in your library.")


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(404, "That item is not in your library.")
