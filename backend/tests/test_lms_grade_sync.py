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

    def request(self, method, url, headers=None, timeout=None, params=None, data=None):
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
