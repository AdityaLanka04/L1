"""School SSO (OIDC), domain verification and SCIM directory sync against a fake identity provider."""
import base64
import hashlib
import importlib.util
import os
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

os.environ['CERBYL_NO_ENV_FILES'] = '1'
os.environ['SECRET_KEY'] = 'b2b-test-secret-not-a-real-deployment'
os.environ['DATABASE_URL'] = 'sqlite://'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models
from database import get_db
from deps import get_password_hash
from routes import auth as auth_routes, scim as scim_routes, school_sso
from routes.institution import router as institution_router
from services import school_sso as sso

ISSUER = 'https://idp.northstar.edu'
CLIENT_ID = 'cerbyl-client'
SECRET = 'top-secret-value~with=symbols'


def b64(n):
    raw = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def rsa_key(kid):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    pub = key.public_key().public_numbers()
    return pem, {'kty': 'RSA', 'kid': kid, 'use': 'sig', 'alg': 'RS256', 'n': b64(pub.n), 'e': b64(pub.e)}


SIGNING_PEM, SIGNING_JWK = rsa_key('k1')
ROGUE_PEM, _ = rsa_key('k1')


class FakeIdP:
    def __init__(self):
        self.claims, self.challenge, self.token_requests, self.dns = {}, None, [], {}
        self.issuer_reported = ISSUER
        self.sign_with = SIGNING_PEM

    def get_json(self, url):
        if url == ISSUER + '/.well-known/openid-configuration':
            return {'issuer': self.issuer_reported, 'authorization_endpoint': ISSUER + '/authorize', 'token_endpoint': ISSUER + '/token',
                    'jwks_uri': ISSUER + '/keys', 'token_endpoint_auth_methods_supported': ['client_secret_post', 'client_secret_basic']}
        if url == ISSUER + '/keys':
            return {'keys': [SIGNING_JWK]}
        raise AssertionError(url)

    def post_form(self, url, data, auth=None):
        assert url == ISSUER + '/token'
        self.token_requests.append((data, auth))
        verifier = data['code_verifier']
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        if challenge != self.challenge or data['code'] != 'good-code' or auth != (CLIENT_ID, 'top-secret-value~with%3Dsymbols'):
            return 400, {'error': 'invalid_grant'}
        now = int(time.time())
        claims = {'iss': ISSUER, 'aud': CLIENT_ID, 'iat': now, 'exp': now + 300, **self.claims}
        return 200, {'id_token': jwt.encode(claims, self.sign_with, algorithm='RS256', headers={'kid': 'k1'}), 'token_type': 'Bearer'}

    def txt(self, name):
        return self.dns.get(name, [])


@pytest.fixture
def env(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)

    @event.listens_for(engine, 'connect')
    def fk(conn, _): conn.execute('PRAGMA foreign_keys=ON')
    models.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    idp = FakeIdP()
    monkeypatch.setattr(sso, 'http_get_json', idp.get_json)
    monkeypatch.setattr(sso, 'http_post_form', idp.post_form)
    monkeypatch.setattr(sso, 'dns_txt_records', idp.txt)
    monkeypatch.setenv('SSO_REDIRECT_BASE_URL', 'https://app.cerbyl.test')
    sso._jwks_cache.clear()
    names = ['owner@northstar.edu', 'teacher@northstar.edu', 'aarav@northstar.edu', 'personal@gmail.com', 'admin@rival.edu']
    users = [models.User(username=n.split('@')[0], email=n, account_role='learner', hashed_password=get_password_hash('Password123!')) for n in names]
    db.add_all(users); db.commit()
    app = FastAPI()
    for r in (institution_router, school_sso.router, scim_routes.router, auth_routes.router):
        app.include_router(r)
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    def login(i):
        from services.auth_tokens import create_user_access_token
        client.headers['Authorization'] = 'Bearer ' + create_user_access_token(users[i])
    login(0)
    org = client.post('/api/institution/companies', json={'name': 'Northstar School'}).json()['id']
    yield type('Env', (), dict(db=db, users=users, c=client, login=login, org=org, idp=idp))
    db.close(); engine.dispose()


def verify_domain(e, domain='northstar.edu', org=None):
    org = org or e.org
    data = e.c.post(f'/api/institution/companies/{org}/domains', json={'domain': domain}).json()
    d = next(x for x in data['domains'] if x['domain'] == domain)
    e.idp.dns[d['txt_name']] = [d['txt_value']]
    r = e.c.post(f'/api/institution/companies/{org}/domains/{d["id"]}/verify')
    assert r.status_code == 200, r.text
    return d


def configure(e, **extra):
    verify_domain(e)
    body = {'provider': 'microsoft', 'issuer': ISSUER, 'client_id': CLIENT_ID, 'client_secret': SECRET, **extra}
    r = e.c.put(f'/api/institution/companies/{e.org}/sso', json=body); assert r.status_code == 200, r.text
    r = e.c.post(f'/api/institution/companies/{e.org}/sso/status', json={'status': 'active'}); assert r.status_code == 200, r.text


def sso_login(e, email, sub, code='good-code', claims=None):
    saved = e.c.headers.pop('Authorization', None)
    try:
        r = e.c.post('/api/auth/sso/start', json={'email': email, 'return_to': '/student/classes'})
        assert r.status_code == 200, r.text
        url = urlparse(r.json()['authorization_url'])
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        assert url.netloc == 'idp.northstar.edu' and q['redirect_uri'] == 'https://app.cerbyl.test/sso/callback'
        assert q['code_challenge_method'] == 'S256' and q['login_hint'] == email
        e.idp.challenge = q['code_challenge']
        e.idp.claims = {'sub': sub, 'nonce': q['nonce'], 'email': email, 'given_name': 'Aarav', 'family_name': 'Northstar', **(claims or {})}
        return e.c.post('/api/auth/sso/callback', json={'code': code, 'state': q['state']}), q['state']
    finally:
        if saved: e.c.headers['Authorization'] = saved


def invite(e, email, role='student', section=None):
    e.login(0)
    r = e.c.post(f'/api/institution/companies/{e.org}/invitations', json={'entries': [{'email': email, 'role': role, 'section_id': section}]})
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------- domains and settings

def test_domain_must_be_proved_with_dns_and_cannot_be_shared(env):
    e = env
    assert e.c.post(f'/api/institution/companies/{e.org}/domains', json={'domain': 'gmail.com'}).status_code == 422
    assert e.c.post(f'/api/institution/companies/{e.org}/domains', json={'domain': 'https://bad'}).status_code == 422
    data = e.c.post(f'/api/institution/companies/{e.org}/domains', json={'domain': '@NorthStar.EDU'}).json()
    d = data['domains'][0]
    assert d['domain'] == 'northstar.edu' and not d['verified'] and d['txt_name'] == '_cerbyl-verification.northstar.edu'
    assert e.c.post(f'/api/institution/companies/{e.org}/domains/{d["id"]}/verify').status_code == 409
    e.idp.dns[d['txt_name']] = ['some-other-record', d['txt_value']]
    assert e.c.post(f'/api/institution/companies/{e.org}/domains/{d["id"]}/verify').json()['domains'][0]['verified']
    # Another school cannot claim or verify the same domain.
    e.login(4)
    rival = e.c.post('/api/institution/companies', json={'name': 'Rival Academy'}).json()['id']
    assert e.c.post(f'/api/institution/companies/{rival}/domains', json={'domain': 'northstar.edu'}).status_code == 409
    assert e.c.get(f'/api/institution/companies/{e.org}/identity').status_code == 404


def test_sso_settings_validate_issuer_encrypt_secret_and_require_a_verified_domain(env):
    e = env
    e.idp.issuer_reported = 'https://evil.example'
    assert e.c.put(f'/api/institution/companies/{e.org}/sso', json={'issuer': ISSUER, 'client_id': CLIENT_ID, 'client_secret': SECRET}).status_code == 422
    e.idp.issuer_reported = ISSUER
    assert e.c.put(f'/api/institution/companies/{e.org}/sso', json={'issuer': 'http://idp.northstar.edu', 'client_id': CLIENT_ID, 'client_secret': SECRET}).status_code == 422
    assert e.c.put(f'/api/institution/companies/{e.org}/sso', json={'issuer': ISSUER, 'client_id': CLIENT_ID}).status_code == 422
    data = e.c.put(f'/api/institution/companies/{e.org}/sso', json={'issuer': ISSUER + '/', 'client_id': CLIENT_ID, 'client_secret': SECRET}).json()
    assert data['sso']['status'] == 'draft' and data['sso']['has_secret'] and 'client_secret' not in data['sso']
    stored = e.db.get(models.OrganizationSSO, e.org)
    assert SECRET not in stored.client_secret_encrypted and sso.decrypt_secret(stored.client_secret_encrypted) == SECRET
    assert stored.token_auth_method == 'client_secret_basic'
    assert e.c.post(f'/api/institution/companies/{e.org}/sso/status', json={'status': 'active'}).status_code == 409
    # Keeping the secret: a later save without one keeps the stored value.
    verify_domain(e)
    assert e.c.put(f'/api/institution/companies/{e.org}/sso', json={'issuer': ISSUER, 'client_id': CLIENT_ID, 'enforced': True}).status_code == 200
    assert e.c.put(f'/api/institution/companies/{e.org}/sso', json={'issuer': ISSUER, 'client_id': 'new-client'}).status_code == 422
    assert e.c.post(f'/api/institution/companies/{e.org}/sso/status', json={'status': 'active'}).json()['sso']['status'] == 'active'
    e.login(1)
    assert e.c.get(f'/api/institution/companies/{e.org}/identity').status_code == 404


# ---------------------------------------------------------------- sign-in

def test_invited_student_signs_in_with_sso_and_gets_class_access(env):
    e = env
    e.c.post(f'/api/institution/companies/{e.org}/invitations', json={'entries': [{'email': 'teacher@northstar.edu', 'role': 'educator'}]})
    configure(e)
    disc = e.c.post('/api/auth/sso/discover', json={'email': 'new.student@northstar.edu'}).json()
    assert disc == {'sso': True, 'organization_name': 'Northstar School', 'provider': 'microsoft', 'provider_label': 'Microsoft', 'required': False}
    assert e.c.post('/api/auth/sso/discover', json={'email': 'someone@gmail.com'}).json() == {'sso': False}
    sid = e.c.post(f'/api/institution/companies/{e.org}/sections', json={'code': 'MATH', 'title': 'Maths', 'name': 'Section A', 'instructor_id': e.users[0].id}).json()['id']
    invite(e, 'new.student@northstar.edu', section=sid)
    start = e.c.post('/api/auth/sso/start', json={'email': 'new.student@northstar.edu'}).json()['authorization_url']
    assert 'domain_hint=northstar.edu' in start and 'prompt' not in start
    r, state = sso_login(e, 'new.student@northstar.edu', 'entra-oid-1')
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['user']['account_role'] == 'student' and body['user']['landing_route'] == '/student'
    assert body['return_to'] == '/student/classes' and body['new_member'] and body['user']['first_name'] == 'Aarav'
    # The issued session works for school routes and the enrolment came from the invitation.
    e.c.headers['Authorization'] = 'Bearer ' + body['access_token']
    assert [c['id'] for c in e.c.get('/api/institution/profile').json()['classes']] == [sid]
    # Replaying the same state is rejected.
    assert e.c.post('/api/auth/sso/callback', json={'code': 'good-code', 'state': state}).status_code == 400
    # A second sign-in reuses the account through the stable subject.
    r2, _ = sso_login(e, 'new.student@northstar.edu', 'entra-oid-1')
    assert r2.status_code == 200 and r2.json()['user']['id'] == body['user']['id'] and not r2.json()['new_member']
    assert e.db.query(models.User).filter_by(email='new.student@northstar.edu').count() == 1
    data, auth = e.idp.token_requests[-1]
    assert auth is not None and 'client_secret' not in data


def test_uninvited_people_are_refused_unless_auto_join_is_on(env):
    e = env
    configure(e)
    r, _ = sso_login(e, 'stranger@northstar.edu', 'oid-stranger')
    assert r.status_code == 403 and 'access' in r.json()['detail']
    assert e.db.query(models.User).filter_by(email='stranger@northstar.edu').count() == 0
    e.login(0)
    e.c.put(f'/api/institution/companies/{e.org}/sso', json={'issuer': ISSUER, 'client_id': CLIENT_ID, 'auto_provision': True, 'default_role': 'educator'})
    r, _ = sso_login(e, 'stranger@northstar.edu', 'oid-stranger')
    assert r.status_code == 200 and r.json()['user']['account_role'] == 'educator'
    m = e.db.query(models.OrganizationMembership).filter_by(organization_id=e.org, user_id=r.json()['user']['id']).one()
    assert m.role == 'educator' and m.status == 'active'
    # Existing accounts on the domain are linked, not duplicated.
    r, _ = sso_login(e, 'aarav@northstar.edu', 'oid-aarav')
    assert r.status_code == 200 and r.json()['user']['id'] == e.users[2].id


@pytest.mark.parametrize('case', ['bad_signature', 'wrong_audience', 'expired', 'wrong_nonce', 'unverified_domain', 'email_unverified', 'bad_code'])
def test_tampered_or_mismatched_sign_ins_are_rejected(env, case):
    e = env
    configure(e, auto_provision=True)
    extra, code, email = {}, 'good-code', 'aarav@northstar.edu'
    if case == 'bad_signature': e.idp.sign_with = ROGUE_PEM
    if case == 'wrong_audience': extra = {'aud': 'someone-else'}
    if case == 'expired': extra = {'exp': int(time.time()) - 3600, 'iat': int(time.time()) - 7200}
    if case == 'wrong_nonce': extra = {'nonce': 'forged'}
    if case == 'email_unverified': extra = {'email_verified': False}
    if case == 'bad_code': code = 'stolen-code'
    original = e.idp.post_form
    if extra:
        def post_form(url, data, auth=None):
            e.idp.claims.update(extra)
            return original(url, data, auth)
        e.idp.post_form = post_form
        sso.http_post_form = post_form
    # unverified_domain: the IdP asserts an address on a domain this school never verified.
    r, _ = sso_login(e, email, 'oid-x', code=code, claims={'email': 'victim@rival.edu'} if case == 'unverified_domain' else None)
    assert r.status_code in {401, 403}, (case, r.text)
    assert e.db.query(models.OrganizationIdentity).filter_by(subject='oid-x').count() == 0
    assert e.db.query(models.User).filter_by(email='victim@rival.edu').count() == 0


def test_deactivated_members_cannot_sign_in(env):
    e = env
    configure(e, auto_provision=True)
    r, _ = sso_login(e, 'aarav@northstar.edu', 'oid-aarav'); assert r.status_code == 200
    m = e.db.query(models.OrganizationMembership).filter_by(organization_id=e.org, user_id=e.users[2].id).one()
    e.login(0)
    assert e.c.patch(f'/api/institution/companies/{e.org}/members/{m.id}', json={'status': 'inactive'}).status_code == 200
    r, _ = sso_login(e, 'aarav@northstar.edu', 'oid-aarav')
    assert r.status_code == 403 and 'turned off' in r.json()['detail']


def test_required_sso_blocks_password_and_google_but_keeps_owner_break_glass(env):
    e = env
    configure(e, auto_provision=True, enforced=True)
    r, _ = sso_login(e, 'aarav@northstar.edu', 'oid-aarav'); assert r.status_code == 200
    e.c.headers.pop('Authorization')
    blocked = e.c.post('/api/token', data={'username': 'aarav', 'password': 'Password123!'})
    assert blocked.status_code == 403 and 'single sign-on' in blocked.json()['detail']
    assert e.c.post('/api/token', data={'username': 'owner', 'password': 'Password123!'}).status_code == 200
    assert e.c.post('/api/token', data={'username': 'personal', 'password': 'Password123!'}).status_code == 200
    with pytest.raises(Exception) as err:
        sso.require_social_login_allowed(e.db, 'brand.new@northstar.edu', None)
    assert err.value.status_code == 403
    sso.require_social_login_allowed(e.db, 'someone@gmail.com', None)
    # Turning SSO off restores password sign-in.
    e.login(0)
    e.c.post(f'/api/institution/companies/{e.org}/sso/status', json={'status': 'disabled'})
    e.c.headers.pop('Authorization')
    assert e.c.post('/api/token', data={'username': 'aarav', 'password': 'Password123!'}).status_code == 200
    assert e.c.post('/api/auth/sso/start', json={'email': 'aarav@northstar.edu'}).status_code == 404


# ---------------------------------------------------------------- SCIM

def scim_token(e, org=None):
    e.login(0)
    r = e.c.post(f'/api/institution/companies/{org or e.org}/scim-tokens', json={'label': 'Entra provisioning'})
    assert r.status_code == 201, r.text
    return r.json()['token']


def scim(e, method, path, token, json=None):
    headers = {'Authorization': f'Bearer {token}', 'Content-Type': 'application/scim+json'}
    saved = e.c.headers.pop('Authorization', None)
    try:
        return e.c.request(method, '/api/scim/v2' + path, headers=headers, json=json)
    finally:
        if saved: e.c.headers['Authorization'] = saved


def test_scim_provisions_updates_and_deprovisions_school_members(env):
    e = env
    verify_domain(e)
    token = scim_token(e)
    assert scim(e, 'GET', '/Users', 'scim_wrong').status_code == 401
    assert scim(e, 'GET', '/ServiceProviderConfig', token).json()['patch']['supported']
    new = {'schemas': ['urn:ietf:params:scim:schemas:core:2.0:User'], 'userName': 'Priya.Teacher@northstar.edu', 'externalId': 'ext-1',
           'name': {'givenName': 'Priya', 'familyName': 'Rao'}, 'userType': 'Teacher', 'active': True}
    r = scim(e, 'POST', '/Users', token, new)
    assert r.status_code == 201, r.text
    created = r.json()
    assert r.headers['content-type'].startswith('application/scim+json')
    assert created['userName'] == 'priya.teacher@northstar.edu' and created['userType'] == 'Teacher' and created['externalId'] == 'ext-1' and created['active']
    assert scim(e, 'POST', '/Users', token, new).status_code == 409
    assert scim(e, 'POST', '/Users', token, {**new, 'userName': 'x@rival.edu'}).status_code == 400
    found = scim(e, 'GET', '/Users?filter=userName%20eq%20%22PRIYA.teacher@northstar.edu%22', token).json()
    assert found['totalResults'] == 1 and found['Resources'][0]['id'] == created['id']
    assert scim(e, 'GET', '/Users?filter=externalId%20eq%20%22ext-1%22', token).json()['totalResults'] == 1
    assert scim(e, 'GET', '/Users?filter=title%20co%20%22x%22', token).status_code == 400
    # Entra sends booleans as strings and names as path/value pairs.
    patch = {'schemas': ['urn:ietf:params:scim:api:messages:2.0:PatchOp'], 'Operations': [
        {'op': 'Replace', 'path': 'name.familyName', 'value': 'Rao-Iyer'}, {'op': 'Replace', 'path': 'active', 'value': 'False'}]}
    r = scim(e, 'PATCH', f'/Users/{created["id"]}', token, patch)
    assert r.status_code == 200 and r.json()['active'] is False and r.json()['name']['familyName'] == 'Rao-Iyer'
    e.login(0)
    people = {m['user']['email']: m for m in e.c.get(f'/api/institution/companies/{e.org}').json()['members']}
    assert people['priya.teacher@northstar.edu']['status'] == 'inactive' and people['priya.teacher@northstar.edu']['role'] == 'educator'
    # Okta-style replace with an object reactivates.
    r = scim(e, 'PATCH', f'/Users/{created["id"]}', token, {'Operations': [{'op': 'replace', 'value': {'active': True}}]})
    assert r.json()['active'] is True
    assert scim(e, 'PATCH', f'/Users/{created["id"]}', token, {'Operations': [{'op': 'replace', 'path': 'userName', 'value': 'other@northstar.edu'}]}).status_code == 400
    assert scim(e, 'DELETE', f'/Users/{created["id"]}', token).status_code == 204
    assert scim(e, 'GET', f'/Users/{created["id"]}', token).json()['active'] is False
    activity = [a['action'] for a in e.c.get(f'/api/institution/companies/{e.org}').json()['audit']]
    assert 'member_provisioned' in activity and 'member_inactive' in activity


def test_scim_is_scoped_to_one_school_and_protects_the_owner(env):
    e = env
    verify_domain(e)
    token = scim_token(e)
    owner_id = next(m['id'] for m in e.c.get(f'/api/institution/companies/{e.org}').json()['members'] if m['role'] == 'owner')
    assert scim(e, 'PATCH', f'/Users/{owner_id}', token, {'Operations': [{'op': 'replace', 'path': 'active', 'value': False}]}).status_code == 409
    e.login(4)
    rival = e.c.post('/api/institution/companies', json={'name': 'Rival Academy'}).json()['id']
    rival_token = e.c.post(f'/api/institution/companies/{rival}/scim-tokens', json={}).json()['token']
    assert scim(e, 'GET', f'/Users/{owner_id}', rival_token).status_code == 404
    assert scim(e, 'GET', '/Users', rival_token).json()['totalResults'] == 1
    assert scim(e, 'POST', '/Users', rival_token, {'userName': 'kid@northstar.edu'}).status_code == 400
    e.login(0)
    tid = e.c.get(f'/api/institution/companies/{e.org}/identity').json()['scim']['tokens'][0]['id']
    assert e.c.delete(f'/api/institution/companies/{e.org}/scim-tokens/{tid}').status_code == 200
    assert scim(e, 'GET', '/Users', token).status_code == 401


def test_scim_respects_seat_limits(env):
    e = env
    verify_domain(e)
    token = scim_token(e)
    e.db.get(models.OrganizationLicense, e.org).seat_limit = 2; e.db.commit()
    assert scim(e, 'POST', '/Users', token, {'userName': 'one@northstar.edu'}).status_code == 201
    r = scim(e, 'POST', '/Users', token, {'userName': 'two@northstar.edu'})
    assert r.status_code == 409 and 'seats' in r.json()['detail']
    assert e.db.query(models.User).filter_by(email='two@northstar.edu').count() == 0


def test_sso_migration_round_trips():
    engine = create_engine('sqlite://')
    names = {'organization_domains', 'organization_sso', 'organization_identities', 'sso_login_states', 'organization_scim_tokens'}
    models.Base.metadata.create_all(engine, tables=[t for t in models.Base.metadata.sorted_tables if t.name not in names])
    file = Path(__file__).resolve().parents[1] / 'alembic/versions/e5s20261228_school_sso.py'
    spec = importlib.util.spec_from_file_location('revision', file); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)): module.upgrade()
        for name in names:
            assert {c['name'] for c in inspect(conn).get_columns(name)} == set(models.Base.metadata.tables[name].columns.keys())
        with Operations.context(MigrationContext.configure(conn)): module.downgrade()
        assert not names & set(inspect(conn).get_table_names())
