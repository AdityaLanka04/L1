"""Company administration and the approved learning / intervention loop."""
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Index, JSON, Float, UniqueConstraint
from database import Base
from models.institution import utc_now


class OrganizationLicense(Base):
    __tablename__ = 'organization_licenses'
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), primary_key=True)
    seat_limit = Column(Integer, nullable=False, default=25)
    plan = Column(String(30), nullable=False, default='pilot')
    # Operator-managed contract information. Never grants personal AI entitlements.
    expires_at = Column(DateTime)


class OrganizationInvite(Base):
    __tablename__ = 'organization_invites'
    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False, index=True)
    section_id = Column(Integer, ForeignKey('class_sections.id', ondelete='CASCADE'))
    email = Column(String(100), nullable=False)
    role = Column(String(20), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    status = Column(String(20), nullable=False, default='pending')
    expires_at = Column(DateTime, nullable=False)
    created_by = Column(Integer, ForeignKey('users.id'), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class OrganizationAudit(Base):
    __tablename__ = 'organization_audit'
    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    action = Column(String(80), nullable=False)
    detail = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class LearningLesson(Base):
    __tablename__ = 'learning_lessons'
    id = Column(Integer, primary_key=True)
    section_id = Column(Integer, ForeignKey('class_sections.id', ondelete='CASCADE'), nullable=False, index=True)
    title = Column(String(180), nullable=False)
    objective = Column(String(500), nullable=False)
    content = Column(Text, nullable=False)
    source_url = Column(String(500))
    position = Column(Integer, nullable=False, default=1)
    minutes = Column(Integer, nullable=False, default=10)
    status = Column(String(20), nullable=False, default='draft')
    created_by = Column(Integer, ForeignKey('users.id'), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class LessonCompletion(Base):
    __tablename__ = 'lesson_completions'
    __table_args__ = (UniqueConstraint('lesson_id', 'student_id', name='uq_lesson_completion'),)
    id = Column(Integer, primary_key=True)
    lesson_id = Column(Integer, ForeignKey('learning_lessons.id', ondelete='CASCADE'), nullable=False)
    student_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    confidence = Column(Integer, nullable=False)
    completed_at = Column(DateTime, nullable=False, default=utc_now)


class LearningCheckpoint(Base):
    __tablename__ = 'learning_checkpoints'
    __table_args__ = (Index('uq_checkpoint_launch', 'section_id', 'launch_key', unique=True),)
    id = Column(Integer, primary_key=True)
    section_id = Column(Integer, ForeignKey('class_sections.id', ondelete='CASCADE'), nullable=False, index=True)
    title = Column(String(180), nullable=False)
    concept = Column(String(120), nullable=False)
    questions = Column(JSON, nullable=False)
    material_id = Column(Integer, ForeignKey('course_materials.id', ondelete='SET NULL'))
    due_at = Column(DateTime)
    written_prompt = Column(Text)
    written_rubric = Column(Text)
    launch_key = Column(String(36))
    status = Column(String(20), nullable=False, default='draft')
    approved_by = Column(Integer, ForeignKey('users.id'))
    approved_at = Column(DateTime)
    created_by = Column(Integer, ForeignKey('users.id'), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class CheckpointAttempt(Base):
    __tablename__ = 'checkpoint_attempts'
    __table_args__ = (UniqueConstraint('checkpoint_id', 'student_id', name='uq_checkpoint_student'),)
    id = Column(Integer, primary_key=True)
    checkpoint_id = Column(Integer, ForeignKey('learning_checkpoints.id', ondelete='CASCADE'), nullable=False)
    student_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    answers = Column(JSON, nullable=False)
    confidence = Column(JSON, nullable=False)
    results = Column(JSON, nullable=False)
    score_percent = Column(Float, nullable=False)
    submitted_at = Column(DateTime, nullable=False, default=utc_now)
    written_response = Column(Text)
    estimate_job_id = Column(Integer, ForeignKey('ai_jobs.id', ondelete='SET NULL'))


class CheckpointRetry(Base):
    __tablename__ = 'checkpoint_retries'
    attempt_id = Column(Integer, ForeignKey('checkpoint_attempts.id', ondelete='CASCADE'), primary_key=True)
    results = Column(JSON, nullable=False)
    submitted_at = Column(DateTime, nullable=False, default=utc_now)


class LearningIntervention(Base):
    __tablename__ = 'learning_interventions'
    id = Column(Integer, primary_key=True)
    section_id = Column(Integer, ForeignKey('class_sections.id', ondelete='CASCADE'), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    created_by = Column(Integer, ForeignKey('users.id'), nullable=False)
    title = Column(String(180), nullable=False)
    instructions = Column(Text, nullable=False)
    evidence = Column(JSON, nullable=False)
    due_at = Column(DateTime)
    status = Column(String(20), nullable=False, default='assigned')
    student_response = Column(Text)
    review = Column(Text)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    responded_at = Column(DateTime)
    reviewed_at = Column(DateTime)


class SubmissionRevision(Base):
    __tablename__ = 'submission_revisions'
    id = Column(Integer, primary_key=True)
    submission_id = Column(Integer, ForeignKey('submissions.id', ondelete='CASCADE'), nullable=False, index=True)
    attempt_number = Column(Integer, nullable=False)
    event = Column(String(20), nullable=False)
    snapshot = Column(JSON, nullable=False)
    actor_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class ClassStudy(Base):
    """A teacher's review copy. Published quizzes use the checkpoint attempt ledger."""
    __tablename__ = 'class_studies'
    id = Column(Integer, primary_key=True)
    section_id = Column(Integer, ForeignKey('class_sections.id', ondelete='CASCADE'), nullable=False, index=True)
    created_by = Column(Integer, ForeignKey('users.id'), nullable=False)
    material_id = Column(Integer, ForeignKey('course_materials.id', ondelete='SET NULL'))
    checkpoint_id = Column(Integer, ForeignKey('learning_checkpoints.id'), unique=True)
    kind = Column(String(20), nullable=False)
    title = Column(String(180), nullable=False)
    chapter = Column(String(120), nullable=False)
    content = Column(JSON, nullable=False)
    due_at = Column(DateTime)
    revision = Column(Integer, nullable=False, default=1)
    status = Column(String(20), nullable=False, default='draft')
    published_at = Column(DateTime)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class ClassStudyProgress(Base):
    __tablename__ = 'class_study_progress'
    study_id = Column(Integer, ForeignKey('class_studies.id', ondelete='CASCADE'), primary_key=True)
    student_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    steps = Column(Integer, nullable=False, default=0)
    completed_at = Column(DateTime)


class CourseChat(Base):
    __tablename__ = 'course_chats'
    chat_id = Column(Integer, ForeignKey('chat_sessions.id', ondelete='CASCADE'), primary_key=True)
    section_id = Column(Integer, ForeignKey('class_sections.id', ondelete='CASCADE'), nullable=False)
    material_ids = Column(JSON, nullable=False)
    study_id = Column(Integer, ForeignKey('class_studies.id', ondelete='CASCADE'))


class CourseMaterialText(Base):
    __tablename__ = 'course_material_text'
    material_id = Column(Integer, ForeignKey('course_materials.id', ondelete='CASCADE'), primary_key=True)
    source_key = Column(String(64), nullable=False)
    content = Column(Text, nullable=False)
