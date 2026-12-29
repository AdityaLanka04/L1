"""Generate study drafts (notes, flashcards, a quiz or a learning path) from one class material.

The model only sees the material's own extracted text and is told to stay inside it. Output is
validated and returned as the same drafts the library import produces, so the teacher reviews
every answer key and lesson before anything reaches students.
"""
import json
import logging
import re

from fastapi import HTTPException

from services.class_library_import import lesson_draft, lessons_draft

logger = logging.getLogger(__name__)
MAX_SOURCE_CHARS = 24000
KINDS = {"notes", "flashcards", "quiz", "path"}

PROMPTS = {
    "notes": 'Write clear study notes for students from the SOURCE. Use short headings and bullet points. '
             'Return {"title": str, "objective": str, "notes": str}.',
    "flashcards": 'Write 8 to 15 flashcards that test the most important facts and ideas in the SOURCE. '
                  'Return {"title": str, "cards": [{"front": str, "back": str}]}.',
    "quiz": 'Write 5 to 10 multiple-choice questions that check understanding of the SOURCE. Each has 4 distinct options, '
            'exactly one correct, and a one-sentence explanation that cites the SOURCE. '
            'Return {"title": str, "concept": str, "questions": [{"prompt": str, "options": [str, str, str, str], "correct_index": int, "explanation": str}]}.',
    "path": 'Break the SOURCE into 3 to 8 ordered learning steps, from foundations to application. Each step teaches one idea in 120-300 words. '
            'Return {"title": str, "steps": [{"title": str, "objective": str, "content": str}]}.',
}


def material_text(db, user, section, material) -> str:
    """Extract readable text from a class file or link (same pipeline as ContextHub)."""
    from routes.context import _download_url, _is_safe_url, name_for_download
    from routes.institution.materials import _file_name, contexthub_ready
    from services.document_processor import process_upload
    from services.storage_service import StorageService
    if not contexthub_ready(material):
        raise HTTPException(422, "Cerbyl can't read this material's text. Use a PDF, Word, PowerPoint, text, image or web link.")
    if material.storage_path:
        try:
            data = StorageService.get_storage().download_bytes(material.storage_path)
        except Exception:
            raise HTTPException(404, "The class file could not be read. Upload it again.")
        filename = _file_name(material)
    else:
        url = (material.source_url or "").strip()
        if not _is_safe_url(url):
            raise HTTPException(422, "This link can't be read. Open it instead.")
        data, content_type, hint = _download_url(url)
        filename = name_for_download(url, data, content_type, hint, fallback_title=material.title)
    result = process_upload(file_bytes=data, filename=filename)
    chunks = result.get("chunks") or []
    text = "\n\n".join(c if isinstance(c, str) else c.get("text", "") for c in chunks).strip()
    if len(text) < 200:
        raise HTTPException(422, result.get("error") or "There is not enough text in this material to generate from.")
    return text[:MAX_SOURCE_CHARS]


def _ai():
    from deps import unified_ai
    return unified_ai


def _parse(raw: str) -> dict:
    raw = (raw or "").strip()
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    try:
        data = json.loads(match.group(0) if match else raw)
    except (ValueError, AttributeError):
        raise HTTPException(502, "The AI response could not be read. Try again.")
    if not isinstance(data, dict):
        raise HTTPException(502, "The AI response could not be read. Try again.")
    return data


def generate(kind: str, title: str, text: str) -> dict:
    if kind not in KINDS:
        raise HTTPException(422, "Choose notes, flashcards, a quiz or a learning path.")
    prompt = (f"You are helping a teacher prepare class material titled \"{title}\". Use ONLY facts stated in the SOURCE; "
              "do not add outside facts. Write for secondary or university students in plain English.\n"
              f"{PROMPTS[kind]}\n\nSOURCE:\n\"\"\"\n{text}\n\"\"\"")
    try:
        data = _parse(_ai().generate_json(prompt, 4000, 0.3))
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Class material generation failed: %s", exc)
        raise HTTPException(503, "AI is busy right now. Try again in a minute.")
    source = f"Class material · {title}"[:1000]
    name = str(data.get("title") or title)[:170]
    if kind == "notes":
        return {"skipped": [], "lesson": lesson_draft(name, str(data.get("objective") or f"Understand {title}.")[:500], str(data.get("notes") or ""), source)}
    if kind == "flashcards":
        cards = [c for c in data.get("cards") or [] if isinstance(c, dict) and str(c.get("front", "")).strip() and str(c.get("back", "")).strip()][:30]
        if not cards:
            raise HTTPException(502, "No usable flashcards came back. Try again.")
        content = "\n\n".join(f"Q: {str(c['front']).strip()}\nA: {str(c['back']).strip()}" for c in cards)
        return {"skipped": [], "lesson": lesson_draft(f"{name} · flashcards", "Recall each answer before reading it.", content, source)}
    if kind == "quiz":
        questions, skipped = [], []
        for q in data.get("questions") or []:
            try:
                options = [str(o).strip() for o in q.get("options") or []]
                index = int(q.get("correct_index"))
                prompt_text = str(q.get("prompt") or "").strip()
                if not (2 <= len(options) <= 6) or not 0 <= index < len(options) or len({o.lower() for o in options}) != len(options) or len(prompt_text) < 5 or any(not o for o in options):
                    raise ValueError
                explanation = str(q.get("explanation") or "").strip()
                questions.append({"prompt": prompt_text[:2000], "options": options, "correct_index": index,
                                  "explanation": (explanation if len(explanation) >= 10 else f"The correct answer is {options[index]}.")[:3000], "source": source})
            except (TypeError, ValueError, AttributeError):
                skipped.append({"prompt": str((q or {}).get("prompt", ""))[:200] if isinstance(q, dict) else "", "reason": "The generated question was incomplete or had an unclear answer key."})
        if not questions:
            raise HTTPException(502, "No usable questions came back. Try again.")
        return {"skipped": skipped, "checkpoint": {"title": name, "concept": str(data.get("concept") or title)[:120], "questions": questions[:20]}}
    steps = [(str(s.get("title") or "Step")[:170], str(s.get("objective") or "")[:480], str(s.get("content") or "")) for s in data.get("steps") or [] if isinstance(s, dict)]
    return lessons_draft(name, steps, source)
