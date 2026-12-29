import re
import uuid

from io import BytesIO
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile, status
from starlette.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

import models
from database import get_db
from deps import get_current_user
from services import class_copies
from services.access_control import require_account_role
from services.storage_service import StorageService

from .helpers import _accessible_section, _display_name, _file_section, _notify_section_students, _record_activity, _safe_filename
from .schemas import CourseMaterialCreate

router = APIRouter()


@router.post(
    "/educator/sections/{section_id}/materials",
    status_code=status.HTTP_201_CREATED,
)
def create_course_material(
    section_id: int,
    payload: CourseMaterialCreate,
    current_user: models.User = Depends(require_account_role("educator")),
    db: Session = Depends(get_db),
):
    section = _accessible_section(db, section_id, current_user)
    material = models.CourseMaterial(
        course_id=section.course_id,
        section_id=section.id,
        title=payload.title.strip(),
        material_type=payload.material_type.strip().lower(),
        source_url=str(payload.source_url) if payload.source_url else None,
        created_by=current_user.id,
    )
    db.add(material)
    db.flush()
    _record_activity(
        db,
        section_id=section.id,
        actor_id=current_user.id,
        event_type="material_published",
        entity_type="course_material",
        entity_id=material.id,
        title=material.title,
        detail="A new course resource is available.",
        visible_to_students=True,
    )
    _notify_section_students(
        db,
        section,
        f"New class material · {material.title}",
        f"{section.course.code} has a new {material.material_type}.",
        "class_material",
        action_url=f"/student/library?section={section.id}", source_id=material.id,
    )
    db.commit()
    db.refresh(material)
    return {
        "id": material.id,
        "title": material.title,
        "material_type": material.material_type,
        "source_url": material.source_url,
        "created_at": material.created_at,
    }


@router.post("/educator/sections/{section_id}/materials/upload")
async def upload_course_material(
    section_id: int,
    request: Request,
    title: str = Form(...),
    file: UploadFile = File(...),
    current_user: models.User = Depends(require_account_role("educator")),
    db: Session = Depends(get_db),
):
    section = _accessible_section(db, section_id, current_user)
    clean_title = title.strip()
    if len(clean_title) < 3 or len(clean_title) > 180:
        raise HTTPException(status_code=422, detail="Material title must be 3–180 characters.")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Choose a non-empty file.")
    if len(raw) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Materials must be 50 MB or smaller.")
    safe_name = _safe_filename(file.filename)
    storage_path = f"classroom/materials/{section.course_id}/{uuid.uuid4()}_{safe_name}"
    StorageService.get_storage().upload_bytes(raw, storage_path, file.content_type)
    material = models.CourseMaterial(
        course_id=section.course_id,
        section_id=section.id,
        title=clean_title,
        material_type="document",
        status="published",
        storage_path=storage_path,
        original_filename=safe_name,
        content_type=(file.content_type or "application/octet-stream")[:120],
        file_size=len(raw),
        created_by=current_user.id,
    )
    db.add(material)
    db.flush()
    material.source_url = str(request.url_for("download_course_material", section_id=section.id, material_id=material.id))
    _notify_section_students(db, section, f"New class material · {material.title}", f"{section.course.code} has a new file.", "class_material", action_url=f"/student/library?section={section.id}", source_id=material.id)
    db.commit()
    return {"id": material.id, "title": material.title, "source_url": material.source_url, "file_size": material.file_size}


@router.post("/sections/{section_id}/materials/{material_id}/context")
async def copy_to_context(
    section_id: int, material_id: int, background_tasks: BackgroundTasks,
    user: models.User = Depends(require_account_role("student")), db: Session = Depends(get_db),
):
    from routes.context import upload_document
    from .learning import section_sources

    section = _accessible_section(db, section_id, user)
    material = section_sources(db, section).filter_by(id=material_id).first()
    if not material or not material.storage_path:
        raise HTTPException(404, "This class file is unavailable.")
    source = f"/api/institution/files/sections/{section_id}/materials/{material_id}"
    existing = db.query(models.ContextDocument).filter_by(
        user_id=user.id, source_url=source, status="ready", scope="private"
    ).first()
    if existing:
        return {"doc_id": existing.doc_id}
    storage = StorageService.get_storage()
    raw = await run_in_threadpool(storage.download_bytes, material.storage_path)
    # A student may already have uploaded the same handout manually. Match
    # the bytes before reusing it, since a teacher can reuse a filename.
    prior = db.query(models.ContextDocument).filter(
        models.ContextDocument.user_id == user.id,
        models.ContextDocument.scope == "private",
        models.ContextDocument.source_type.is_(None),
        func.coalesce(models.ContextDocument.license, "") != "Class material",
        ~func.coalesce(models.ContextDocument.source_url, "").like("/api/institution/files/sections/%"),
        models.ContextDocument.status == "ready",
        func.lower(models.ContextDocument.filename) == material.original_filename.lower(),
    ).first()
    if prior and prior.storage_path:
        original = await run_in_threadpool(storage.download_bytes, prior.storage_path)
        if original == raw:
            return {"doc_id": prior.doc_id}
    file = UploadFile(filename=material.original_filename, file=BytesIO(raw))
    result = await upload_document(
        background_tasks=background_tasks, file=file, subject="", grade_level="", scope="private",
        folder_id=None, source_url=source, source_name=material.title, license="",
        db=db, current_user=user,
    )
    _finish_copy(db, user, section_id, material_id, result["doc_id"])
    return result


@router.get("/files/sections/{section_id}/materials/{material_id}", name="download_course_material")
def download_course_material(
    section_id: int,
    material_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    section = _file_section(db, section_id, current_user)
    material = db.query(models.CourseMaterial).filter(
        models.CourseMaterial.id == material_id,
        models.CourseMaterial.status == "published",
        models.CourseMaterial.course_id == section.course_id,
        (models.CourseMaterial.section_id.is_(None))
        | (models.CourseMaterial.section_id == section.id),
    ).first()
    if not material or not material.storage_path:
        raise HTTPException(status_code=404, detail="Material file not found.")
    storage = StorageService.get_storage()
    if getattr(storage, "storage_type", "local") != "local":
        return RedirectResponse(storage.get_private_file_url(material.storage_path))
    return Response(
        storage.download_bytes(material.storage_path),
        media_type=material.content_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{material.original_filename or "material"}"'},
    )


CONTEXTHUB_FILE_TYPES = (".pdf", ".docx", ".pptx", ".txt", ".md", ".png", ".jpg", ".jpeg", ".webp")


def contexthub_ready(material) -> bool:
    """Whether a class material can be copied into a personal ContextHub library."""
    if material.storage_path:
        return (material.original_filename or "").lower().endswith(CONTEXTHUB_FILE_TYPES)
    return bool(material.source_url)


def _file_name(material) -> str:
    original = material.original_filename or "material"
    extension = "." + original.rsplit(".", 1)[-1].lower()
    base = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|]+', " ", material.title)).strip()[:150] or "Class material"
    return base if base.lower().endswith(extension) else base + extension


def _existing_copy(db, user, section, material):
    return db.query(models.ContextDocument).filter_by(
        user_id=user.id, status="ready", scope="private",
        source_type=class_copies.marker(section.id, material.id),
    ).first()


def _finish_copy(db, user, sid, mid, doc_id):
    # The student could have left during a download or OCR.
    doc = db.query(models.ContextDocument).filter_by(user_id=user.id, doc_id=doc_id).first()
    if not doc:
        raise HTTPException(404, "Class copy unavailable.")
    try:
        _accessible_section(db, sid, user)
    except HTTPException:
        class_copies.discard(db, doc)
        db.commit()
        raise
    doc.source_type = class_copies.marker(sid, mid)
    db.commit()


def copy_material(db, user, section, material, folder=None) -> dict:
    from routes.context import _download_url, _is_safe_url, ingest_context_document, name_for_download
    if not contexthub_ready(material):
        raise HTTPException(status_code=422, detail="This file type can't be added to ContextHub. Download it instead.")
    if _existing_copy(db, user, section, material):
        raise HTTPException(409, "This class material is already in ContextHub.")
    teacher = _display_name(section.instructor) if section.instructor else "your teacher"
    source_name = f"{section.course.code} · {teacher}"
    if material.storage_path:
        filename = _file_name(material)
        try:
            file_bytes = StorageService.get_storage().download_bytes(material.storage_path)
        except Exception:
            raise HTTPException(status_code=404, detail="The class file could not be read. Ask your teacher to upload it again.")
        source_url, content_type = "", material.content_type or ""
    else:
        source_url = material.source_url.strip()
        if not _is_safe_url(source_url):
            raise HTTPException(status_code=422, detail="This link can't be imported. Open it instead.")
        file_bytes, content_type, hint = _download_url(source_url)
        filename = name_for_download(source_url, file_bytes, content_type, hint, fallback_title=material.title)
    sid, mid = section.id, material.id
    if db.query(models.ContextDocument).filter(
        models.ContextDocument.user_id == user.id,
        func.lower(models.ContextDocument.filename) == filename.lower(),
        models.ContextDocument.status.in_(("processing", "ready")),
    ).first():
        stem, _, extension = filename.rpartition(".")
        filename = f"{stem[:180]} (class {sid}-{mid}).{extension}"
    result = ingest_context_document(
        db, user, file_bytes=file_bytes, filename=filename, content_type=content_type,
        source_url=source_url, source_name=source_name, license="Class material", folder=folder,
        source_type=class_copies.marker(sid, mid),
    )
    _finish_copy(db, user, sid, mid, result["doc_id"])
    return {"doc_id": result["doc_id"], "filename": result["filename"], "chunk_count": result["chunk_count"], "subject": result.get("subject", "")}


def _published_materials(db, section):
    return db.query(models.CourseMaterial).filter(
        models.CourseMaterial.course_id == section.course_id,
        models.CourseMaterial.status == "published",
        (models.CourseMaterial.section_id.is_(None)) | (models.CourseMaterial.section_id == section.id),
    )


@router.post("/sections/{section_id}/materials/{material_id}/contexthub", status_code=status.HTTP_201_CREATED)
def save_material_to_contexthub(
    section_id: int,
    material_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Copy a class file or link into the caller's own ContextHub library so every personal
    AI tool can use it. The class copy is untouched; the personal copy is private."""
    section = _accessible_section(db, section_id, current_user)
    material = _published_materials(db, section).filter(models.CourseMaterial.id == material_id).first()
    if not material:
        raise HTTPException(status_code=404, detail="Material not found.")
    return copy_material(db, current_user, section, material)


CLASS_SOURCE_LIMIT = 12


@router.post("/sections/{section_id}/class-sources")
def sync_class_sources(
    section_id: int,
    manifest: bool = False,
    material_id: int | None = None,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Make sure the class's readable materials are in the caller's ContextHub, in a folder for
    the class, and return their document ids so personal tools can attach them automatically.
    Materials already copied are reused; only new ones are imported."""
    section = _accessible_section(db, section_id, current_user)
    materials = [m for m in _published_materials(db, section).order_by(models.CourseMaterial.created_at.desc()).limit(50) if contexthub_ready(m)][:CLASS_SOURCE_LIMIT]
    if material_id is not None:
        materials = [m for m in materials if m.id == material_id]
        if not materials:
            raise HTTPException(404, "This class source is no longer available.")
    if manifest:
        ready, pending = [], []
        for material in materials:
            doc = _existing_copy(db, current_user, section, material)
            if doc:
                ready.append(doc.doc_id)
            else:
                pending.append(material.id)
        return {"doc_ids": ready, "pending": pending}
    folder_name = f"Class · {section.course.code} · {section.name}"[:255]
    folder = db.query(models.ContextFolder).filter_by(user_id=current_user.id, name=folder_name).first()
    if materials and not folder:
        folder = models.ContextFolder(user_id=current_user.id, name=folder_name)
        db.add(folder); db.commit(); db.refresh(folder)
    doc_ids, added, skipped = [], 0, []
    for material in materials:
        existing = _existing_copy(db, current_user, section, material)
        if existing:
            doc_ids.append(existing.doc_id)
            continue
        try:
            doc_ids.append(copy_material(db, current_user, section, material, folder)["doc_id"])
            added += 1
        except HTTPException as exc:
            if exc.status_code == 409:
                existing = _existing_copy(db, current_user, section, material)
                if existing:
                    doc_ids.append(existing.doc_id)
                    continue
            skipped.append({"title": material.title, "reason": exc.detail if isinstance(exc.detail, str) else "Could not be imported."})
    return {"doc_ids": doc_ids, "added": added, "skipped": skipped, "folder_id": folder.id if folder else None, "folder_name": folder_name}
