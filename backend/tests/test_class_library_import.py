"""Teachers turn their own Question Bank sets, flashcards, notes and ContextHub documents into class drafts."""
import json

import pytest

from test_b2b_journey import world  # noqa: F401  (pytest fixture; also sets test env)
import models
from services import context_store

MERMAID = "```mermaid\ngraph LR\n  A[Battery] --> B[Resistor 4 ohm] --> A\n```"


def qset(db, owner, questions, title='Electric circuits'):
    s = models.QuestionSet(user_id=owner.id, title=title, total_questions=len(questions))
    db.add(s); db.flush()
    for i, (kind, text, options, answer, explanation) in enumerate(questions):
        db.add(models.Question(question_set_id=s.id, question_text=text, question_type=kind, options=json.dumps(options) if options is not None else None,
                               correct_answer=answer, explanation=explanation, order_index=i, topic='Current electricity', points=2 if kind == 'short_answer' else 1))
    db.commit(); db.refresh(s)
    return s


def drafts(c, sid, kind, source_id):
    r = c.post(f'/api/institution/educator/sections/{sid}/library-import', json={'source_type': kind, 'source_id': str(source_id)})
    assert r.status_code == 200, r.text
    return r.json()


def test_question_set_becomes_a_checkpoint_with_diagrams_and_a_written_assignment(world):
    db, users, c, login, org, sid, token = world
    s = qset(db, users[1], [
        ('multiple_choice', f'What current flows in this circuit with a 12 V battery?\n{MERMAID}', ['A) 2 A', 'B) 3 A', 'C) 4 A', 'D) 48 A'], 'B) 3 A', 'I = V / R = 12 / 4 = 3 A.'),
        ('true_false', 'Current is the same at every point in a series circuit.', None, 'True', ''),
        ('multiple_choice', 'Which meter in the figure below reads the largest value?', ['V1', 'V2', 'V3', 'V4'], 'V2', 'V2 is across the largest resistor.'),
        ('multiple_choice', 'Pick the SI unit of resistance from this photo ![label](https://cdn.example.org/ohm.png)', ['ohm', 'volt', 'ampere', 'watt'], 'ohm', 'Resistance is measured in ohms.'),
        ('multiple_choice', 'A broken key with no matching option', ['1', '2', '3', '4'], '5', 'Nothing matches.'),
        ('short_answer', 'Explain why the filament lamp gets dimmer when a second lamp is added in series.', None, 'Total resistance rises so the current falls; each lamp gets less power.', ''),
        ('essay', 'Compare series and parallel wiring for household circuits.', None, '', ''),
    ])
    login(1)
    library = c.get('/api/institution/educator/library').json()
    assert library['question_sets'] == [{'id': s.id, 'title': 'Electric circuits', 'questions': 7, 'choice': 5, 'written': 2}]
    out = drafts(c, sid, 'question_set', s.id)
    cp = out['checkpoint']
    assert cp['title'] == 'Electric circuits' and cp['concept'] == 'Current electricity'
    assert [q['prompt'][:20] for q in cp['questions']] == ['What current flows i', 'Current is the same ', 'Pick the SI unit of ']
    first = cp['questions'][0]
    assert first['options'] == ['2 A', '3 A', '4 A', '48 A'] and first['correct_index'] == 1  # letter prefixes removed
    assert first['figure'] == {'kind': 'diagram', 'content': 'graph LR\n  A[Battery] --> B[Resistor 4 ohm] --> A', 'alt': ''}
    assert '```' not in first['prompt']
    assert cp['questions'][1]['options'] == ['True', 'False'] and cp['questions'][1]['explanation'] == 'The correct answer is True.'
    assert cp['questions'][2]['figure'] == {'kind': 'image', 'content': 'https://cdn.example.org/ohm.png', 'alt': 'label'}
    reasons = {x['prompt'][:20]: x['reason'] for x in out['skipped']}
    assert 'figure that was not saved' in reasons['Which meter in the f'] and 'answer key' in reasons['A broken key with no']
    a = out['assignment']
    assert a['status'] == 'draft' and a['points_possible'] == 3.0
    assert '1. Explain why the filament lamp' in a['description'] and '2. Compare series and parallel' in a['description']
    assert '(2 pts) Total resistance rises' in a['rubric_text'] and 'No model answer saved' in a['rubric_text']

    # The drafts save through the normal editors, and students see the diagram but not the key.
    r = c.post(f'/api/institution/educator/sections/{sid}/checkpoints', json=cp); assert r.status_code == 201, r.text
    assert c.post(f"/api/institution/educator/checkpoints/{r.json()['id']}/approve").status_code == 200
    r = c.post('/api/institution/educator/assignments', json={**a, 'section_id': sid}); assert r.status_code == 201, r.text
    login(2)
    q = c.get(f'/api/institution/sections/{sid}/learning').json()['checkpoints'][0]['questions']
    assert q[0]['figure']['kind'] == 'diagram' and set(q[0]) == {'prompt', 'options', 'figure'} and set(q[1]) == {'prompt', 'options'}


def test_unsafe_figures_are_rejected_by_the_editor(world):
    db, users, c, login, org, sid, token = world; login(1)
    base = {'prompt': 'Which component is shown?', 'options': ['Resistor', 'Diode'], 'correct_index': 0, 'explanation': 'It is a resistor symbol.', 'source': 'Lesson 2'}
    for figure in [{'kind': 'image', 'content': 'http://insecure.example/a.png'}, {'kind': 'image', 'content': 'javascript:alert(1)'}, {'kind': 'video', 'content': 'https://x.example/v.mp4'}]:
        r = c.post(f'/api/institution/educator/sections/{sid}/checkpoints', json={'title': 'Figures', 'concept': 'Circuits', 'questions': [{**base, 'figure': figure}]})
        assert r.status_code == 422, figure


def test_flashcards_with_distractors_become_questions_and_the_rest_a_review_lesson(world):
    db, users, c, login, org, sid, token = world
    f = models.FlashcardSet(user_id=users[1].id, title='Cell biology'); db.add(f); db.flush()
    db.add(models.Flashcard(set_id=f.id, question='Which organelle makes ATP?', answer='Mitochondrion', wrong_options=json.dumps(['Ribosome', 'Nucleus', 'Golgi body'])))
    db.add(models.Flashcard(set_id=f.id, question='What does the cell membrane control?', answer='What enters and leaves the cell'))
    db.commit(); login(1)
    out = drafts(c, sid, 'flashcard_set', f.id)
    q = out['checkpoint']['questions'][0]
    assert sorted(q['options']) == ['Golgi body', 'Mitochondrion', 'Nucleus', 'Ribosome'] and q['options'][q['correct_index']] == 'Mitochondrion'
    assert drafts(c, sid, 'flashcard_set', f.id)['checkpoint']['questions'][0]['options'] == q['options']  # stable
    assert 'Q: What does the cell membrane control?\nA: What enters and leaves the cell' in out['lesson']['content']
    assert out['lesson']['status'] == 'draft'


def test_notes_and_contexthub_documents_become_lessons(world, monkeypatch):
    db, users, c, login, org, sid, token = world
    note = models.Note(user_id=users[1].id, title='Ohm’s law', content='<h1>Ohm’s law</h1><p>Voltage equals current times resistance in an ohmic conductor at constant temperature.</p><script>x()</script>')
    doc = models.ContextDocument(user_id=users[1].id, doc_id='doc-1', filename='Circuits chapter.pdf', file_type='pdf', status='ready', scope='private', chunk_count=2)
    db.add_all([note, doc]); db.commit()
    monkeypatch.setattr(context_store, 'get_document_chunks', lambda uid, ids, **kw: [{'text': 'A series circuit has one path for current.'}, {'text': 'A parallel circuit has several branches.'}] if uid == str(users[1].id) else [])
    login(1)
    lesson = drafts(c, sid, 'note', note.id)['lesson']
    assert lesson['title'] == 'Ohm’s law' and 'Voltage equals current times resistance' in lesson['content'] and 'x()' not in lesson['content']
    lesson = drafts(c, sid, 'document', 'doc-1')['lesson']
    assert lesson['title'] == 'Circuits chapter' and 'several branches' in lesson['content'] and lesson['content'].endswith('Source: ContextHub · Circuits chapter.pdf')
    assert c.post(f'/api/institution/educator/sections/{sid}/lessons', json=lesson).status_code == 201


def test_only_your_own_library_and_your_own_classes(world):
    db, users, c, login, org, sid, token = world
    mine = qset(db, users[0], [('true_false', 'Electrons flow from negative to positive.', None, 'True', 'Conventional current is the opposite.')])
    login(1)
    r = c.post(f'/api/institution/educator/sections/{sid}/library-import', json={'source_type': 'question_set', 'source_id': str(mine.id)})
    assert r.status_code == 404  # the owner's set, not the teacher's
    assert c.post(f'/api/institution/educator/sections/{sid}/library-import', json={'source_type': 'playlist', 'source_id': '1'}).status_code == 422
    login(2)
    assert c.get('/api/institution/educator/library').status_code == 403
    teacher_set = qset(db, users[1], [('true_false', 'Electrons flow from negative to positive.', None, 'True', 'Conventional current is the opposite.')])
    login(0)  # the owner does not teach this class
    assert c.post(f'/api/institution/educator/sections/{sid}/library-import', json={'source_type': 'question_set', 'source_id': str(teacher_set.id)}).status_code in {403, 404}


def test_learning_paths_knowledge_maps_slides_and_study_files_become_lessons(world):
    db, users, c, login, org, sid, token = world
    teacher = users[1]
    path = models.LearningPath(user_id=teacher.id, title='Mechanics basics', topic_prompt='mechanics')
    db.add(path); db.flush()
    db.add_all([
        models.LearningPathNode(path_id=path.id, order_index=2, title='Newton\u2019s second law', description='Relate force and acceleration.',
                                introduction='Force equals mass times acceleration for a body of constant mass.', core_sections=json.dumps([{'title': 'Units', 'content': 'Force is measured in newtons, mass in kilograms.'}])),
        models.LearningPathNode(path_id=path.id, order_index=1, title='Forces', introduction='A force is a push or a pull that can change motion.', summary=['Forces have size and direction.']),
        models.LearningPathNode(path_id=path.id, order_index=3, title='Empty step'),
    ])
    roadmap = models.KnowledgeRoadmap(user_id=teacher.id, title='Cells', root_topic='Cells'); db.add(roadmap); db.flush()
    root = models.KnowledgeNode(user_id=teacher.id, roadmap_id=roadmap.id, topic_name='Cells', ai_explanation='Cells are the basic units of life in every organism.')
    db.add(root); db.flush(); roadmap.root_node_id = root.id
    db.add(models.KnowledgeNode(user_id=teacher.id, roadmap_id=roadmap.id, parent_node_id=root.id, topic_name='Mitochondria', ai_explanation='Mitochondria release energy from glucose during respiration.', key_concepts=json.dumps(['ATP', 'aerobic respiration'])))
    slides = models.UploadedSlide(user_id=teacher.id, filename='s.pptx', original_filename='Waves lecture.pptx', file_path='x', file_size=1, file_type='pptx', extracted_text='Slide 1: Waves transfer energy without transferring matter.')
    study = models.UploadedDocument(user_id=teacher.id, filename='Revision sheet.pdf', content='Electric current is the rate of flow of charge through a conductor.')
    db.add_all([slides, study]); db.commit()
    login(1)
    lib = c.get('/api/institution/educator/library').json()
    assert lib['learning_paths'] == [{'id': path.id, 'title': 'Mechanics basics', 'steps': 3}]
    assert lib['knowledge_maps'][0]['title'] == 'Cells' and lib['slide_decks'][0]['title'] == 'Waves lecture.pptx' and lib['study_files'][0]['title'] == 'Revision sheet.pdf'

    out = drafts(c, sid, 'learning_path', path.id)
    assert out['sequence_title'] == 'Mechanics basics'
    assert [(l['title'], l['position']) for l in out['lessons']] == [('Forces', 1), ('Newton\u2019s second law', 2)]
    assert 'Force is measured in newtons' in out['lessons'][1]['content'] and '- Forces have size and direction.' in out['lessons'][0]['content']
    assert out['skipped'][0]['prompt'] == 'Empty step'
    for lesson in out['lessons']:
        assert c.post(f'/api/institution/educator/sections/{sid}/lessons', json=lesson).status_code == 201

    out = drafts(c, sid, 'knowledge_map', roadmap.id)
    assert [l['title'] for l in out['lessons']] == ['Cells', 'Mitochondria'] and 'Key ideas:\n- ATP' in out['lessons'][1]['content']
    assert 'Waves transfer energy' in drafts(c, sid, 'slide_deck', slides.id)['lesson']['content']
    assert drafts(c, sid, 'study_file', study.id)['lesson']['title'] == 'Revision sheet'
    login(2)
    assert c.post(f'/api/institution/educator/sections/{sid}/library-import', json={'source_type': 'learning_path', 'source_id': path.id}).status_code == 403
