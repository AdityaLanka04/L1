"""Explicit, one-way snapshots from an instructor's own learning tools."""
import json
from fastapi import HTTPException

import models as m
from services.answer_validation import resolve_option_answer
from services.course_context import read_file
from services.storage_service import StorageService
from services.study import normalize_artifact_markdown

LIBRARY = {
    'notes': (m.Note, 'Notes', 'title'),
    'flashcards': (m.FlashcardSet, 'Flashcards', 'title'),
    'quiz': (m.QuestionSet, 'Question Bank', 'title'),
    'path': (m.LearningPath, 'Learning Paths', 'title'),
    'map': (m.KnowledgeRoadmap, 'Knowledge Map', 'title'),
    'context': (m.ContextDocument, 'ContextHub', 'filename'),
    'study': (m.StudyMaterial, 'Study materials', 'title'),
    'paper': (m.StudyPaper, 'Study papers', 'title'),
    'slides': (m.UploadedSlide, 'Slides', 'original_filename'),
}


def private_query(db, uid, key):
    if key not in LIBRARY:
        raise HTTPException(404, 'Unknown library.')
    model = LIBRARY[key][0]
    query = db.query(model).filter_by(user_id=uid)
    if key == 'notes':
        query = query.filter_by(is_deleted=False)
    if key == 'study':
        query = query.filter(model.status.in_(['ready', 'confirmed']), model.text.is_not(None))
    if key == 'slides':
        query = query.filter(model.extracted_text.is_not(None))
    if key == 'context':
        query = query.filter_by(status='ready')
    return query


def library(db, uid):
    result = []
    for key, (model, label, field) in LIBRARY.items():
        rows = private_query(db, uid, key).with_entities(model.id, getattr(model, field)).order_by(
            model.uploaded_at.desc() if key == 'slides' else model.created_at.desc())
        result.extend({'type': key, 'label': label, 'id': str(i), 'title': title or label} for i, title in rows)
    return result


def as_mcq(prompt, options, answer, explanation, source):
    if isinstance(options, str):
        try:
            options = json.loads(options)
        except ValueError:
            return None
    if not isinstance(options, list) or not 2 <= len(options) <= 6 or not all(isinstance(v, str) for v in options):
        return None
    resolved = answer if answer in options else resolve_option_answer(answer, options)
    if not prompt or resolved not in options:
        return None
    return dict(prompt=prompt, options=options, correct_index=options.index(resolved),
                explanation=explanation or '', source=source)


def snapshot(db, uid, key, item_id):
    query = private_query(db, uid, key)
    if key != 'path':
        if not item_id.isdigit() or len(item_id) > 10:
            raise HTTPException(404, 'Library item unavailable.')
        item_id = int(item_id)
    row = query.filter_by(id=item_id).first()
    if not row:
        raise HTTPException(404, 'Library item unavailable.')
    title = (getattr(row, LIBRARY[key][2]) or LIBRARY[key][1])[:180]
    kind = 'notes'
    omitted = 0
    if key == 'flashcards':
        kind = key
        cards = sorted(row.flashcards, key=lambda card: card.id)
        content = {'cards': [dict(question=c.question, answer=c.answer) for c in cards[:80]]}
        omitted = len(cards) - len(content['cards'])
    elif key in ('path', 'map'):
        kind = 'path'
        nodes = row.nodes if key == 'path' else db.query(m.KnowledgeNode).filter_by(
            roadmap_id=row.id, user_id=uid).order_by(m.KnowledgeNode.depth_level, m.KnowledgeNode.id).all()
        content = {'steps': [dict(title=n.title if key == 'path' else n.topic_name,
                                  body=n.description or getattr(n, 'ai_explanation', '') or '') for n in nodes[:50]]}
        omitted = len(nodes) - len(content['steps'])
    elif key in ('quiz', 'paper'):
        kind = 'quiz'
        if key == 'quiz':
            questions = [as_mcq(q.question_text, q.options, q.correct_answer, q.explanation, title)
                         for q in sorted(row.questions, key=lambda q: q.order_index or 0)]
        else:
            questions = [as_mcq(q.get('text'), q.get('options'), q.get('answer'), q.get('explanation'), title)
                         if q.get('type') == 'mcq' and not q.get('requires_figure') else None for q in row.questions]
        content = {'questions': [q for q in questions if q][:20]}
        omitted = len(questions) - len(content['questions'])
    else:
        if key == 'context':
            if row.storage_path:
                text = read_file(StorageService.get_storage().download_bytes(row.storage_path), row.filename)
            else:
                from services.context_store import get_document_chunks
                chunks = get_document_chunks(str(uid), [row.doc_id], max_chunks_per_doc=100, max_chars_per_chunk=4000)
                text = '\n\n'.join(c['text'] for c in chunks)
        else:
            text = row.content if key == 'notes' else row.text if key == 'study' else row.extracted_text
        text = normalize_artifact_markdown(text or '').strip()
        content = {'markdown': text[:40000]}
        omitted = len(text) - len(content['markdown'])
    if not any(content.values()):
        raise HTTPException(422, 'No readable items to review. For quizzes choose a set with text-only multiple-choice questions and answer keys.')
    return dict(title=title, chapter=title[:120], kind=kind, content=content, omitted=omitted)


def save_personal(db, uid, row):
    if row.kind == 'notes':
        target = m.Note(user_id=uid, title=row.title, content=row.content['markdown'], is_public=False)
        db.add(target)
        db.flush()
        return f'/notes/editor/{target.id}'
    if row.kind == 'flashcards':
        target = m.FlashcardSet(user_id=uid, title=row.title, description=row.chapter, is_public=False, source_type='class')
        db.add(target)
        db.flush()
        db.add_all(m.Flashcard(set_id=target.id, category=row.chapter[:50], **card) for card in row.content['cards'])
        return f'/flashcards/set/{target.id}'
    if row.kind == 'path':
        target = m.LearningPath(user_id=uid, title=row.title, topic_prompt=row.chapter, description=row.chapter,
                                total_nodes=len(row.content['steps']))
        db.add(target)
        db.flush()
        db.add(m.LearningPathProgress(user_id=uid, path_id=target.id))
        for i, step in enumerate(row.content['steps']):
            node = m.LearningPathNode(path_id=target.id, title=step['title'], description=step['body'], order_index=i)
            db.add(node)
            db.flush()
            db.add(m.LearningNodeProgress(user_id=uid, node_id=node.id, status='locked' if i else 'unlocked'))
        return f'/learning-paths/{target.id}'
    raise HTTPException(422, 'Open the class quiz to answer it.')
