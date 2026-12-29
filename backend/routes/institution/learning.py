"""Teacher-approved learning, confidence evidence and closed-loop follow-up."""
from datetime import datetime, timezone, timedelta
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, AnyHttpUrl, model_validator, ConfigDict, StrictInt
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_
import models
from database import get_db
from deps import get_current_user
from services.access_control import require_account_role
from .helpers import _accessible_section, _active_section_ids, _display_name, _notify, _notify_section_students
from .company import csv_response

router = APIRouter()


def utc(): return datetime.now(timezone.utc).replace(tzinfo=None)


def scoped(db, cls, item_id, user):
    row = db.get(cls, item_id)
    if not row: raise HTTPException(404, 'Learning item not found.')
    _accessible_section(db, row.section_id, user)
    return row


class LessonBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=3, max_length=180)
    objective: str = Field(min_length=3, max_length=500)
    content: str = Field(min_length=20, max_length=30000)
    source_url: AnyHttpUrl | None = Field(default=None, max_length=500)
    position: int = Field(default=1, ge=1, le=1000)
    minutes: int = Field(default=10, ge=1, le=180)
    status: str = Field(default='draft', pattern='^(draft|published|archived)$')


class Confidence(BaseModel):
    confidence: int = Field(ge=1, le=3, strict=True)


class QuestionFigure(BaseModel):
    """A diagram (Mermaid source) or an https image shown with the question."""
    model_config = ConfigDict(str_strip_whitespace=True)
    kind: str = Field(pattern='^(diagram|image)$')
    content: str = Field(min_length=3, max_length=8000)
    alt: str = Field(default='', max_length=300)
    @model_validator(mode='after')
    def safe(self):
        if self.kind == 'image' and (not self.content.startswith('https://') or len(self.content) > 1500 or any(c in self.content for c in ' "<>')):
            raise ValueError('Images must be an https link.')
        return self
class CheckQuestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    prompt: str = Field(min_length=5, max_length=2000)
    figure: QuestionFigure | None = None
    options: list[str] = Field(min_length=2, max_length=6)
    correct_index: int = Field(ge=0, le=5, strict=True)
    explanation: str = Field(min_length=10, max_length=3000)
    source: str = Field(min_length=3, max_length=1000)

    @model_validator(mode='after')
    def choices(self):
        if self.correct_index >= len(self.options) or any(not o.strip() or len(o)>1000 for o in self.options) or len(set(o.strip().lower() for o in self.options)) != len(self.options):
            raise ValueError('Provide distinct, non-empty options and a valid answer key.')
        return self


class CheckpointBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=3, max_length=180)
    concept: str = Field(min_length=2, max_length=120)
    questions: list[CheckQuestion] = Field(min_length=1, max_length=20)
    material_id: int | None = None
    due_at: datetime | None = None
    written_prompt: str | None = Field(default=None, min_length=10, max_length=2000)
    written_rubric: str | None = Field(default=None, min_length=10, max_length=3000)

    @model_validator(mode='after')
    def assignment_fields(self):
        if bool(self.written_prompt) != bool(self.written_rubric):
            raise ValueError('Provide both a written prompt and its grading rubric.')
        if self.due_at and self.due_at.tzinfo:
            self.due_at = self.due_at.astimezone(timezone.utc).replace(tzinfo=None)
        return self


class CheckpointAnswers(BaseModel):
    answers: list[StrictInt] = Field(min_length=1, max_length=20)
    confidence: list[StrictInt] = Field(min_length=1, max_length=20)
    written_response: str | None = Field(default=None, max_length=5000)


class RetryAnswers(BaseModel):
    answers: list[StrictInt] = Field(min_length=1, max_length=20)


class FollowupBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    student_id: int
    title: str = Field(min_length=3, max_length=180)
    instructions: str = Field(min_length=20, max_length=5000)
    due_at: datetime | None = None
    checkpoint_attempt_id: int | None = None
    submission_id: int | None = None


class FollowupResponse(BaseModel):
    response: str = Field(min_length=20, max_length=10000)


class FollowupReview(BaseModel):
    review: str = Field(min_length=10, max_length=5000)
    status: str = Field(pattern='^(resolved|assigned)$')


def lesson_json(row, completion=None):
    return {k: getattr(row, k) for k in ('id','section_id','title','objective','content','source_url','position','minutes','status')} | {'completion': {'confidence': completion.confidence, 'completed_at': completion.completed_at} if completion else None}


def attempt_json(row, retry=None, job=None):
    result = {k: getattr(row, k) for k in ('id','checkpoint_id','score_percent','answers','confidence','results','submitted_at','written_response')}
    result['retry'] = {'results': retry.results, 'submitted_at': retry.submitted_at} if retry else None
    result['written_estimate'] = {'status': job.status, 'result': job.result_json if job.status == 'completed' else None} if job else None
    return result


def section_sources(db, section):
    return db.query(models.CourseMaterial).filter(
        models.CourseMaterial.course_id == section.course_id,
        models.CourseMaterial.status == 'published',
        or_(models.CourseMaterial.section_id == section.id, models.CourseMaterial.section_id.is_(None)),
        or_(models.CourseMaterial.source_url.is_not(None), models.CourseMaterial.storage_path.is_not(None)),
    )


def source_json(material, section_id):
    return {
        'id': material.id, 'title': material.title, 'filename': material.original_filename,
        'path': f'/files/sections/{section_id}/materials/{material.id}' if material.storage_path else None,
        'url': material.source_url if not material.storage_path else None,
    }


def followup_json(row, db):
    student = db.get(models.User, row.student_id)
    return {k: getattr(row, k) for k in ('id','section_id','student_id','title','instructions','evidence','due_at','status','student_response','review','created_at','responded_at','reviewed_at')} | {'student_name': _display_name(student)}


@router.get('/sections/{section_id}/learning')
def learning_workspace(section_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user); teacher = user.account_role == 'educator'
    lessons = db.query(models.LearningLesson).filter_by(section_id=section_id).order_by(models.LearningLesson.position, models.LearningLesson.id).all()
    checkpoints = db.query(models.LearningCheckpoint).filter_by(section_id=section_id).order_by(models.LearningCheckpoint.id).all()
    own_done = {r.lesson_id: r for r in db.query(models.LessonCompletion).join(models.LearningLesson).filter(models.LearningLesson.section_id == section_id, models.LessonCompletion.student_id == user.id)}
    own_attempts = {r.checkpoint_id: r for r in db.query(models.CheckpointAttempt).join(models.LearningCheckpoint).filter(models.LearningCheckpoint.section_id == section_id, models.CheckpointAttempt.student_id == user.id)}
    retries = {r.attempt_id: r for r in db.query(models.CheckpointRetry).filter(models.CheckpointRetry.attempt_id.in_([a.id for a in own_attempts.values()]))}
    jobs = {j.id: j for j in db.query(models.AIJob).filter(models.AIJob.id.in_([a.estimate_job_id for a in own_attempts.values() if a.estimate_job_id]), models.AIJob.user_id == user.id)}
    sources = {r.id: source_json(r, section_id) for r in section_sources(db, section).all()}
    check_rows = []
    for c in checkpoints:
        attempt = own_attempts.get(c.id)
        if not teacher and c.status != 'published' and not attempt: continue
        check_rows.append({'id': c.id, 'title': c.title, 'concept': c.concept, 'status': c.status, 'approved_at': c.approved_at,
            'due_at': c.due_at, 'written_prompt': c.written_prompt,
            'material': sources.get(c.material_id),
            **({'material_id': c.material_id, 'written_rubric': c.written_rubric} if teacher else {}),
            'questions': c.questions if teacher else [{'prompt': q['prompt'], 'options': q['options'], **({'figure': q['figure']} if q.get('figure') else {})} for q in c.questions],
            'attempt': attempt_json(attempt, retries.get(attempt.id), jobs.get(attempt.estimate_job_id)) if attempt else None})
    followups = db.query(models.LearningIntervention).filter_by(section_id=section_id)
    if not teacher: followups = followups.filter_by(student_id=user.id)
    studies = []
    if not teacher:
        studies = [{'id': row.id, 'title': row.title, 'completed': bool(done)} for row, done in
                   db.query(models.ClassStudy, models.ClassStudyProgress.completed_at).outerjoin(
                       models.ClassStudyProgress, (models.ClassStudyProgress.study_id == models.ClassStudy.id)
                       & (models.ClassStudyProgress.student_id == user.id)).filter(
                       models.ClassStudy.section_id == section.id, models.ClassStudy.status == 'published',
                       models.ClassStudy.kind != 'quiz')]
    return {'studies': studies, 'section': {'id': section.id, 'title': section.course.title, 'code': section.course.code, 'name': section.name, 'organization_id': section.course.organization_id, 'organization_name': section.course.organization.name},
        'lessons': [lesson_json(l, own_done.get(l.id)) for l in lessons if teacher or l.status == 'published'],
        'checkpoints': check_rows,
        'sources': list(sources.values()) if teacher else [],
        'followups': [followup_json(r, db) for r in followups.order_by(models.LearningIntervention.id.desc()).limit(200)],
        'reports': [{'id': r.id, 'student_name': _display_name(db.get(models.User,r.user_id)), 'reason': r.reason, 'detail': r.detail, 'snapshot': r.snapshot, 'status': r.status, 'resolution': r.resolution} for r in db.query(models.AnswerReport).join(models.CheckpointAttempt, models.AnswerReport.resource_id == models.CheckpointAttempt.id).join(models.LearningCheckpoint).filter(models.AnswerReport.resource_type == 'checkpoint_attempt', models.LearningCheckpoint.section_id == section_id).order_by(models.AnswerReport.id.desc()).limit(200)] if teacher else [],
        'roster': [{'id': e.student_id, 'name': _display_name(e.student)} for e in section.enrollments if e.status == 'active'] if teacher else []}


@router.post('/educator/sections/{section_id}/lessons', status_code=201)
def create_lesson(section_id: int, payload: LessonBody, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    row = models.LearningLesson(section_id=section_id, created_by=user.id, **payload.model_dump(mode='json'))
    db.add(row); db.flush()
    if row.status == 'published': _notify_section_students(db, section, 'New lesson · '+row.title, row.objective, 'class_lesson')
    db.commit(); return lesson_json(row)


@router.put('/educator/lessons/{lesson_id}')
def edit_lesson(lesson_id: int, payload: LessonBody, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    row = scoped(db, models.LearningLesson, lesson_id, user)
    for k, v in payload.model_dump(mode='json').items(): setattr(row, k, v)
    db.commit(); return lesson_json(row)


@router.post('/student/lessons/{lesson_id}/complete')
def complete_lesson(lesson_id: int, payload: Confidence, user=Depends(require_account_role('student')), db: Session = Depends(get_db)):
    lesson = scoped(db, models.LearningLesson, lesson_id, user)
    if lesson.status != 'published': raise HTTPException(404, 'Published lesson not found.')
    row = db.query(models.LessonCompletion).filter_by(lesson_id=lesson_id, student_id=user.id).first()
    if not row:
        row = models.LessonCompletion(lesson_id=lesson_id, student_id=user.id, confidence=payload.confidence); db.add(row)
    else: row.confidence = payload.confidence
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409, 'Lesson already saved. Refresh to see your progress.')
    return {'status': 'completed', 'confidence': row.confidence, 'basis': 'student_self_report'}


def validate_source(db, section, material_id):
    if material_id is not None and not section_sources(db, section).filter_by(id=material_id).first():
        raise HTTPException(422, 'Choose a published resource in this batch.')


def publish_checkpoint(db, row, section, user):
    row.status = 'published'
    row.approved_by = user.id
    row.approved_at = utc()
    _notify_section_students(
        db, section, 'Practice assigned · ' + row.title, f'Your teacher assigned practice for {row.concept}.',
        'class_checkpoint', action_url=f'/student/learning?section={row.section_id}&view=Checkpoints&item={row.id}', source_id=row.id,
    )


@router.post('/educator/sections/{section_id}/checkpoints', status_code=201)
def create_checkpoint(section_id: int, payload: CheckpointBody, publish: bool = False, launch_key: UUID | None = None, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    key = str(launch_key) if launch_key else None
    if key:
        previous = db.query(models.LearningCheckpoint).filter_by(section_id=section_id, launch_key=key).first()
        if previous:
            return {'id': previous.id, 'status': previous.status}
    validate_source(db, section, payload.material_id)
    if publish and not payload.material_id:
        raise HTTPException(422, 'Link a published chapter resource before assigning practice.')
    row = models.LearningCheckpoint(section_id=section_id, created_by=user.id, launch_key=key, **payload.model_dump(exclude_none=True))
    db.add(row)
    try:
        db.flush()
        if publish:
            publish_checkpoint(db, row, section, user)
        db.commit()
    except IntegrityError:
        db.rollback()
        row = db.query(models.LearningCheckpoint).filter_by(section_id=section_id, launch_key=key).first() if key else None
        if not row:
            raise
    return {'id': row.id, 'status': row.status}


@router.put('/educator/checkpoints/{checkpoint_id}')
def edit_checkpoint(checkpoint_id: int, payload: CheckpointBody, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    row = scoped(db, models.LearningCheckpoint, checkpoint_id, user)
    db.query(models.LearningCheckpoint).filter_by(id=row.id).with_for_update().one(); db.refresh(row)
    if row.status != 'draft': raise HTTPException(409, 'Published checkpoints are fixed. Create a revised checkpoint to preserve student results.')
    validate_source(db, db.get(models.ClassSection, row.section_id), payload.material_id)
    # Clear optional checkpoint fields on edit, but omit absent figures in question JSON.
    fields = payload.model_dump(exclude={'questions'})
    fields['questions'] = [q.model_dump(exclude_none=True) for q in payload.questions]
    for k, v in fields.items(): setattr(row, k, v)
    db.commit(); return {'id': row.id}


@router.post('/educator/checkpoints/{checkpoint_id}/approve')
def approve_checkpoint(checkpoint_id: int, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    row = scoped(db, models.LearningCheckpoint, checkpoint_id, user)
    db.query(models.LearningCheckpoint).filter_by(id=row.id).with_for_update().one(); db.refresh(row)
    if row.status != 'draft': return {'id': row.id, 'status': row.status}
    CheckpointBody.model_validate(row, from_attributes=True)
    section = db.get(models.ClassSection, row.section_id)
    validate_source(db, section, row.material_id)
    publish_checkpoint(db, row, section, user)
    db.commit(); return {'id': row.id, 'status': row.status}


@router.post('/student/checkpoints/{checkpoint_id}/submit')
def submit_checkpoint(checkpoint_id: int, payload: CheckpointAnswers, user=Depends(require_account_role('student')), db: Session = Depends(get_db)):
    row = scoped(db, models.LearningCheckpoint, checkpoint_id, user)
    if row.status != 'published': raise HTTPException(404, 'Approved checkpoint not found.')
    existing = db.query(models.CheckpointAttempt).filter_by(checkpoint_id=row.id, student_id=user.id).first()
    if existing: return attempt_json(existing, db.get(models.CheckpointRetry, existing.id), db.get(models.AIJob, existing.estimate_job_id) if existing.estimate_job_id else None)
    if len(payload.answers) != len(row.questions) or len(payload.confidence) != len(row.questions): raise HTTPException(422, 'Answer every question and choose a confidence level.')
    results = []
    for q, answer, confidence in zip(row.questions, payload.answers, payload.confidence):
        if answer < 0 or answer >= len(q['options']) or confidence not in {1,2,3}: raise HTTPException(422, 'Invalid choice or confidence value.')
        results.append({**q, 'chosen_index': answer, 'is_correct': answer == q['correct_index'], 'confidence': confidence})
    written = (payload.written_response or '').strip()
    if written and (not row.written_prompt or len(written) < 10):
        raise HTTPException(422, 'Enter at least 10 characters for the written response.')
    attempt = models.CheckpointAttempt(checkpoint_id=row.id, student_id=user.id, answers=payload.answers, confidence=payload.confidence, results=results, score_percent=round(100*sum(r['is_correct'] for r in results)/len(results), 1), written_response=written or None)
    db.add(attempt)
    try: db.commit()
    except IntegrityError:
        db.rollback()
        attempt = db.query(models.CheckpointAttempt).filter_by(checkpoint_id=row.id, student_id=user.id).one()
    return attempt_json(attempt)


@router.post('/student/checkpoints/{checkpoint_id}/retry')
def retry_checkpoint(checkpoint_id: int, payload: RetryAnswers, user=Depends(require_account_role('student')), db: Session = Depends(get_db)):
    row = scoped(db, models.LearningCheckpoint, checkpoint_id, user)
    if row.status != 'published':
        raise HTTPException(404, 'Published practice not found.')
    attempt = db.query(models.CheckpointAttempt).filter_by(checkpoint_id=row.id, student_id=user.id).first()
    if not attempt:
        raise HTTPException(409, 'Submit your first attempt before retrying.')
    retry = db.get(models.CheckpointRetry, attempt.id)
    if not retry:
        missed = [(i, result) for i, result in enumerate(attempt.results) if not result['is_correct']]
        if len(payload.answers) != len(missed) or any(not 0 <= answer < len(result['options']) for (_, result), answer in zip(missed, payload.answers)):
            raise HTTPException(422, 'Choose one valid answer for each missed question.')
        retry = models.CheckpointRetry(attempt_id=attempt.id, results=[
            {'question_index': i, 'chosen_index': answer, 'is_correct': answer == result['correct_index']}
            for (i, result), answer in zip(missed, payload.answers)
        ])
        db.add(retry)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            retry = db.get(models.CheckpointRetry, attempt.id)
            if not retry:
                raise
    return {'results': retry.results, 'submitted_at': retry.submitted_at}


@router.post('/student/checkpoints/{checkpoint_id}/estimate', status_code=202)
def request_written_estimate(checkpoint_id: int, user=Depends(require_account_role('student')), db: Session = Depends(get_db)):
    from routes.study import deliver, enqueue

    checkpoint = scoped(db, models.LearningCheckpoint, checkpoint_id, user)
    if checkpoint.status != 'published':
        raise HTTPException(404, 'Published practice not found.')
    attempt = db.query(models.CheckpointAttempt).filter_by(checkpoint_id=checkpoint_id, student_id=user.id).first()
    if not attempt or not attempt.written_response:
        raise HTTPException(409, 'Submit a written response before requesting feedback.')
    previous_id = attempt.estimate_job_id
    previous = db.get(models.AIJob, previous_id) if previous_id else None
    if previous and previous.status not in {'failed', 'cancelled'}:
        return {'status': previous.status}
    job = enqueue(db, user.id, {'action': 'classroom_estimate', 'attempt_id': attempt.id})
    claimed = db.query(models.CheckpointAttempt).filter_by(id=attempt.id, estimate_job_id=previous_id).update(
        {'estimate_job_id': job.id}, synchronize_session=False,
    )
    if not claimed:
        db.rollback()
        return {'status': 'queued'}
    deliver(db, job)
    return {'status': 'queued'}


@router.get('/educator/sections/{section_id}/briefing')
def briefing(section_id: int, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    attempts = db.query(models.CheckpointAttempt).join(models.LearningCheckpoint).filter(models.LearningCheckpoint.section_id == section_id).order_by(models.CheckpointAttempt.submitted_at.desc()).all()
    evidence = []
    for a in attempts:
        for index, r in enumerate(a.results):
            if not r['is_correct']:
                evidence.append({'attempt_id': a.id, 'student_id': a.student_id, 'student_name': _display_name(db.get(models.User, a.student_id)), 'concept': db.get(models.LearningCheckpoint, a.checkpoint_id).concept,
                    'question': r['prompt'], 'answer': r['options'][r['chosen_index']], 'expected': r['options'][r['correct_index']], 'source': r['source'], 'confidence': r['confidence'], 'submitted_at': a.submitted_at,
                    'signal': 'Confident but incorrect' if r['confidence'] == 3 else 'Needs another explanation', 'question_index': index})
    pending = []
    for assignment in section.assignments:
        if assignment.status != 'published' or not assignment.due_at or assignment.due_at > utc(): continue
        completed = {s.student_id for s in assignment.submissions if s.status in {'submitted','graded'}}
        for e in section.enrollments:
            if e.status == 'active' and e.student_id not in completed: pending.append({'student_id': e.student_id, 'student_name': _display_name(e.student), 'assignment': assignment.title, 'assignment_id': assignment.id})
    followups = db.query(models.LearningIntervention).filter_by(section_id=section_id).all()
    recent = [a for a in attempts if a.submitted_at >= utc()-timedelta(days=7)]
    checkins = db.query(models.LessonCompletion, models.LearningLesson).join(models.LearningLesson).filter(models.LearningLesson.section_id == section_id, models.LessonCompletion.confidence == 1).all()
    return {'lesson_checkins': [{'student_id': c.student_id, 'student_name': _display_name(db.get(models.User,c.student_id)), 'lesson': l.title, 'completed_at': c.completed_at} for c,l in checkins], 'window_days': 7, 'recent_attempts': len(recent), 'participating_students': len({a.student_id for a in recent}),
        'students': sum(e.status == 'active' for e in section.enrollments), 'waiting_for_review': sum(f.status == 'responded' for f in followups),
        'resolved_followups': sum(f.status == 'resolved' and f.reviewed_at and f.reviewed_at >= utc()-timedelta(days=7) for f in followups),
        'evidence': sorted(evidence, key=lambda e: -e['confidence'])[:200], 'missing_work': pending[:200],
        'basis': 'Checkpoint answers and assignment status. Confidence is self-reported; these are teaching signals, not a diagnosis.'}


@router.post('/educator/sections/{section_id}/followups', status_code=201)
def create_followup(section_id: int, payload: FollowupBody, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    if not any(e.student_id == payload.student_id and e.status == 'active' for e in section.enrollments): raise HTTPException(404, 'Active student not found in this cohort.')
    evidence = {'basis': 'teacher_observation'}
    if payload.checkpoint_attempt_id:
        attempt = db.get(models.CheckpointAttempt, payload.checkpoint_attempt_id)
        if not attempt or attempt.student_id != payload.student_id or db.get(models.LearningCheckpoint, attempt.checkpoint_id).section_id != section_id: raise HTTPException(404, 'Attempt not found for this student and cohort.')
        evidence = {'basis': 'checkpoint', 'attempt_id': attempt.id, 'score_percent': attempt.score_percent, 'results': attempt.results}
    if payload.submission_id:
        submission = db.get(models.Submission, payload.submission_id)
        if not submission or submission.student_id != payload.student_id or submission.assignment.section_id != section_id: raise HTTPException(404, 'Submission not found for this student and cohort.')
        evidence = {'basis': 'assignment', 'submission_id': submission.id, 'answer': submission.content_text, 'score': submission.score, 'feedback': submission.feedback}
    row = models.LearningIntervention(section_id=section_id, student_id=payload.student_id, created_by=user.id, title=payload.title, instructions=payload.instructions, due_at=payload.due_at.replace(tzinfo=None) if payload.due_at and not payload.due_at.tzinfo else payload.due_at.astimezone(timezone.utc).replace(tzinfo=None) if payload.due_at else None, evidence=evidence)
    db.add(row); _notify(db, payload.student_id, 'Your next step · '+row.title, row.instructions, 'class_followup')
    db.commit(); return followup_json(row, db)


@router.post('/student/followups/{followup_id}/respond')
def respond_followup(followup_id: int, payload: FollowupResponse, user=Depends(require_account_role('student')), db: Session = Depends(get_db)):
    row = scoped(db, models.LearningIntervention, followup_id, user)
    if row.student_id != user.id: raise HTTPException(404, 'Follow-up not found.')
    if row.status != 'assigned': raise HTTPException(409, 'This response is already awaiting review or resolved.')
    changed = db.query(models.LearningIntervention).filter_by(id=row.id, status='assigned').update({'student_response': payload.response.strip(), 'status': 'responded', 'responded_at': utc()}, synchronize_session=False)
    if not changed: raise HTTPException(409, 'Response already saved. Refresh this page.')
    _notify(db, row.created_by, 'Follow-up ready to review', row.title, 'class_followup')
    db.commit(); return {'status': 'responded'}


@router.post('/educator/followups/{followup_id}/review')
def review_followup(followup_id: int, payload: FollowupReview, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    row = scoped(db, models.LearningIntervention, followup_id, user)
    changed = db.query(models.LearningIntervention).filter_by(id=row.id, status='responded').update({'review': payload.review.strip(), 'status': payload.status, 'reviewed_at': utc()}, synchronize_session=False)
    if not changed: raise HTTPException(409, 'Only a submitted response can be reviewed. Refresh this page.')
    _notify(db, row.student_id, 'Follow-up feedback · '+row.title, payload.review, 'class_followup')
    db.commit(); return {'status': payload.status}


@router.get('/student/plan')
def daily_plan(user=Depends(require_account_role('student')), db: Session = Depends(get_db)):
    ids = _active_section_ids(db, user)
    tasks = []
    for f in db.query(models.LearningIntervention).filter(models.LearningIntervention.section_id.in_(ids), models.LearningIntervention.student_id == user.id, models.LearningIntervention.status == 'assigned'):
        tasks.append({'type': 'followup', 'id': f.id, 'section_id': f.section_id, 'title': f.title, 'reason': 'Your instructor chose this next step for you.', 'minutes': 10, 'priority': 0, 'due_at': f.due_at})
    for sid in ids:
        section = db.get(models.ClassSection, sid)
        for a in section.assignments:
            if a.status != 'published' or (a.start_at and a.start_at > utc()): continue
            s = next((s for s in a.submissions if s.student_id == user.id), None)
            if s and s.status in {'submitted','graded'}: continue
            overdue = a.due_at and a.due_at < utc()
            tasks.append({'type': 'assignment', 'id': a.id, 'section_id': sid, 'title': a.title, 'reason': 'Past due. Submit your work or message your instructor.' if overdue else 'Finish your assigned coursework.', 'minutes': a.estimated_minutes, 'priority': 1 if overdue else 2, 'due_at': a.due_at})
    from .studio import total_steps
    pending = db.query(models.ClassStudy, models.ClassStudyProgress).outerjoin(
        models.ClassStudyProgress, (models.ClassStudyProgress.study_id == models.ClassStudy.id)
        & (models.ClassStudyProgress.student_id == user.id)).filter(
            models.ClassStudy.section_id.in_(ids), models.ClassStudy.status == 'published',
            models.ClassStudy.kind != 'quiz', models.ClassStudyProgress.completed_at.is_(None))
    for row, progress in pending:
        left = total_steps(row) - (progress.steps if progress else 0)
        action = {'notes': 'Read the notes', 'flashcards': f'Review {left} remaining cards',
                  'path': f'Complete {left} remaining steps'}[row.kind]
        tasks.append(dict(type='study', id=row.id, section_id=row.section_id, title=row.title,
                          reason=f'{action} for {row.chapter}.', minutes=5 if row.kind == 'notes' else left * (4 if row.kind == 'path' else 1),
                          priority=1 if row.due_at and row.due_at < utc() else 2, due_at=row.due_at))
    done_lessons = db.query(models.LessonCompletion.lesson_id).filter_by(student_id=user.id)
    for l in db.query(models.LearningLesson).filter(models.LearningLesson.section_id.in_(ids), models.LearningLesson.status == 'published', ~models.LearningLesson.id.in_(done_lessons)).order_by(models.LearningLesson.position):
        tasks.append({'type': 'lesson','id': l.id,'section_id': l.section_id,'title': l.title,'reason': l.objective,'minutes': l.minutes,'priority': 3,'due_at': None})
    checkpoints = db.query(models.LearningCheckpoint, models.CheckpointAttempt, models.CheckpointRetry).outerjoin(
        models.CheckpointAttempt,
        (models.CheckpointAttempt.checkpoint_id == models.LearningCheckpoint.id) & (models.CheckpointAttempt.student_id == user.id),
    ).outerjoin(models.CheckpointRetry, models.CheckpointRetry.attempt_id == models.CheckpointAttempt.id).filter(
        models.LearningCheckpoint.section_id.in_(ids), models.LearningCheckpoint.status == 'published',
    )
    for c, attempt, retry in checkpoints:
        if not attempt:
            overdue = c.due_at and c.due_at < utc()
            tasks.append({'type': 'checkpoint', 'id': c.id, 'section_id': c.section_id, 'title': c.title, 'reason': f'Your teacher assigned practice for {c.concept}.', 'minutes': len(c.questions)*2, 'priority': 1 if overdue else 2 if c.material_id else 4, 'due_at': c.due_at})
        elif not retry:
            missed = sum(not r['is_correct'] for r in attempt.results)
            if missed:
                tasks.append({'type': 'retry', 'id': c.id, 'section_id': c.section_id, 'title': c.title, 'reason': 'Review your explanations and try the questions you missed.', 'minutes': missed*2, 'priority': 2.5, 'due_at': None})
    tasks.sort(key=lambda t: (t['priority'], t['due_at'] or datetime.max, t['section_id'], t['id']))
    return {'tasks': tasks[:50], 'total_tasks': len(tasks), 'suggested_minutes': sum(t['minutes'] for t in tasks[:3])}


@router.get('/submissions/{submission_id}/history')
def history(submission_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(models.Submission, submission_id)
    if not row: raise HTTPException(404, 'Submission not found.')
    _accessible_section(db, row.assignment.section_id, user)
    if user.account_role == 'student' and row.student_id != user.id: raise HTTPException(404, 'Submission not found.')
    return [{'id': r.id, 'attempt_number': r.attempt_number, 'event': r.event, 'snapshot': r.snapshot, 'created_at': r.created_at} for r in db.query(models.SubmissionRevision).filter_by(submission_id=submission_id).order_by(models.SubmissionRevision.id.desc())]


@router.get('/educator/sections/{section_id}/grades.csv')
def grades_export(section_id: int, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    section = _accessible_section(db, section_id, user)
    rows = [[_display_name(s.student), a.title, s.attempt_number, s.status, s.score, a.points_possible, s.feedback] for a in section.assignments for s in a.submissions if s.status in {'submitted','graded'}]
    return csv_response('cohort-grades.csv', ['Student','Assignment','Attempt','Status','Score','Possible','Feedback'], rows)


@router.post('/educator/checkpoints/{checkpoint_id}/archive')
def archive_checkpoint(checkpoint_id: int, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    row = scoped(db, models.LearningCheckpoint, checkpoint_id, user)
    row.status = 'archived'
    db.commit()
    return {'status': 'archived'}


class ReportResolution(BaseModel):
    resolution: str = Field(min_length=10, max_length=5000)


@router.post('/educator/checkpoint-reports/{report_id}/resolve')
def resolve_checkpoint_report(report_id: int, payload: ReportResolution, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    report = db.query(models.AnswerReport).filter_by(id=report_id, resource_type='checkpoint_attempt').first()
    if not report: raise HTTPException(404, 'Report not found.')
    attempt = db.get(models.CheckpointAttempt, report.resource_id)
    if not attempt: raise HTTPException(404, 'Attempt not found.')
    checkpoint = scoped(db, models.LearningCheckpoint, attempt.checkpoint_id, user)
    report.status = 'resolved'; report.resolution = payload.resolution.strip(); report.resolved_by = user.id; report.resolved_at = utc()
    _notify(db, report.user_id, 'Checkpoint correction reviewed', payload.resolution, 'class_correction')
    db.commit()
    return {'status': 'resolved'}


class LibraryImport(BaseModel):
    source_type: str = Field(pattern='^(question_set|flashcard_set|note|document|learning_path|knowledge_map|slide_deck|study_file)$')
    source_id: str = Field(min_length=1, max_length=64)


@router.get('/educator/library')
def teacher_library(user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    """The teacher's own Question Bank sets, flashcards, notes and ContextHub documents."""
    from services import class_library_import
    return class_library_import.library(db, user)


@router.post('/educator/sections/{section_id}/library-import')
def library_import(section_id: int, payload: LibraryImport, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    """Convert one personal item into class drafts. Nothing is saved until the teacher reviews and saves."""
    from services import class_library_import
    _accessible_section(db, section_id, user)
    return class_library_import.build_drafts(db, user, payload.source_type, payload.source_id)


class MaterialGeneration(BaseModel):
    material_id: int
    kind: str = Field(pattern='^(notes|flashcards|quiz|path)$')


@router.post('/educator/sections/{section_id}/generate')
def generate_from_material(section_id: int, payload: MaterialGeneration, user=Depends(require_account_role('educator')), db: Session = Depends(get_db)):
    """Draft notes, flashcards, a quiz or a learning path from one of this class's materials. Nothing is saved."""
    from services import class_material_generation
    section = _accessible_section(db, section_id, user)
    material = db.query(models.CourseMaterial).filter(
        models.CourseMaterial.id == payload.material_id, models.CourseMaterial.course_id == section.course_id,
        models.CourseMaterial.status == 'published',
        (models.CourseMaterial.section_id.is_(None)) | (models.CourseMaterial.section_id == section.id)).first()
    if not material: raise HTTPException(404, 'Material not found in this class.')
    text = class_material_generation.material_text(db, user, section, material)
    return class_material_generation.generate(payload.kind, material.title, text)
