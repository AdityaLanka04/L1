"""School invitations are emailed when SMTP is configured, and links still work when it is not."""
import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

from test_b2b_journey import world  # noqa: F401  (pytest fixture; also sets test env)
import models
from services import mailer


class FakeSMTP:
    sent, refuse, fail_connect, instances = [], set(), False, 0

    def __init__(self, host, port, timeout=None):
        if FakeSMTP.fail_connect: raise OSError('connection refused')
        FakeSMTP.instances += 1
        self.host, self.port = host, port

    def starttls(self): pass
    def login(self, user, password): assert (user, password) == ('mailer', 'pw')
    def quit(self): pass

    def send_message(self, message):
        if message['To'] in FakeSMTP.refuse: raise RuntimeError('550 mailbox unavailable')
        FakeSMTP.sent.append(message)


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.sent, FakeSMTP.refuse, FakeSMTP.fail_connect, FakeSMTP.instances = [], set(), False, 0
    monkeypatch.setattr(mailer.smtplib, 'SMTP', FakeSMTP)
    for k, v in {'SMTP_HOST': 'smtp.test', 'SMTP_USERNAME': 'mailer', 'SMTP_PASSWORD': 'pw', 'SMTP_FROM_EMAIL': 'hello@cerbyl.test', 'FRONTEND_URL': 'https://app.cerbyl.test/'}.items():
        monkeypatch.setenv(k, v)
    return FakeSMTP


def invite(c, org, *entries, **extra):
    return c.post(f'/api/institution/companies/{org}/invitations', json={'entries': [dict(e) for e in entries], **extra})


def body(message):
    return message.get_body(('plain',)).get_content()


def test_invitations_are_emailed_with_a_working_link(world, smtp):
    db, users, c, login, org, sid, token = world; login(0)
    r = invite(c, org, {'email': 'new.student@example.com', 'role': 'student', 'section_id': sid}, {'email': 'new.teacher@example.com', 'role': 'educator'})
    assert r.status_code == 201, r.text
    data = r.json()
    assert (data['emailed'], data['failed']) == (2, 0) and smtp.instances == 1  # one connection per batch
    assert [i['delivery'] for i in data['invitations']] == ['sent', 'sent']
    student = next(m for m in smtp.sent if m['To'] == 'new.student@example.com')
    assert student['Subject'] == 'owner invited you to First Learning Centre on Cerbyl'
    assert student['From'] == 'hello@cerbyl.test'
    text = body(student)
    link = data['invitations'][0]['token']
    assert f'https://app.cerbyl.test/join-company?invite={link}' in text
    assert 'as a student in MATH101 · September' in text and 'works only for new.student@example.com' in text
    html = student.get_body(('html',)).get_content()
    assert 'Accept invitation' in html and link in html
    teacher = next(m for m in smtp.sent if m['To'] == 'new.teacher@example.com')
    assert 'as a teacher.' in body(teacher)
    # The emailed link is the real one: the invitee can accept with it.
    invitee = models.User(username='newstudent', email='new.student@example.com', account_role='learner'); db.add(invitee); db.commit()
    users.append(invitee); login(len(users) - 1)
    assert c.post('/api/institution/invitations/accept', json={'token': link}).status_code == 200
    login(0)
    detail = c.get(f'/api/institution/companies/{org}').json()
    assert detail['email_delivery'] is True
    row = next(i for i in detail['invitations'] if i['email'] == 'new.teacher@example.com')
    assert row['delivery'] == 'sent' and row['delivered_at']
    assert detail['audit'][1]['detail'].endswith('Invitations were emailed.')


def test_html_is_escaped(world, smtp):
    db, users, c, login, org, sid, token = world
    db.get(models.Organization, org).name = '<script>alert(1)</script> Academy'; db.commit()
    login(0)
    assert invite(c, org, {'email': 'x@example.com', 'role': 'student'}).status_code == 201
    html = smtp.sent[0].get_body(('html',)).get_content()
    assert '<script>' not in html and '&lt;script&gt;' in html


def test_refused_addresses_are_recorded_and_links_still_returned(world, smtp):
    db, users, c, login, org, sid, token = world; login(0)
    smtp.refuse = {'bounce@example.com'}
    r = invite(c, org, {'email': 'ok@example.com', 'role': 'student'}, {'email': 'bounce@example.com', 'role': 'student'})
    assert r.status_code == 201 and (r.json()['emailed'], r.json()['failed']) == (1, 1)
    failed = next(i for i in r.json()['invitations'] if i['email'] == 'bounce@example.com')
    assert failed['delivery'] == 'failed' and 'refused' in failed['email_error'] and failed['token']
    # A broken mail server never loses the invitations either.
    smtp.fail_connect = True
    r = invite(c, org, {'email': 'later@example.com', 'role': 'student'})
    assert r.status_code == 201 and r.json()['invitations'][0]['delivery'] == 'failed'
    assert db.query(models.OrganizationInvite).filter_by(email='later@example.com', status='pending').count() == 1


def test_without_smtp_or_when_opted_out_links_are_shared_by_hand(world, smtp, monkeypatch):
    db, users, c, login, org, sid, token = world; login(0)
    r = invite(c, org, {'email': 'manual@example.com', 'role': 'student'}, send_email=False)
    assert r.json()['invitations'][0]['delivery'] == 'link' and r.json()['emailed'] == 0 and not smtp.sent
    monkeypatch.delenv('SMTP_HOST')
    r = invite(c, org, {'email': 'nosmtp@example.com', 'role': 'student'})
    assert r.json()['invitations'][0]['delivery'] == 'link' and not smtp.sent
    detail = c.get(f'/api/institution/companies/{org}').json()
    assert detail['email_delivery'] is False
    assert detail['audit'][0]['detail'].endswith('generated for manual sharing.')


def test_resend_issues_a_fresh_link_and_retires_the_old_one(world, smtp):
    db, users, c, login, org, sid, token = world; login(0)
    first = invite(c, org, {'email': users[3].email, 'role': 'student', 'section_id': sid}).json()['invitations'][0]['token']
    row = db.query(models.OrganizationInvite).filter_by(email=users[3].email).one()
    url = f'/api/institution/companies/{org}/invitations/{row.id}/resend'
    login(1)
    assert c.post(url).status_code == 404  # teachers cannot resend
    login(0)
    r = c.post(url); assert r.status_code == 200, r.text
    fresh = r.json()['token']
    assert fresh != first and r.json()['delivery'] == 'sent'
    assert fresh in body(smtp.sent[-1]) and len(smtp.sent) == 2
    login(3)
    assert c.post('/api/institution/invitations/accept', json={'token': first}).status_code == 404
    assert c.post('/api/institution/invitations/accept', json={'token': fresh}).status_code == 200
    login(0)
    assert c.post(url).status_code == 404  # accepted invitations cannot be resent


def test_resending_an_expired_invitation_needs_a_free_seat(world, smtp):
    db, users, c, login, org, sid, token = world; login(0)
    invite(c, org, {'email': 'late@example.com', 'role': 'student'})
    row = db.query(models.OrganizationInvite).filter_by(email='late@example.com').one()
    row.expires_at = datetime.utcnow() - timedelta(days=1)
    db.get(models.OrganizationLicense, org).seat_limit = 4; db.commit()  # owner, teacher, two students
    url = f'/api/institution/companies/{org}/invitations/{row.id}/resend'
    assert c.post(url).status_code == 409
    db.get(models.OrganizationLicense, org).seat_limit = 5; db.commit()
    r = c.post(url); assert r.status_code == 200
    db.refresh(row)
    assert row.expires_at > datetime.utcnow() + timedelta(days=6)
    assert c.get(f'/api/institution/companies/{org}').json()['invitations'][0]['status'] == 'pending'


def test_school_sign_in_is_mentioned_when_the_school_uses_it(world, smtp):
    db, users, c, login, org, sid, token = world
    db.add(models.OrganizationDomain(organization_id=org, domain='northstar.edu', verification_token='t', verified_at=datetime.utcnow()))
    db.add(models.OrganizationSSO(organization_id=org, issuer='https://idp.test', client_id='c', client_secret_encrypted='x', authorization_endpoint='https://idp.test/a',
                                  token_endpoint='https://idp.test/t', jwks_uri='https://idp.test/k', status='active'))
    db.commit(); login(0)
    invite(c, org, {'email': 'pupil@northstar.edu', 'role': 'student'}, {'email': 'guest@example.com', 'role': 'student'})
    by = {m['To']: body(m) for m in smtp.sent}
    assert 'Sign in with your school' in by['pupil@northstar.edu']
    assert 'Sign in with your school' not in by['guest@example.com']


def test_delivery_migration_round_trips():
    engine = create_engine('sqlite://')
    models.Base.metadata.create_all(engine)
    file = Path(__file__).resolve().parents[1] / 'alembic/versions/f6i20261228_invitation_delivery.py'
    spec = importlib.util.spec_from_file_location('revision', file); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    cols = lambda conn: {c['name'] for c in inspect(conn).get_columns('organization_invites')}
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)): module.downgrade()
        assert not {'delivery', 'delivered_at', 'delivery_error'} & cols(conn)
        with Operations.context(MigrationContext.configure(conn)): module.upgrade()
        assert cols(conn) == set(models.Base.metadata.tables['organization_invites'].columns.keys())


def test_large_batch_returns_queued_and_records_outcomes(world, smtp):
    import models
    db, users, c, login, org, sid, token = world
    login(0)
    db.get(models.OrganizationLicense, org).seat_limit = 300
    db.commit()
    smtp.refuse.add('new75@example.com')
    r = invite(c, org, *[{'email': f'new{i}@example.com'} for i in range(200)])
    assert r.status_code == 201, r.text
    assert r.json()['queued'] == 200 and r.json()['emailed'] == 0
    assert {row['delivery'] for row in r.json()['invitations']} == {'queued'}
    # Starlette's test client waits for the background task after collecting the response.
    assert len(smtp.sent) == 199
    db.expire_all()
    assert db.query(models.OrganizationInvite).filter_by(email='new75@example.com').one().delivery == 'failed'
    assert db.query(models.OrganizationInvite).filter_by(email='new76@example.com').one().delivery == 'sent'
