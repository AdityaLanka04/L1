"""Teachers generate reviewable notes, flashcards, quizzes and learning paths from a class material."""
import json

import pytest

from test_b2b_journey import world  # noqa: F401  (pytest fixture; also sets test env)
from routes.institution import materials as material_routes
from services import class_material_generation as gen

TEXT = ('Photosynthesis happens in chloroplasts. Light-dependent reactions in the thylakoid membranes split water and make ATP and NADPH. '
        'The Calvin cycle in the stroma uses ATP and NADPH to fix carbon dioxide into glucose. Chlorophyll absorbs red and blue light. ') * 3


class Storage:
    storage_type = 'local'
    def __init__(self): self.files = {}
    def upload_bytes(self, content, path, content_type=None): self.files[path] = content; return {'storage_path': path}
    def download_bytes(self, path): return self.files[path]


class FakeAI:
    def __init__(self, reply): self.reply, self.prompts = reply, []
    def generate_json(self, prompt, max_tokens, temperature):
        self.prompts.append(prompt); return self.reply if isinstance(self.reply, str) else json.dumps(self.reply)


@pytest.fixture
def setup(world, monkeypatch):
    db, users, c, login, org, sid, token = world
    storage = Storage()
    monkeypatch.setattr(material_routes.StorageService, 'get_storage', staticmethod(lambda: storage))
    import services.storage_service as ss
    monkeypatch.setattr(ss.StorageService, 'get_storage', staticmethod(lambda: storage))
    monkeypatch.setattr('services.document_processor.infer_grade_level', lambda t: '')
    login(1)
    r = c.post(f'/api/institution/educator/sections/{sid}/materials/upload', data={'title': 'Photosynthesis notes'}, files={'file': ('photo.txt', TEXT.encode(), 'text/plain')})
    return world, r.json()['id'], monkeypatch


def run(c, sid, mid, kind):
    return c.post(f'/api/institution/educator/sections/{sid}/generate', json={'material_id': mid, 'kind': kind})


def test_quiz_is_grounded_in_the_material_and_validated(setup):
    (db, users, c, login, org, sid, token), mid, mp = setup
    ai = FakeAI({'title': 'Photosynthesis check', 'concept': 'Photosynthesis', 'questions': [
        {'prompt': 'Where does the Calvin cycle happen?', 'options': ['Stroma', 'Thylakoid', 'Nucleus', 'Cell wall'], 'correct_index': 0, 'explanation': 'The source says the Calvin cycle is in the stroma.'},
        {'prompt': 'Broken question', 'options': ['A', 'A', 'B', 'C'], 'correct_index': 0, 'explanation': 'Duplicate options.'},
        {'prompt': 'Which pigment absorbs red and blue light?', 'options': ['Chlorophyll', 'Keratin', 'Melanin', 'Haemoglobin'], 'correct_index': 7}]})
    mp.setattr(gen, '_ai', lambda: ai)
    r = run(c, sid, mid, 'quiz'); assert r.status_code == 200, r.text
    out = r.json()
    assert [q['prompt'] for q in out['checkpoint']['questions']] == ['Where does the Calvin cycle happen?']
    assert len(out['skipped']) == 2 and out['checkpoint']['questions'][0]['source'] == 'Class material · Photosynthesis notes'
    assert 'Use ONLY facts stated in the SOURCE' in ai.prompts[0] and 'Calvin cycle in the stroma' in ai.prompts[0]
    assert c.post(f'/api/institution/educator/sections/{sid}/checkpoints', json=out['checkpoint']).status_code == 201


def test_notes_flashcards_and_path(setup):
    (db, users, c, login, org, sid, token), mid, mp = setup
    mp.setattr(gen, '_ai', lambda: FakeAI({'title': 'Photosynthesis', 'objective': 'Explain both stages.', 'notes': '## Stages\n- Light-dependent reactions make ATP and NADPH.\n- The Calvin cycle fixes carbon dioxide.'}))
    lesson = run(c, sid, mid, 'notes').json()['lesson']
    assert lesson['status'] == 'draft' and 'Calvin cycle fixes' in lesson['content']
    mp.setattr(gen, '_ai', lambda: FakeAI({'title': 'Photosynthesis', 'cards': [{'front': 'Where are thylakoids?', 'back': 'Inside chloroplasts'}, {'front': '', 'back': 'skip me'}]}))
    lesson = run(c, sid, mid, 'flashcards').json()['lesson']
    assert lesson['title'] == 'Photosynthesis · flashcards' and 'Q: Where are thylakoids?\nA: Inside chloroplasts' in lesson['content'] and 'skip me' not in lesson['content']
    mp.setattr(gen, '_ai', lambda: FakeAI({'title': 'Photosynthesis path', 'steps': [
        {'title': 'Chloroplasts', 'objective': 'Locate photosynthesis.', 'content': 'Photosynthesis happens in chloroplasts, which contain thylakoids and stroma.'},
        {'title': 'Calvin cycle', 'objective': 'Explain carbon fixation.', 'content': 'The Calvin cycle uses ATP and NADPH to fix carbon dioxide into glucose.'}]}))
    out = run(c, sid, mid, 'path').json()
    assert [(l['title'], l['position']) for l in out['lessons']] == [('Chloroplasts', 1), ('Calvin cycle', 2)]


def test_failures_and_access(setup):
    (db, users, c, login, org, sid, token), mid, mp = setup
    mp.setattr(gen, '_ai', lambda: FakeAI('not json at all'))
    assert run(c, sid, mid, 'quiz').status_code == 502
    class Busy:
        def generate_json(self, *a): raise RuntimeError('quota')
    mp.setattr(gen, '_ai', lambda: Busy())
    assert run(c, sid, mid, 'notes').status_code == 503
    assert run(c, sid, mid, 'essay').status_code == 422
    assert run(c, sid, 9999, 'notes').status_code == 404
    short = c.post(f'/api/institution/educator/sections/{sid}/materials/upload', data={'title': 'Tiny'}, files={'file': ('tiny.txt', b'Too short to use.', 'text/plain')}).json()['id']
    assert run(c, sid, short, 'notes').status_code == 422
    login(2)
    assert run(c, sid, mid, 'notes').status_code == 403
