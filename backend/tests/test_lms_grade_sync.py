"""Canvas grade passback: school connection, class link, idempotent assignment mirrors and score posting."""
import importlib.util
import json
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import pytest
from sqlalchemy import create_engine, inspect

from test_b2b_journey import world  # noqa: F401  (pytest fixture; also sets test env)
import models
from services import lms_sync

BASE = 'https://northstar.instructure.test'
TOKEN = '1234~canvas-token-value'


class Resp:
    def __init__(self, status, data, headers=None):
        self.status_code, self._data, self.headers = status, data, headers or {}
        self.ok, self.text = status < 400, json.dumps(data)
    def json(self): return self._data


class FakeCanvas:
    def __init__(self):
        self.assignments, self.grades, self.calls, self.next_id = {}, {}, [], 900
        # Two pages of students; one Cerbyl student (peer) is not enrolled in Canvas.
        self.students = [{'id': 501, 'name': 'Student', 'email': 'student@example.com'}, {'id': 502, 'name': 'Other', 'login_id': 'someone@else.test'}]

    def request(self, method, url, headers=None, timeout=None, params=None, data=None, allow_redirects=False):
        assert not allow_redirects
        self.calls.append((method, url, params, data))
        if headers.get('Authorization') != f'Bearer {TOKEN}':
            return Resp(401, {'errors': [{'message': 'Invalid access token.'}]})
        path = urlparse(url).path.replace('/api/v1', '')
        if path == '/users/self':
            return Resp(200, {'id': 1, 'name': 'Meera Rao'})
        if path == '/courses/777':
            return Resp(200, {'id': 777, 'name': 'Physics 11'})
        if path.startswith('/courses/') and path.count('/') == 2:
            return Resp(404, {'errors': [{'message': 'not found'}]})
        if path == '/courses/777/users':
            if 'page=2' in url:
                return Resp(200, self.students[1:])
            assert params['enrollment_type[]'] == 'student' and params['include[]'] == 'email'
            return Resp(200, self.students[:1], {'Link': f'<{BASE}/api/v1/courses/777/users?page=2&per_page=100>; rel="next"'})
        if path == '/courses/777/assignments' and method == 'POST':
            self.next_id += 1
            self.assignments[str(self.next_id)] = dict(data)
            return Resp(200, {'id': self.next_id})
        if path.startswith('/courses/777/assignments/') and method == 'PUT':
            aid = path.rsplit('/', 1)[-1]
            if aid not in self.assignments: return Resp(404, {})
            self.assignments[aid] = dict(data); return Resp(200, {'id': int(aid)})
        if path.endswith('/submissions/update_grades'):
            aid = path.split('/')[4]
            self.grades[aid] = {k: v for k, v in data.items()}
            return Resp(200, {'id': 1, 'workflow_state': 'queued'})
        return Resp(404, {})


@pytest.fixture
def canvas(world, monkeypatch):
    monkeypatch.setenv('CANVAS_ALLOWED_HOSTS', 'northstar.instructure.test')
    fake = FakeCanvas()
    monkeypatch.setattr(lms_sync.requests, 'request', fake.request)
    return fake


def graded_assignment(c, login, db, sid, users, title='Kinematics quiz', score=8.5):
    login(1)
    aid = c.post('/api/institution/educator/assignments', json={'section_id': sid, 'title': title, 'points_possible': 10}).json()['id']
    sub = models.Submission(assignment_id=aid, student_id=users[2].id, status='graded', score=score, submitted_at=datetime.utcnow())
    peer = models.Submission(assignment_id=aid, student_id=users[4].id, status='graded', score=6)
    db.add_all([sub, peer]); db.commit()
    return aid


def test_owner_connects_canvas_with_a_checked_token(world, canvas):
    db, users, c, login, org, sid, token = world; login(0)
    url = f'/api/institution/companies/{org}/lms'
    assert c.get(url).json() == {'connected': False}
    assert c.put(url, json={'base_url': 'http://northstar.instructure.test', 'token': TOKEN}).status_code == 422
    assert c.put(url, json={'base_url': BASE, 'token': 'wrong-token-value'}).status_code == 409
    r = c.put(url, json={'base_url': 'northstar.instructure.test/', 'token': TOKEN}); assert r.status_code == 200, r.text
    assert r.json()['base_url'] == BASE and r.json()['account_name'] == 'Meera Rao'
    row = db.get(models.OrganizationLMS, org)
    assert TOKEN not in row.token_encrypted and 'token' not in json.dumps(r.json(), default=str)
    login(1)
    assert c.get(url).status_code == 404 and c.put(url, json={'base_url': BASE, 'token': TOKEN}).status_code == 404


def test_teacher_links_a_course_and_syncs_grades_once(world, canvas):
    db, users, c, login, org, sid, token = world; login(0)
    c.put(f'/api/institution/companies/{org}/lms', json={'base_url': BASE, 'token': TOKEN})
    aid = graded_assignment(c, login, db, sid, users)
    login(1)
    url = f'/api/institution/educator/sections/{sid}/lms'
    assert c.put(url, json={'course_id': 'abc'}).status_code == 422
    assert c.put(url, json={'course_id': '404'}).status_code == 404
    r = c.put(url, json={'course_id': '777'}); assert r.status_code == 200
    assert r.json()['link']['course_name'] == 'Physics 11' and r.json()['link']['course_url'] == f'{BASE}/courses/777'
    r = c.post(f'{url}/sync'); assert r.status_code == 200, r.text
    result = r.json()['link']['last_result']
    assert result == {'assignments': 1, 'grades': 1, 'students_matched': 1, 'unmatched': ['peer@example.com']}
    (canvas_id, fields), = canvas.assignments.items()
    assert fields['assignment[name]'] == 'Kinematics quiz (Cerbyl)' and fields['assignment[points_possible]'] == '10.0' and fields['assignment[submission_types][]'] == 'none'
    assert canvas.grades[canvas_id] == {'grade_data[501][posted_grade]': '8.5'}
    # Re-syncing updates the same Canvas assignment instead of creating another.
    db.query(models.Submission).filter_by(assignment_id=aid, student_id=users[2].id).one().score = 9; db.commit()
    c.post(f'{url}/sync')
    assert len(canvas.assignments) == 1 and canvas.grades[canvas_id] == {'grade_data[501][posted_grade]': '9'}
    assert db.get(models.AssignmentLMSLink, aid).external_assignment_id == canvas_id
    login(0)
    audit = c.get(f'/api/institution/companies/{org}').json()['audit']
    assert audit[0]['action'] == 'grades_synced' and '1 students not found in Canvas' in audit[0]['detail']


def test_deleted_canvas_assignment_is_recreated_and_ungraded_work_is_skipped(world, canvas):
    db, users, c, login, org, sid, token = world; login(0)
    c.put(f'/api/institution/companies/{org}/lms', json={'base_url': BASE, 'token': TOKEN})
    graded_assignment(c, login, db, sid, users)
    login(1)
    c.post('/api/institution/educator/assignments', json={'section_id': sid, 'title': 'Not graded yet'})
    url = f'/api/institution/educator/sections/{sid}/lms'
    c.put(url, json={'course_id': '777'}); c.post(f'{url}/sync')
    canvas.assignments.clear()  # a teacher deleted it in Canvas
    assert c.post(f'{url}/sync').json()['link']['last_result']['assignments'] == 1
    assert len(canvas.assignments) == 1 and all('Not graded yet' not in f['assignment[name]'] for f in canvas.assignments.values())


def test_sync_needs_a_school_connection_and_class_access(world, canvas):
    db, users, c, login, org, sid, token = world; login(1)
    url = f'/api/institution/educator/sections/{sid}/lms'
    assert c.get(url).json() == {'school_connected': False, 'base_url': None, 'link': None}
    assert c.put(url, json={'course_id': '777'}).status_code == 409
    assert c.post(f'{url}/sync').status_code == 409
    login(2)
    assert c.post(f'{url}/sync').status_code == 403
    # An expired licence still allows sending existing grades.
    login(0)
    c.put(f'/api/institution/companies/{org}/lms', json={'base_url': BASE, 'token': TOKEN})
    graded_assignment(c, login, db, sid, users)
    login(1); c.put(url, json={'course_id': '777'})
    db.get(models.OrganizationLicense, org).expires_at = datetime.utcnow() - timedelta(days=1); db.commit()
    assert c.post(f'{url}/sync').status_code == 200
    # Disconnecting keeps the class link but stops syncing.
    login(0)
    assert c.delete(f'/api/institution/companies/{org}/lms').status_code == 200
    login(1)
    assert c.post(f'{url}/sync').status_code == 409


def test_lms_migration_round_trips():
    engine = create_engine('sqlite://')
    names = {'organization_lms', 'section_lms_links', 'assignment_lms_links'}
    models.Base.metadata.create_all(engine, tables=[t for t in models.Base.metadata.sorted_tables if t.name not in names])
    file = Path(__file__).resolve().parents[1] / 'alembic/versions/i9l20261229_lms_grade_sync.py'
    spec = importlib.util.spec_from_file_location('revision', file); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)): module.upgrade()
        for name in names:
            assert {c['name'] for c in inspect(conn).get_columns(name)} == set(models.Base.metadata.tables[name].columns.keys())
        with Operations.context(MigrationContext.configure(conn)): module.downgrade()
        assert not names & set(inspect(conn).get_table_names())


def test_mismatched_emails_can_be_linked_without_guessing_or_duplicating_grades(world, canvas):
    db, users, c, login, org, sid, token = world
    login(0)
    c.put(f'/api/institution/companies/{org}/lms', json={'base_url': BASE, 'token': TOKEN})
    graded_assignment(c, login, db, sid, users)
    url = f'/api/institution/educator/sections/{sid}/lms'
    login(1)
    c.put(url, json={'course_id': '777'})
    canvas.students[1]['login_id'] = canvas.students[0]['email']
    preview = c.get(url + '/roster').json()
    assert not any(r['matched_id'] for r in preview['students'])
    body = {'course_id': '777', 'students': [
        {'student_id': users[2].id, 'external_user_id': '501'},
        {'student_id': users[4].id, 'external_user_id': '501'}]}
    assert c.put(url + '/roster', json=body).status_code == 422
    body['students'][1]['external_user_id'] = '999'
    assert c.put(url + '/roster', json=body).status_code == 422
    body['students'][1]['external_user_id'] = '502'
    assert c.put(url + '/roster', json=body).status_code == 200
    login(2)
    assert c.get(url + '/roster').status_code == 403
    login(1)
    assert c.post(url + '/sync').json()['link']['last_result']['grades'] == 2
    assert next(iter(canvas.grades.values()))['grade_data[502][posted_grade]'] == '6'
    canvas.students.pop()
    assert c.post(url + '/sync').json()['link']['last_result']['unmatched'] == ['peer@example.com']
    c.delete(url)
    assert db.query(models.SectionLMSStudent).count() == 0


def test_teacher_authorization_code_is_one_use_and_refresh_is_teacher_scoped(world, canvas, monkeypatch):
    from urllib.parse import parse_qs
    from services.school_sso import decrypt_secret
    db, users, c, login, org, sid, token = world
    login(0)
    school = f'/api/institution/companies/{org}/lms'
    key = dict(base_url=BASE, client_id='123', client_secret='fake-developer-key')
    config = c.put(school + '/oauth', json=key)
    assert config.status_code == 200 and key['client_secret'] not in config.text
    url = f'/api/institution/educator/sections/{sid}/lms'
    login(1)
    assert c.put(url, json={'course_id': '777'}).status_code == 409
    start = c.post(url + '/oauth')
    params = parse_qs(urlparse(start.json()['url']).query)
    state = params['state'][0]
    assert len(params['scope']) == 1 and len(params['scope'][0].split()) == 5
    assert 'url:POST|/api/v1/courses/:course_id/assignments/:assignment_id/submissions/update_grades' in params['scope'][0]
    assert key['client_secret'] not in start.text
    callback = '/api/institution/educator/canvas/callback'
    payload = dict(state=state, code='temporary')
    calls = []
    def exchange(url, data, timeout, allow_redirects):
        assert url == BASE + '/login/oauth2/token' and not allow_redirects
        assert data['client_secret'] == key['client_secret']
        calls.append(data['grant_type'])
        if data['grant_type'] == 'refresh_token':
            assert data['refresh_token'] == 'example-refresh'
            return Resp(200, {'access_token': TOKEN, 'expires_in': 3600})
        return Resp(200, {'access_token': TOKEN, 'refresh_token': 'example-refresh', 'user': {'name': 'Teacher'}})
    monkeypatch.setattr(lms_sync.requests, 'post', exchange)
    login(2)
    assert c.post(callback, json=payload).status_code == 403
    login(1)
    assert c.post(callback, json={**payload, 'state': 'x' * 43}).status_code == 400
    assert c.post(callback, json=payload).json() == {'section_id': sid}
    assert c.post(callback, json=payload).status_code == 400
    grant = db.get(models.TeacherLMSGrant, (org, users[1].id))
    assert TOKEN not in grant.credentials
    assert c.get(url).json()['account_name'] == 'Teacher'
    grant.expires_at = datetime.utcnow() - timedelta(minutes=2)
    db.commit()
    assert c.put(url, json={'course_id': '777'}).status_code == 200
    assert 'example-refresh' in decrypt_secret(grant.credentials)
    assert calls == ['authorization_code', 'refresh_token']
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        lms_sync.client_for(db, org, users[0])
    monkeypatch.setattr(lms_sync.requests, 'delete', lambda *args, **kwargs: Resp(200, {}))
    assert c.delete(url + '/oauth').json()['revoked']
    assert c.post(url + '/sync').status_code == 409


def test_legacy_school_keys_rotate_before_changing_signing_secret(world, canvas, monkeypatch):
    from cryptography.fernet import Fernet
    from services.school_sso import decrypt_secret, encrypt_secret
    from scripts.rotate_school_secrets import rotate
    db, users, c, login, org, sid, token = world
    monkeypatch.setenv('ENVIRONMENT', 'development')
    login(0)
    c.put(f'/api/institution/companies/{org}/lms', json={'base_url': BASE, 'token': TOKEN})
    old = db.get(models.OrganizationLMS, org).token_encrypted
    new_key = Fernet.generate_key().decode()
    monkeypatch.setenv('SSO_ENCRYPTION_KEY', new_key)
    assert decrypt_secret(old) == TOKEN
    assert rotate(db) == 1 and db.get(models.OrganizationLMS, org).token_encrypted == old
    assert rotate(db, apply=True) == 1
    db.commit()
    monkeypatch.setenv('SECRET_KEY', 'new-signing-secret')
    assert decrypt_secret(db.get(models.OrganizationLMS, org).token_encrypted) == TOKEN
    monkeypatch.setenv('SSO_PREVIOUS_ENCRYPTION_KEY', new_key)
    monkeypatch.setenv('SSO_ENCRYPTION_KEY', Fernet.generate_key().decode())
    assert rotate(db, apply=True) == 1
    db.commit()
    monkeypatch.delenv('SSO_PREVIOUS_ENCRYPTION_KEY')
    assert decrypt_secret(db.get(models.OrganizationLMS, org).token_encrypted) == TOKEN
    assert rotate(db) == 0
    monkeypatch.setenv('ENVIRONMENT', 'production')
    monkeypatch.delenv('SSO_ENCRYPTION_KEY')
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        encrypt_secret('new-secret')


def test_teacher_grant_migration_roundtrip():
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    engine = create_engine('sqlite://')
    file = Path(__file__).resolve().parents[1] / 'alembic/versions/j1c20261229_class_sources_and_canvas.py'
    spec = importlib.util.spec_from_file_location('revision', file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with engine.begin() as conn:
        conn.exec_driver_sql('CREATE TABLE course_chats (chat_id INTEGER PRIMARY KEY)')
        conn.exec_driver_sql('INSERT INTO course_chats VALUES (1)')
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
            for name in ('teacher_lms_grants', 'section_lms_students'):
                assert {c['name'] for c in inspect(conn).get_columns(name)} == set(models.Base.metadata.tables[name].columns.keys())
            assert conn.exec_driver_sql('SELECT use_context_hub FROM course_chats').scalar() == 0
            module.downgrade()
            assert set(inspect(conn).get_table_names()) == {'course_chats'}
