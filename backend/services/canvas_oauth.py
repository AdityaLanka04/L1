"""Canvas developer key setup and teacher-specific authorization code grants."""
import hashlib
import json
import secrets
from datetime import timedelta
from urllib.parse import urlencode

import requests
from fastapi import HTTPException

import models as m
from services import mailer
from services.school_sso import encrypt_secret, decrypt_secret, require_https
from services.lms_sync import now, TIMEOUT, normalize_base_url, reset_school


# Canvas requires a single space-separated scope parameter for scoped API keys.
SCOPES = (
    'url:GET|/api/v1/courses/:id',
    'url:GET|/api/v1/courses/:course_id/users',
    'url:POST|/api/v1/courses/:course_id/assignments',
    'url:PUT|/api/v1/courses/:course_id/assignments/:id',
    'url:POST|/api/v1/courses/:course_id/assignments/:assignment_id/submissions/update_grades',
)


def callback():
    return require_https(mailer.app_base_url() + '/canvas/callback', 'Canvas callback')


def setup(db, org_id, user, address, client_id, secret):
    base = normalize_base_url(address)
    callback()
    row = db.get(m.OrganizationLMS, org_id) or m.OrganizationLMS(organization_id=org_id)
    reset_school(db, org_id, clear_links=row.base_url != base)
    row.base_url, row.provider = base, 'canvas_oauth'
    row.token_encrypted = encrypt_secret(json.dumps({'client_id': client_id, 'client_secret': secret}))
    row.account_name, row.updated_at, row.updated_by = 'Teacher sign-in', now(), user.id
    db.add(row)
    return row


def _config(db, org):
    config = db.get(m.OrganizationLMS, org)
    if not config or config.provider != 'canvas_oauth':
        raise HTTPException(409, 'Ask your school to set up Canvas teacher sign-in first.')
    return config


def start(db, section, user):
    org = section.course.organization_id
    config = _config(db, org)
    key = json.loads(decrypt_secret(config.token_encrypted))
    grant = db.get(m.TeacherLMSGrant, (org, user.id)) or m.TeacherLMSGrant(organization_id=org, user_id=user.id)
    state = secrets.token_urlsafe(32)
    grant.state_hash = hashlib.sha256(state.encode()).hexdigest()
    grant.state_section_id = section.id
    grant.state_expires_at = now() + timedelta(minutes=10)
    db.add(grant)
    query = urlencode(dict(client_id=key['client_id'], response_type='code', redirect_uri=callback(),
                           state=state, scope=' '.join(SCOPES)))
    url = config.base_url + '/login/oauth2/auth?' + query
    db.commit()
    return {'url': url}


def _exchange(config, grant, **params):
    key = json.loads(decrypt_secret(config.token_encrypted))
    try:
        response = requests.post(config.base_url + '/login/oauth2/token', data={**key, **params},
                                 timeout=TIMEOUT, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError()
        data = response.json()
        access = data['access_token']
        refresh = data.get('refresh_token') or params.get('refresh_token')
        lifetime = int(data.get('expires_in', 3600))
        if not access or not refresh or not 0 < lifetime <= 31536000:
            raise ValueError()
        grant.account_name = ((data.get('user') or {}).get('name') or grant.account_name or 'Teacher')[:200]
    except (requests.RequestException, KeyError, ValueError, AttributeError, TypeError):
        raise HTTPException(409, 'Canvas sign-in failed. Reconnect your account in the gradebook.') from None
    grant.credentials = encrypt_secret(json.dumps({'access_token': access, 'refresh_token': refresh}))
    grant.expires_at = now() + timedelta(seconds=lifetime)
    return access


def finish(db, user, state, code):
    from routes.institution.helpers import _accessible_section
    digest = hashlib.sha256(state.encode()).hexdigest()
    query = db.query(m.TeacherLMSGrant).filter_by(user_id=user.id, state_hash=digest).filter(
        m.TeacherLMSGrant.state_expires_at > now())
    grant = query.with_for_update().first()
    if not grant or not grant.state_section_id:
        raise HTTPException(400, 'Sign-in expired or already used. Start again from the gradebook.')
    sid, org = grant.state_section_id, grant.organization_id
    section = _accessible_section(db, sid, user)
    if section.course.organization_id != org:
        raise HTTPException(403, 'Class unavailable.')
    # Consume before exchanging the code, including when Canvas rejects it.
    if query.update({'state_hash': None, 'state_section_id': None, 'state_expires_at': None},
                    synchronize_session=False) != 1:
        raise HTTPException(400, 'Sign-in already used.')
    db.commit()
    grant = db.query(m.TeacherLMSGrant).filter_by(organization_id=org, user_id=user.id).populate_existing().with_for_update().first()
    if not grant or grant.state_hash:
        raise HTTPException(409, 'Connection changed. Start sign-in again.')
    _exchange(_config(db, org), grant, grant_type='authorization_code', code=code, redirect_uri=callback())
    db.commit()
    return {'section_id': sid}


def access_token(db, config, user):
    grant = db.query(m.TeacherLMSGrant).filter_by(
        organization_id=config.organization_id, user_id=user.id).with_for_update().first()
    if not grant or not grant.credentials:
        raise HTTPException(409, 'Connect your own Canvas account in the gradebook.')
    credentials = json.loads(decrypt_secret(grant.credentials))
    if grant.expires_at and grant.expires_at > now() + timedelta(seconds=60):
        return credentials['access_token']
    return _exchange(config, grant, grant_type='refresh_token', refresh_token=credentials['refresh_token'])


def disconnect(db, section, user):
    config = _config(db, section.course.organization_id)
    grant = db.get(m.TeacherLMSGrant, (config.organization_id, user.id))
    if grant:
        if grant.credentials:
            try:
                token = access_token(db, config, user)
                response = requests.delete(config.base_url + '/login/oauth2/token',
                    headers={'Authorization': f'Bearer {token}'}, timeout=TIMEOUT, allow_redirects=False)
                revoked = response.status_code in (200, 204)
            except (HTTPException, requests.RequestException):
                revoked = False
        else:
            revoked = True
        db.delete(grant)
        db.commit()
        return revoked
    return True
