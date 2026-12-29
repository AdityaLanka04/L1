"""Self-service company workspaces. Membership, not client role, authorizes operations."""
import csv
import hashlib
import io
import secrets
from datetime import date, datetime, timedelta, timezone
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, EmailStr, ConfigDict
from sqlalchemy import func
from sqlalchemy.orm import Session
import models
from database import get_db
from deps import get_current_user
from services import mailer, class_copies
from services.access_control import require_account_role
from .helpers import _accessible_section, _user_summary, _display_name

router = APIRouter()


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def member(db, org_id, user, owner=False):
    row = db.query(models.OrganizationMembership).join(models.Organization).filter(
        models.OrganizationMembership.organization_id == org_id,
        models.OrganizationMembership.user_id == user.id,
        models.OrganizationMembership.status == 'active', models.Organization.status == 'active').first()
    if not row or (owner and row.role != 'owner'):
        raise HTTPException(404, 'Company workspace not found or not available to this account.')
    return row


def audit(db, org_id, user, action, detail):
    # user is None for automated changes such as directory sync.
    db.add(models.OrganizationAudit(organization_id=org_id, actor_id=user.id if user else None, action=action, detail=detail))


def locked_company(db, org_id):
    return db.query(models.Organization).filter_by(id=org_id).with_for_update().one()


def capacity(db, org_id):
    license = db.get(models.OrganizationLicense, org_id)
    active = db.query(models.OrganizationMembership).filter_by(organization_id=org_id, status='active').count()
    pending = db.query(models.OrganizationInvite).filter_by(organization_id=org_id, status='pending').filter(models.OrganizationInvite.expires_at > now()).count()
    return license, active, pending


def suspend_membership(db, row):
    """Turn off school access and class enrolments. Reactivation deliberately
    requires the owner to choose the cohorts again rather than restoring stale access."""
    row.status = 'inactive'
    section_ids = [r[0] for r in db.query(models.ClassSection.id).join(models.Course).filter(models.Course.organization_id == row.organization_id)]
    class_copies.revoke(db, section_ids, row.user_id)
    db.query(models.TeacherLMSGrant).filter_by(organization_id=row.organization_id, user_id=row.user_id).delete()
    db.query(models.Enrollment).filter(models.Enrollment.section_id.in_(section_ids), models.Enrollment.student_id == row.user_id).update({'status': 'inactive'}, synchronize_session=False)


def require_capacity(db, org_id, additional=1, reserve=True):
    license, active, pending = capacity(db, org_id)
    if not license or (license.expires_at and license.expires_at < now()):
        raise HTTPException(409, 'Company licence needs operator renewal before adding members.')
    if active + (pending if reserve else 0) + additional > license.seat_limit:
        raise HTTPException(409, 'No available seats. Revoke an unused invitation or contact your Cerbyl operator.')


class CompanyCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=3, max_length=160)
    institution_type: str = Field(default='coaching', pattern='^(coaching|training|school|university|company)$')


class SectionCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(min_length=2, max_length=30, pattern=r'^[A-Za-z0-9_-]+$')
    title: str = Field(min_length=3, max_length=160)
    name: str = Field(min_length=2, max_length=80)
    instructor_id: int
    student_ids: list[int] = Field(default_factory=list, max_length=200)
    schedule: str = Field(default='', max_length=120)
    room: str = Field(default='', max_length=80)
    group_id: int | None = None


class InviteEntry(BaseModel):
    email: EmailStr
    role: str = Field(default='student', pattern='^(student|educator)$')
    section_id: int | None = None


class InviteBatch(BaseModel):
    entries: list[InviteEntry] = Field(min_length=1, max_length=200)
    send_email: bool = True


class SectionRoster(BaseModel):
    emails: list[EmailStr] = Field(default_factory=list, max_length=200)
    student_ids: list[int] = Field(default_factory=list, max_length=200)


class AcceptInvite(BaseModel):
    token: str = Field(min_length=30, max_length=200)


class MemberState(BaseModel):
    status: str = Field(pattern='^(active|inactive)$')


class SectionState(BaseModel):
    status: str = Field(pattern='^(active|archived)$')


class ClassUpdate(BaseModel):
    instructor_id: int
    student_ids: list[int] = Field(default_factory=list, max_length=200)


class OwnershipTransfer(BaseModel):
    membership_id: int


class GroupCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=80)


class GroupUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=2, max_length=80)
    status: str | None = Field(default=None, pattern='^(active|archived)$')


class SectionGroup(BaseModel):
    group_id: int | None = None


class SectionTeachers(BaseModel):
    lead_id: int
    co_teacher_ids: list[int] = Field(default_factory=list, max_length=10)


class GroupTeacherAdd(BaseModel):
    user_id: int


def org_group(db, org_id, group_id, active=False):
    q = db.query(models.OrganizationGroup).filter_by(id=group_id, organization_id=org_id)
    if active: q = q.filter_by(status='active')
    row = q.first()
    if not row: raise HTTPException(404, 'Group not found in this school.' if not active else 'Choose an active group in this school.')
    return row


def org_section(db, org_id, section_id, active=False):
    q = db.query(models.ClassSection).join(models.Course).filter(models.ClassSection.id == section_id, models.Course.organization_id == org_id)
    if active: q = q.filter(models.ClassSection.status == 'active')
    return q.first()


def staff_ids(db, org_id):
    return {m.user_id for m in db.query(models.OrganizationMembership).filter(
        models.OrganizationMembership.organization_id == org_id, models.OrganizationMembership.status == 'active',
        models.OrganizationMembership.role.in_(['owner', 'educator']))}


def display(db, user_id):
    user = db.get(models.User, user_id)
    return _user_summary(user)['display_name'] if user else 'Unknown'


def active_student(db, org_id, student_id):
    return db.query(models.OrganizationMembership).filter_by(organization_id=org_id, user_id=student_id, role='student', status='active').first()


@router.post('/companies', status_code=201)
def create_company(payload: CompanyCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    if user.account_role == 'student':
        raise HTTPException(403, 'Student accounts cannot create a company workspace.')
    if db.query(models.OrganizationMembership).filter_by(user_id=user.id, role='owner', status='active').count() >= 3:
        raise HTTPException(409, 'Contact your Cerbyl operator to provision more workspaces.')
    org = models.Organization(name=payload.name.strip(), slug='workspace-' + secrets.token_hex(8), institution_type=payload.institution_type)
    db.add(org); db.flush()
    db.add(models.OrganizationMembership(organization_id=org.id, user_id=user.id, role='owner'))
    db.add(models.OrganizationLicense(organization_id=org.id, seat_limit=25, plan='pilot', expires_at=now()+timedelta(days=30)))
    user.account_role = 'educator'
    audit(db, org.id, user, 'company_created', 'Created a 30-day, 25-seat pilot workspace.')
    db.commit()
    return {'id': org.id, 'name': org.name}


@router.get('/companies')
def companies(user=Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(models.OrganizationMembership).join(models.Organization).filter(models.OrganizationMembership.user_id == user.id, models.OrganizationMembership.status == 'active', models.Organization.status == 'active').all()
    return [{'id': r.organization_id, 'name': r.organization.name, 'role': r.role} for r in rows]


@router.get('/companies/{org_id}')
def company_detail(org_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    membership = member(db, org_id, user, owner=True)
    license, active, pending = capacity(db, org_id)
    sections = db.query(models.ClassSection).join(models.Course).filter(models.Course.organization_id == org_id).all()
    invites = db.query(models.OrganizationInvite).filter_by(organization_id=org_id).order_by(models.OrganizationInvite.id.desc()).limit(200).all()
    log = db.query(models.OrganizationAudit).filter_by(organization_id=org_id).order_by(models.OrganizationAudit.id.desc()).limit(200).all()
    actors = {u.id: u for u in db.query(models.User).filter(models.User.id.in_({a.actor_id for a in log if a.actor_id})).all()}
    groups = db.query(models.OrganizationGroup).filter_by(organization_id=org_id).order_by(models.OrganizationGroup.name).all()
    co = {}
    for r in db.query(models.SectionTeacher).filter(models.SectionTeacher.section_id.in_([s.id for s in sections] or [0])).order_by(models.SectionTeacher.id):
        co.setdefault(r.section_id, []).append(r.user_id)
    group_teachers = {}
    for r in db.query(models.GroupTeacher).filter(models.GroupTeacher.group_id.in_([g.id for g in groups] or [0])).order_by(models.GroupTeacher.id):
        group_teachers.setdefault(r.group_id, []).append(r.user_id)
    def roster(s):
        return [{'id': e.student_id, 'name': _user_summary(e.student)['display_name'], 'email': e.student.email} for e in s.enrollments if e.status == 'active']
    return {'id': org_id, 'name': membership.organization.name,
        'license': {'plan': license.plan if license else 'unconfigured', 'seat_limit': license.seat_limit if license else 0, 'active': active, 'reserved': pending, 'expires_at': license.expires_at if license else None, 'includes_personal_ai': False},
        'members': [{'id': r.id, 'role': r.role, 'status': r.status, 'user': _user_summary(r.user)} for r in db.query(models.OrganizationMembership).filter_by(organization_id=org_id).all()],
        'sections': [{'id': s.id, 'code': s.course.code, 'title': s.course.title, 'name': s.name, 'instructor_id': s.instructor_id, 'student_ids': [e.student_id for e in s.enrollments if e.status == 'active'], 'co_teacher_ids': co.get(s.id, []), 'status': s.status, 'group_id': s.group_id, 'students': sum(e.status == 'active' for e in s.enrollments), 'roster': roster(s)} for s in sections],
        'groups': [{'id': g.id, 'name': g.name, 'status': g.status, 'teacher_ids': group_teachers.get(g.id, []),
            'section_ids': [s.id for s in sections if s.group_id == g.id],
            'students': len({e.student_id for s in sections if s.group_id == g.id and s.status == 'active' for e in s.enrollments if e.status == 'active'})} for g in groups],
        'email_delivery': mailer.email_configured(),
        'invitations': [{'id': i.id, 'email': i.email, 'role': i.role, 'status': 'expired' if i.status == 'pending' and i.expires_at < now() else i.status, 'expires_at': i.expires_at,
            **invitation_delivery(i)} for i in invites],
        'audit': [{'id': a.id, 'action': a.action, 'detail': a.detail, 'created_at': a.created_at,
            'actor': _user_summary(actors[a.actor_id])['display_name'] if a.actor_id in actors else None} for a in log]}


@router.get('/educator/class-setup')
def class_setup(user=Depends(get_current_user), db: Session = Depends(get_db)):
    if user.account_role != 'educator':
        raise HTTPException(403, 'Class setup is available to teachers.')
    memberships = db.query(models.OrganizationMembership).join(models.Organization).filter(
        models.OrganizationMembership.user_id == user.id, models.OrganizationMembership.status == 'active',
        models.OrganizationMembership.role.in_(['owner', 'educator']), models.Organization.status == 'active').all()
    return {'instructor_id': user.id, 'companies': [{'id': m.organization_id, 'name': m.organization.name,
        'students': [_user_summary(student.user) for student in db.query(models.OrganizationMembership).filter_by(
            organization_id=m.organization_id, status='active', role='student').all()]} for m in memberships]}


@router.post('/companies/{org_id}/sections', status_code=201)
def create_section(org_id: int, payload: SectionCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    membership = member(db, org_id, user)
    if membership.role not in {'owner', 'educator'} or (membership.role == 'educator' and payload.instructor_id != user.id):
        raise HTTPException(403, 'Teachers can create classes only for themselves.')
    locked_company(db, org_id)
    license, _, _ = capacity(db, org_id)
    if license and license.expires_at and license.expires_at < now():
        raise HTTPException(402, 'Your company licence has expired. Ask the company owner to renew before creating a class.')
    student_ids = set(payload.student_ids)
    eligible = {m.user_id for m in db.query(models.OrganizationMembership).filter(
        models.OrganizationMembership.organization_id == org_id,
        models.OrganizationMembership.role == 'student', models.OrganizationMembership.status == 'active',
        models.OrganizationMembership.user_id.in_(student_ids)).all()}
    if eligible != student_ids:
        raise HTTPException(422, 'Choose active students from this company.')
    instructor = db.query(models.OrganizationMembership).filter_by(organization_id=org_id, user_id=payload.instructor_id, status='active').first()
    if not instructor or instructor.role not in {'owner', 'educator'}:
        raise HTTPException(422, 'Choose an active instructor in this company.')
    code = payload.code.upper()
    course = db.query(models.Course).filter_by(organization_id=org_id, code=code).first()
    if not course:
        course = models.Course(organization_id=org_id, code=code, title=payload.title.strip(), created_by=user.id)
        db.add(course); db.flush()
    elif course.title != payload.title.strip():
        raise HTTPException(409, 'That course code already has a different title. Use its existing title or a new code.')
    term = db.query(models.AcademicTerm).filter_by(organization_id=org_id, is_current=True).first()
    if not term:
        term = models.AcademicTerm(organization_id=org_id, name=f'{date.today().year} learning year', starts_on=date.today(), ends_on=date.today()+timedelta(days=365), is_current=True)
        db.add(term); db.flush()
    if db.query(models.ClassSection).filter_by(course_id=course.id, academic_term_id=term.id, name=payload.name.strip()).first():
        raise HTTPException(409, 'This cohort name already exists for the course.')
    if payload.group_id is not None: org_group(db, org_id, payload.group_id, active=True)
    section = models.ClassSection(course_id=course.id, academic_term_id=term.id, name=payload.name.strip(), instructor_id=payload.instructor_id, schedule_text=payload.schedule, room=payload.room, group_id=payload.group_id)
    db.add(section); db.flush()
    for student_id in student_ids:
        db.add(models.Enrollment(section_id=section.id, student_id=student_id))
    audit(db, org_id, user, 'cohort_created', f'{code} · {section.name}')
    db.commit(); return {'id': section.id}


@router.patch('/companies/{org_id}/sections/{section_id}')
def section_state(org_id: int, section_id: int, payload: SectionState, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True)
    section = db.query(models.ClassSection).join(models.Course).filter(models.ClassSection.id == section_id, models.Course.organization_id == org_id).first()
    if not section: raise HTTPException(404, 'Cohort not found.')
    section.status = payload.status
    if payload.status == 'archived':
        class_copies.revoke(db, [section_id])
    audit(db, org_id, user, 'cohort_' + payload.status, f'{section.course.code} · {section.name}')
    db.commit(); return {'status': section.status}


class OwnerClass(ClassUpdate):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=3, max_length=80)


@router.post('/companies/{org_id}/classes', status_code=201)
def create_class(org_id: int, payload: OwnerClass, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True)
    locked_company(db, org_id)
    existing = db.query(models.ClassSection).join(models.Course).filter(
        models.Course.organization_id == org_id, models.ClassSection.status == 'active',
        func.lower(models.ClassSection.name) == payload.name.lower(),
    ).first()
    if existing:
        raise HTTPException(409, 'A class with this name already exists. Open it to change the teacher or add students.')
    return create_section(org_id, SectionCreate(
        code='CLS-' + secrets.token_hex(5), title=payload.name, name=payload.name,
        instructor_id=payload.instructor_id, student_ids=payload.student_ids,
    ), user, db)


@router.get('/companies/{org_id}/sections/{section_id}/work')
def class_work(org_id: int, section_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    from .learning import section_sources, source_json
    member(db, org_id, user, owner=True)
    section = db.query(models.ClassSection).join(models.Course).filter(
        models.Course.organization_id == org_id, models.ClassSection.id == section_id,
        models.ClassSection.status == 'active',
    ).first()
    if not section:
        raise HTTPException(404, 'Active class not found.')
    resources = [dict(source_json(row, section_id), teacher=_display_name(row.creator))
                 for row in section_sources(db, section).order_by(models.CourseMaterial.id.desc())]
    submissions = db.query(models.Submission).join(models.Assignment).filter(
        models.Assignment.section_id == section_id, models.Submission.status.in_(['submitted', 'graded']),
    ).order_by(models.Submission.submitted_at.desc())
    work = [{'id': row.id, 'title': row.assignment.title, 'student': _display_name(row.student),
             'text': row.content_text, 'filename': row.attachment_name, 'score': row.score,
             'total': row.assignment.points_possible, 'submitted_at': row.submitted_at,
             'path': f'/files/submissions/{row.id}' if row.attachment_storage_path else None}
            for row in submissions]
    attempts = db.query(models.CheckpointAttempt, models.LearningCheckpoint, models.User).join(
        models.LearningCheckpoint, models.LearningCheckpoint.id == models.CheckpointAttempt.checkpoint_id,
    ).join(models.User, models.User.id == models.CheckpointAttempt.student_id).filter(
        models.LearningCheckpoint.section_id == section_id,
    ).order_by(models.CheckpointAttempt.submitted_at.desc())
    for attempt, checkpoint, student in attempts:
        work.append({'id': f'practice-{attempt.id}', 'title': checkpoint.title, 'student': _display_name(student),
                     'text': attempt.written_response, 'score': attempt.score_percent, 'total': 100,
                     'submitted_at': attempt.submitted_at,
                     'answers': [{'prompt': item['prompt'], 'answer': item['options'][item['chosen_index']]}
                                 for item in attempt.results]})
    for item, creator in db.query(models.ClassStudy, models.User).join(
        models.User, models.User.id == models.ClassStudy.created_by
    ).filter(models.ClassStudy.section_id == section_id, models.ClassStudy.status == 'published'):
        if item.checkpoint_id and db.get(models.LearningCheckpoint, item.checkpoint_id).status != 'published':
            continue
        resources.append(dict(id=f'study-{item.id}', title=item.title, teacher=_display_name(creator),
                              kind=item.kind, content=item.content))
    return {'resources': resources, 'work': work}


@router.patch('/companies/{org_id}/sections/{section_id}/classroom')
def update_classroom(org_id: int, section_id: int, payload: ClassUpdate,
                      user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True)
    locked_company(db, org_id)
    section = db.query(models.ClassSection).join(models.Course).filter(
        models.ClassSection.id == section_id, models.Course.organization_id == org_id,
        models.ClassSection.status == 'active',
    ).first()
    if not section:
        raise HTTPException(404, 'Active cohort not found.')
    instructor = db.query(models.OrganizationMembership).filter_by(
        organization_id=org_id, user_id=payload.instructor_id, status='active',
    ).first()
    if not instructor or instructor.role not in {'owner', 'educator'}:
        raise HTTPException(422, 'Choose an active instructor in this company.')
    added = add_students(db, section, user, payload.student_ids)
    if section.instructor_id != instructor.user_id:
        previous_id = section.instructor_id
        previous = _user_summary(section.instructor)['display_name']
        current = _user_summary(instructor.user)['display_name']
        section.instructor_id = instructor.user_id
        db.query(models.SectionTeacher).filter_by(section_id=section.id, user_id=instructor.user_id).delete()
        if previous_id:
            class_copies.prune_teachers(db, [section_id], [previous_id])
        audit(db, org_id, user, 'instructor_changed', f'{section.course.code} · {section.name} · {previous} → {current}')
    db.commit()
    return {'instructor_id': instructor.user_id, 'enrolled': added}


@router.post('/companies/{org_id}/invitations', status_code=201)
def invite(org_id: int, payload: InviteBatch, background_tasks: BackgroundTasks, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    return issue_invites(db, org_id, user, payload.entries, send_email=payload.send_email, background_tasks=background_tasks)


def issue_invites(db, org_id, user, entries, *, send_email=False, background_tasks=None):
    emails = [str(e.email).lower() for e in entries]
    if len(set(emails)) != len(emails): raise HTTPException(422, 'Remove duplicate email addresses from this import.')
    if emails:
        require_capacity(db, org_id, len(emails))
    # Validate the entire import before reserving seats or creating tokens.
    for e, email in zip(entries, emails):
        if len(email) > 100: raise HTTPException(422, 'Email addresses must be at most 100 characters.')
        if db.query(models.OrganizationMembership).join(models.User).filter(models.OrganizationMembership.organization_id == org_id, func.lower(models.User.email) == email).first():
            raise HTTPException(409, f'{email} is already a member. Manage their access in People.')
        if db.query(models.OrganizationInvite).filter_by(organization_id=org_id, email=email, status='pending').filter(models.OrganizationInvite.expires_at > now()).first():
            raise HTTPException(409, f'{email} already has a pending invitation.')
        if e.section_id:
            s = db.query(models.ClassSection).join(models.Course).filter(models.ClassSection.id == e.section_id, models.Course.organization_id == org_id, models.ClassSection.status == 'active').first()
            if not s or e.role != 'student': raise HTTPException(422, 'Student invitations must reference an active cohort in this company.')
    result, rows = [], []
    for e, email in zip(entries, emails):
        token = secrets.token_urlsafe(32)
        row = models.OrganizationInvite(organization_id=org_id, email=email, role=e.role, section_id=e.section_id, token_hash=hashlib.sha256(token.encode()).hexdigest(), expires_at=now()+timedelta(days=7), created_by=user.id)
        db.add(row); rows.append(row)
        result.append({'email': email, 'token': token, 'path': '/join-company?invite=' + token})
    emailing = bool(result) and send_email and mailer.email_configured()
    deferred = emailing and background_tasks is not None and len(rows) > 2
    if deferred:
        for row in rows:
            row.delivery = 'queued'
    if result:
        detail = 'Emails queued.' if deferred else ('Invitations were emailed.' if emailing else 'Invitation links were generated for manual sharing.')
        audit(db, org_id, user, 'members_invited', f'Reserved {len(result)} seats. ' + detail)
    db.flush()
    for r, row in zip(result, rows):
        r.update(id=row.id, delivery=row.delivery, email_error=None)
    inviter_id = user.id
    db.commit()
    if deferred:
        background_tasks.add_task(send_queued_invitations, db.get_bind(), inviter_id,
                                  [(r['id'], r['token']) for r in result])
    elif emailing:
        deliver_invitations(db, user, [(row, r['token']) for row, r in zip(rows, result)])
        for r, row in zip(result, rows):
            r.update(delivery=row.delivery, email_error=row.delivery_error)
    return {'invitations': result, 'queued': len(result) if deferred else 0,
            'emailed': sum(r['delivery'] == 'sent' for r in result),
            'failed': sum(r['delivery'] == 'failed' for r in result)}


def invitation_delivery(invite):
    if invite.delivery == 'queued' and invite.created_at < now() - timedelta(minutes=15):
        return {'delivery': 'unconfirmed', 'delivered_at': None, 'email_error': 'Delivery has not been confirmed. Resend if needed.'}
    return {'delivery': invite.delivery, 'delivered_at': invite.delivered_at, 'email_error': invite.delivery_error}


def send_queued_invitations(bind, inviter_id, jobs):
    """No request-scoped sessions or raw invitation tokens on disk."""
    with Session(bind=bind) as db:
        for start in range(0, len(jobs), 20):
            batch = dict(jobs[start:start + 20])
            rows = db.query(models.OrganizationInvite).filter(
                models.OrganizationInvite.id.in_(batch), models.OrganizationInvite.status == 'pending',
                models.OrganizationInvite.delivery == 'queued', models.OrganizationInvite.expires_at > now()).all()
            pairs = [(row, batch[row.id]) for row in rows
                     if row.token_hash == hashlib.sha256(batch[row.id].encode()).hexdigest()]
            if pairs:
                deliver_invitations(db, db.get(models.User, inviter_id), pairs)


def deliver_invitations(db, inviter, pairs):
    """Email (invite, raw token) pairs and record the outcome on each invitation.
    Seats and links already exist, so a mail failure never undoes the invitation."""
    from services.school_sso import active_sso_for_domain, email_domain
    messages = []
    for row, token in pairs:
        section = db.get(models.ClassSection, row.section_id) if row.section_id else None
        sso = active_sso_for_domain(db, email_domain(row.email))
        messages.append(mailer.invitation_email(
            to=row.email, school=db.get(models.Organization, row.organization_id).name,
            inviter=_user_summary(inviter)['display_name'], role=row.role,
            link=f'{mailer.app_base_url()}/join-company?invite={token}', expires_at=row.expires_at,
            class_name=f'{section.course.code} · {section.name}' if section else None,
            school_sign_in=bool(sso and sso.organization_id == row.organization_id)))
    keys = [(row.id, row.email, row.token_hash) for row, _ in pairs]
    db.commit()  # Release the connection before waiting for SMTP.
    try:
        outcome = mailer.send_batch(messages)
    except Exception:
        outcome = {}
    for invite_id, email, digest in keys:
        error = outcome.get(email, 'Mail delivery interrupted. Please resend.')
        db.query(models.OrganizationInvite).filter_by(id=invite_id, status='pending', token_hash=digest).update(
            {'delivery': 'failed' if error else 'sent', 'delivery_error': error,
             'delivered_at': None if error else now()}, synchronize_session=False)
    db.commit()


@router.post('/companies/{org_id}/invitations/{invite_id}/resend')
def resend_invite(org_id: int, invite_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Issue a fresh seven-day link for a pending or expired invitation and email it when possible.
    The previous link stops working because only a hash of the newest token is stored."""
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    row = db.query(models.OrganizationInvite).filter_by(id=invite_id, organization_id=org_id, status='pending').first()
    if not row: raise HTTPException(404, 'Pending invitation not found. Revoked or accepted invitations cannot be resent.')
    if db.query(models.OrganizationMembership).join(models.User).filter(models.OrganizationMembership.organization_id == org_id, func.lower(models.User.email) == row.email).first():
        raise HTTPException(409, f'{row.email} is already a member. Revoke this invitation instead.')
    if row.expires_at < now():
        require_capacity(db, org_id)  # an expired invitation no longer holds a seat
    if row.section_id and db.get(models.ClassSection, row.section_id).status != 'active':
        raise HTTPException(409, 'This cohort is archived. Revoke this invitation and invite them to an active cohort.')
    token = secrets.token_urlsafe(32)
    row.token_hash, row.expires_at = hashlib.sha256(token.encode()).hexdigest(), now() + timedelta(days=7)
    row.delivery, row.delivery_error, row.delivered_at = 'link', None, None
    audit(db, org_id, user, 'invitation_resent', row.email)
    db.commit()
    if mailer.email_configured():
        deliver_invitations(db, user, [(row, token)])
    return {'email': row.email, 'token': token, 'path': '/join-company?invite=' + token, 'delivery': row.delivery, 'email_error': row.delivery_error}


def add_students(db, section, user, student_ids):
    org_id = section.course.organization_id
    db.expire(section, ['enrollments'])
    student_ids = set(student_ids)
    eligible = db.query(models.OrganizationMembership).filter(
        models.OrganizationMembership.organization_id == org_id,
        models.OrganizationMembership.role == 'student', models.OrganizationMembership.status == 'active',
        models.OrganizationMembership.user_id.in_(student_ids),
    ).all()
    if {row.user_id for row in eligible} != student_ids:
        raise HTTPException(422, 'Choose active students from this company.')
    enrolled = {row.student_id: row for row in section.enrollments}
    added = 0
    for student_id in student_ids:
        row = enrolled.get(student_id)
        if row and row.status == 'active':
            continue
        if row:
            row.status = 'active'
        else:
            db.add(models.Enrollment(section_id=section.id, student_id=student_id))
        added += 1
    if added:
        audit(db, org_id, user, 'cohort_roster_updated', f'Added {added} students to {section.name}.')
    return added


@router.post('/educator/sections/{section_id}/roster', status_code=201)
def setup_section_roster(section_id: int, payload: SectionRoster, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    org_id = section.course.organization_id
    locked_company(db, org_id)
    added = add_students(db, section, user, payload.student_ids)
    invites = issue_invites(db, org_id, user, [
        InviteEntry(email=email, section_id=section.id) for email in payload.emails
    ])
    return {**invites, 'enrolled': added}


@router.get('/educator/sections/{section_id}/invitations')
def section_invitations(section_id: int, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    rows = db.query(models.OrganizationInvite).filter_by(
        organization_id=section.course.organization_id, section_id=section.id, role='student',
    ).order_by(models.OrganizationInvite.id.desc()).limit(200)
    return [{'id': row.id, 'email': row.email, 'status': 'expired' if row.status == 'pending' and row.expires_at <= now() else row.status} for row in rows]


@router.post('/educator/sections/{section_id}/invitations/{invite_id}/replace')
def replace_section_invitation(section_id: int, invite_id: int, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    org_id = section.course.organization_id
    locked_company(db, org_id)
    row = db.query(models.OrganizationInvite).filter_by(
        id=invite_id, organization_id=org_id, section_id=section_id, role='student', status='pending',
    ).first()
    if not row:
        raise HTTPException(404, 'This student invitation can no longer be replaced.')
    row.status = 'revoked'
    db.flush()
    return issue_invites(db, org_id, user, [InviteEntry(email=row.email, section_id=section_id)])


@router.delete('/companies/{org_id}/invitations/{invite_id}')
def revoke_invite(org_id: int, invite_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    row = db.query(models.OrganizationInvite).filter_by(id=invite_id, organization_id=org_id, status='pending').first()
    if not row: raise HTTPException(404, 'Pending invitation not found.')
    row.status = 'revoked'; audit(db, org_id, user, 'invitation_revoked', row.email)
    db.commit(); return {'status': 'revoked'}


@router.post('/invitations/accept')
def accept_invite(payload: AcceptInvite, user=Depends(get_current_user), db: Session = Depends(get_db)):
    hashed = hashlib.sha256(payload.token.encode()).hexdigest()
    row = db.query(models.OrganizationInvite).filter_by(token_hash=hashed).first()
    if not row: raise HTTPException(404, 'Invitation not found.')
    locked_company(db, row.organization_id)
    db.refresh(row)
    if row.status != 'pending' or row.expires_at < now(): raise HTTPException(409, 'Invitation expired or already used. Ask the company owner for a new link.')
    if db.get(models.Organization, row.organization_id).status != 'active': raise HTTPException(404, 'Company unavailable.')
    if (user.email or '').lower() != row.email: raise HTTPException(403, 'Sign in using the email address this invitation was sent to.')
    if user.account_role not in {'learner', row.role}: raise HTTPException(409, 'This account has a different classroom role. Use a separate account for this role.')
    require_capacity(db, row.organization_id, reserve=False)
    if db.query(models.OrganizationMembership).filter_by(organization_id=row.organization_id, user_id=user.id).first(): raise HTTPException(409, 'You already belong to this company. Ask its owner to manage your access.')
    if row.section_id and db.get(models.ClassSection, row.section_id).status != 'active': raise HTTPException(409, 'This cohort is archived. Ask for a new invitation.')
    db.add(models.OrganizationMembership(organization_id=row.organization_id, user_id=user.id, role=row.role))
    if row.section_id: db.add(models.Enrollment(section_id=row.section_id, student_id=user.id))
    user.account_role = row.role; row.status = 'accepted'
    audit(db, row.organization_id, user, 'invitation_accepted', user.email)
    db.commit(); return {'role': row.role, 'organization_id': row.organization_id}


@router.patch('/companies/{org_id}/members/{membership_id}')
def member_state(org_id: int, membership_id: int, payload: MemberState, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    row = db.query(models.OrganizationMembership).filter_by(id=membership_id, organization_id=org_id).first()
    if not row: raise HTTPException(404, 'Member not found.')
    if row.role == 'owner': raise HTTPException(409, 'Owner access cannot be changed here.')
    if row.status != payload.status:
        if payload.status == 'active': require_capacity(db, org_id)
        if payload.status == 'inactive': suspend_membership(db, row)
        else: row.status = 'active'
        audit(db, org_id, user, 'member_' + payload.status, row.user.email)
    db.commit(); return {'status': row.status}


class EnrollmentAdd(BaseModel):
    student_id: int


@router.post('/companies/{org_id}/sections/{section_id}/enrollments')
def enroll(org_id: int, section_id: int, payload: EnrollmentAdd, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    section = db.query(models.ClassSection).join(models.Course).filter(models.ClassSection.id == section_id, models.Course.organization_id == org_id, models.ClassSection.status == 'active').first()
    student = db.query(models.OrganizationMembership).filter_by(organization_id=org_id, user_id=payload.student_id, role='student', status='active').first()
    if not section or not student: raise HTTPException(404, 'Active cohort or student not found in this company.')
    row = db.query(models.Enrollment).filter_by(section_id=section_id, student_id=payload.student_id).first()
    if row: row.status = 'active'
    else: db.add(models.Enrollment(section_id=section_id, student_id=payload.student_id))
    audit(db, org_id, user, 'student_enrolled', f'{student.user.email} · {section.course.code} · {section.name}')
    db.commit(); return {'status': 'active'}


def csv_response(filename, headers, rows):
    # Prevent spreadsheet formula execution in user-supplied cells.
    def cell(v):
        s = '' if v is None else str(v)
        return "'" + s if s.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else s
    output = io.StringIO(); writer = csv.writer(output); writer.writerow(headers)
    writer.writerows([[cell(v) for v in row] for row in rows])
    return Response(output.getvalue(), media_type='text/csv', headers={'Content-Disposition': f'attachment; filename="{filename}"'})


@router.get('/companies/{org_id}/roster.csv')
def roster_export(org_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True)
    rows = db.query(models.OrganizationMembership).filter_by(organization_id=org_id).all()
    return csv_response('company-roster.csv', ['Name', 'Email', 'Role', 'Status'], [[r.user.first_name, r.user.email, r.role, r.status] for r in rows])


@router.delete('/companies/{org_id}/sections/{section_id}/enrollments/{student_id}')
def unenroll(org_id: int, section_id: int, student_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Remove one student from one class. Their submitted work stays on record."""
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    section = org_section(db, org_id, section_id)
    row = section and db.query(models.Enrollment).filter_by(section_id=section_id, student_id=student_id, status='active').first()
    if not row: raise HTTPException(404, 'This student is not enrolled in that class.')
    row.status = 'inactive'
    class_copies.revoke(db, [section_id], student_id)
    audit(db, org_id, user, 'student_removed', f'{row.student.email} · {section.course.code} · {section.name}')
    db.commit(); return {'status': 'inactive'}


@router.post('/companies/{org_id}/transfer-ownership')
def transfer_ownership(org_id: int, payload: OwnershipTransfer, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Hand the workspace to an active teacher. The previous owner stays on as a teacher."""
    current = member(db, org_id, user, owner=True); locked_company(db, org_id)
    target = db.query(models.OrganizationMembership).filter_by(id=payload.membership_id, organization_id=org_id).first()
    if not target or target.id == current.id: raise HTTPException(404, 'Member not found.')
    if target.status != 'active' or target.role != 'educator':
        raise HTTPException(409, 'Ownership can only move to an active teacher. Invite them as a teacher first.')
    if db.query(models.OrganizationMembership).filter_by(user_id=target.user_id, role='owner', status='active').count() >= 3:
        raise HTTPException(409, 'That teacher already owns the maximum number of workspaces.')
    target.role, current.role = 'owner', 'educator'
    audit(db, org_id, user, 'ownership_transferred', f'{user.email} → {target.user.email}')
    db.commit(); return {'owner_membership_id': target.id}


@router.post('/companies/{org_id}/groups', status_code=201)
def create_group(org_id: int, payload: GroupCreate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    if db.query(models.OrganizationGroup).filter(models.OrganizationGroup.organization_id == org_id, func.lower(models.OrganizationGroup.name) == payload.name.lower()).first():
        raise HTTPException(409, 'A group with this name already exists.')
    row = models.OrganizationGroup(organization_id=org_id, name=payload.name)
    db.add(row); audit(db, org_id, user, 'group_created', payload.name)
    db.commit(); return {'id': row.id, 'name': row.name}


@router.patch('/companies/{org_id}/groups/{group_id}')
def update_group(org_id: int, group_id: int, payload: GroupUpdate, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    row = org_group(db, org_id, group_id)
    if payload.name and payload.name != row.name:
        if db.query(models.OrganizationGroup).filter(models.OrganizationGroup.organization_id == org_id, models.OrganizationGroup.id != group_id, func.lower(models.OrganizationGroup.name) == payload.name.lower()).first():
            raise HTTPException(409, 'A group with this name already exists.')
        audit(db, org_id, user, 'group_renamed', f'{row.name} → {payload.name}'); row.name = payload.name
    if payload.status and payload.status != row.status:
        row.status = payload.status
        if payload.status == 'archived':
            section_ids = [sid for sid, in db.query(models.ClassSection.id).filter_by(group_id=row.id)]
            teachers = [uid for uid, in db.query(models.GroupTeacher.user_id).filter_by(group_id=row.id)]
            class_copies.prune_teachers(db, section_ids, teachers)
        audit(db, org_id, user, 'group_' + payload.status, row.name)
    db.commit(); return {'id': row.id, 'name': row.name, 'status': row.status}


@router.put('/companies/{org_id}/sections/{section_id}/group')
def set_section_group(org_id: int, section_id: int, payload: SectionGroup, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    section = org_section(db, org_id, section_id)
    if not section: raise HTTPException(404, 'Cohort not found.')
    group = org_group(db, org_id, payload.group_id, active=True) if payload.group_id is not None else None
    previous_group = section.group_id
    section.group_id = group.id if group else None
    if previous_group and previous_group != section.group_id:
        teachers = [uid for uid, in db.query(models.GroupTeacher.user_id).filter_by(group_id=previous_group)]
        class_copies.prune_teachers(db, [section.id], teachers)
    audit(db, org_id, user, 'cohort_grouped' if group else 'cohort_ungrouped', f'{section.course.code} · {section.name}' + (f' → {group.name}' if group else ''))
    db.commit(); return {'group_id': section.group_id}


@router.post('/companies/{org_id}/groups/{group_id}/enrollments')
def enroll_group(org_id: int, group_id: int, payload: EnrollmentAdd, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Enrol one student into every active class in the group in one step."""
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    group = org_group(db, org_id, group_id, active=True)
    student = active_student(db, org_id, payload.student_id)
    if not student: raise HTTPException(404, 'Active student not found in this school.')
    sections = db.query(models.ClassSection).filter_by(group_id=group.id, status='active').all()
    if not sections: raise HTTPException(409, 'Add an active class to this group first.')
    added = 0
    for section in sections:
        row = db.query(models.Enrollment).filter_by(section_id=section.id, student_id=payload.student_id).first()
        if row and row.status == 'active': continue
        if row: row.status = 'active'
        else: db.add(models.Enrollment(section_id=section.id, student_id=payload.student_id))
        added += 1
    audit(db, org_id, user, 'group_enrolled', f'{student.user.email} · {group.name} · {added} of {len(sections)} classes')
    db.commit(); return {'added': added, 'classes': len(sections)}


@router.delete('/companies/{org_id}/groups/{group_id}/enrollments/{student_id}')
def unenroll_group(org_id: int, group_id: int, student_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    group = org_group(db, org_id, group_id)
    section_ids = [r[0] for r in db.query(models.ClassSection.id).filter_by(group_id=group.id)]
    rows = db.query(models.Enrollment).filter(models.Enrollment.section_id.in_(section_ids), models.Enrollment.student_id == student_id, models.Enrollment.status == 'active').all()
    if not rows: raise HTTPException(404, 'This student is not enrolled in any class in this group.')
    for row in rows: row.status = 'inactive'
    class_copies.revoke(db, [r.section_id for r in rows], student_id)
    audit(db, org_id, user, 'group_unenrolled', f'{rows[0].student.email} · {group.name} · {len(rows)} classes')
    db.commit(); return {'removed': len(rows)}


@router.put('/companies/{org_id}/sections/{section_id}/teachers')
def set_section_teachers(org_id: int, section_id: int, payload: SectionTeachers, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Set a class's lead teacher and co-teachers. Co-teachers have the same classroom access as the lead."""
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    section = org_section(db, org_id, section_id)
    if not section: raise HTTPException(404, 'Cohort not found.')
    co_ids = [i for i in dict.fromkeys(payload.co_teacher_ids) if i != payload.lead_id]
    if not {payload.lead_id, *co_ids} <= staff_ids(db, org_id):
        raise HTTPException(422, 'Choose active teachers from this school.')
    before = (section.instructor_id, [r.user_id for r in db.query(models.SectionTeacher).filter_by(section_id=section.id).order_by(models.SectionTeacher.id)])
    section.instructor_id = payload.lead_id
    db.query(models.SectionTeacher).filter(models.SectionTeacher.section_id == section.id, models.SectionTeacher.user_id.notin_(co_ids or [0])).delete(synchronize_session=False)
    for uid in co_ids:
        if uid not in before[1]: db.add(models.SectionTeacher(section_id=section.id, user_id=uid, created_by=user.id))
    if before != (payload.lead_id, co_ids):
        removed = {before[0], *before[1]} - {None, payload.lead_id, *co_ids}
        class_copies.prune_teachers(db, [section_id], removed)
        co_names = ', '.join(display(db, i) for i in co_ids) or 'none'
        audit(db, org_id, user, 'class_teachers_updated', f'{section.course.code} · {section.name}: lead {display(db, payload.lead_id)}; co-teachers {co_names}')
    db.commit()
    return {'lead_id': section.instructor_id, 'co_teacher_ids': co_ids}


@router.post('/companies/{org_id}/groups/{group_id}/teachers', status_code=201)
def add_group_teacher(org_id: int, group_id: int, payload: GroupTeacherAdd, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Give a teacher every class in the group, now and as classes are added to it."""
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    group = org_group(db, org_id, group_id, active=True)
    if payload.user_id not in staff_ids(db, org_id): raise HTTPException(422, 'Choose an active teacher from this school.')
    if db.query(models.GroupTeacher).filter_by(group_id=group.id, user_id=payload.user_id).first():
        raise HTTPException(409, 'That teacher already teaches this group.')
    db.add(models.GroupTeacher(group_id=group.id, user_id=payload.user_id, created_by=user.id))
    audit(db, org_id, user, 'group_teacher_added', f'{display(db, payload.user_id)} → {group.name}')
    db.commit()
    return {'group_id': group.id, 'user_id': payload.user_id}


@router.delete('/companies/{org_id}/groups/{group_id}/teachers/{teacher_id}')
def remove_group_teacher(org_id: int, group_id: int, teacher_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    member(db, org_id, user, owner=True); locked_company(db, org_id)
    group = org_group(db, org_id, group_id)
    row = db.query(models.GroupTeacher).filter_by(group_id=group.id, user_id=teacher_id).first()
    if not row: raise HTTPException(404, 'That teacher is not assigned to this group.')
    db.delete(row)
    section_ids = [sid for sid, in db.query(models.ClassSection.id).filter_by(group_id=group.id)]
    class_copies.prune_teachers(db, section_ids, [teacher_id])
    audit(db, org_id, user, 'group_teacher_removed', f'{display(db, teacher_id)} ← {group.name}')
    db.commit()
    return {'status': 'removed'}


class LicencePurchase(BaseModel):
    seats: int = Field(ge=1, le=100000)
    months: int = Field(ge=1, le=24)


class CheckoutSync(BaseModel):
    session_id: str = Field(min_length=3, max_length=255)


@router.get('/companies/{org_id}/billing')
def billing(org_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    from services import school_billing
    member(db, org_id, user, owner=True)
    payments = db.query(models.OrganizationPayment).filter_by(organization_id=org_id).order_by(models.OrganizationPayment.id.desc()).limit(50).all()
    return {**school_billing.settings(), 'payments': [school_billing.payment_row(p) for p in payments if p.status != 'pending' or p.created_at > now() - timedelta(days=1)]}


@router.post('/companies/{org_id}/billing/checkout')
def billing_checkout(org_id: int, payload: LicencePurchase, request: Request, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Start a Stripe Checkout for seats and a licence term. Nothing changes until Stripe confirms payment."""
    from routes.subscription import _checkout_app_base
    from services import school_billing
    membership = member(db, org_id, user, owner=True)
    return school_billing.create_checkout(db, membership.organization, user, payload.seats, payload.months, _checkout_app_base(request))


@router.post('/companies/{org_id}/billing/sync')
def billing_sync(org_id: int, payload: CheckoutSync, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Called from the Checkout success page so the licence updates even if the webhook is late."""
    from services import school_billing
    member(db, org_id, user, owner=True)
    payment = school_billing.apply_session(db, payload.session_id, org_id=org_id)
    if not payment: raise HTTPException(404, 'Payment not found for this school.')
    return school_billing.payment_row(payment)
