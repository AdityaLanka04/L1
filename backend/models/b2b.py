"""Company administration and the approved learning / intervention loop."""
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Index, JSON, Float, UniqueConstraint, Boolean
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
    # How the link reached the person: 'link' (shared by hand), 'sent' or 'failed'.
    delivery = Column(String(20), nullable=False, default='link', server_default='link')
    delivered_at = Column(DateTime)
    delivery_error = Column(String(200))


class OrganizationAudit(Base):
    __tablename__ = 'organization_audit'
    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    action = Column(String(80), nullable=False)
    detail = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class OrganizationGroup(Base):
    """A grade or exam batch (Class 11, NEET) that holds several subject classes."""
    __tablename__ = 'organization_groups'
    __table_args__ = (UniqueConstraint('organization_id', 'name', name='uq_organization_group_name'),)
    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False, index=True)
    name = Column(String(80), nullable=False)
    status = Column(String(20), nullable=False, default='active')
    created_at = Column(DateTime, nullable=False, default=utc_now)


class SectionTeacher(Base):
    """A co-teacher on one class. The lead teacher stays on ClassSection.instructor_id."""
    __tablename__ = 'section_teachers'
    __table_args__ = (UniqueConstraint('section_id', 'user_id', name='uq_section_teacher'),)
    id = Column(Integer, primary_key=True)
    section_id = Column(Integer, ForeignKey('class_sections.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    created_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    created_at = Column(DateTime, nullable=False, default=utc_now)


class GroupTeacher(Base):
    """A teacher for every class in a group, including classes added to the group later."""
    __tablename__ = 'group_teachers'
    __table_args__ = (UniqueConstraint('group_id', 'user_id', name='uq_group_teacher'),)
    id = Column(Integer, primary_key=True)
    group_id = Column(Integer, ForeignKey('organization_groups.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    created_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    created_at = Column(DateTime, nullable=False, default=utc_now)


class OrganizationPayment(Base):
    """One online licence purchase. The licence changes only after Stripe confirms payment."""
    __tablename__ = 'organization_payments'
    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False, index=True)
    created_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    seats = Column(Integer, nullable=False)
    months = Column(Integer, nullable=False)
    amount_minor = Column(Integer, nullable=False)
    currency = Column(String(3), nullable=False)
    status = Column(String(20), nullable=False, default='pending')  # pending, paid, expired
    stripe_session_id = Column(String(255), unique=True)
    stripe_payment_intent = Column(String(255))
    license_expires_at = Column(DateTime)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    paid_at = Column(DateTime)


class OrganizationLMS(Base):
    """A school's connection to an external LMS (Canvas) used for grade passback."""
    __tablename__ = 'organization_lms'
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), primary_key=True)
    provider = Column(String(20), nullable=False, default='canvas')
    base_url = Column(String(300), nullable=False)
    token_encrypted = Column(Text, nullable=False)
    account_name = Column(String(200))
    updated_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)


class TeacherLMSGrant(Base):
    __tablename__ = 'teacher_lms_grants'
    organization_id = Column(Integer, ForeignKey('organization_lms.organization_id', ondelete='CASCADE'), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    credentials = Column(Text)
    expires_at = Column(DateTime)
    account_name = Column(String(200))
    state_hash = Column(String(64), unique=True)
    state_expires_at = Column(DateTime)
    state_section_id = Column(Integer, ForeignKey('class_sections.id', ondelete='SET NULL'))


class SectionLMSStudent(Base):
    __tablename__ = 'section_lms_students'
    __table_args__ = (UniqueConstraint('section_id', 'external_user_id', name='uq_section_canvas_student'),)
    section_id = Column(Integer, ForeignKey('section_lms_links.section_id', ondelete='CASCADE'), primary_key=True)
    student_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    external_user_id = Column(String(30), nullable=False)


class SectionLMSLink(Base):
    """Which LMS course a Cerbyl class sends its grades to, and the last sync outcome."""
    __tablename__ = 'section_lms_links'
    section_id = Column(Integer, ForeignKey('class_sections.id', ondelete='CASCADE'), primary_key=True)
    external_course_id = Column(String(64), nullable=False)
    external_course_name = Column(String(255))
    last_synced_at = Column(DateTime)
    last_result = Column(JSON)
    updated_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))


class AssignmentLMSLink(Base):
    """The LMS assignment that mirrors a Cerbyl assignment, so re-syncs update it instead of duplicating."""
    __tablename__ = 'assignment_lms_links'
    assignment_id = Column(Integer, ForeignKey('assignments.id', ondelete='CASCADE'), primary_key=True)
    external_course_id = Column(String(64), nullable=False)
    external_assignment_id = Column(String(64), nullable=False)


class OrganizationDomain(Base):
    """An email domain a school has claimed. SSO and directory sync only trust verified domains."""
    __tablename__ = 'organization_domains'
    __table_args__ = (UniqueConstraint('organization_id', 'domain', name='uq_organization_domain'),)
    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False, index=True)
    domain = Column(String(253), nullable=False, index=True)
    verification_token = Column(String(64), nullable=False)
    verified_at = Column(DateTime)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class OrganizationSSO(Base):
    """One OpenID Connect identity provider per school (Microsoft Entra ID, Google Workspace, Okta...)."""
    __tablename__ = 'organization_sso'
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), primary_key=True)
    provider = Column(String(30), nullable=False, default='oidc')
    issuer = Column(String(300), nullable=False)
    client_id = Column(String(255), nullable=False)
    client_secret_encrypted = Column(Text, nullable=False)
    authorization_endpoint = Column(String(500), nullable=False)
    token_endpoint = Column(String(500), nullable=False)
    jwks_uri = Column(String(500), nullable=False)
    token_auth_method = Column(String(30), nullable=False, default='client_secret_basic')
    default_role = Column(String(20), nullable=False, default='student')
    auto_provision = Column(Boolean, nullable=False, default=False)
    enforced = Column(Boolean, nullable=False, default=False)
    status = Column(String(20), nullable=False, default='draft')
    last_login_at = Column(DateTime)
    updated_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)


class OrganizationIdentity(Base):
    """Stable link between a school identity (OIDC subject or SCIM externalId) and a Cerbyl user."""
    __tablename__ = 'organization_identities'
    __table_args__ = (UniqueConstraint('organization_id', 'source', 'subject', name='uq_organization_identity'),)
    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    source = Column(String(10), nullable=False)
    subject = Column(String(255), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    last_seen_at = Column(DateTime)


class SSOLoginState(Base):
    """Single-use authorization request (state, nonce and PKCE verifier) for one sign-in attempt."""
    __tablename__ = 'sso_login_states'
    id = Column(Integer, primary_key=True)
    state_hash = Column(String(64), nullable=False, unique=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False)
    nonce = Column(String(64), nullable=False)
    code_verifier = Column(String(128), nullable=False)
    return_to = Column(String(300))
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime)


class OrganizationScimToken(Base):
    __tablename__ = 'organization_scim_tokens'
    id = Column(Integer, primary_key=True)
    organization_id = Column(Integer, ForeignKey('organizations.id', ondelete='CASCADE'), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    prefix = Column(String(16), nullable=False)
    label = Column(String(80), nullable=False)
    created_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    created_at = Column(DateTime, nullable=False, default=utc_now)
    last_used_at = Column(DateTime)
    revoked_at = Column(DateTime)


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
    use_context_hub = Column(Boolean, nullable=False, default=False, server_default='false')
    study_id = Column(Integer, ForeignKey('class_studies.id', ondelete='CASCADE'))


class CourseMaterialText(Base):
    __tablename__ = 'course_material_text'
    material_id = Column(Integer, ForeignKey('course_materials.id', ondelete='CASCADE'), primary_key=True)
    source_key = Column(String(64), nullable=False)
    content = Column(Text, nullable=False)
