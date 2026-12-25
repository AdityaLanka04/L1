"""Authenticated study hub API. Client chapter IDs never bypass syllabus ownership."""

import io
import json
import logging
import re
from datetime import date, timedelta
from typing import Literal
from fastapi import APIRouter, Depends, UploadFile, File, Form
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, defer
from sqlalchemy import or_
import models as m
from deps import get_db, get_current_user
from services import study as s
from services import study_starter
from services.study_quality import distinct_options, key_conflict
from services.study_pdf import page_count, pdf_text, render_page, source_duration

router = APIRouter(prefix="/api/study", tags=["study"])
log = logging.getLogger(__name__)


class Context(BaseModel):
    syllabus_id: int
    subject_id: str = Field(max_length=100)
    chapter_id: str | None = Field(default=None, max_length=100)


class StudyScope(BaseModel):
    syllabus_id: int
    subject_id: str = Field(default="", max_length=100)
    chapter_id: str | None = Field(default=None, max_length=100)


class SourceIn(Context):
    document_id: str = Field(max_length=36)


class ArtifactIn(StudyScope):
    kind: Literal["note", "flashcards"]


class ProfileIn(BaseModel):
    syllabus_id: int
    exam_date: date | None = None


class CustomChapter(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    topics: list[str] = Field(default_factory=list, max_length=30)


class CustomSubject(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    chapters: list[CustomChapter] = Field(min_length=1, max_length=100)


class CustomIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    subjects: list[CustomSubject] = Field(min_length=1, max_length=20)


class StarterIn(BaseModel):
    syllabus_id: int


class ReviewIn(BaseModel):
    duration_minutes: int | None = Field(default=None, ge=5, le=300)
    questions: list[dict] = Field(min_length=1, max_length=100)


class BuildIn(BaseModel):
    syllabus_id: int
    subject_id: str
    chapter_ids: list[str] = Field(min_length=1, max_length=100)
    marks: Literal[20, 40, 80] = 20
    title: str = Field(default="", max_length=200)
    duration_minutes: int = Field(default=40, ge=5, le=300)
    mode: Literal["chapter", "weak", "unit_weighted"] = "chapter"
    ai_fill: bool = False


class AnswersIn(BaseModel):
    answers: dict[str, str]
    ai_grade: bool = False


class ResourceIn(StudyScope):
    kind: Literal["chat", "path", "note", "flashcards"]
    attempt_id: int | None = None


def sy_json(sy):
    return {
        k: getattr(sy, k)
        for k in (
            "id",
            "title",
            "board",
            "grade",
            "academic_year",
            "source_url",
        )
    } | {
        "custom": sy.user_id is not None,
        "sample_url": next(
            (
                subject.get("sample_url")
                for subject in sy.subjects
                if subject.get("sample_url")
            ),
            None,
        ),
        "subjects": [
            dict(subject, unit_weighting=s.has_unit_weighting(subject))
            for subject in sy.subjects
        ],
    }


def paper_json(p, answers=False):
    questions = []
    for row in p.questions:
        q = dict(row)
        if key_conflict(q):
            q.update(answer="", explanation="", answer_source="not_provided", key_needs_review=True)
        if not answers:
            for key in ("answer", "explanation", "answer_source"):
                q.pop(key, None)
        questions.append(q)
    return {
        "id": p.id, "syllabus_id": p.syllabus_id, "subject_id": p.subject_id,
        "title": p.title, "source": p.source, "total_marks": p.total_marks,
        "duration_minutes": p.duration_minutes, "created_at": s.iso(p.created_at),
        "questions": questions,
    }


def material_json(db, mat, full=False):
    job = db.get(m.AIJob, mat.job_id) if mat.job_id else None
    status = (
        "failed"
        if job and job.status == "failed" and mat.status == "queued"
        else mat.status
    )
    data = {
        k: getattr(mat, k)
        for k in (
            "id",
            "title",
            "kind",
            "subject_id",
            "chapter_id",
            "syllabus_id",
            "job_id",
            "paper_id",
            "filename",
        )
    }
    data.update(
        status=status, error=job.error if job and job.status == "failed" else None,
        progress=job.progress_message if job and mat.status == "queued" else None
    )
    if full:
        review = mat.review
        if mat.status == "review" and review and any(not item.get("chapter_id") for item in review):
            from services.study_import import suggest_chapters
            sy, subject, _ = s.scope(db, mat.user_id, mat.syllabus_id, mat.subject_id)
            review = suggest_chapters(review, sy, subject)
        data.update(
            review=review, text=mat.text if mat.kind == "notes" else None,
            source_pages=page_count(mat.file_data, mat.content_type) if mat.file_data else 0,
            suggested_duration=source_duration(mat.text),
        )
    return data


def enqueue(db, uid, payload):
    if (
        db.query(m.AIJob)
        .filter(
            m.AIJob.user_id == uid,
            m.AIJob.status.in_(["queued", "running", "retrying", "preparing"]),
        )
        .count()
        >= 5
    ):
        s.fail(
            "You already have five tasks processing. Wait for one to finish before adding another.",
            429,
        )
    job = m.AIJob(
        user_id=uid,
        job_type="study_workflow",
        input_json=payload,
        status="queued",
        timeout_seconds=600,
        progress_message="Waiting for study worker",
    )
    db.add(job)
    db.flush()
    return job


def deliver(db, job):
    db.commit()
    try:
        from services.ai_job_queue import enqueue_ai_job

        enqueue_ai_job(job.id)
    except Exception:
        log.warning("Study job %s saved for durable queue recovery", job.id)


@router.get("/bootstrap")
def bootstrap(db: Session = Depends(get_db), user=Depends(get_current_user)):
    s.seed_catalog(db)
    syllabuses = (
        db.query(m.StudySyllabus)
        .filter(
            or_(m.StudySyllabus.user_id == user.id, m.StudySyllabus.user_id.is_(None))
        )
        .order_by(m.StudySyllabus.id)
        .all()
    )
    profile = db.get(m.StudyProfile, user.id)
    if not profile:
        return {
            "syllabuses": [sy_json(x) for x in syllabuses],
            "active": None,
            "profile": {"syllabus_id": None, "exam_date": None, "last_chapter": None},
            "scores": {},
            "materials": [],
            "papers": [],
            "resources": [],
            "attempts": [],
        }
    sy = s.syllabus(db, profile.syllabus_id, user.id)
    materials = (
        db.query(m.StudyMaterial)
        .options(
            defer(m.StudyMaterial.file_data),
            defer(m.StudyMaterial.text),
            defer(m.StudyMaterial.review),
        )
        .filter_by(user_id=user.id, syllabus_id=sy.id)
        .order_by(m.StudyMaterial.id.desc())
        .limit(100)
        .all()
    )
    papers = (
        db.query(m.StudyPaper)
        .filter_by(user_id=user.id, syllabus_id=sy.id)
        .order_by(m.StudyPaper.id.desc())
        .limit(100)
        .all()
    )
    links = (
        db.query(m.StudyResource)
        .filter_by(user_id=user.id, syllabus_id=sy.id)
        .order_by(m.StudyResource.id.desc())
        .limit(100)
        .all()
    )
    attempts = (
        db.query(m.StudyAttempt)
        .join(m.StudyPaper)
        .filter(m.StudyAttempt.user_id == user.id, m.StudyPaper.syllabus_id == sy.id)
        .order_by(m.StudyAttempt.id.desc())
        .limit(30)
        .all()
    )
    jobs = []
    seen_tasks = set()
    for job in db.query(m.AIJob).filter_by(user_id=user.id, job_type="study_workflow").filter(
        m.AIJob.status.in_(["queued", "preparing", "running", "retrying", "failed", "completed"]),
    ).order_by(m.AIJob.id.desc()).limit(30):
        task = job.input_json or {}
        if task.get("syllabus_id") == sy.id and task.get("action") in {"build", "artifact"}:
            identity = (task.get("action"), task.get("kind"), task.get("subject_id"), task.get("chapter_id"),
                        tuple(task.get("chapter_ids") or []), task.get("marks"), task.get("mode"))
            if job.status == "failed" and identity in seen_tasks:
                continue
            seen_tasks.add(identity)
            if job.status == "completed":
                continue
            jobs.append({"id": job.id, "status": job.status, "kind": task.get("kind") or "paper",
                         "chapter_id": task.get("chapter_id"), "subject_id": task.get("subject_id"),
                         "message": job.progress_message, "error": job.error})
    linked_sources = db.query(m.StudySource, m.ContextDocument).join(
        m.ContextDocument, m.ContextDocument.id == m.StudySource.document_id,
    ).filter(m.StudySource.user_id == user.id, m.StudySource.syllabus_id == sy.id).order_by(m.StudySource.id.desc()).limit(10)
    bank_marks = {}
    for q in db.query(m.StudyQuestion).filter_by(user_id=user.id, syllabus_id=sy.id):
        key = f"{q.subject_id}:{q.chapter_id}"
        bank_marks.setdefault(key, []).append(q.content["marks"])
    return {
        "syllabuses": [sy_json(x) for x in syllabuses],
        "active": sy_json(sy),
        "starter_available": study_starter.available(sy),
        "bank_marks": bank_marks,
        "jobs": jobs,
        "sources": [{"title": doc.filename or "Study source", "status": doc.status,
                     "url": f"/contexthub/file/{doc.doc_id}", "id": link.id,
                     "subject_id": link.subject_id, "chapter_id": link.chapter_id}
                    for link, doc in linked_sources],
        "profile": {
            "syllabus_id": sy.id,
            "exam_date": profile.exam_date if profile else None,
            "last_chapter": profile.last_chapter if profile else None,
        },
        "scores": s.chapter_scores(db, user.id, sy.id),
        "materials": [material_json(db, x) for x in materials],
        "papers": [
            dict(paper_json(x), questions_count=len(x.questions), questions=[])
            for x in papers
        ],
        "resources": [
            {
                "id": x.id,
                "kind": x.kind,
                "target_id": x.target_id,
                "subject_id": x.subject_id,
                "chapter_id": x.chapter_id,
                "title": x.title,
                "created_at": s.iso(x.created_at),
                "url": resource_url(x),
            }
            for x in links
            if resource_exists(db, x)
        ],
        "attempts": [
            {"id": x.id, "paper_id": x.paper_id, "status": x.status, "result": x.result,
             "expired": x.status == "in_progress" and x.deadline <= s.now()}
            for x in attempts
        ],
    }


@router.put("/profile")
def profile_update(
    body: ProfileIn, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    s.syllabus(db, body.syllabus_id, user.id)
    row = db.get(m.StudyProfile, user.id)
    if not row:
        row = m.StudyProfile(user_id=user.id)
        db.add(row)
    if row.syllabus_id != body.syllabus_id:
        row.last_chapter = None
    row.syllabus_id = body.syllabus_id
    if "exam_date" in body.model_fields_set:
        row.exam_date = body.exam_date.isoformat() if body.exam_date else None
    db.commit()
    return {"ok": True}


@router.post("/syllabuses", status_code=201)
def custom(
    body: CustomIn, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    subjects = []
    for i, subject in enumerate(body.subjects):
        if not subject.title.strip():
            s.fail("Subject title cannot be blank")
        chapters = []
        for j, c in enumerate(subject.chapters):
            if not c.title.strip() or any(len(t) > 250 for t in c.topics):
                s.fail("Use a chapter title and topics shorter than 250 characters")
            chapters.append(
                {
                    "id": f"chapter-{j + 1}",
                    "title": c.title.strip(),
                    "topics": c.topics or [c.title.strip()],
                    "unit": subject.title.strip(),
                    "unit_marks": None,
                    "assessment_note": "Your custom syllabus.",
                }
            )
        subjects.append(
            {
                "id": f"subject-{i + 1}",
                "title": subject.title.strip(),
                "chapters": chapters,
                "source_url": None,
                "sample_url": None,
            }
        )
    if not body.title.strip():
        s.fail("Syllabus title cannot be blank")
    sy = m.StudySyllabus(
        user_id=user.id,
        title=body.title.strip(),
        board="Custom",
        grade="Custom course",
        academic_year="Custom",
        subjects=subjects,
    )
    db.add(sy)
    db.flush()
    profile = db.get(m.StudyProfile, user.id)
    if not profile:
        profile = m.StudyProfile(user_id=user.id)
        db.add(profile)
    profile.syllabus_id = sy.id
    profile.last_chapter = None
    db.commit()
    return sy_json(sy)


@router.post("/materials", status_code=202)
async def upload(
    syllabus_id: int = Form(...),
    subject_id: str = Form(...),
    chapter_id: str = Form(""),
    title: str = Form(...),
    kind: Literal["paper", "notes"] = Form("paper"),
    text: str = Form(""),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    s.scope(db, user.id, syllabus_id, subject_id, chapter_id or None)
    if kind == "notes" and not chapter_id:
        s.fail("Choose a chapter for your notes so the tutor can use them.")
    if not 1 <= len(title.strip()) <= 200 or len(text) > 120000:
        s.fail("Use a title up to 200 characters and text up to 120,000 characters")
    data = None
    mime = None
    if file:
        data = await file.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            s.fail("Files must be 8 MB or smaller", 413)
        if not data:
            s.fail("The file is empty")
        if data.startswith(b"%PDF-"):
            mime = "application/pdf"
        elif data.startswith(b"\x89PNG"):
            mime = "image/png"
        elif data.startswith(b"\xff\xd8\xff"):
            mime = "image/jpeg"
        else:
            try:
                data.decode("utf-8-sig")
            except UnicodeDecodeError:
                s.fail("Upload a PDF, PNG, JPEG, UTF-8 text or question JSON file")
            if not (file.filename or "").lower().endswith((".txt", ".json", ".md")):
                s.fail("Unsupported file type")
            mime = "text/plain"
    if not data and not text.strip():
        s.fail("Choose a file or paste text")
    mat = m.StudyMaterial(
        user_id=user.id,
        syllabus_id=syllabus_id,
        subject_id=subject_id,
        chapter_id=chapter_id or None,
        title=title.strip(),
        kind=kind,
        text=text,
        file_data=data,
        filename=(file.filename or "upload")[:200] if file else None,
        content_type=mime,
        status="queued",
    )
    db.add(mat)
    db.flush()
    job = enqueue(db, user.id, {"action": "extract", "material_id": mat.id})
    mat.job_id = job.id
    deliver(db, job)
    return material_json(db, mat)


@router.get("/materials/{mid}")
def get_material(
    mid: int, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    return material_json(db, s.owned(db, m.StudyMaterial, mid, user.id), True)


@router.get("/materials/{mid}/download")
def download(mid: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    mat = s.owned(db, m.StudyMaterial, mid, user.id)
    extension = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg"}.get(mat.content_type, "txt")
    return Response(
        mat.file_data or (mat.text or "").encode(),
        media_type=mat.content_type or "text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="material-{mid}.{extension}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/materials/{mid}/pages/{page}")
def material_page(mid: int, page: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    material = s.owned(db, m.StudyMaterial, mid, user.id)
    if not material.file_data:
        s.fail("Source page not found", 404)
    return Response(render_page(material.file_data, material.content_type, page), media_type="image/png",
                    headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


@router.post("/materials/{mid}/retry", status_code=202)
def retry_material(
    mid: int, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    mat = s.owned(db, m.StudyMaterial, mid, user.id, True)
    if material_json(db, mat)["status"] != "failed":
        s.fail("This upload is not awaiting retry", 409)
    prior = db.get(m.AIJob, mat.job_id)
    checkpoint = (prior.input_json or {}).get("extraction") if prior else None
    payload = {"action": "extract", "material_id": mid}
    if checkpoint:
        payload["extraction"] = checkpoint
    job = enqueue(db, user.id, payload)
    mat.job_id = job.id
    deliver(db, job)
    return material_json(db, mat)


@router.post("/materials/{mid}/confirm")
def confirm(
    mid: int,
    body: ReviewIn,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    mat = s.owned(db, m.StudyMaterial, mid, user.id, True)
    if mat.status == "confirmed":
        return {"paper_id": mat.paper_id}
    if mat.status != "review":
        s.fail("Extraction must finish before review", 409)
    _, subject, _ = s.scope(db, user.id, mat.syllabus_id, mat.subject_id)
    questions = s.validate_questions(
        body.questions, {c["id"] for c in subject["chapters"]}, reviewed=True
    )
    pages = page_count(mat.file_data, mat.content_type) if mat.file_data else 0
    for q in questions:
        if q["type"] == "mcq" and not distinct_options(q["options"]):
            s.fail("Multiple-choice options must represent distinct answers. Check equivalent fractions and decimals.")
        if q["requires_figure"] and (not q["source_page"] or q["source_page"] > pages):
            s.fail("Attach the original page for each question that needs a figure, or remove that question.")
        if q["source_page"] and q["source_page"] <= pages:
            q["source_material_id"] = mat.id
        else:
            q["source_page"] = None
        q["answer_source"] = "user_reviewed" if q["answer"] else "not_provided"
        fp = s.fingerprint(q)
        existing = (
            db.query(m.StudyQuestion)
            .filter_by(
                user_id=user.id,
                syllabus_id=mat.syllabus_id,
                subject_id=mat.subject_id,
                fingerprint=fp,
            )
            .first()
        )
        if not existing:
            existing = m.StudyQuestion(
                user_id=user.id,
                syllabus_id=mat.syllabus_id,
                subject_id=mat.subject_id,
                chapter_id=q["chapter_id"],
                fingerprint=fp,
                content=q,
            )
            db.add(existing)
            db.flush()
        # A reviewed correction updates the bank; older papers retain their snapshots.
        existing.content = dict(q)
        existing.chapter_id = q["chapter_id"]
        q["bank_id"] = existing.id
    marks = sum(q["marks"] for q in questions)
    paper = m.StudyPaper(
        user_id=user.id,
        syllabus_id=mat.syllabus_id,
        subject_id=mat.subject_id,
        title=mat.title,
        source="private_upload",
        questions=questions,
        total_marks=marks,
        duration_minutes=body.duration_minutes or source_duration(mat.text) or max(5, min(300, marks * 2)),
    )
    db.add(paper)
    db.flush()
    mat.review = questions
    mat.paper_id = paper.id
    mat.status = "confirmed"
    db.commit()
    return {"paper_id": paper.id}


@router.get("/questions")
def questions(
    syllabus_id: int,
    subject_id: str,
    chapter_id: str,
    kind: str = "",
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    s.scope(db, user.id, syllabus_id, subject_id, chapter_id)
    rows = (
        db.query(m.StudyQuestion)
        .filter_by(
            user_id=user.id,
            syllabus_id=syllabus_id,
            subject_id=subject_id,
            chapter_id=chapter_id,
        )
        .order_by(m.StudyQuestion.id.desc())
        .limit(500)
        .all()
    )
    return [
        dict(q.content, id=q.id) for q in rows if not kind or q.content["type"] == kind
    ]


@router.post("/papers/starter", status_code=201)
def starter(body: StarterIn, db: Session = Depends(get_db), user=Depends(get_current_user)):
    result = study_starter.open_starter(db, user.id, body.syllabus_id)
    db.commit()
    return result


@router.post("/papers/build", status_code=202)
def build(body: BuildIn, db: Session = Depends(get_db), user=Depends(get_current_user)):
    s.scope(db, user.id, body.syllabus_id, body.subject_id)
    if not body.ai_fill:
        result = s.build_paper(db, user.id, body.model_dump())
        db.commit()
        return result
    job = enqueue(db, user.id, dict(body.model_dump(), action="build"))
    deliver(db, job)
    return {"job_id": job.id}


@router.get("/jobs/{jid}")
def job_status(jid: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    job = s.owned(db, m.AIJob, jid, user.id)
    if job.job_type != "study_workflow":
        s.fail("Not found", 404)
    return {
        "id": job.id,
        "status": job.status,
        "error": job.error,
        "result": job.result_json,
        "message": job.progress_message,
    }


@router.get("/papers/{pid}")
def get_paper(
    pid: int,
    solutions: bool = False,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    return paper_json(s.owned(db, m.StudyPaper, pid, user.id), solutions)


@router.get("/papers/{pid}/pdf")
def pdf(pid: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, KeepTogether, Image
    from reportlab.lib.styles import getSampleStyleSheet
    p = s.owned(db, m.StudyPaper, pid, user.id)
    out = io.BytesIO()
    styles = getSampleStyleSheet()
    for style in styles.byName.values():
        style.fontName = "StudySans"
    story = [
        Paragraph(pdf_text(p.title), styles["Title"]),
        Paragraph(
            f"Private practice · {p.total_marks} marks · {p.duration_minutes} minutes",
            styles["Normal"],
        ),
        Spacer(1, 20),
    ]
    for i, q in enumerate(p.questions):
        question_block = [
            Paragraph(
                pdf_text(f"{i + 1}. {q['text']} [{q['marks']} marks]"), styles["BodyText"]
            )
        ]
        for j, opt in enumerate(q.get("options", [])):
            question_block.append(
                Paragraph(pdf_text(f"{chr(65 + j)}. {opt}"), styles["BodyText"])
            )
        question_block.append(Spacer(1, 22))
        story.append(KeepTogether(question_block))
        if q.get("requires_figure") and q.get("source_material_id") and q.get("source_page"):
            source = s.owned(db, m.StudyMaterial, q["source_material_id"], user.id)
            figure = Image(io.BytesIO(render_page(source.file_data, source.content_type, q["source_page"])))
            scale = min(440 / figure.imageWidth, 490 / figure.imageHeight)
            figure.drawWidth, figure.drawHeight = figure.imageWidth * scale, figure.imageHeight * scale
            story.append(KeepTogether([
                Paragraph(pdf_text(f"Question {i + 1} · original page {q['source_page']}"), styles["BodyText"]),
                figure, Spacer(1, 14),
            ]))

    def page_footer(canvas, document):
        canvas.saveState()
        canvas.setFont("StudySans", 9)
        canvas.drawRightString(
            document.pagesize[0] - document.rightMargin,
            30,
            f"Cerbyl practice · {document.page}",
        )
        canvas.restoreState()

    SimpleDocTemplate(out, title=p.title, author="Cerbyl").build(
        story, onFirstPage=page_footer, onLaterPages=page_footer
    )
    return Response(
        out.getvalue(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="cerbyl-paper-{pid}.pdf"',
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/papers/{pid}/attempts", status_code=201)
def start(pid: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    p = s.owned(db, m.StudyPaper, pid, user.id, True)
    a = (
        db.query(m.StudyAttempt)
        .filter_by(user_id=user.id, paper_id=pid, status="in_progress")
        .first()
    )
    if not a:
        a = m.StudyAttempt(
            user_id=user.id,
            paper_id=pid,
            deadline=s.now() + timedelta(minutes=p.duration_minutes),
            answers={},
        )
        db.add(a)
        db.flush()
    db.commit()
    return {"attempt_id": a.id}


def attempt_json(db, a):
    p = s.owned(db, m.StudyPaper, a.paper_id, a.user_id)
    job = db.get(m.AIJob, a.job_id) if a.job_id else None
    return {
        "id": a.id,
        "status": a.status,
        "answers": a.answers,
        "result": s.safe_result(p, a.result),
        "can_estimate": a.status == "completed" and bool((a.result or {}).get("pending_marks"))
            and any(q["type"] != "mcq" and q.get("answer") and not key_conflict(q)
                    and (a.answers or {}).get(str(i)) for i, q in enumerate(p.questions)),
        "deadline": s.iso(a.deadline),
        "server_now": s.iso(s.now()),
        "paper": paper_json(p, a.status == "completed"),
        "job_id": a.job_id,
        "grading_error": job.error if job and job.status == "failed" else None,
    }


@router.get("/attempts/{aid}")
def get_attempt(
    aid: int, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    return attempt_json(db, s.owned(db, m.StudyAttempt, aid, user.id))


def checked_answers(p, answers):
    if any(
        k not in {str(i) for i in range(len(p.questions))} or len(v) > 12000
        for k, v in answers.items()
    ):
        s.fail("Invalid answer index or answer length")
    for k, v in answers.items():
        q = p.questions[int(k)]
        if q["type"] == "mcq" and v and v not in q["options"]:
            s.fail("Choose one of the listed options")
    return answers


@router.put("/attempts/{aid}/answers")
def save_answers(
    aid: int,
    body: AnswersIn,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    a = s.owned(db, m.StudyAttempt, aid, user.id, True)
    if a.status != "in_progress" or s.now() > a.deadline:
        s.fail("The attempt is closed. Submit your saved answers.", 409)
    p = s.owned(db, m.StudyPaper, a.paper_id, user.id)
    a.answers = checked_answers(p, body.answers)
    db.commit()
    return {"saved_at": s.iso(s.now())}


@router.post("/attempts/{aid}/submit")
def submit(
    aid: int,
    body: AnswersIn,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    a = s.owned(db, m.StudyAttempt, aid, user.id, True)
    if a.status != "in_progress":
        return attempt_json(db, a)
    p = s.owned(db, m.StudyPaper, a.paper_id, user.id)
    if s.now() <= a.deadline:
        a.answers = checked_answers(p, body.answers)
    a.status = "grading"
    a.submitted_at = s.now()
    if body.ai_grade and any(
        q["type"] != "mcq" and q.get("answer") for q in p.questions
    ):
        job = enqueue(db, user.id, {"action": "grade", "attempt_id": aid})
        a.job_id = job.id
        deliver(db, job)
    else:
        s.grade_attempt(db, user.id, aid)
        db.commit()
    return attempt_json(db, a)


@router.post("/attempts/{aid}/grade", status_code=202)
def regrade(aid: int, db: Session = Depends(get_db), user=Depends(get_current_user)):
    a = s.owned(db, m.StudyAttempt, aid, user.id, True)
    job = db.get(m.AIJob, a.job_id) if a.job_id else None
    if a.status == "in_progress" or (
        a.status == "grading" and job and job.status != "failed"
    ):
        s.fail("Submit first or wait for grading", 409)
    if a.status == "completed" and not (a.result or {}).get("pending_marks"):
        return attempt_json(db, a)
    paper = s.owned(db, m.StudyPaper, a.paper_id, user.id)
    if not any(q["type"] != "mcq" and q.get("answer") and not key_conflict(q) and (a.answers or {}).get(str(i))
               for i, q in enumerate(paper.questions)):
        s.fail("No submitted written answers with a usable marking key are available for AI review.")
    a.status = "grading"
    job = enqueue(db, user.id, {"action": "grade", "attempt_id": aid})
    a.job_id = job.id
    deliver(db, job)
    return attempt_json(db, a)


def resource_exists(db, row):
    model = {
        "chat": m.ChatSession,
        "path": m.LearningPath,
        "note": m.Note,
        "flashcards": m.FlashcardSet,
        "quiz": m.QuestionSet,
        "map": m.KnowledgeRoadmap,
    }.get(row.kind)
    return bool(
        model
        and db.query(model).filter_by(id=row.target_id, user_id=row.user_id).first()
    )


def resource_url(row):
    return {
        "chat": f"/ai-chat/{row.target_id}",
        "quiz": f"/question-bank?set_id={row.target_id}",
        "map": f"/knowledge-map/{row.target_id}",
        "path": f"/learning-paths/{row.target_id}",
        "flashcards": f"/flashcards/set/{row.target_id}",
        "note": f"/notes/editor/{row.target_id}",
    }[row.kind]


@router.get("/active-context")
def active_context(db: Session = Depends(get_db), user=Depends(get_current_user)):
    profile = db.get(m.StudyProfile, user.id)
    if not profile:
        return None
    sy = s.syllabus(db, profile.syllabus_id, user.id)
    return {
        "id": sy.id,
        "title": sy.title,
        "subjects": [
            {"id": subject["id"], "title": subject["title"]} for subject in sy.subjects
        ],
    }


@router.get("/sources")
def list_sources(
    syllabus_id: int,
    subject_id: str,
    chapter_id: str = "",
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    sy, subject, chapter = s.scope(
        db, user.id, syllabus_id, subject_id, chapter_id or None
    )
    uploads = (
        db.query(m.StudyMaterial)
        .options(
            defer(m.StudyMaterial.text),
            defer(m.StudyMaterial.file_data),
            defer(m.StudyMaterial.review),
        )
        .filter_by(user_id=user.id, syllabus_id=sy.id, subject_id=subject_id)
    )
    if chapter_id:
        uploads = uploads.filter(
            or_(
                m.StudyMaterial.chapter_id == chapter_id,
                m.StudyMaterial.chapter_id.is_(None),
            )
        )
    return {
        "title": chapter["title"] if chapter else subject["title"],
        "subject": subject["title"],
        "url": workspace_url(sy.id, subject_id, chapter_id),
        "uploads": [
            {
                "id": item.id,
                "title": item.title,
                "status": item.status,
                "url": f"/study/paper/{item.paper_id}"
                if item.paper_id
                else f"/study/review/{item.id}",
            }
            for item in uploads.order_by(m.StudyMaterial.id.desc()).limit(30)
        ],
        "documents": [
            {
                "id": link.id,
                "doc_id": doc.doc_id,
                "title": doc.filename,
                "status": doc.status,
                "chapter_id": link.chapter_id,
            }
            for doc, link in s.context_documents(
                db, user.id, sy.id, subject_id, chapter_id
            )
        ],
    }


@router.post("/sources", status_code=201)
def attach_source(
    body: SourceIn, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    from sqlalchemy.exc import IntegrityError

    s.scope(db, user.id, body.syllabus_id, body.subject_id, body.chapter_id)
    doc = (
        db.query(m.ContextDocument)
        .filter_by(user_id=user.id, doc_id=body.document_id)
        .first()
    )
    if not doc:
        s.fail("Source not found", 404)
    identity = dict(
        user_id=user.id,
        syllabus_id=body.syllabus_id,
        subject_id=body.subject_id,
        chapter_id=body.chapter_id or "",
        document_id=doc.id,
    )
    link = db.query(m.StudySource).filter_by(**identity).first()
    if not link:
        try:
            with db.begin_nested():
                link = m.StudySource(**identity)
                db.add(link)
                db.flush()
        except IntegrityError:
            link = db.query(m.StudySource).filter_by(**identity).one()
    db.commit()
    return {"id": link.id}


@router.delete("/sources/{link_id}")
def detach_source(
    link_id: int, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    db.delete(s.owned(db, m.StudySource, link_id, user.id))
    db.commit()
    return {"ok": True}


@router.post("/artifacts", status_code=202)
def generate_artifact(
    body: ArtifactIn, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    s.resolve_scope(db, user.id, body.syllabus_id, body.subject_id, body.chapter_id)
    job = enqueue(db, user.id, {"action": "artifact", **body.model_dump()})
    deliver(db, job)
    return {"job_id": job.id}


def workspace_url(syllabus_id, subject_id="", chapter_id=""):
    path = "/study/subjects"
    if subject_id:
        path += "/" + subject_id
    if chapter_id:
        path += "/" + chapter_id
    return f"{path}?syllabus={syllabus_id}"


@router.get("/weak-areas")
def workspace_weak_areas(db: Session = Depends(get_db), user=Depends(get_current_user)):
    profile = db.get(m.StudyProfile, user.id)
    if not profile:
        return []
    sy = s.syllabus(db, profile.syllabus_id, user.id)
    scores = s.chapter_scores(db, user.id, sy.id)
    rows = []
    for subject in sy.subjects:
        for chapter in subject["chapters"]:
            score = scores.get(f"{subject['id']}:{chapter['id']}", {}).get("percent")
            if score is not None and score < 70:
                rows.append(
                    {
                        "subject": subject["title"],
                        "chapter": chapter["title"],
                        "percent": score,
                        "evidence": scores[f"{subject['id']}:{chapter['id']}"],
                        "url": workspace_url(sy.id, subject["id"], chapter["id"]),
                    }
                )
    return sorted(rows, key=lambda row: row["percent"])


@router.post("/resources", status_code=201)
def create_resource(
    body: ResourceIn, db: Session = Depends(get_db), user=Depends(get_current_user)
):
    sy, subject, chapter = s.resolve_scope(
        db, user.id, body.syllabus_id, body.subject_id, body.chapter_id
    )
    if not chapter and (body.kind != "chat" or body.attempt_id):
        s.fail("Choose a chapter")
    attempt = None
    mistakes = []
    if body.attempt_id:
        attempt = s.owned(db, m.StudyAttempt, body.attempt_id, user.id)
        p = s.owned(db, m.StudyPaper, attempt.paper_id, user.id)
        if (
            p.syllabus_id != sy.id
            or p.subject_id != subject["id"]
            or attempt.status != "completed"
        ):
            s.fail("Choose a completed attempt in this subject")
        mistakes = [
            p.questions[r["index"]]
            for r in attempt.result["rows"]
            if r["chapter_id"] == chapter["id"]
            and r["earned"] is not None
            and r["earned"] < r["marks"]
            and p.questions[r["index"]].get("answer")
            and not key_conflict(p.questions[r["index"]])
        ]
    profile = db.get(m.StudyProfile, user.id)
    if not profile:
        profile = m.StudyProfile(user_id=user.id, syllabus_id=sy.id)
        db.add(profile)
    profile.syllabus_id = sy.id
    if chapter:
        profile.last_chapter = subject["id"] + "/" + chapter["id"]
    existing = (
        db.query(m.StudyResource)
        .filter_by(
            user_id=user.id,
            syllabus_id=sy.id,
            subject_id=body.subject_id,
            chapter_id=body.chapter_id or "",
            kind=body.kind,
            attempt_id=body.attempt_id,
        )
        .first()
    )
    if existing and resource_exists(db, existing):
        db.commit()
        return {"url": resource_url(existing), "target_id": existing.target_id}
    if existing:
        db.delete(existing)
        db.flush()
    title = chapter["title"] if chapter else subject["title"] if subject else sy.title
    if body.kind == "chat":
        chat_title = f"{subject['title']} · {title}" if chapter else title
        obj = m.ChatSession(user_id=user.id, title=chat_title)
        db.add(obj)
        db.flush()
        target = str(obj.id)
    elif body.kind == "flashcards":
        if not mistakes:
            s.fail("No graded mistakes with answers in this chapter yet")
        obj = m.FlashcardSet(
            user_id=user.id,
            title=f"Revisit · {title}",
            description="From your reviewed practice answers",
            source_type="study_hub",
            is_public=False,
        )
        db.add(obj)
        db.flush()
        for q in mistakes:
            db.add(
                m.Flashcard(
                    set_id=obj.id,
                    question=q["text"],
                    answer=q["answer"] + "\n" + q.get("explanation", ""),
                    category=title[:50],
                    marked_for_review=True,
                )
            )
        target = str(obj.id)
    elif body.kind == "note":
        obj = m.Note(
            user_id=user.id,
            title=title,
            content=f"# {title}\n\n## What I need to understand\n"
            + "\n".join("- " + t for t in chapter["topics"]),
            is_public=False,
        )
        db.add(obj)
        db.flush()
        target = str(obj.id)
    else:
        topics = chapter["topics"][:8]
        obj = m.LearningPath(
            user_id=user.id,
            title=f"{title} · Study path",
            topic_prompt=f"{sy.title} / {subject['title']} / {title}. Focus on "
            + ", ".join(topics)
            + ". Revisit mistakes: "
            + json.dumps([q["text"] for q in mistakes]),
            description="A chapter-based plan. Open each step to generate its lesson with your AI allowance.",
            difficulty="beginner",
            total_nodes=len(topics),
            estimated_hours=len(topics) * 0.5,
        )
        db.add(obj)
        db.flush()
        for i, topic in enumerate(topics):
            node = m.LearningPathNode(
                path_id=obj.id,
                order_index=i,
                title=topic,
                description=f"Study {topic} in {subject['title']}.",
                objectives=[f"Explain and apply {topic}"],
                keywords=[topic, title],
                estimated_minutes=30,
                content_plan={
                    "focus": topic,
                    "chapter": title,
                    "mistakes": [q["text"] for q in mistakes],
                },
            )
            db.add(node)
            db.flush()
            db.add(
                m.LearningNodeProgress(
                    node_id=node.id,
                    user_id=user.id,
                    status="unlocked" if i == 0 else "locked",
                    difficulty_view="beginner",
                )
            )
        db.add(m.LearningPathProgress(path_id=obj.id, user_id=user.id))
        target = obj.id
    row = m.StudyResource(
        user_id=user.id,
        syllabus_id=sy.id,
        subject_id=body.subject_id,
        chapter_id=body.chapter_id or "",
        kind=body.kind,
        target_id=target,
        title=title,
        attempt_id=body.attempt_id,
    )
    db.add(row)
    db.commit()
    return {"url": resource_url(row), "target_id": target}


@router.get("/context/{kind}/{target_id}")
def get_resource_context(
    kind: str,
    target_id: str,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    if kind == "chat" and not target_id.isdigit():
        chat = (
            db.query(m.ChatSession)
            .filter_by(user_id=user.id, public_token=target_id)
            .first()
        )
        if not chat:
            return None
        target_id = str(chat.id)
    row = (
        db.query(m.StudyResource)
        .filter_by(user_id=user.id, kind=kind, target_id=target_id)
        .first()
    )
    if not row:
        return None
    sy, subject, chapter = s.resolve_scope(
        db, user.id, row.syllabus_id, row.subject_id, row.chapter_id
    )
    return {
        "syllabus": sy.title,
        "subject": subject["title"] if subject else None,
        "chapter": chapter["title"] if chapter else None,
        "url": workspace_url(sy.id, row.subject_id, row.chapter_id),
    }
