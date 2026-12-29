"""Attachment limits shared by AI Chat and its queued file jobs."""
import mimetypes

from fastapi import HTTPException


IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
MAX_ATTACHMENTS = 50
MAX_DOCUMENTS = 10
MAX_FILE_BYTES = 20 * 1024 * 1024


def upload_mime(content_type, filename):
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if not mime or mime == "application/octet-stream":
        mime = (mimetypes.guess_type(filename or "")[0] or "").lower()
    return "image/jpeg" if mime == "image/jpg" else mime


def validate_chat_files(files):
    if len(files) > MAX_ATTACHMENTS:
        raise HTTPException(422, f"Attach at most {MAX_ATTACHMENTS} pictures or files per message.")
    documents = 0
    for upload in files:
        if upload_mime(upload.content_type, upload.filename) not in IMAGE_TYPES:
            documents += 1
        size = getattr(upload, "size", None)
        if size is not None and (size <= 0 or size > MAX_FILE_BYTES):
            raise HTTPException(422, f"{upload.filename or 'File'} must be non-empty and at most 20 MB.")
    if documents > MAX_DOCUMENTS:
        raise HTTPException(422, f"Attach at most {MAX_DOCUMENTS} non-image documents per message.")
