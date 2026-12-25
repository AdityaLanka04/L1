from test_b2b_journey import world, QUESTION
import pytest
from fastapi import HTTPException
import models as m
from services import study

ROOT = '/api/institution'


@pytest.mark.parametrize('kind,content', [
    ('notes', {'markdown': '## Probability\nCount every outcome.'}),
    ('flashcards', {'cards': [{'question': 'Gold?', 'answer': '1/4'}, {'question': 'Blue?', 'answer': '3/4'}]}),
    ('path', {'steps': [{'title': 'Count', 'body': 'Count all four counters.'}, {'title': 'Compare', 'body': 'Compare the two colours.'}]}),
])
def test_publish_and_complete(world, kind, content):
    db, users, c, login, org, sid, _ = world
    url = f'{ROOT}/sections/{sid}/studio'
    payload = dict(kind=kind, title='Class probability', chapter='Outcomes', content=content)
    login(2)
    assert c.post(url+'/drafts', json=payload).status_code == 403
    login(1)
    r = c.post(url+'/drafts', json=payload)
    assert r.status_code == 201, r.text
    key = r.json()['id']
    draft = f'{url}/drafts/{key}'
    login(2)
    assert not c.get(url).json()['activities']
    assert c.post(f'{url}/{key}/copy').status_code == 404
    login(1)
    assert c.put(draft, json=dict(payload, revision=1)).json()['revision'] == 2
    assert c.post(draft+'/publish', json={'reviewed': False, 'revision': 2}).status_code == 422
    assert c.post(draft+'/publish', json={'reviewed': True, 'revision': 1}).status_code == 409
    for status in (200, 409):
        assert c.post(draft+'/publish', json={'reviewed': True, 'revision': 2}).status_code == status
    assert c.put(draft, json=dict(payload, revision=3)).status_code == 409
    assert c.get(f'{ROOT}/companies/{org}/report').status_code == 404
    login(3)
    assert c.get(url).status_code in (403, 404)
    login(2)
    def tasks():
        return [t for t in c.get(ROOT+'/student/plan').json()['tasks'] if t['type']=='study']
    assert tasks()[0]['id'] == key
    progress = f'{url}/{key}/progress'
    assert c.post(progress, json={'step': 2}).status_code == 422
    assert c.post(progress, json={'step': 1}).status_code == 200
    assert c.get(url).json()['activities'][0]['steps'] == 1
    if kind != 'notes':
        assert tasks()
        assert c.post(progress, json={'step': 2}).json()['completed']
    assert not tasks()
    assert c.post(f'{url}/{key}/copy').json()['url']
    login(4)
    assert not c.get(url).json()['activities'][0]['completed']
    login(1)
    assert not c.get(url+'/library').json()
    report = c.get(f'{ROOT}/educator/sections/{sid}/pilot-report').json()
    assert report['assignments'][0]['completed'] == 1
    assert report['assignments'][0]['waiting_for'] == ['peer']
    login(0)
    report = c.get(f'{ROOT}/companies/{org}/report').json()
    assert (report['completed'], report['expected'], report['students']) == (1, 2, 2)
    assert report['answers'] == 0
    assert c.get(f'{ROOT}/companies/{org}/sections/{sid}/work').json()['resources'][0]['content'] == content
    login(1)
    assert c.post(f'{url}/{key}/archive').status_code == 200
    login(2)
    assert not c.get(url).json()['activities']


def test_snapshot_and_quiz(world):
    db, users, c, login, org, sid, _ = world
    url = f'{ROOT}/sections/{sid}/studio'
    note = m.Note(title='Private draft', content='Only for me', user_id=users[2].id)
    quiz = m.QuestionSet(title='Counting outcomes', user_id=users[1].id)
    db.add_all([note, quiz])
    db.flush()
    import json
    db.add(m.Question(question_set_id=quiz.id, question_text=QUESTION['prompt'], options=json.dumps(QUESTION['options']),
                      correct_answer='B', explanation=QUESTION['explanation']))
    db.commit()
    login(1)
    assert c.get(f'{url}/library/notes/{note.id}').status_code == 404
    assert len(c.get(url+'/library').json()) == 1
    draft = c.get(f'{url}/library/quiz/{quiz.id}').json()
    assert draft.pop('omitted') == 0
    q = draft['content']['questions'][0]
    assert q['correct_index'] == 1
    q['options'][0] = '25%'
    assert c.post(url+'/drafts', json=draft).status_code == 422
    q['options'][0] = '1/3'
    key = c.post(url+'/drafts', json=draft).json()['id']
    ck = c.post(f'{url}/drafts/{key}/publish', json={'reviewed': True, 'revision': 1}).json()['checkpoint_id']
    login(2)
    assert not c.get(url).json()['activities']
    assert 'correct_index' not in c.get(f'{ROOT}/sections/{sid}/learning').text
    assert c.post(f'{url}/{key}/copy').status_code == 404
    assert c.post(f'{ROOT}/student/checkpoints/{ck}/submit', json={'answers':[1], 'confidence':[3]}).json()['score_percent'] == 100
    login(0)
    report = c.get(f'{ROOT}/companies/{org}/report').json()
    assert (report['answers'], report['wrong'], report['expected']) == (1, 0, 2)


def test_real_source_and_worker(world, monkeypatch):
    db, users, c, login, org, sid, _ = world
    from services.storage_service import StorageService
    from unittest.mock import Mock
    storage = Mock()
    storage.download_bytes.return_value = b'Four counters include one gold. The marker is Goldenrod.'
    monkeypatch.setattr(StorageService, 'get_storage', lambda: storage)
    monkeypatch.setattr('services.ai_job_queue.enqueue_ai_job', lambda jid: None)
    calls = []
    def ai(db, uid, prompt, **kwargs):
        assert 'Goldenrod' in prompt
        calls.append(prompt)
        return {'cards':[{'question': 'What is the marker?', 'answer':'Goldenrod'}]}
    monkeypatch.setattr(study, 'ai_json', ai)
    login(1)
    mid = c.post(f'{ROOT}/educator/sections/{sid}/materials/upload', data={'title':'Counters'},
                 files={'file': ('lesson.txt', storage.download_bytes.return_value, 'text/plain')}).json()['id']
    url = f'{ROOT}/sections/{sid}'
    job = c.post(url+'/studio/generate', json={'material_id':mid,'chapter':'Gold','kind':'flashcards'})
    assert job.status_code == 202
    draft = study.process_study_job(db, db.get(m.AIJob, job.json()['job_id']))
    db.commit()
    assert len(calls) == 2
    assert db.get(m.ClassStudy, draft['draft_id']).status == 'draft'
    login(2)
    assert c.post(url+'/tutor', json={'study_id':draft['draft_id']}).status_code == 404
    assert c.post(url+'/tutor', json={'material_ids':[mid+99]}).status_code == 404
    chat = c.post(url+'/tutor', json={'material_ids':[mid]}).json()
    assert c.get(ROOT+'/tutor/'+chat['uid']).json()['materials'] == ['Counters']
    assert 'Goldenrod' in study.chat_context(db, users[2].id, chat['id'], 'marker')
    assert storage.download_bytes.call_count == 1
    with pytest.raises(HTTPException):
        study.chat_context(db, users[4].id, chat['id'])
    db.get(m.CourseMaterial, mid).status='archived'
    db.commit()
    with pytest.raises(HTTPException):
        study.chat_context(db, users[2].id, chat['id'])
    db.get(m.CourseMaterial, mid).status='published'
    db.query(m.Enrollment).filter_by(student_id=users[2].id).one().status = 'inactive'
    db.commit()
    assert c.get(ROOT+'/tutor/'+chat['uid']).status_code == 404
    with pytest.raises(HTTPException):
        study.chat_context(db, users[2].id, chat['id'])


def test_class_file_to_private_context_is_scoped_and_idempotent(world, monkeypatch):
    from unittest.mock import Mock
    from services.storage_service import StorageService
    from routes import context
    db, users, client, login, _, sid, _ = world
    storage = Mock()
    storage.download_bytes.return_value = b'Probability. Four blue marbles from eight means one half.'
    monkeypatch.setattr(StorageService, 'get_storage', lambda: storage)
    login(1)
    material = client.post(f'{ROOT}/educator/sections/{sid}/materials/upload',
                           data={'title': 'Probability'}, files={'file': ('marbles.txt', storage.download_bytes.return_value, 'text/plain')})
    url = f"{ROOT}/sections/{sid}/materials/{material.json()['id']}/context"
    login(3)
    assert client.post(url).status_code == 403
    login(2)
    async def upload(**kwargs):
        assert kwargs['scope'] == 'private'
        assert await kwargs['file'].read() == storage.download_bytes.return_value
        db.add(m.ContextDocument(doc_id='private-copy', user_id=kwargs['current_user'].id, status='ready',
                                 filename='marbles.txt', scope='private', source_url=kwargs['source_url']))
        db.commit()
        return {'doc_id': 'private-copy'}
    monkeypatch.setattr(context, 'upload_document', upload)
    assert client.post(url).json()['doc_id'] == 'private-copy'
    assert client.post(url).json()['doc_id'] == 'private-copy'
    assert storage.download_bytes.call_count == 1
    assert db.query(m.ContextDocument).one().user_id == users[2].id


def test_class_evidence_is_personal_and_retry_clears_weakness(world):
    db, users, c, login, org, sid, _ = world
    login(1)
    check = m.LearningCheckpoint(section_id=sid, created_by=users[1].id, concept='Counting',
                                 title='Probability', questions=[QUESTION], status='published')
    db.add(check)
    db.commit()
    url = f'{ROOT}/student/checkpoints/{check.id}'
    login(2)
    assert c.post(url+'/submit', json={'answers':[0],'confidence':[2]}).status_code == 200
    evidence = ROOT+'/student/evidence'
    before = c.get(evidence).json()
    assert before['answers'] == 1 and before['weak'][0]['missed'] == 1
    assert len(before['events']) == 1 and 'correct_index' not in str(before)
    login(4)
    assert not c.get(evidence).json()['events']
    login(2)
    assert c.post(url+'/retry', json={'answers':[1]}).status_code == 200
    after = c.get(evidence).json()
    assert after['correct'] == 0 and after['recovered'] == 1 and not after['weak']
    assert len(after['events']) == 2
    login(1)
    assert c.get(evidence).status_code == 403


def test_provider_noise_and_invalid_questions():
    from routes.institution.studio import generated_content
    note = 'In this example, there are four equally likely outcomes. Only one gold counter is in the bag, so the probability of gold is 1/4.'
    assert generated_content('notes', {'chapter':'Sun', 'markdown':note}) == {'markdown':note}
    with pytest.raises(HTTPException):
        generated_content('notes', {'markdown':'structured study notes with worked examples and source references'})
    with pytest.raises(HTTPException):
        generated_content('flashcards', {'cards':[{'question':'...', 'answer':'...'}]})
    bad = dict(QUESTION, options=['1/3', '1/4', '2/8', '1/2'])
    assert generated_content('quiz', {'questions':[bad, QUESTION, QUESTION]}) == {'questions':[QUESTION]}
    with pytest.raises(HTTPException):
        generated_content('quiz', {'questions':[bad]})


def test_searchhub_personal_scope(world):
    from routes import searchhub
    _, _, client, login, *_ = world
    client.app.include_router(searchhub.router)
    login(1)
    endpoint = '/api/agents/searchhub/clear-context'
    assert client.post(endpoint, json={'user_id':'student', 'session_id':'same'}).status_code == 403
    assert client.post(endpoint, json={'user_id':'teacher', 'session_id':'same'}).status_code == 200
