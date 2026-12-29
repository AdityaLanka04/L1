"""Cerbyl operator console for schools: one directory, licences and owner appointments.

Only accounts listed in ADMIN_EMAILS can use these endpoints. Every change is written to
the school's own activity log so its owner can see what the operator did.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user
from routes.auth import _is_admin_email
from routes.institution.company import audit, capacity, locked_company, now
from routes.institution.helpers import _user_summary

router = APIRouter(prefix="/api/admin/schools", tags=["platform-admin"])

EXPIRING_DAYS = 30
MAX_OWNED_WORKSPACES = 3


def require_platform_admin(user=Depends(get_current_user)):
    if not _is_admin_email(getattr(user, "email", None)):
        raise HTTPException(403, "Cerbyl operator access required.")
    return user


def _licence_state(license, active, pending):
    if not license:
        return {"plan": "unconfigured", "seat_limit": 0, "active": active, "reserved": pending, "available": 0,
                "expires_at": None, "days_left": None, "state": "unconfigured"}
    days_left = None
    state = "active"
    if license.expires_at:
        days_left = (license.expires_at - now()).days
        if license.expires_at < now():
            state = "expired"
        elif days_left <= EXPIRING_DAYS:
            state = "expiring"
    if state == "active" and active + pending >= license.seat_limit:
        state = "full"
    return {"plan": license.plan, "seat_limit": license.seat_limit, "active": active, "reserved": pending,
            "available": max(0, license.seat_limit - active - pending), "expires_at": license.expires_at,
            "days_left": days_left, "state": state}


def _school_row(db, org):
    license, active, pending = capacity(db, org.id)
    owners = db.query(models.OrganizationMembership).filter_by(organization_id=org.id, role="owner", status="active").all()
    counts = dict(db.query(models.OrganizationMembership.role, func.count()).filter_by(organization_id=org.id, status="active")
                  .group_by(models.OrganizationMembership.role).all())
    sso = db.get(models.OrganizationSSO, org.id)
    return {
        "id": org.id, "name": org.name, "institution_type": org.institution_type, "status": org.status,
        "created_at": org.created_at,
        "owners": [{"membership_id": o.id, "user_id": o.user_id, "name": _user_summary(o.user)["display_name"], "email": o.user.email} for o in owners],
        "teachers": counts.get("educator", 0), "students": counts.get("student", 0),
        "license": _licence_state(license, active, pending),
        "sso": sso.status if sso else None,
    }


def _school(db, org_id, lock=False):
    if not db.get(models.Organization, org_id):
        raise HTTPException(404, "School not found.")
    return locked_company(db, org_id) if lock else db.get(models.Organization, org_id)


@router.get("")
def directory(q: str = Query("", max_length=120), status: str = Query("all", pattern="^(all|active|suspended|expiring|expired|full)$"),
              _=Depends(require_platform_admin), db: Session = Depends(get_db)):
    everything = [_school_row(db, org) for org in db.query(models.Organization).order_by(models.Organization.name).limit(2000).all()]
    term = q.strip().lower()
    rows = [r for r in everything if not term or term in r["name"].lower() or any(term in (o["email"] or "").lower() for o in r["owners"])]
    if status in {"active", "suspended"}:
        rows = [r for r in rows if r["status"] == status]
    elif status != "all":
        rows = [r for r in rows if r["license"]["state"] == status]
    summary = {
        "schools": len(everything),
        "active": sum(r["status"] == "active" for r in everything),
        "seats": sum(r["license"]["seat_limit"] for r in everything),
        "used": sum(r["license"]["active"] for r in everything),
        "expiring": sum(r["license"]["state"] == "expiring" for r in everything),
        "expired": sum(r["license"]["state"] == "expired" for r in everything),
    }
    return {"summary": summary, "schools": rows}


@router.get("/{org_id}")
def school_detail(org_id: int, _=Depends(require_platform_admin), db: Session = Depends(get_db)):
    org = _school(db, org_id)
    row = _school_row(db, org)
    members = db.query(models.OrganizationMembership).filter_by(organization_id=org_id).filter(
        models.OrganizationMembership.role.in_(["owner", "educator"])).all()
    row["staff"] = [{"membership_id": m.id, "role": m.role, "status": m.status, "name": _user_summary(m.user)["display_name"], "email": m.user.email} for m in members]
    log = db.query(models.OrganizationAudit).filter_by(organization_id=org_id).order_by(models.OrganizationAudit.id.desc()).limit(25).all()
    row["activity"] = [{"id": a.id, "action": a.action, "detail": a.detail, "created_at": a.created_at} for a in log]
    from services.school_billing import payment_row
    row["payments"] = [payment_row(p) for p in db.query(models.OrganizationPayment).filter_by(organization_id=org_id, status="paid").order_by(models.OrganizationPayment.id.desc()).limit(20)]
    return row


class LicenceUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    seat_limit: int = Field(ge=1, le=100000)
    plan: str = Field(pattern="^(pilot|cohort|annual)$")
    expires_at: datetime
    note: str = Field(default="", max_length=300)


@router.put("/{org_id}/license")
def update_licence(org_id: int, payload: LicenceUpdate, admin=Depends(require_platform_admin), db: Session = Depends(get_db)):
    _school(db, org_id, lock=True)
    expires = payload.expires_at.astimezone(timezone.utc).replace(tzinfo=None) if payload.expires_at.tzinfo else payload.expires_at
    if expires <= now():
        raise HTTPException(422, "The renewal date must be in the future.")
    license, active, pending = capacity(db, org_id)
    if payload.seat_limit < active + pending:
        raise HTTPException(409, f"Seats cannot go below the {active} people and {pending} pending invitations already using them.")
    if not license:
        license = models.OrganizationLicense(organization_id=org_id)
        db.add(license)
    changes = []
    if license.seat_limit != payload.seat_limit: changes.append(f"{license.seat_limit or 0} → {payload.seat_limit} seats")
    if license.plan != payload.plan: changes.append(f"plan {license.plan or 'none'} → {payload.plan}")
    if license.expires_at != expires: changes.append(f"renewal {license.expires_at.date() if license.expires_at else 'none'} → {expires.date()}")
    license.seat_limit, license.plan, license.expires_at = payload.seat_limit, payload.plan, expires
    detail = "Cerbyl updated the licence: " + ("; ".join(changes) or "no changes") + "."
    if payload.note: detail += f" Note: {payload.note}"
    audit(db, org_id, admin, "license_updated", detail)
    db.commit()
    return _school_row(db, db.get(models.Organization, org_id))["license"]


class OwnerAppointment(BaseModel):
    email: EmailStr
    previous_owner: str = Field(default="educator", pattern="^(educator|keep)$")


@router.post("/{org_id}/owner")
def appoint_owner(org_id: int, payload: OwnerAppointment, admin=Depends(require_platform_admin), db: Session = Depends(get_db)):
    """Make an existing Cerbyl account the school's owner. Previous owners become teachers unless kept."""
    org = _school(db, org_id, lock=True)
    email = str(payload.email).lower()
    user = db.query(models.User).filter(func.lower(models.User.email) == email).first()
    if not user:
        raise HTTPException(404, "No Cerbyl account uses that email. Ask them to sign up first, then appoint them.")
    if user.account_role == "student":
        raise HTTPException(409, "Student accounts cannot own a school. Use their staff account.")
    if db.query(models.OrganizationMembership).filter_by(user_id=user.id, role="owner", status="active").filter(
            models.OrganizationMembership.organization_id != org_id).count() >= MAX_OWNED_WORKSPACES:
        raise HTTPException(409, "That person already owns the maximum number of schools.")
    target = db.query(models.OrganizationMembership).filter_by(organization_id=org_id, user_id=user.id).first()
    if target and target.role == "owner" and target.status == "active":
        raise HTTPException(409, "That person already owns this school.")
    if target and target.role == "student":
        raise HTTPException(409, "That account is a student in this school. Appoint a staff account instead.")
    if not target or target.status != "active":
        license, active, pending = capacity(db, org_id)
        if license and active + pending + 1 > license.seat_limit:
            raise HTTPException(409, "No seat is free for a new owner. Add a seat to the licence first.")
    previous = db.query(models.OrganizationMembership).filter_by(organization_id=org_id, role="owner", status="active").all()
    if not target:
        target = models.OrganizationMembership(organization_id=org_id, user_id=user.id, role="owner", status="active")
        db.add(target)
    target.role, target.status = "owner", "active"
    if user.account_role in {None, "", "learner"}:
        user.account_role = "educator"
    if payload.previous_owner == "educator":
        for row in previous:
            if row.user_id != user.id:
                row.role = "educator"
    audit(db, org_id, admin, "owner_appointed", f"Cerbyl appointed {email} as owner" + (
        "; previous owners stay on as teachers." if previous and payload.previous_owner == "educator" else "."))
    db.commit()
    return _school_row(db, org)


class SchoolStatus(BaseModel):
    status: str = Field(pattern="^(active|suspended)$")
    reason: str = Field(min_length=3, max_length=300)


@router.post("/{org_id}/status")
def school_status(org_id: int, payload: SchoolStatus, admin=Depends(require_platform_admin), db: Session = Depends(get_db)):
    """Suspending hides the workspace from everyone in it without deleting any data."""
    org = _school(db, org_id, lock=True)
    if org.status != payload.status:
        org.status = payload.status
        audit(db, org_id, admin, "school_" + payload.status, f"Cerbyl {'restored' if payload.status == 'active' else 'suspended'} the school: {payload.reason.strip()}")
        db.commit()
    return _school_row(db, org)
