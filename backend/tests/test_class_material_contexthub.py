"""Students copy class files (including PowerPoint) and teacher links into their own ContextHub."""
import io

import pytest

from test_b2b_journey import world  # noqa: F401  (pytest fixture; also sets test env)
import models
from routes import context as context_routes
from routes.institution import materials as material_routes
from services import document_processor

ARTICLE = b"""<!doctype html><html><head><title>Photosynthesis | Open Biology</title><style>.x{color:red}</style>
<script>var tracking = 'secret';</script></head><body><nav>Home Courses Login</nav>
<main><h1>Photosynthesis</h1><p>Plants convert light energy into chemical energy stored in glucose.</p>
<p>The light reactions happen in the thylakoid membranes and produce ATP and NADPH for the Calvin cycle.</p>
<p>Chlorophyll absorbs mostly blue and red light, reflecting green, which is why leaves look green to us.</p></main>
<footer>Copyright 2026 Open Biology</footer></body></html>"""


def deck_bytes():
    from pptx import Presentation
    from pptx.util import Inches
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = 'Newton\u2019s laws of motion'
    slide.placeholders[1].text = 'An object stays at rest or in uniform motion unless a net external force acts on it.'
    slide.notes_slide.notes_text_frame.text = 'Ask students for everyday examples of inertia before moving on.'
    second = deck.slides.add_slide(deck.slide_layouts[5])
    second.shapes.title.text = 'Force and acceleration'
    table = second.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = 'Quantity', 'Unit'
    table.cell(1, 0).text, table.cell(1, 1).text = 'Force equals mass times acceleration', 'newton'
    out = io.BytesIO(); deck.save(out); return out.getvalue()


class FakeStorage:
    storage_type = 'local'
    def __init__(self): self.files = {}
    def upload_bytes(self, content, path, content_type=None):
        self.files[path] = content; return {'storage_path': path, 'storage_type': 'local', 'url': ''}
    def download_bytes(self, path): return self.files[path]


@pytest.fixture
def hub(world, monkeypatch):
    storage = FakeStorage()
    indexed = {}
    monkeypatch.setattr(material_routes.StorageService, 'get_storage', staticmethod(lambda: storage))
    monkeypatch.setattr(context_routes.StorageService, 'get_storage', staticmethod(lambda: storage))
    monkeypatch.setattr(context_routes.context_store, 'available', lambda: True)
    monkeypatch.setattr(context_routes.context_store, 'canonicalize_subject', lambda s: s)
    monkeypatch.setattr(document_processor, 'infer_grade_level', lambda text: '')
    def add_chunks(**kw):
        indexed[kw['doc_id']] = kw; return len(kw['chunks'])
    monkeypatch.setattr(context_routes.context_store, 'add_document_chunks', add_chunks)
    pages = {}
    def fake_download(url):
        if url not in pages: raise context_routes.HTTPException(400, 'Failed to fetch the URL.')
        return pages[url]
    monkeypatch.setattr(context_routes, '_download_url', fake_download)
    monkeypatch.setattr(context_routes, '_is_safe_url', lambda url: url.startswith('https://'))
    db, users, c, login, org, sid, token = world
    c.app.include_router(context_routes.router)
    return world, storage, indexed, pages


def upload(c, login, sid, name, data, title):
    login(1)
    r = c.post(f'/api/institution/educator/sections/{sid}/materials/upload', data={'title': title}, files={'file': (name, data, 'application/octet-stream')})
    assert r.status_code == 200, r.text
    return r.json()['id']


def materials(c, login, sid, index=2):
    login(index)
    return {m['title']: m for m in c.get(f'/api/institution/sections/{sid}').json()['materials']}


def test_student_saves_a_powerpoint_into_contexthub(hub):
    (db, users, c, login, org, sid, token), storage, indexed, pages = hub
    mid = upload(c, login, sid, 'week3.pptx', deck_bytes(), 'Week 3: Newton')
    listing = materials(c, login, sid)
    assert listing['Week 3: Newton']['contexthub'] is True
    r = c.post(f'/api/institution/sections/{sid}/materials/{mid}/contexthub')
    assert r.status_code == 201, r.text
    assert r.json()['filename'] == 'Week 3 Newton.pptx'
    doc = db.query(models.ContextDocument).filter_by(user_id=users[2].id).one()
    assert (doc.status, doc.file_type, doc.source_name, doc.license) == ('ready', 'pptx', 'MATH101 · teacher', 'Class material')
    text = ' '.join(ch if isinstance(ch, str) else ch.get('text', '') for ch in indexed[doc.doc_id]['chunks'])
    for phrase in ['Newton\u2019s laws of motion', 'net external force', 'Speaker notes: Ask students', 'Force equals mass times acceleration | newton']:
        assert phrase in text
    # Saving twice is refused; the personal copy is private to the student.
    assert c.post(f'/api/institution/sections/{sid}/materials/{mid}/contexthub').status_code == 409
    assert indexed[doc.doc_id]['user_id'] == str(users[2].id)


def test_student_saves_a_teacher_web_link_as_readable_text(hub):
    (db, users, c, login, org, sid, token), storage, indexed, pages = hub
    login(1)
    r = c.post(f'/api/institution/educator/sections/{sid}/materials', json={'title': 'Photosynthesis reading', 'material_type': 'link', 'source_url': 'https://bio.example/photosynthesis'})
    assert r.status_code == 201, r.text
    mid = r.json()['id']
    pages['https://bio.example/photosynthesis'] = (ARTICLE, 'text/html; charset=utf-8', '')
    login(2)
    r = c.post(f'/api/institution/sections/{sid}/materials/{mid}/contexthub')
    assert r.status_code == 201, r.text
    assert r.json()['filename'] == 'Photosynthesis reading.html'
    doc = db.query(models.ContextDocument).filter_by(user_id=users[2].id).one()
    assert doc.source_url == 'https://bio.example/photosynthesis'
    text = ' '.join(ch if isinstance(ch, str) else ch.get('text', '') for ch in indexed[doc.doc_id]['chunks'])
    assert 'thylakoid membranes' in text and 'Chlorophyll absorbs' in text
    for junk in ['tracking', 'color:red', 'Home Courses Login', 'Copyright 2026']:
        assert junk not in text


def test_access_and_unsupported_files(hub):
    (db, users, c, login, org, sid, token), storage, indexed, pages = hub
    mid = upload(c, login, sid, 'diagrams.zip', b'PK fake', 'Cell diagram')
    assert materials(c, login, sid)['Cell diagram']['contexthub'] is False
    assert c.post(f'/api/institution/sections/{sid}/materials/{mid}/contexthub').status_code == 422
    doc_mid = upload(c, login, sid, 'notes.txt', b'Mitochondria are the site of aerobic respiration in eukaryotic cells. ' * 5, 'Notes')
    login(3)  # not in the class
    assert c.post(f'/api/institution/sections/{sid}/materials/{doc_mid}/contexthub').status_code in {403, 404}
    login(2)
    assert c.post(f'/api/institution/sections/{sid}/materials/9999/contexthub').status_code == 404
    # The teacher can save their own class material too.
    login(1)
    assert c.post(f'/api/institution/sections/{sid}/materials/{doc_mid}/contexthub').status_code == 201
    assert not db.query(models.ContextDocument).filter_by(user_id=users[2].id).count()


def test_personal_import_accepts_pptx_and_web_pages(hub):
    (db, users, c, login, org, sid, token), storage, indexed, pages = hub
    login(2)
    pages['https://bio.example/page'] = (ARTICLE, 'text/html', '')
    r = c.post('/api/context/import_url', json={'url': 'https://bio.example/page'})
    assert r.status_code == 200, r.text
    assert r.json()['filename'] == 'Photosynthesis Open Biology.html'
    pages['https://files.example/raw'] = (b'\x00\x01binary', 'application/octet-stream', '')
    assert c.post('/api/context/import_url', json={'url': 'https://files.example/raw'}).status_code == 400
    r = c.post('/api/context/upload', files={'file': ('lecture.pptx', deck_bytes(), 'application/vnd.openxmlformats-officedocument.presentationml.presentation')})
    assert r.status_code == 200, r.text
    assert r.json()['chunk_count'] >= 1


def test_course_tutor_syncs_class_sources_into_a_class_folder_once(hub):
    (db, users, c, login, org, sid, token), storage, indexed, pages = hub
    upload(c, login, sid, 'week3.pptx', deck_bytes(), 'Week 3: Newton')
    upload(c, login, sid, 'notes.txt', b'Momentum is mass times velocity and is conserved in closed systems. ' * 4, 'Momentum notes')
    upload(c, login, sid, 'pack.zip', b'PK', 'Zip pack')  # unreadable, never imported
    login(1)
    c.post(f'/api/institution/educator/sections/{sid}/materials', json={'title': 'Photosynthesis reading', 'material_type': 'link', 'source_url': 'https://bio.example/photo'})
    pages['https://bio.example/photo'] = (ARTICLE, 'text/html', '')
    c.post(f'/api/institution/educator/sections/{sid}/materials', json={'title': 'Broken link', 'material_type': 'link', 'source_url': 'https://gone.example/x'})
    login(2)
    r = c.post(f'/api/institution/sections/{sid}/class-sources'); assert r.status_code == 200, r.text
    out = r.json()
    assert out['added'] == 3 and len(out['doc_ids']) == 3 and out['folder_name'] == 'Class · MATH101 · September'
    assert [s['title'] for s in out['skipped']] == ['Broken link']
    docs = db.query(models.ContextDocument).filter_by(user_id=users[2].id).all()
    assert {d.folder_id for d in docs} == {out['folder_id']} and len(docs) == 3
    # Opening Course Tutor again reuses the copies, including one the student saved by hand.
    again = c.post(f'/api/institution/sections/{sid}/class-sources').json()
    assert again['added'] == 0 and sorted(again['doc_ids']) == sorted(out['doc_ids'])
    assert db.query(models.ContextDocument).filter_by(user_id=users[2].id).count() == 3
    assert db.query(models.ContextFolder).filter_by(user_id=users[2].id).count() == 1
    login(3)
    assert c.post(f'/api/institution/sections/{sid}/class-sources').status_code in {403, 404}
