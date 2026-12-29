"""SCIM 2.0 directory sync (RFC 7643/7644) for school identity providers.

Each school gets bearer tokens from its admin portal. A token can only see and change
that school's memberships, and can only provision addresses on the school's verified
domains. Deprovisioning turns school access off; it never deletes a person's account.
"""
import hashlib
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

import models
from database import get_db
from services import school_sso as sso

router = APIRouter(prefix='/api/scim/v2', tags=['scim'])

USER_SCHEMA = 'urn:ietf:params:scim:schemas:core:2.0:User'
LIST_SCHEMA = 'urn:ietf:params:scim:api:messages:2.0:ListResponse'
ERROR_SCHEMA = 'urn:ietf:params:scim:api:messages:2.0:Error'
PATCH_SCHEMA = 'urn:ietf:params:scim:api:messages:2.0:PatchOp'
MEDIA = 'application/scim+json'


class ScimError(Exception):
    def __init__(self, status: int, detail: str, scim_type: str | None = None):
        self.status, self.detail, self.scim_type = status, detail, scim_type


def scim_json(body, status=200):
    return JSONResponse(body, status_code=status, media_type=MEDIA)


def error_response(e: ScimError):
    body = {'schemas': [ERROR_SCHEMA], 'status': str(e.status), 'detail': e.detail}
    if e.scim_type: body['scimType'] = e.scim_type
    return scim_json(body, e.status)


def scim_route(fn):
    """Return SCIM-formatted errors for both SCIM and ordinary HTTP failures."""
    import functools, inspect

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        db = kwargs.get('db')
        try:
            result = fn(*args, **kwargs)
            return await result if inspect.isawaitable(result) else result
        except ScimError as e:
            if db is not None: db.rollback()
            return error_response(e)
        except HTTPException as e:
            if db is not None: db.rollback()
            return error_response(ScimError(e.status_code, str(e.detail), 'uniqueness' if e.status_code == 409 else None))
    return wrapper


def scim_org(request: Request, db: Session) -> int:
    header = request.headers.get('authorization') or ''
    scheme, _, token = header.partition(' ')
    if scheme.lower() != 'bearer' or not token.startswith('scim_'):
        raise ScimError(401, 'A school directory token is required.')
    row = db.query(models.OrganizationScimToken).filter_by(token_hash=hashlib.sha256(token.encode()).hexdigest()).first()
    org = row and db.get(models.Organization, row.organization_id)
    if not row or row.revoked_at or not org or org.status != 'active':
        raise ScimError(401, 'This directory token was revoked or is not valid.')
    if not row.last_used_at or sso.now() - row.last_used_at > timedelta(minutes=1):
        row.last_used_at = sso.now(); db.commit()
    return row.organization_id


async def body_json(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        raise ScimError(400, 'The request body must be JSON.', 'invalidSyntax')
    if not isinstance(data, dict):
        raise ScimError(400, 'The request body must be a JSON object.', 'invalidSyntax')
    return data


def as_bool(value) -> bool:
    if isinstance(value, bool): return value
    if isinstance(value, str) and value.strip().lower() in {'true', 'false'}: return value.strip().lower() == 'true'
    raise ScimError(400, 'active must be true or false.', 'invalidValue')


def base_url(request: Request) -> str:
    return str(request.base_url).rstrip('/') + '/api/scim/v2'


def external_id(db, org_id, user_id):
    row = db.query(models.OrganizationIdentity).filter_by(organization_id=org_id, source='scim', user_id=user_id).first()
    return row.subject if row else None


def resource(db, request, m) -> dict:
    u = m.user
    given, family = u.first_name or '', u.last_name or ''
    body = {'schemas': [USER_SCHEMA], 'id': str(m.id), 'userName': u.email,
            'name': {'givenName': given, 'familyName': family, 'formatted': f'{given} {family}'.strip()},
            'displayName': f'{given} {family}'.strip() or u.email,
            'emails': [{'value': u.email, 'type': 'work', 'primary': True}],
            'active': m.status == 'active', 'userType': {'owner': 'Owner', 'educator': 'Teacher'}.get(m.role, 'Student'),
            'meta': {'resourceType': 'User', 'created': m.joined_at.isoformat() + 'Z' if m.joined_at else None,
                     'location': f'{base_url(request)}/Users/{m.id}'}}
    ext = external_id(db, m.organization_id, u.id)
    if ext: body['externalId'] = ext
    return body


def membership(db, org_id, resource_id):
    if not str(resource_id).isdigit():
        raise ScimError(404, 'User not found.')
    m = db.query(models.OrganizationMembership).filter_by(id=int(resource_id), organization_id=org_id).first()
    if not m: raise ScimError(404, 'User not found.')
    return m


def payload_email(data: dict) -> str:
    emails = data.get('emails') or []
    primary = next((e.get('value') for e in emails if isinstance(e, dict) and e.get('primary')), None)
    value = str(data.get('userName') or primary or (emails[0].get('value') if emails and isinstance(emails[0], dict) else '') or '').strip().lower()
    if '@' not in value or len(value) > 100:
        raise ScimError(400, 'userName must be the person’s school email address.', 'invalidValue')
    return value


def set_active(db, m, active: bool):
    from routes.institution.company import audit, require_capacity, suspend_membership, locked_company
    if (m.status == 'active') == active: return
    if m.role == 'owner':
        raise ScimError(409, 'The school owner’s access cannot be changed by directory sync.', 'mutability')
    locked_company(db, m.organization_id)
    if active:
        require_capacity(db, m.organization_id)
        m.status = 'active'
    else:
        suspend_membership(db, m)
    audit(db, m.organization_id, None, 'member_' + ('active' if active else 'inactive'), f'{m.user.email} · directory sync')


def apply_names(user, given=None, family=None):
    if given is not None: user.first_name = str(given)[:50] or None
    if family is not None: user.last_name = str(family)[:50] or None


@router.get('/ServiceProviderConfig')
def service_provider_config():
    return scim_json({'schemas': ['urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig'],
        'documentationUri': 'https://cerbyl.com', 'patch': {'supported': True}, 'bulk': {'supported': False, 'maxOperations': 0, 'maxPayloadSize': 0},
        'filter': {'supported': True, 'maxResults': 100}, 'changePassword': {'supported': False}, 'sort': {'supported': False},
        'etag': {'supported': False},
        'authenticationSchemes': [{'type': 'oauthbearertoken', 'name': 'Bearer token', 'description': 'School directory token from the Cerbyl admin portal.', 'primary': True}]})


@router.get('/ResourceTypes')
def resource_types():
    return scim_json({'schemas': [LIST_SCHEMA], 'totalResults': 1, 'Resources': [{'schemas': ['urn:ietf:params:scim:schemas:core:2.0:ResourceType'],
        'id': 'User', 'name': 'User', 'endpoint': '/Users', 'schema': USER_SCHEMA}]})


@router.get('/Schemas')
def schemas():
    attrs = [{'name': n, 'type': t, 'multiValued': mv, 'required': n == 'userName', 'mutability': 'readWrite', 'returned': 'default', 'uniqueness': 'server' if n == 'userName' else 'none'}
             for n, t, mv in [('userName', 'string', False), ('name', 'complex', False), ('displayName', 'string', False), ('emails', 'complex', True), ('active', 'boolean', False), ('userType', 'string', False), ('externalId', 'string', False)]]
    return scim_json({'schemas': [LIST_SCHEMA], 'totalResults': 1, 'Resources': [{'id': USER_SCHEMA, 'name': 'User', 'attributes': attrs}]})


@router.get('/Users')
@scim_route
def list_users(request: Request, db: Session = Depends(get_db)):
    org_id = scim_org(request, db)
    q = db.query(models.OrganizationMembership).join(models.User).filter(models.OrganizationMembership.organization_id == org_id)
    flt = (request.query_params.get('filter') or '').strip()
    if flt:
        import re
        match = re.fullmatch(r'(userName|externalId|emails(?:\.value|\[type eq "work"\]\.value)?)\s+eq\s+"([^"]*)"', flt, re.I)
        if not match:
            raise ScimError(400, 'Only userName, externalId or emails eq "value" filters are supported.', 'invalidFilter')
        attr, value = match.group(1).lower(), match.group(2)
        if attr == 'externalid':
            q = q.join(models.OrganizationIdentity, (models.OrganizationIdentity.user_id == models.User.id) & (models.OrganizationIdentity.organization_id == org_id)).filter(
                models.OrganizationIdentity.source == 'scim', models.OrganizationIdentity.subject == value)
        else:
            q = q.filter(func.lower(models.User.email) == value.strip().lower())
    total = q.count()
    try:
        start = max(1, int(request.query_params.get('startIndex', 1)))
        count = min(100, max(0, int(request.query_params.get('count', 100))))
    except ValueError:
        raise ScimError(400, 'startIndex and count must be numbers.', 'invalidValue')
    rows = q.order_by(models.OrganizationMembership.id).offset(start - 1).limit(count).all()
    return scim_json({'schemas': [LIST_SCHEMA], 'totalResults': total, 'startIndex': start, 'itemsPerPage': len(rows),
                      'Resources': [resource(db, request, m) for m in rows]})


@router.get('/Users/{resource_id}')
@scim_route
def get_user(resource_id: str, request: Request, db: Session = Depends(get_db)):
    org_id = scim_org(request, db)
    return scim_json(resource(db, request, membership(db, org_id, resource_id)))


@router.post('/Users')
@scim_route
async def create_user(request: Request, db: Session = Depends(get_db)):
    org_id = scim_org(request, db)
    data = await body_json(request)
    email = payload_email(data)
    if not sso.org_owns_domain(db, org_id, email):
        raise ScimError(400, f'{sso.email_domain(email)} is not a verified domain for this school.', 'invalidValue')
    user = db.query(models.User).filter(func.lower(models.User.email) == email).first()
    if user and db.query(models.OrganizationMembership).filter_by(organization_id=org_id, user_id=user.id).first():
        raise ScimError(409, f'{email} is already in this school.', 'uniqueness')
    name = data.get('name') if isinstance(data.get('name'), dict) else {}
    created = user is None
    if created:
        user = sso.create_school_user(db, email, name.get('givenName'), name.get('familyName'))
    config = db.get(models.OrganizationSSO, org_id)
    user_type = str(data.get('userType') or '').strip().lower()
    role = 'educator' if user_type in sso.EDUCATOR_USER_TYPES else (config.default_role if config else 'student')
    m, _ = sso.join_school(db, org_id, user, role, allow_without_invite=True, actor=None, via='directory sync')
    if data.get('externalId'):
        sso.link_identity(db, org_id, user, 'scim', str(data['externalId'])[:255])
    if not user.first_name and not user.last_name:
        apply_names(user, name.get('givenName'), name.get('familyName'))
    db.flush()
    if 'active' in data and not as_bool(data['active']):
        set_active(db, m, False)
    db.commit(); db.refresh(m)
    return scim_json(resource(db, request, m), 201)


def _check_email_unchanged(m, value):
    if value and str(value).strip().lower() != (m.user.email or '').lower():
        raise ScimError(400, 'Changing a person’s email is not supported. Remove and re-add them instead.', 'mutability')


@router.put('/Users/{resource_id}')
@scim_route
async def replace_user(resource_id: str, request: Request, db: Session = Depends(get_db)):
    org_id = scim_org(request, db)
    m = membership(db, org_id, resource_id)
    data = await body_json(request)
    _check_email_unchanged(m, data.get('userName'))
    name = data.get('name') if isinstance(data.get('name'), dict) else {}
    apply_names(m.user, name.get('givenName'), name.get('familyName'))
    if data.get('externalId'): sso.link_identity(db, org_id, m.user, 'scim', str(data['externalId'])[:255])
    if 'active' in data: set_active(db, m, as_bool(data['active']))
    db.commit(); db.refresh(m)
    return scim_json(resource(db, request, m))


@router.patch('/Users/{resource_id}')
@scim_route
async def patch_user(resource_id: str, request: Request, db: Session = Depends(get_db)):
    org_id = scim_org(request, db)
    m = membership(db, org_id, resource_id)
    data = await body_json(request)
    ops = data.get('Operations')
    if not isinstance(ops, list) or not ops:
        raise ScimError(400, 'Operations must be a non-empty list.', 'invalidSyntax')
    for op in ops:
        if not isinstance(op, dict) or str(op.get('op', '')).lower() not in {'add', 'replace', 'remove'}:
            raise ScimError(400, 'Each operation needs op add, replace or remove.', 'invalidSyntax')
        kind, path, value = str(op['op']).lower(), (op.get('path') or '').strip(), op.get('value')
        # Normalise "replace with object" into individual path/value pairs.
        pairs = list(value.items()) if not path and isinstance(value, dict) else [(path, value)]
        for p, v in pairs:
            key = p.lower()
            if key == 'active':
                set_active(db, m, False if kind == 'remove' else as_bool(v))
            elif key in {'name.givenname', 'name.familyname'}:
                v = None if kind == 'remove' else v
                apply_names(m.user, **({'given': v or ''} if key.endswith('givenname') else {'family': v or ''}))
            elif key == 'name' and isinstance(v, dict):
                apply_names(m.user, v.get('givenName'), v.get('familyName'))
            elif key == 'externalid' and v and kind != 'remove':
                sso.link_identity(db, org_id, m.user, 'scim', str(v)[:255])
            elif key in {'username', 'emails[type eq "work"].value'}:
                _check_email_unchanged(m, v)
            # displayName, title, userType and unknown attributes are accepted and ignored.
    db.commit(); db.refresh(m)
    return scim_json(resource(db, request, m))


@router.delete('/Users/{resource_id}')
@scim_route
def delete_user(resource_id: str, request: Request, db: Session = Depends(get_db)):
    org_id = scim_org(request, db)
    m = membership(db, org_id, resource_id)
    set_active(db, m, False)
    db.commit()
    return Response(status_code=204)
