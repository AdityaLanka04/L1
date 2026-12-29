"""School admin controls: class removal, ownership transfer, groups and the audit view."""
import importlib.util
from pathlib import Path
from sqlalchemy import create_engine, inspect
from alembic.migration import MigrationContext
from alembic.operations import Operations
import models
from test_b2b_journey import world  # noqa: F401  (pytest fixture)


def detail(c, org):
    r = c.get(f'/api/institution/companies/{org}'); assert r.status_code == 200, r.text
    return r.json()


def section(c, org, code, name, teacher_id, group_id=None):
    r = c.post(f'/api/institution/companies/{org}/sections', json={'code': code, 'title': code.title() + ' course', 'name': name, 'instructor_id': teacher_id, 'group_id': group_id})
    assert r.status_code == 201, r.text
    return r.json()['id']


def test_owner_removes_one_student_from_one_class(world):
    db, users, c, login, org, sid, token = world; login(0)
    other = section(c, org, 'PHYS101', 'September', users[1].id)
    assert c.post(f'/api/institution/companies/{org}/sections/{other}/enrollments', json={'student_id': users[2].id}).status_code == 200
    data = detail(c, org)
    math = next(s for s in data['sections'] if s['id'] == sid)
    assert {r['id'] for r in math['roster']} == {users[2].id, users[4].id}
    r = c.delete(f'/api/institution/companies/{org}/sections/{sid}/enrollments/{users[2].id}')
    assert r.status_code == 200, r.text
    data = detail(c, org)
    math = next(s for s in data['sections'] if s['id'] == sid)
    phys = next(s for s in data['sections'] if s['id'] == other)
    assert [r['id'] for r in math['roster']] == [users[4].id] and math['students'] == 1
    assert [r['id'] for r in phys['roster']] == [users[2].id]
    assert data['audit'][0]['action'] == 'student_removed' and data['audit'][0]['actor']
    # Record is preserved, access is not.
    assert db.query(models.Enrollment).filter_by(section_id=sid, student_id=users[2].id).one().status == 'inactive'
    assert c.delete(f'/api/institution/companies/{org}/sections/{sid}/enrollments/{users[2].id}').status_code == 404
    login(1)
    assert c.delete(f'/api/institution/companies/{org}/sections/{sid}/enrollments/{users[4].id}').status_code == 404


def test_owner_transfers_school_to_an_active_teacher(world):
    db, users, c, login, org, sid, token = world; login(0)
    members = {m['user']['id']: m for m in detail(c, org)['members']}
    # Students and the owner themselves cannot receive ownership.
    assert c.post(f'/api/institution/companies/{org}/transfer-ownership', json={'membership_id': members[users[2].id]['id']}).status_code == 409
    assert c.post(f'/api/institution/companies/{org}/transfer-ownership', json={'membership_id': members[users[0].id]['id']}).status_code == 404
    login(1)
    assert c.post(f'/api/institution/companies/{org}/transfer-ownership', json={'membership_id': members[users[1].id]['id']}).status_code == 404
    login(0)
    r = c.post(f'/api/institution/companies/{org}/transfer-ownership', json={'membership_id': members[users[1].id]['id']})
    assert r.status_code == 200, r.text
    assert c.get(f'/api/institution/companies/{org}').status_code == 404
    assert c.get('/api/institution/companies').json()[0]['role'] == 'educator'
    login(1)
    data = detail(c, org)
    roles = {m['user']['id']: m['role'] for m in data['members']}
    assert roles[users[1].id] == 'owner' and roles[users[0].id] == 'educator'
    assert data['audit'][0]['action'] == 'ownership_transferred'
    # The new owner can manage the previous owner like any teacher.
    assert c.patch(f'/api/institution/companies/{org}/members/{members[users[0].id]["id"]}', json={'status': 'inactive'}).status_code == 200


def test_groups_hold_subject_classes_and_enrol_students_across_them(world):
    db, users, c, login, org, sid, token = world; login(0)
    r = c.post(f'/api/institution/companies/{org}/groups', json={'name': 'Class 11'}); assert r.status_code == 201, r.text
    gid = r.json()['id']
    assert c.post(f'/api/institution/companies/{org}/groups', json={'name': 'class 11'}).status_code == 409
    phys = section(c, org, 'PHYS11', 'Class 11', users[1].id, gid)
    assert c.put(f'/api/institution/companies/{org}/sections/{sid}/group', json={'group_id': gid}).status_code == 200
    data = detail(c, org)
    group = data['groups'][0]
    assert group['name'] == 'Class 11' and set(group['section_ids']) == {sid, phys}
    # Student 2 is already in MATH101; group enrolment adds only the missing class.
    r = c.post(f'/api/institution/companies/{org}/groups/{gid}/enrollments', json={'student_id': users[2].id})
    assert r.status_code == 200 and r.json() == {'added': 1, 'classes': 2}
    assert c.post(f'/api/institution/companies/{org}/groups/{gid}/enrollments', json={'student_id': users[2].id}).json()['added'] == 0
    assert c.post(f'/api/institution/companies/{org}/groups/{gid}/enrollments', json={'student_id': users[1].id}).status_code == 404
    login(2)
    classes = {s['id'] for s in c.get('/api/institution/profile').json()['classes']}
    assert classes == {sid, phys}
    login(0)
    assert detail(c, org)['groups'][0]['students'] == 2
    r = c.delete(f'/api/institution/companies/{org}/groups/{gid}/enrollments/{users[2].id}')
    assert r.status_code == 200 and r.json()['removed'] == 2
    login(2)
    assert c.get('/api/institution/profile').json()['classes'] == []
    login(0)
    # Archived groups cannot receive classes or enrolments; ungrouping is allowed.
    assert c.patch(f'/api/institution/companies/{org}/groups/{gid}', json={'name': 'Class 11 Science', 'status': 'archived'}).status_code == 200
    assert c.post(f'/api/institution/companies/{org}/groups/{gid}/enrollments', json={'student_id': users[2].id}).status_code == 404
    assert c.put(f'/api/institution/companies/{org}/sections/{sid}/group', json={'group_id': None}).status_code == 200
    data = detail(c, org)
    assert data['groups'][0]['name'] == 'Class 11 Science' and data['groups'][0]['section_ids'] == [phys]


def test_groups_are_isolated_between_schools(world):
    db, users, c, login, org, sid, token = world; login(0)
    gid = c.post(f'/api/institution/companies/{org}/groups', json={'name': 'NEET'}).json()['id']
    other = c.post('/api/institution/companies', json={'name': 'Second Learning Centre'}).json()['id']
    assert c.put(f'/api/institution/companies/{other}/sections/{sid}/group', json={'group_id': gid}).status_code == 404
    assert c.patch(f'/api/institution/companies/{other}/groups/{gid}', json={'status': 'archived'}).status_code == 404
    assert c.post(f'/api/institution/companies/{org}/sections', json={'code': 'BIO', 'title': 'Biology', 'name': 'NEET', 'instructor_id': users[1].id, 'group_id': 99999}).status_code == 404
    login(3)
    assert c.post(f'/api/institution/companies/{org}/groups', json={'name': 'Hijack'}).status_code == 404


def test_group_migration_round_trips():
    engine = create_engine('sqlite://')
    models.Base.metadata.create_all(engine)
    file = Path(__file__).resolve().parents[1] / 'alembic/versions/d4g20261226_organization_groups.py'
    spec = importlib.util.spec_from_file_location('revision', file); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    # Recreate the pre-groups shape of class_sections.
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)) as op:
            with op.batch_alter_table('class_sections') as b:
                b.drop_index('ix_class_sections_group_id'); b.drop_column('group_id')
            op.drop_table('organization_groups')
        conn.execute(models.User.__table__.insert().values(username='existing', email='existing@example.com', account_role='learner', session_version=0))
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)): module.upgrade()
        assert {c['name'] for c in inspect(conn).get_columns('organization_groups')} == set(models.Base.metadata.tables['organization_groups'].columns.keys())
        assert 'group_id' in {c['name'] for c in inspect(conn).get_columns('class_sections')}
        with Operations.context(MigrationContext.configure(conn)): module.downgrade()
        assert 'organization_groups' not in inspect(conn).get_table_names()
        assert 'group_id' not in {c['name'] for c in inspect(conn).get_columns('class_sections')}
        assert conn.exec_driver_sql('select username from users').scalar() == 'existing'
