"""Grade passback to the school's LMS (Canvas)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user
from services import lms_sync, canvas_oauth
from services.access_control import require_account_role

from .company import audit, member
from .helpers import _accessible_section

router = APIRouter()


class LMSConnect(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    base_url: str = Field(min_length=4, max_length=300)
    token: str = Field(min_length=10, max_length=500)


class DeveloperKey(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    base_url: str = Field(min_length=4, max_length=300)
    client_id: str = Field(pattern=r'^[0-9]{1,32}$')
    client_secret: str = Field(min_length=10, max_length=500)


class Callback(BaseModel):
    code: str = Field(min_length=1, max_length=2000)
    state: str = Field(min_length=32, max_length=128)


class StudentMatch(BaseModel):
    student_id: int = Field(gt=0)
    external_user_id: str | None = Field(None, pattern=r'^[0-9]{1,30}$')


class Matches(BaseModel):
    course_id: str
    students: list[StudentMatch] = Field(max_length=2000)


class CourseLink(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    course_id: str = Field(min_length=1, max_length=20)


def _school_view(db, org_id):
    row = db.get(models.OrganizationLMS, org_id)
    if not row:
        return {"connected": False}
    linked = db.query(models.SectionLMSLink).join(models.ClassSection).join(models.Course).filter(models.Course.organization_id == org_id).count()
    return {"connected": True, "provider": row.provider, "base_url": row.base_url, "account_name": row.account_name, "updated_at": row.updated_at, "linked_classes": linked}


@router.get("/companies/{org_id}/lms")
def school_lms(org_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True)
    return _school_view(db, org_id)


@router.put("/companies/{org_id}/lms")
def connect_lms(org_id: int, payload: LMSConnect, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Connect Canvas with an access token. The token is checked against Canvas, stored encrypted and never shown again."""
    member(db, org_id, user, owner=True)
    row = lms_sync.connect(db, org_id, user, payload.base_url, payload.token)
    audit(db, org_id, user, "lms_connected", f"Canvas {row.base_url} as {row.account_name or 'token user'}")
    db.commit()
    return _school_view(db, org_id)


@router.delete("/companies/{org_id}/lms")
def disconnect_lms(org_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True)
    row = db.get(models.OrganizationLMS, org_id)
    if not row:
        raise HTTPException(404, "No LMS is connected.")
    lms_sync.reset_school(db, org_id)
    db.delete(row)
    audit(db, org_id, user, "lms_disconnected", "Canvas disconnected. Removed grants, class links and student matches.")
    db.commit()
    return {"connected": False}


def _class_view(db, section, user):
    school = db.get(models.OrganizationLMS, section.course.organization_id)
    link = db.get(models.SectionLMSLink, section.id)
    extra = {}
    if school and school.provider == 'canvas_oauth':
        grant = db.get(models.TeacherLMSGrant, (school.organization_id, user.id))
        extra = dict(teacher_login=True, account_name=grant.account_name if grant and grant.credentials else None)
    return {**extra, "school_connected": bool(school), "base_url": school.base_url if school else None,
            "link": {"course_id": link.external_course_id, "course_name": link.external_course_name,
                     "course_url": f"{school.base_url}/courses/{link.external_course_id}" if school else None,
                     "last_synced_at": link.last_synced_at, "last_result": link.last_result} if link else None}


@router.get("/educator/sections/{section_id}/lms")
def class_lms(section_id: int, user=Depends(require_account_role("educator")), db: Session = Depends(get_db)):
    return _class_view(db, _accessible_section(db, section_id, user), user)


@router.put("/educator/sections/{section_id}/lms")
def link_class(section_id: int, payload: CourseLink, user=Depends(require_account_role("educator")), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    link = lms_sync.link_course(db, section, user, payload.course_id)
    audit(db, section.course.organization_id, user, "lms_class_linked", f"{section.course.code} · {section.name} → Canvas course {link.external_course_id} ({link.external_course_name})")
    db.commit()
    return _class_view(db, section, user)


@router.delete("/educator/sections/{section_id}/lms")
def unlink_class(section_id: int, user=Depends(require_account_role("educator")), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    link = db.get(models.SectionLMSLink, section.id)
    if link:
        lms_sync.clear_course(db, section_id)
        db.delete(link); db.commit()
    return _class_view(db, section, user)


@router.post("/educator/sections/{section_id}/lms/sync")
def sync_class(section_id: int, user=Depends(require_account_role("educator")), db: Session = Depends(get_db)):
    """Send every graded score in this class to the linked Canvas course."""
    section = _accessible_section(db, section_id, user)
    result = lms_sync.sync_section(db, section, user)
    audit(db, section.course.organization_id, user, "grades_synced",
          f"{section.course.code} · {section.name}: {result['grades']} grades in {result['assignments']} assignments sent to Canvas" + (f"; {len(result['unmatched'])} students not found in Canvas" if result["unmatched"] else ""))
    db.commit()
    return _class_view(db, section, user)


@router.get('/companies/{org_id}/lms/oauth')
def oauth_settings(org_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True)
    return {'redirect_uri': canvas_oauth.callback(), 'scopes': canvas_oauth.SCOPES}


@router.put('/companies/{org_id}/lms/oauth')
def configure_oauth(org_id: int, payload: DeveloperKey, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True)
    row = canvas_oauth.setup(db, org_id, user, payload.base_url, payload.client_id, payload.client_secret)
    audit(db, org_id, user, 'canvas_teacher_login', f'Configured teacher sign-in at {row.base_url}')
    db.commit()
    return _school_view(db, org_id)


teacher = require_account_role('educator')


@router.post('/educator/sections/{section_id}/lms/oauth')
def start_login(section_id: int, user=Depends(teacher), db: Session = Depends(get_db)):
    return canvas_oauth.start(db, _accessible_section(db, section_id, user), user)


@router.post('/educator/canvas/callback')
def finish_login(payload: Callback, user=Depends(teacher), db: Session = Depends(get_db)):
    return canvas_oauth.finish(db, user, payload.state, payload.code)


@router.delete('/educator/sections/{section_id}/lms/oauth')
def disconnect_teacher(section_id: int, user=Depends(teacher), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    revoked = canvas_oauth.disconnect(db, section, user)
    return {**_class_view(db, section, user), 'revoked': revoked}


@router.get('/educator/sections/{section_id}/lms/roster')
def preview_roster(section_id: int, user=Depends(teacher), db: Session = Depends(get_db)):
    result = lms_sync.review_roster(db, _accessible_section(db, section_id, user), user)
    db.commit()  # A teacher token may have been refreshed.
    return result


@router.put('/educator/sections/{section_id}/lms/roster')
def save_roster(section_id: int, payload: Matches, user=Depends(teacher), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    result = lms_sync.review_roster(db, section, user, payload.students, payload.course_id)
    count = sum(bool(row['external_user_id']) for row in result['students'])
    audit(db, section.course.organization_id, user, 'canvas_matches_saved',
          f'{section.course.code} · {section.name} · {count} confirmed matches')
    db.commit()
    return result
