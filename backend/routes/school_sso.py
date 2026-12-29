"""Public school single sign-on endpoints: discover, start and complete an OIDC sign-in."""
import hashlib
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

import models
from database import get_db
from services import school_sso as sso
from services.access_control import landing_route_for_role
from services.auth_tokens import create_user_access_token

router = APIRouter(prefix='/api/auth/sso', tags=['school-sso'])

PROVIDER_LABELS = {'microsoft': 'Microsoft', 'google': 'Google Workspace', 'okta': 'Okta', 'oidc': 'your school'}


def _rate_limit(request: Request):
    # Reuse the account-auth limiter so SSO cannot be used to bypass it.
    from routes.auth import _check_auth_rate_limit
    _check_auth_rate_limit(request, max_attempts=10, window_seconds=60)


class DiscoverPayload(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class StartPayload(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    return_to: str | None = Field(default=None, max_length=300)


class CallbackPayload(BaseModel):
    code: str = Field(min_length=1, max_length=4096)
    state: str = Field(min_length=20, max_length=200)


def _config_for_email(db, email: str):
    domain = sso.email_domain(email)
    config = sso.active_sso_for_domain(db, domain) if domain else None
    return domain, config


@router.post('/discover')
def discover(payload: DiscoverPayload, request: Request, db: Session = Depends(get_db)):
    """Tell the login page whether this email's school uses SSO. Reveals only
    domain-level facts, never whether a particular account exists."""
    _rate_limit(request)
    domain, config = _config_for_email(db, payload.email)
    if not config:
        return {'sso': False}
    org = db.get(models.Organization, config.organization_id)
    return {'sso': True, 'organization_name': org.name, 'provider': config.provider,
            'provider_label': PROVIDER_LABELS.get(config.provider, 'your school'), 'required': bool(config.enforced)}


@router.post('/start')
def start(payload: StartPayload, request: Request, db: Session = Depends(get_db)):
    _rate_limit(request)
    email = payload.email.strip().lower()
    domain, config = _config_for_email(db, email)
    if not config:
        raise HTTPException(404, 'Single sign-on is not set up for this email domain. Sign in with your password or Google instead.')
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    verifier, challenge = sso.pkce_pair()
    db.query(models.SSOLoginState).filter(models.SSOLoginState.expires_at < sso.now() - sso.STATE_TTL).delete(synchronize_session=False)
    db.add(models.SSOLoginState(state_hash=hashlib.sha256(state.encode()).hexdigest(), organization_id=config.organization_id,
                                nonce=nonce, code_verifier=verifier, return_to=sso.safe_return_to(payload.return_to),
                                expires_at=sso.now() + sso.STATE_TTL))
    db.commit()
    return {'authorization_url': sso.authorization_url(config, state, nonce, challenge, login_hint=email, domain=domain)}


@router.post('/callback')
def callback(payload: CallbackPayload, request: Request, db: Session = Depends(get_db)):
    _rate_limit(request)
    state_hash = hashlib.sha256(payload.state.encode()).hexdigest()
    # Claim the state atomically so a replayed callback cannot complete twice.
    claimed = db.query(models.SSOLoginState).filter(
        models.SSOLoginState.state_hash == state_hash, models.SSOLoginState.used_at.is_(None),
        models.SSOLoginState.expires_at > sso.now()).update({'used_at': sso.now()}, synchronize_session=False)
    db.commit()
    row = db.query(models.SSOLoginState).filter_by(state_hash=state_hash).first() if claimed else None
    if not row:
        raise HTTPException(400, 'This sign-in link expired or was already used. Start again from the login page.')
    config = db.get(models.OrganizationSSO, row.organization_id)
    org = db.get(models.Organization, row.organization_id)
    if not config or config.status != 'active' or not org or org.status != 'active':
        raise HTTPException(403, 'Single sign-on is turned off for this school.')

    try:
        return _complete(db, config, org, row, payload.code)
    except HTTPException:
        db.rollback()
        raise


def _complete(db, config, org, row, code):
    tokens = sso.exchange_code(config, code, row.code_verifier)
    claims = sso.verify_id_token(config, tokens['id_token'], row.nonce, tokens.get('access_token'))
    email = sso.claim_email(claims)
    if not sso.org_owns_domain(db, org.id, email):
        raise HTTPException(403, f'{email} is not on a domain that {org.name} has verified for sign-in.')

    subject = str(claims['sub'])[:255]
    identity = db.query(models.OrganizationIdentity).filter_by(organization_id=org.id, source='oidc', subject=subject).first()
    user = db.get(models.User, identity.user_id) if identity else None
    if user is None:
        user = db.query(models.User).filter(func.lower(models.User.email) == email).first()
    created = False
    if user is None:
        # Only create an account when the person is allowed to join; otherwise fail before writing.
        invited = db.query(models.OrganizationInvite).filter_by(organization_id=org.id, email=email, status='pending').filter(
            models.OrganizationInvite.expires_at > sso.now()).first()
        if not invited and not config.auto_provision:
            raise HTTPException(403, f'{org.name} has not given {email} access yet. Ask your school admin for an invitation.')
        user = sso.create_school_user(db, email, claims.get('given_name'), claims.get('family_name'))
        created = True
    membership, joined = sso.join_school(db, org.id, user, config.default_role, allow_without_invite=config.auto_provision)
    sso.link_identity(db, org.id, user, 'oidc', subject)
    if created or not user.first_name:
        user.first_name = (claims.get('given_name') or user.first_name or '')[:50] or None
        user.last_name = (claims.get('family_name') or user.last_name or '')[:50] or None
    from routes.auth import _record_login_and_welcome_notification
    _record_login_and_welcome_notification(db, user)
    config.last_login_at = sso.now()
    db.commit()
    landing = '/company' if membership.role == 'owner' else landing_route_for_role(user.account_role)
    return {'access_token': create_user_access_token(user), 'token_type': 'bearer', 'return_to': row.return_to,
            'organization': {'id': org.id, 'name': org.name}, 'new_member': joined,
            'user': {'id': user.id, 'username': user.username, 'email': user.email, 'first_name': user.first_name,
                     'last_name': user.last_name, 'picture_url': user.picture_url, 'account_role': user.account_role,
                     'landing_route': landing}}
