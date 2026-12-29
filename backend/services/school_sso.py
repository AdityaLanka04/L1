"""School single sign-on (OpenID Connect), domain verification and shared provisioning.

Trust model
-----------
* A school may only use SSO or directory sync for email domains it has proved it
  owns with a DNS TXT record. Without this, a school admin could point any domain
  at an identity provider they control and sign in as someone else's account.
* Public mailbox domains (gmail.com, outlook.com, ...) can never be claimed.
* Every sign-in uses the authorization-code flow with PKCE, a single-use state and a
  nonce. ID tokens are verified against the provider's published keys, issuer,
  audience and expiry before any account is touched.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus, urlencode, urlparse

import requests
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from jose import JWTError, jwt
from sqlalchemy import func

import models

STATE_TTL = timedelta(minutes=10)
HTTP_TIMEOUT = 8
ALLOWED_ALGORITHMS = {'RS256', 'RS384', 'RS512', 'PS256', 'PS384', 'PS512', 'ES256', 'ES384', 'ES512'}
TXT_PREFIX = '_cerbyl-verification'
EDUCATOR_USER_TYPES = {'teacher', 'educator', 'faculty', 'staff', 'instructor', 'lecturer', 'professor', 'tutor'}
PUBLIC_EMAIL_DOMAINS = {
    'gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com', 'msn.com', 'yahoo.com',
    'yahoo.co.in', 'yahoo.co.uk', 'ymail.com', 'icloud.com', 'me.com', 'mac.com', 'aol.com',
    'proton.me', 'protonmail.com', 'pm.me', 'gmx.com', 'gmx.net', 'mail.com', 'zoho.com',
    'yandex.com', 'yandex.ru', 'rediffmail.com', 'qq.com', '163.com',
}
_DOMAIN_RE = re.compile(r'^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$')


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_production():
    return (os.getenv('ENVIRONMENT') or os.getenv('ENV') or '').strip().lower() == 'production'


# ---------------------------------------------------------------- domains

def normalize_domain(value: str) -> str:
    domain = (value or '').strip().lower().lstrip('@').rstrip('.')
    if not _DOMAIN_RE.match(domain):
        raise HTTPException(422, 'Enter a domain such as school.edu, without https:// or an email name.')
    if domain in PUBLIC_EMAIL_DOMAINS:
        raise HTTPException(422, f'{domain} is a public email provider. Use a domain your school owns.')
    return domain


def email_domain(email: str | None) -> str:
    return (email or '').rsplit('@', 1)[-1].strip().lower() if '@' in (email or '') else ''


def txt_record_name(domain: str) -> str:
    return f'{TXT_PREFIX}.{domain}'


def txt_record_value(token: str) -> str:
    return f'cerbyl-verification={token}'


def dns_txt_records(name: str) -> list[str]:
    """Resolve TXT records over DNS-over-HTTPS (no system resolver dependency)."""
    try:
        r = requests.get('https://cloudflare-dns.com/dns-query', params={'name': name, 'type': 'TXT'},
                         headers={'Accept': 'application/dns-json'}, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        answers = r.json().get('Answer') or []
    except (requests.RequestException, ValueError):
        raise HTTPException(503, 'We could not check DNS right now. Try again in a minute.')
    # TXT data arrives quoted and may be split into several 255-byte strings.
    return [''.join(re.findall(r'"([^"]*)"', a.get('data', ''))) or a.get('data', '') for a in answers if a.get('type') == 16]


def verified_domain(db, domain: str):
    return db.query(models.OrganizationDomain).join(models.Organization, models.Organization.id == models.OrganizationDomain.organization_id).filter(
        models.OrganizationDomain.domain == domain, models.OrganizationDomain.verified_at.isnot(None),
        models.Organization.status == 'active').first()


def org_owns_domain(db, org_id: int, email: str) -> bool:
    row = verified_domain(db, email_domain(email))
    return bool(row and row.organization_id == org_id)


# ---------------------------------------------------------------- secrets

def _legacy_fernet() -> Fernet:
    digest = hashlib.sha256(('cerbyl-sso-secret:' + os.environ['SECRET_KEY']).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _configured_key(name):
    try:
        return Fernet(os.environ[name].strip().encode())
    except (ValueError, TypeError):
        raise HTTPException(503, f'Invalid {name}. Contact the platform operator.') from None


def _fernet() -> Fernet:
    if os.getenv('SSO_ENCRYPTION_KEY'):
        return _configured_key('SSO_ENCRYPTION_KEY')
    if is_production():
        raise HTTPException(503, 'Configure SSO_ENCRYPTION_KEY before saving school credentials.')
    return _legacy_fernet()


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    # Legacy rows remain readable during migration. New ciphertext always uses
    # the active key. A previous dedicated key can be supplied for a rolling change.
    for name in ('SSO_ENCRYPTION_KEY', 'SSO_PREVIOUS_ENCRYPTION_KEY', 'SECRET_KEY'):
        if not os.getenv(name):
            continue
        cipher = _legacy_fernet() if name == 'SECRET_KEY' else _configured_key(name)
        try:
            return cipher.decrypt(value.encode()).decode()
        except InvalidToken:
            continue
    raise HTTPException(409, 'School credentials cannot be read. Ask the platform operator to check the encryption keys.')


# ---------------------------------------------------------------- HTTP (patched in tests)

def http_get_json(url: str) -> dict:
    r = requests.get(url, headers={'Accept': 'application/json'}, timeout=HTTP_TIMEOUT)
    r.raise_for_status()
    return r.json()


def http_post_form(url: str, data: dict, auth: tuple[str, str] | None = None) -> tuple[int, dict]:
    r = requests.post(url, data=data, auth=auth, headers={'Accept': 'application/json'}, timeout=HTTP_TIMEOUT)
    try:
        body = r.json()
    except ValueError:
        body = {}
    return r.status_code, body


def require_https(url: str, label: str) -> str:
    parsed = urlparse(url or '')
    local = parsed.hostname in {'localhost', '127.0.0.1'} and not is_production()
    if not parsed.hostname or not (parsed.scheme == 'https' or (parsed.scheme == 'http' and local)):
        raise HTTPException(422, f'The {label} must be an https:// address.')
    return url


def fetch_discovery(issuer: str) -> dict:
    issuer = require_https((issuer or '').strip().rstrip('/'), 'issuer URL')
    try:
        doc = http_get_json(issuer + '/.well-known/openid-configuration')
    except (requests.RequestException, ValueError):
        raise HTTPException(422, 'We could not read the provider’s OpenID configuration. Check the issuer URL.')
    reported = str(doc.get('issuer') or '')
    if '{tenantid}' in reported:
        raise HTTPException(422, 'Use your tenant-specific issuer, such as https://login.microsoftonline.com/<tenant-id>/v2.0.')
    if reported.rstrip('/') != issuer:
        raise HTTPException(422, f'The provider reports its issuer as {reported or "missing"}. Use exactly that URL.')
    for key in ('authorization_endpoint', 'token_endpoint', 'jwks_uri'):
        require_https(doc.get(key) or '', key.replace('_', ' '))
    methods = doc.get('token_endpoint_auth_methods_supported') or ['client_secret_basic']
    method = next((m for m in ('client_secret_basic', 'client_secret_post') if m in methods), None)
    if not method:
        raise HTTPException(422, 'This provider does not support client-secret sign-in for web apps.')
    return {'issuer': reported, 'authorization_endpoint': doc['authorization_endpoint'],
            'token_endpoint': doc['token_endpoint'], 'jwks_uri': doc['jwks_uri'], 'token_auth_method': method}


_jwks_cache: dict[str, tuple[float, list]] = {}
_jwks_lock = threading.Lock()


def _signing_key(jwks_uri: str, kid: str | None):
    def find(keys):
        return next((k for k in keys if kid is None or k.get('kid') == kid), None)
    with _jwks_lock:
        fetched_at, keys = _jwks_cache.get(jwks_uri, (0.0, []))
    key = find(keys) if time.time() - fetched_at < 3600 else None
    # Refetch on expiry or on an unknown key id (key rotation), at most once a minute.
    if key is None and time.time() - fetched_at > 60:
        try:
            keys = http_get_json(jwks_uri).get('keys') or []
        except (requests.RequestException, ValueError):
            raise HTTPException(502, 'Your school’s sign-in provider did not respond. Try again.')
        with _jwks_lock:
            _jwks_cache[jwks_uri] = (time.time(), keys)
        key = find(keys)
    if key is None:
        raise HTTPException(401, 'Your school sign-in could not be verified. Try again.')
    return key


def verify_id_token(config, id_token: str, nonce: str, access_token: str | None = None) -> dict:
    try:
        header = jwt.get_unverified_header(id_token)
    except JWTError:
        raise HTTPException(401, 'Your school sign-in could not be verified. Try again.')
    alg = header.get('alg')
    if alg not in ALLOWED_ALGORITHMS:
        raise HTTPException(401, 'Your school sign-in used an unsupported signature.')
    key = _signing_key(config.jwks_uri, header.get('kid'))
    try:
        claims = jwt.decode(id_token, key, algorithms=[alg], audience=config.client_id, issuer=config.issuer,
                            access_token=access_token, options={'leeway': 60, 'require_exp': True, 'require_iat': True, 'require_sub': True})
    except JWTError:
        raise HTTPException(401, 'Your school sign-in could not be verified. Try again.')
    if not nonce or not secrets.compare_digest(str(claims.get('nonce') or ''), nonce):
        raise HTTPException(401, 'This sign-in link was already used or does not match. Start again.')
    aud = claims.get('aud')
    if isinstance(aud, list) and len(aud) > 1 and claims.get('azp') != config.client_id:
        raise HTTPException(401, 'Your school sign-in could not be verified. Try again.')
    return claims


def claim_email(claims: dict) -> str:
    if claims.get('email_verified') is False or str(claims.get('email_verified')).lower() == 'false':
        raise HTTPException(403, 'Your school account email is not verified with your provider.')
    for key in ('email', 'preferred_username', 'upn'):
        value = str(claims.get(key) or '').strip().lower()
        if re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value) and len(value) <= 100:
            return value
    raise HTTPException(403, 'Your school account did not share an email address. Ask your admin to release the email claim.')


# ---------------------------------------------------------------- authorization requests

def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    return verifier, challenge


def redirect_uri() -> str:
    from services.mailer import app_base_url
    return app_base_url() + '/sso/callback'


def safe_return_to(value) -> str | None:
    if isinstance(value, str) and value.startswith('/') and not value.startswith('//') and '\\' not in value and len(value) <= 300:
        return value
    return None


def authorization_url(config, state: str, nonce: str, challenge: str, login_hint: str | None = None, domain: str | None = None) -> str:
    params = {'response_type': 'code', 'client_id': config.client_id, 'redirect_uri': redirect_uri(),
              'scope': 'openid email profile', 'state': state, 'nonce': nonce,
              'code_challenge': challenge, 'code_challenge_method': 'S256'}
    if login_hint: params['login_hint'] = login_hint
    if domain and config.provider == 'google': params['hd'] = domain
    if domain and config.provider == 'microsoft': params['domain_hint'] = domain
    sep = '&' if '?' in config.authorization_endpoint else '?'
    return config.authorization_endpoint + sep + urlencode(params)


def exchange_code(config, code: str, verifier: str) -> dict:
    secret = decrypt_secret(config.client_secret_encrypted)
    data = {'grant_type': 'authorization_code', 'code': code, 'redirect_uri': redirect_uri(), 'code_verifier': verifier}
    auth = None
    if config.token_auth_method == 'client_secret_basic':
        auth = (quote_plus(config.client_id), quote_plus(secret))  # RFC 6749 section 2.3.1
    else:
        data.update(client_id=config.client_id, client_secret=secret)
    try:
        status, body = http_post_form(config.token_endpoint, data, auth)
    except requests.RequestException:
        raise HTTPException(502, 'Your school’s sign-in provider did not respond. Try again.')
    if status != 200 or not body.get('id_token'):
        raise HTTPException(401, 'Your school sign-in was not accepted. Start again, or ask your admin to check the app settings.')
    return body


# ---------------------------------------------------------------- enforcement

def active_sso_for_domain(db, domain: str):
    row = verified_domain(db, domain)
    if not row:
        return None
    config = db.get(models.OrganizationSSO, row.organization_id)
    org = db.get(models.Organization, row.organization_id)
    # A suspended school cannot sign anyone in, and does not block their other sign-in routes.
    return config if config and config.status == 'active' and org and org.status == 'active' else None


def password_login_block_reason(db, user) -> str | None:
    """Return a message when the user's school requires SSO. School owners keep
    password access as a break-glass route if the identity provider breaks."""
    config = active_sso_for_domain(db, email_domain(getattr(user, 'email', None)))
    if not config or not config.enforced:
        return None
    owner = db.query(models.OrganizationMembership).filter_by(
        organization_id=config.organization_id, user_id=user.id, role='owner', status='active').first()
    if owner:
        return None
    return 'Your school requires single sign-on. Choose “Sign in with your school” and use your school email.'


def require_password_login_allowed(db, user) -> None:
    reason = password_login_block_reason(db, user)
    if reason:
        raise HTTPException(403, reason)


def require_social_login_allowed(db, email: str, user=None) -> None:
    """Google / Firebase sign-in: also stop new accounts on an enforced school domain."""
    if user is not None:
        return require_password_login_allowed(db, user)
    config = active_sso_for_domain(db, email_domain(email))
    if config and config.enforced:
        raise HTTPException(403, 'Your school requires single sign-on. Choose “Sign in with your school” and use your school email.')


# ---------------------------------------------------------------- provisioning

def _unique_username(db, email: str) -> str:
    if len(email) <= 50 and not db.query(models.User).filter(func.lower(models.User.username) == email).first():
        return email
    base = re.sub(r'[^a-z0-9._-]', '', email.split('@')[0].lower())[:40] or 'member'
    while True:
        candidate = f'{base}-{secrets.token_hex(3)}'
        if not db.query(models.User).filter(models.User.username == candidate).first():
            return candidate


def create_school_user(db, email: str, first_name: str | None = None, last_name: str | None = None):
    from deps import get_password_hash
    user = models.User(email=email, username=_unique_username(db, email), first_name=(first_name or '')[:50] or None,
                       last_name=(last_name or '')[:50] or None, hashed_password=get_password_hash(secrets.token_hex(32)),
                       account_role='learner', session_version=0)
    db.add(user); db.flush()
    db.add(models.UserStats(user_id=user.id))
    db.add(models.UserGamificationStats(user_id=user.id, week_start_date=datetime.now(timezone.utc)))
    db.add(models.ComprehensiveUserProfile(user_id=user.id))
    return user


def link_identity(db, org_id: int, user, source: str, subject: str):
    row = db.query(models.OrganizationIdentity).filter_by(organization_id=org_id, source=source, subject=subject).first()
    if row and row.user_id != user.id:
        raise HTTPException(409, 'This school identity is already linked to a different Cerbyl account.')
    if not row:
        row = models.OrganizationIdentity(organization_id=org_id, user_id=user.id, source=source, subject=subject)
        db.add(row)
    row.last_seen_at = now()
    return row


def join_school(db, org_id: int, user, role: str, *, allow_without_invite: bool, actor='self', via: str = 'SSO'):
    """Make sure the user is an active member. Pending invitations are honoured first;
    otherwise the caller decides whether self-joining is allowed. Inactive members
    stay inactive: the admin or directory is the source of truth for removals."""
    from routes.institution.company import audit, require_capacity, locked_company
    membership = db.query(models.OrganizationMembership).filter_by(organization_id=org_id, user_id=user.id).first()
    if membership:
        if membership.status != 'active':
            raise HTTPException(403, 'Your access to this school is turned off. Ask your school admin to restore it.')
        return membership, False
    locked_company(db, org_id)
    invite = db.query(models.OrganizationInvite).filter_by(organization_id=org_id, email=(user.email or '').lower(), status='pending').filter(
        models.OrganizationInvite.expires_at > now()).first()
    if invite:
        role = invite.role
    elif not allow_without_invite:
        raise HTTPException(403, 'Your school has not given this account access yet. Ask your school admin for an invitation.')
    if user.account_role not in {'learner', role}:
        raise HTTPException(409, 'This account already has a different classroom role. Ask your school admin for help.')
    require_capacity(db, org_id, reserve=not invite)
    membership = models.OrganizationMembership(organization_id=org_id, user_id=user.id, role=role)
    db.add(membership)
    if invite:
        invite.status = 'accepted'
        if invite.section_id and db.get(models.ClassSection, invite.section_id).status == 'active':
            db.add(models.Enrollment(section_id=invite.section_id, student_id=user.id))
    user.account_role = role
    audit(db, org_id, user if actor == 'self' else actor, 'member_provisioned', f'{user.email} joined as {role} via {via}.')
    return membership, True
