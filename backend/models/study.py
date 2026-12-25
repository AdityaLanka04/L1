"""Private syllabus context shared by papers and the existing learning tools."""

from datetime import datetime, timezone
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    DateTime,
    ForeignKey,
    JSON,
    LargeBinary,
    UniqueConstraint,
)
from database import Base


def now():
    return datetime.now(timezone.utc)


class StudySyllabus(Base):
    __tablename__ = "study_syllabuses"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True, nullable=True)
    slug = Column(String(120), unique=True)
    title = Column(String(200), nullable=False)
    board = Column(String(80), nullable=False)
    grade = Column(String(80), nullable=False)
    academic_year = Column(String(40), nullable=False)
    subjects = Column(JSON, nullable=False)
    source_url = Column(String(500))


class StudyProfile(Base):
    __tablename__ = "study_profiles"
    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    syllabus_id = Column(Integer, ForeignKey("study_syllabuses.id"), nullable=False)
    exam_date = Column(String(10))
    last_chapter = Column(String(100))


class StudyMaterial(Base):
    __tablename__ = "study_materials"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    syllabus_id = Column(Integer, ForeignKey("study_syllabuses.id"), nullable=False)
    subject_id = Column(String(100), nullable=False)
    chapter_id = Column(String(100))
    title = Column(String(200), nullable=False)
    kind = Column(String(20), nullable=False)
    filename = Column(String(200))
    content_type = Column(String(100))
    # Small bounded private source objects: never mounted by StaticFiles or given a public URL.
    file_data = Column(LargeBinary)
    text = Column(Text)
    status = Column(String(30), nullable=False, default="queued")
    review = Column(JSON)
    job_id = Column(Integer, ForeignKey("ai_jobs.id"))
    paper_id = Column(Integer)
    created_at = Column(DateTime, default=now)


class StudyQuestion(Base):
    __tablename__ = "study_questions"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "syllabus_id",
            "subject_id",
            "fingerprint",
            name="uq_study_question_owner",
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    syllabus_id = Column(Integer, ForeignKey("study_syllabuses.id"), nullable=False)
    subject_id = Column(String(100), nullable=False)
    chapter_id = Column(String(100), nullable=False)
    fingerprint = Column(String(64), nullable=False)
    content = Column(JSON, nullable=False)


class StudyPaper(Base):
    __tablename__ = "study_papers"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    syllabus_id = Column(Integer, ForeignKey("study_syllabuses.id"), nullable=False)
    subject_id = Column(String(100), nullable=False)
    title = Column(String(200), nullable=False)
    source = Column(String(40), nullable=False)
    questions = Column(JSON, nullable=False)
    total_marks = Column(Integer, nullable=False)
    duration_minutes = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=now)


class StudyAttempt(Base):
    __tablename__ = "study_attempts"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    paper_id = Column(Integer, ForeignKey("study_papers.id"), nullable=False)
    status = Column(String(30), nullable=False, default="in_progress")
    answers = Column(JSON, nullable=False, default=dict)
    result = Column(JSON)
    started_at = Column(DateTime, default=now, nullable=False)
    deadline = Column(DateTime, nullable=False)
    submitted_at = Column(DateTime)
    job_id = Column(Integer, ForeignKey("ai_jobs.id"))


class StudyResource(Base):
    __tablename__ = "study_resources"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "kind", "target_id", name="uq_study_resource_target"
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    syllabus_id = Column(Integer, ForeignKey("study_syllabuses.id"), nullable=False)
    subject_id = Column(String(100), nullable=False)
    chapter_id = Column(String(100), nullable=False)
    kind = Column(String(30), nullable=False)
    target_id = Column(String(80), nullable=False)
    title = Column(String(200), nullable=False)
    attempt_id = Column(Integer, ForeignKey("study_attempts.id"))
    created_at = Column(DateTime, default=now)


class StudySource(Base):
    """An existing ContextHub document attached to a subject or chapter."""

    __tablename__ = "study_sources"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "syllabus_id",
            "subject_id",
            "chapter_id",
            "document_id",
            name="uq_study_source_scope",
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    syllabus_id = Column(Integer, ForeignKey("study_syllabuses.id"), nullable=False)
    subject_id = Column(String(100), nullable=False)
    chapter_id = Column(String(100), nullable=False, default="")
    document_id = Column(
        Integer,
        ForeignKey("context_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
