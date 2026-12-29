"""Co-teachers, lead teacher changes and teachers assigned to a whole group."""
import importlib.util
from pathlib import Path

from sqlalchemy import create_engine, inspect

from test_b2b_journey import world  # noqa: F401  (pytest fixture; also sets test env)
import models

CO = 3  # users[3] joins as a second teacher in these tests


def add_teacher(c, login, org, users, index=CO):
    login(0)
    r = c.post(f'/api/institution/companies/{org}/invitations', json={'entries': [{'email': users[index].email, 'role': 'educator'}], 'send_email': False})
    login(index)
    assert c.post('/api/institution/invitations/accept', json={'token': r.json()['invitations'][0]['token']}).status_code == 200
    login(0)


def teaches(c, login, index, sid):
    """Probe every kind of classroom route a teacher uses."""
    login(index)
    section = c.get(f'/api/institution/sections/{sid}').status_code == 200
    dashboard = any(h.get('section_id', h.get('id')) == sid for h in c.get('/api/institution/educator/dashboard').json()['class_health'])
    assignment = c.post('/api/institution/educator/assignments', json={'section_id': sid, 'title': 'Practice set', 'status': 'draft'}).status_code == 201
    return section, dashboard, assignment


def test_co_teacher_gets_full_class_access_and_loses_it_when_removed(world):
    db, users, c, login, org, sid, token = world
    add_teacher(c, login, org, users)
    assert teaches(c, login, CO, sid) == (False, False, False)
    login(0)
    url = f'/api/institution/companies/{org}/sections/{sid}/teachers'
    r = c.put(url, json={'lead_id': users[1].id, 'co_teacher_ids': [users[CO].id, users[CO].id, users[1].id]})
    assert r.status_code == 200, r.text
    assert r.json() == {'lead_id': users[1].id, 'co_teacher_ids': [users[CO].id]}
    assert teaches(c, login, CO, sid) == (True, True, True)
    assert teaches(c, login, 1, sid) == (True, True, True)  # the lead keeps access
    # Students see both teachers and can message either.
    login(2)
    detail = c.get(f'/api/institution/sections/{sid}').json()
    assert [(t['id'], t['teaching_role']) for t in detail['teachers']] == [(users[1].id, 'lead'), (users[CO].id, 'co_teacher')]
    r = c.post('/api/institution/messages', json={'section_id': sid, 'recipient_id': users[CO].id, 'subject': 'Question', 'body': 'Is the quiz on Friday?'})
    assert r.status_code == 201, r.text
    assert c.post('/api/institution/messages', json={'section_id': sid, 'recipient_id': users[4].id, 'subject': 'Hi', 'body': 'Not a teacher.'}).status_code == 422
    login(0)
    data = c.get(f'/api/institution/companies/{org}').json()
    assert next(s for s in data['sections'] if s['id'] == sid)['co_teacher_ids'] == [users[CO].id]
    assert data['audit'][0]['action'] == 'class_teachers_updated' and 'co-teachers outsider' in data['audit'][0]['detail']
    assert c.put(url, json={'lead_id': users[1].id, 'co_teacher_ids': []}).status_code == 200
    assert teaches(c, login, CO, sid)[:2] == (False, False)


def test_owner_replaces_the_lead_teacher(world):
    db, users, c, login, org, sid, token = world
    add_teacher(c, login, org, users)
    url = f'/api/institution/companies/{org}/sections/{sid}/teachers'
    r = c.put(url, json={'lead_id': users[CO].id, 'co_teacher_ids': []}); assert r.status_code == 200
    assert db.get(models.ClassSection, sid).instructor_id == users[CO].id
    assert teaches(c, login, CO, sid)[:2] == (True, True)
    assert teaches(c, login, 1, sid)[:2] == (False, False)


def test_only_active_staff_of_this_school_can_teach(world):
    db, users, c, login, org, sid, token = world; login(0)
    url = f'/api/institution/companies/{org}/sections/{sid}/teachers'
    assert c.put(url, json={'lead_id': users[2].id, 'co_teacher_ids': []}).status_code == 422  # a student
    assert c.put(url, json={'lead_id': users[1].id, 'co_teacher_ids': [users[CO].id]}).status_code == 422  # not a member
    login(1)
    assert c.put(url, json={'lead_id': users[1].id, 'co_teacher_ids': []}).status_code == 404  # teachers cannot assign
    # A deactivated co-teacher loses access although the assignment row remains.
    add_teacher(c, login, org, users)
    assert c.put(url, json={'lead_id': users[1].id, 'co_teacher_ids': [users[CO].id]}).status_code == 200
    row = db.query(models.OrganizationMembership).filter_by(organization_id=org, user_id=users[CO].id).one()
    assert c.patch(f'/api/institution/companies/{org}/members/{row.id}', json={'status': 'inactive'}).status_code == 200
    assert teaches(c, login, CO, sid) == (False, False, False)
    login(2)
    assert users[CO].id not in [t['id'] for t in c.get(f'/api/institution/sections/{sid}').json()['teachers']]


def test_group_teacher_teaches_every_class_in_the_group_including_new_ones(world):
    db, users, c, login, org, sid, token = world
    add_teacher(c, login, org, users)
    gid = c.post(f'/api/institution/companies/{org}/groups', json={'name': 'Class 11'}).json()['id']
    assert c.put(f'/api/institution/companies/{org}/sections/{sid}/group', json={'group_id': gid}).status_code == 200
    url = f'/api/institution/companies/{org}/groups/{gid}/teachers'
    assert c.post(url, json={'user_id': users[2].id}).status_code == 422
    assert c.post(url, json={'user_id': users[CO].id}).status_code == 201
    assert c.post(url, json={'user_id': users[CO].id}).status_code == 409
    assert teaches(c, login, CO, sid) == (True, True, True)
    # A class created later in the group is taught automatically.
    login(0)
    r = c.post(f'/api/institution/companies/{org}/sections', json={'code': 'PHYS11', 'title': 'Physics course', 'name': 'Class 11', 'instructor_id': users[1].id, 'group_id': gid})
    phys = r.json()['id']
    assert teaches(c, login, CO, phys)[:2] == (True, True)
    login(0)
    data = c.get(f'/api/institution/companies/{org}').json()
    assert data['groups'][0]['teacher_ids'] == [users[CO].id]
    login(2)
    assert [t['teaching_role'] for t in c.get(f'/api/institution/sections/{sid}').json()['teachers']] == ['lead', 'group']
    # Moving a class out of the group, archiving the group or removing the teacher ends access.
    login(0)
    assert c.put(f'/api/institution/companies/{org}/sections/{phys}/group', json={'group_id': None}).status_code == 200
    assert teaches(c, login, CO, phys)[0] is False
    login(0)
    assert c.patch(f'/api/institution/companies/{org}/groups/{gid}', json={'status': 'archived'}).status_code == 200
    assert teaches(c, login, CO, sid)[0] is False
    login(0)
    assert c.patch(f'/api/institution/companies/{org}/groups/{gid}', json={'status': 'active'}).status_code == 200
    assert teaches(c, login, CO, sid)[0] is True
    login(0)
    assert c.delete(f'{url}/{users[CO].id}').status_code == 200
    assert c.delete(f'{url}/{users[CO].id}').status_code == 404
    assert teaches(c, login, CO, sid)[0] is False


def test_class_teacher_migration_round_trips():
    engine = create_engine('sqlite://')
    names = {'section_teachers', 'group_teachers'}
    models.Base.metadata.create_all(engine, tables=[t for t in models.Base.metadata.sorted_tables if t.name not in names])
    file = Path(__file__).resolve().parents[1] / 'alembic/versions/g7t20261229_class_teachers.py'
    spec = importlib.util.spec_from_file_location('revision', file); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)): module.upgrade()
        for name in names:
            assert {c['name'] for c in inspect(conn).get_columns(name)} == set(models.Base.metadata.tables[name].columns.keys())
        with Operations.context(MigrationContext.configure(conn)): module.downgrade()
        assert not names & set(inspect(conn).get_table_names())
