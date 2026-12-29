"""School admin settings for verified domains, single sign-on and directory sync."""
import hashlib
import os
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user
from services import school_sso as sso
from .company import audit, member

router = APIRouter()
MAX_DOMAINS = 10
MAX_SCIM_TOKENS = 5


class DomainCreate(BaseModel):
    domain: str = Field(min_length=3, max_length=260)


class SSOSettings(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    provider: str = Field(default='oidc', pattern='^(microsoft|google|okta|oidc)$')
    issuer: str = Field(min_length=8, max_length=300)
    client_id: str = Field(min_length=1, max_length=255)
    client_secret: str | None = Field(default=None, max_length=1000)
    default_role: str = Field(default='student', pattern='^(student|educator)$')
    auto_provision: bool = False
    enforced: bool = False


class SSOStatus(BaseModel):
    status: str = Field(pattern='^(active|disabled)$')


class ScimTokenCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    label: str = Field(default='Directory sync', min_length=2, max_length=80)


def scim_base_url(request: Request) -> str:
    base = os.getenv('PUBLIC_API_URL') or str(request.base_url).rstrip('/') + '/api'
    return base.rstrip('/') + '/scim/v2'


def identity_payload(db, org_id, request):
    domains = db.query(models.OrganizationDomain).filter_by(organization_id=org_id).order_by(models.OrganizationDomain.domain).all()
    config = db.get(models.OrganizationSSO, org_id)
    tokens = db.query(models.OrganizationScimToken).filter_by(organization_id=org_id, revoked_at=None).order_by(models.OrganizationScimToken.id.desc()).all()
    linked = db.query(models.OrganizationIdentity).filter_by(organization_id=org_id, source='oidc').count()
    return {
        'redirect_uri': sso.redirect_uri(),
        'domains': [{'id': d.id, 'domain': d.domain, 'verified': d.verified_at is not None, 'verified_at': d.verified_at,
                     'txt_name': sso.txt_record_name(d.domain), 'txt_value': sso.txt_record_value(d.verification_token)} for d in domains],
        'sso': config and {'provider': config.provider, 'issuer': config.issuer, 'client_id': config.client_id, 'has_secret': bool(config.client_secret_encrypted),
                           'default_role': config.default_role, 'auto_provision': config.auto_provision, 'enforced': config.enforced,
                           'status': config.status, 'last_login_at': config.last_login_at, 'linked_accounts': linked},
        'scim': {'base_url': scim_base_url(request),
                 'tokens': [{'id': t.id, 'label': t.label, 'prefix': t.prefix, 'created_at': t.created_at, 'last_used_at': t.last_used_at} for t in tokens]},
    }


def owner_org(db, org_id, user):
    member(db, org_id, user, owner=True)
    return org_id


@router.get('/companies/{org_id}/identity')
def identity_settings(org_id: int, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    owner_org(db, org_id, user)
    return identity_payload(db, org_id, request)


@router.post('/companies/{org_id}/domains', status_code=201)
def add_domain(org_id: int, payload: DomainCreate, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    owner_org(db, org_id, user)
    domain = sso.normalize_domain(payload.domain)
    if db.query(models.OrganizationDomain).filter_by(organization_id=org_id).count() >= MAX_DOMAINS:
        raise HTTPException(409, f'A school can claim up to {MAX_DOMAINS} domains.')
    if db.query(models.OrganizationDomain).filter_by(organization_id=org_id, domain=domain).first():
        raise HTTPException(409, f'{domain} is already listed.')
    owner = sso.verified_domain(db, domain)
    if owner and owner.organization_id != org_id:
        raise HTTPException(409, f'{domain} is already verified by another Cerbyl workspace. Contact your Cerbyl operator.')
    db.add(models.OrganizationDomain(organization_id=org_id, domain=domain, verification_token=secrets.token_hex(16)))
    audit(db, org_id, user, 'domain_added', domain)
    db.commit()
    return identity_payload(db, org_id, request)


@router.post('/companies/{org_id}/domains/{domain_id}/verify')
def verify_domain(org_id: int, domain_id: int, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    owner_org(db, org_id, user)
    row = db.query(models.OrganizationDomain).filter_by(id=domain_id, organization_id=org_id).first()
    if not row: raise HTTPException(404, 'Domain not found.')
    if not row.verified_at:
        other = sso.verified_domain(db, row.domain)
        if other and other.organization_id != org_id:
            raise HTTPException(409, f'{row.domain} is already verified by another Cerbyl workspace.')
        expected = sso.txt_record_value(row.verification_token)
        if expected not in [r.strip() for r in sso.dns_txt_records(sso.txt_record_name(row.domain))]:
            raise HTTPException(409, f'We could not find the TXT record yet. Add {sso.txt_record_name(row.domain)} with the value shown, then try again. DNS changes can take up to an hour.')
        row.verified_at = sso.now()
        audit(db, org_id, user, 'domain_verified', row.domain)
        db.commit()
    return identity_payload(db, org_id, request)


@router.delete('/companies/{org_id}/domains/{domain_id}')
def remove_domain(org_id: int, domain_id: int, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    owner_org(db, org_id, user)
    row = db.query(models.OrganizationDomain).filter_by(id=domain_id, organization_id=org_id).first()
    if not row: raise HTTPException(404, 'Domain not found.')
    config = db.get(models.OrganizationSSO, org_id)
    remaining = db.query(models.OrganizationDomain).filter(models.OrganizationDomain.organization_id == org_id, models.OrganizationDomain.id != row.id,
                                                          models.OrganizationDomain.verified_at.isnot(None)).count()
    if row.verified_at and config and config.status == 'active' and not remaining:
        raise HTTPException(409, 'Turn off single sign-on before removing your last verified domain.')
    db.delete(row)
    audit(db, org_id, user, 'domain_removed', row.domain)
    db.commit()
    return identity_payload(db, org_id, request)


@router.put('/companies/{org_id}/sso')
def save_sso(org_id: int, payload: SSOSettings, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    owner_org(db, org_id, user)
    config = db.get(models.OrganizationSSO, org_id)
    if not payload.client_secret and not config:
        raise HTTPException(422, 'Enter the client secret from your identity provider.')
    discovered = sso.fetch_discovery(payload.issuer)
    if not config:
        config = models.OrganizationSSO(organization_id=org_id, status='draft')
        db.add(config)
    elif config.client_id != payload.client_id and not payload.client_secret:
        raise HTTPException(422, 'Enter the client secret again when you change the client ID.')
    config.provider, config.client_id = payload.provider, payload.client_id
    config.issuer = discovered['issuer']
    config.authorization_endpoint, config.token_endpoint = discovered['authorization_endpoint'], discovered['token_endpoint']
    config.jwks_uri, config.token_auth_method = discovered['jwks_uri'], discovered['token_auth_method']
    if payload.client_secret:
        config.client_secret_encrypted = sso.encrypt_secret(payload.client_secret)
    config.default_role, config.auto_provision, config.enforced = payload.default_role, payload.auto_provision, payload.enforced
    config.updated_by = user.id
    audit(db, org_id, user, 'sso_configured', f'{payload.provider} · {config.issuer}' + (' · required for members' if payload.enforced else ''))
    db.commit()
    return identity_payload(db, org_id, request)


@router.post('/companies/{org_id}/sso/status')
def sso_status(org_id: int, payload: SSOStatus, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    owner_org(db, org_id, user)
    config = db.get(models.OrganizationSSO, org_id)
    if not config: raise HTTPException(404, 'Save your identity provider settings first.')
    if payload.status == 'active' and not db.query(models.OrganizationDomain).filter(
            models.OrganizationDomain.organization_id == org_id, models.OrganizationDomain.verified_at.isnot(None)).count():
        raise HTTPException(409, 'Verify at least one email domain before turning on single sign-on.')
    config.status = payload.status
    audit(db, org_id, user, 'sso_' + ('enabled' if payload.status == 'active' else 'disabled'), config.issuer)
    db.commit()
    return identity_payload(db, org_id, request)


@router.delete('/companies/{org_id}/sso')
def delete_sso(org_id: int, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    owner_org(db, org_id, user)
    config = db.get(models.OrganizationSSO, org_id)
    if config:
        db.delete(config)
        audit(db, org_id, user, 'sso_removed', config.issuer)
        db.commit()
    return identity_payload(db, org_id, request)


@router.post('/companies/{org_id}/scim-tokens', status_code=201)
def create_scim_token(org_id: int, payload: ScimTokenCreate, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    owner_org(db, org_id, user)
    if db.query(models.OrganizationScimToken).filter_by(organization_id=org_id, revoked_at=None).count() >= MAX_SCIM_TOKENS:
        raise HTTPException(409, f'Revoke an old token first. A school can have up to {MAX_SCIM_TOKENS} active tokens.')
    token = 'scim_' + secrets.token_urlsafe(32)
    db.add(models.OrganizationScimToken(organization_id=org_id, token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                        prefix=token[:12], label=payload.label, created_by=user.id))
    audit(db, org_id, user, 'scim_token_created', payload.label)
    db.commit()
    return {**identity_payload(db, org_id, request), 'token': token}


@router.delete('/companies/{org_id}/scim-tokens/{token_id}')
def revoke_scim_token(org_id: int, token_id: int, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    owner_org(db, org_id, user)
    row = db.query(models.OrganizationScimToken).filter_by(id=token_id, organization_id=org_id, revoked_at=None).first()
    if not row: raise HTTPException(404, 'Active token not found.')
    row.revoked_at = sso.now()
    audit(db, org_id, user, 'scim_token_revoked', row.label)
    db.commit()
    return identity_payload(db, org_id, request)
