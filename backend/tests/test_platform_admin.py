"""Cerbyl operator console: school directory, licence edits, owner appointment and suspension."""
from datetime import datetime, timedelta

import pytest

from test_b2b_journey import world  # noqa: F401  (pytest fixture; also sets test env)
import models
from routes import platform_admin

OPERATOR = 3  # users[3] ("outsider") belongs to no school; they act as the Cerbyl operator.


@pytest.fixture
def ops(world, monkeypatch):
    db, users, c, login, org, sid, token = world
    monkeypatch.setenv('ADMIN_EMAILS', f' Other@cerbyl.test , {users[OPERATOR].email.upper()} ')
    c.app.include_router(platform_admin.router)
    return world


def future(days):
    return (datetime.utcnow() + timedelta(days=days)).replace(microsecond=0).isoformat()


def test_only_cerbyl_operators_can_open_the_directory(ops):
    db, users, c, login, org, sid, token = ops
    for index in (0, 1, 2):  # owner, teacher and student of the school
        login(index)
        assert c.get('/api/admin/schools').status_code == 403
        assert c.put(f'/api/admin/schools/{org}/license', json={'seat_limit': 99, 'plan': 'annual', 'expires_at': future(300)}).status_code == 403
    login(OPERATOR)
    r = c.get('/api/admin/schools'); assert r.status_code == 200, r.text
    data = r.json()
    school = data['schools'][0]
    assert school['name'] == 'First Learning Centre'
    assert school['owners'][0]['email'] == users[0].email
    assert (school['teachers'], school['students']) == (1, 2)
    # 25-seat, 30-day pilot with the owner, a teacher and two students.
    assert school['license']['seat_limit'] == 25 and school['license']['active'] == 4 and school['license']['available'] == 21
    assert school['license']['state'] == 'expiring' and 28 <= school['license']['days_left'] <= 30
    assert data['summary'] == {'schools': 1, 'active': 1, 'seats': 25, 'used': 4, 'expiring': 1, 'expired': 0}


def test_directory_search_and_filters(ops):
    db, users, c, login, org, sid, token = ops
    other = models.Organization(name='Riverside Academy', slug='riverside', institution_type='school')
    db.add(other); db.flush()
    db.add(models.OrganizationLicense(organization_id=other.id, seat_limit=10, plan='annual', expires_at=datetime.utcnow() - timedelta(days=2)))
    db.commit()
    login(OPERATOR)
    names = lambda **params: [s['name'] for s in c.get('/api/admin/schools', params=params).json()['schools']]
    assert names() == ['First Learning Centre', 'Riverside Academy']
    assert names(q='river') == ['Riverside Academy']
    assert names(q='OWNER@example') == ['First Learning Centre']  # owner email search
    assert names(status='expired') == ['Riverside Academy']
    assert names(status='expiring') == ['First Learning Centre']
    assert c.get('/api/admin/schools', params={'q': 'river'}).json()['summary']['schools'] == 2
    assert c.get('/api/admin/schools', params={'status': 'bogus'}).status_code == 422
    assert c.get('/api/admin/schools/999').status_code == 404


def test_operator_edits_the_licence_and_the_school_sees_it(ops):
    db, users, c, login, org, sid, token = ops
    login(OPERATOR)
    url = f'/api/admin/schools/{org}/license'
    assert c.put(url, json={'seat_limit': 3, 'plan': 'annual', 'expires_at': future(365)}).status_code == 409  # below 4 in use
    assert c.put(url, json={'seat_limit': 40, 'plan': 'annual', 'expires_at': future(-1)}).status_code == 422
    assert c.put(url, json={'seat_limit': 40, 'plan': 'enterprise', 'expires_at': future(365)}).status_code == 422
    r = c.put(url, json={'seat_limit': 40, 'plan': 'annual', 'expires_at': future(365), 'note': 'PO 2207 paid'})
    assert r.status_code == 200, r.text
    assert r.json()['seat_limit'] == 40 and r.json()['state'] == 'active' and r.json()['available'] == 36
    login(0)
    data = c.get(f'/api/institution/companies/{org}').json()
    assert data['license']['seat_limit'] == 40 and data['license']['plan'] == 'annual'
    entry = data['audit'][0]
    assert entry['action'] == 'license_updated' and '25 → 40 seats' in entry['detail'] and 'PO 2207 paid' in entry['detail']
    assert entry['actor'] == 'outsider'


def test_expired_licence_can_be_renewed_from_the_console(ops):
    db, users, c, login, org, sid, token = ops
    db.get(models.OrganizationLicense, org).expires_at = datetime.utcnow() - timedelta(days=1); db.commit()
    login(0)
    assert c.post(f'/api/institution/companies/{org}/invitations', json={'entries': [{'email': 'new@example.com', 'role': 'student'}]}).status_code == 409
    login(OPERATOR)
    assert c.get('/api/admin/schools', params={'status': 'expired'}).json()['schools'][0]['id'] == org
    assert c.put(f'/api/admin/schools/{org}/license', json={'seat_limit': 25, 'plan': 'cohort', 'expires_at': future(90)}).status_code == 200
    login(0)
    assert c.post(f'/api/institution/companies/{org}/invitations', json={'entries': [{'email': 'new@example.com', 'role': 'student'}]}).status_code == 201


def test_operator_appoints_a_new_owner(ops):
    db, users, c, login, org, sid, token = ops
    login(OPERATOR)
    url = f'/api/admin/schools/{org}/owner'
    assert c.post(url, json={'email': 'nobody@example.com'}).status_code == 404
    assert c.post(url, json={'email': users[2].email}).status_code == 409  # student account
    assert c.post(url, json={'email': users[0].email}).status_code == 409  # already the owner
    # Appoint the existing teacher; the previous owner stays on as a teacher.
    r = c.post(url, json={'email': users[1].email.upper()})
    assert r.status_code == 200, r.text
    assert [o['email'] for o in r.json()['owners']] == [users[1].email]
    login(1)
    data = c.get(f'/api/institution/companies/{org}').json()
    roles = {m['user']['id']: m['role'] for m in data['members']}
    assert roles[users[1].id] == 'owner' and roles[users[0].id] == 'educator'
    assert data['audit'][0]['action'] == 'owner_appointed'
    login(0)
    assert c.get(f'/api/institution/companies/{org}').status_code == 404


def test_operator_adds_an_outside_owner_alongside_the_current_one(ops):
    db, users, c, login, org, sid, token = ops
    newcomer = models.User(username='principal', email='principal@example.com', account_role='learner')
    db.add(newcomer); db.commit()
    login(OPERATOR)
    r = c.post(f'/api/admin/schools/{org}/owner', json={'email': newcomer.email, 'previous_owner': 'keep'})
    assert r.status_code == 200, r.text
    assert sorted(o['email'] for o in r.json()['owners']) == sorted([users[0].email, newcomer.email])
    assert r.json()['license']['active'] == 5
    db.refresh(newcomer)
    assert newcomer.account_role == 'educator'
    # A full licence has no seat for an outside owner.
    db.get(models.OrganizationLicense, org).seat_limit = 5; db.commit()
    third = models.User(username='deputy', email='deputy@example.com', account_role='educator')
    db.add(third); db.commit()
    assert c.post(f'/api/admin/schools/{org}/owner', json={'email': third.email}).status_code == 409


def test_suspending_a_school_hides_it_without_deleting_data(ops):
    db, users, c, login, org, sid, token = ops
    login(OPERATOR)
    url = f'/api/admin/schools/{org}/status'
    assert c.post(url, json={'status': 'suspended', 'reason': ''}).status_code == 422
    assert c.post(url, json={'status': 'suspended', 'reason': 'Unpaid invoice'}).json()['status'] == 'suspended'
    login(0)
    assert c.get('/api/institution/companies').json() == []
    assert c.get(f'/api/institution/companies/{org}').status_code == 404
    login(OPERATOR)
    assert [s['id'] for s in c.get('/api/admin/schools', params={'status': 'suspended'}).json()['schools']] == [org]
    assert c.post(url, json={'status': 'active', 'reason': 'Invoice settled'}).status_code == 200
    login(0)
    data = c.get(f'/api/institution/companies/{org}').json()
    assert [a['action'] for a in data['audit'][:2]] == ['school_active', 'school_suspended']
    assert len(data['members']) == 4
