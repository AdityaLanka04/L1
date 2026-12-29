"""ContextHub class copies are private and live only while the user has class access."""
import logging
import re
from sqlalchemy import event, inspect, text
from sqlalchemy.orm import Session

import models as m
from services import redis_cache
from services.storage_service import StorageService

logger = logging.getLogger(__name__)


def marker(section_id, material_id):
    # source_type is internal metadata. ContextHub's public upload API cannot set it.
    return f'class:{section_id}:{material_id}'


def legacy_origin(db, doc):
    """Only attribute older files when one class material matches uniquely."""
    source = re.fullmatch(r'/api/institution/files/sections/(\d+)/materials/(\d+)', doc.source_url or '')
    if source:
        return tuple(map(int, source.groups()))
    if doc.license != 'Class material' or not doc.source_name:
        return None
    matches = []
    code = doc.source_name.partition(' · ')[0]
    sections = db.query(m.ClassSection).join(m.Course).filter(m.Course.code == code)
    from routes.institution.materials import _file_name
    for section in sections:
        sid = section.id
        if not section or not (doc.source_name or '').startswith(section.course.code + ' · '):
            continue
        if doc.folder and doc.folder.name != f'Class · {section.course.code} · {section.name}'[:255]:
            continue
        materials = db.query(m.CourseMaterial).filter_by(course_id=section.course_id).filter(
            (m.CourseMaterial.section_id == sid) | m.CourseMaterial.section_id.is_(None))
        for material in materials:
            if material.storage_path and not doc.source_url and _file_name(material) == doc.filename:
                matches.append((sid, material.id))
            if not material.storage_path and doc.source_url and doc.source_url == (material.source_url or '')[:500]:
                matches.append((sid, material.id))
    return matches[0] if len(matches) == 1 else None


def revoke(db, section_ids, uid=None):
    if not section_ids:
        return
    if uid is not None:
        db.query(m.SectionLMSStudent).filter(m.SectionLMSStudent.section_id.in_(section_ids),
                                             m.SectionLMSStudent.student_id == uid).delete(synchronize_session=False)
    docs = db.query(m.ContextDocument).filter(m.ContextDocument.scope == 'private',
        (m.ContextDocument.source_type.like('class:%')) |
        (m.ContextDocument.source_url.like('/api/institution/files/sections/%')) |
        (m.ContextDocument.license == 'Class material'))
    if uid is not None:
        docs = docs.filter_by(user_id=uid)
    prefixes = tuple(f'class:{sid}:' for sid in section_ids)
    for doc in docs.all():
        legacy = legacy_origin(db, doc) if not doc.source_type else None
        if (doc.source_type or '').startswith(prefixes) or (legacy and legacy[0] in section_ids):
            discard(db, doc)


def prune_teachers(db, section_ids, user_ids):
    """A teacher removed from a group may still lead one of its classes."""
    from routes.institution.helpers import _active_section_ids
    db.flush()
    for uid in set(user_ids):
        missing = set(section_ids) - set(_active_section_ids(db, db.get(m.User, uid)))
        revoke(db, list(missing), uid)


def discard(db, doc):
    remove_content(db, doc.user_id, doc.doc_id, doc.storage_path)
    db.delete(doc)


def check_index_target(db, uid, doc_id, path):
    # Indexing may have finished on a worker after a roster change already
    # deleted the processing row. Clean up the late write in that case.
    from fastapi import HTTPException
    doc = db.query(m.ContextDocument.id).filter_by(user_id=uid, doc_id=doc_id).with_for_update().first()
    if not doc:
        remove_content(db, uid, doc_id, path)
        db.commit()
        raise HTTPException(404, 'The class material is no longer available.')


def remove_content(db, uid, doc_id, path):
    # The embedding table shares the application database. Remove the vectors in
    # the roster transaction, even if the embedding model is offline.
    conn = db.connection()
    if inspect(conn).has_table('embeddings'):
        key = "json_extract(metadata, '$.doc_id')" if conn.dialect.name == 'sqlite' else "metadata->>'doc_id'"
        db.execute(text("DELETE FROM embeddings WHERE collection = 'user_docs' AND user_id = :uid AND "
                        + key + " = :doc"), {'uid': str(uid), 'doc': doc_id})
    db.info.setdefault('class_cleanup', []).append((str(uid), path, doc_id))


@event.listens_for(Session, 'after_rollback')
def cancel_cleanup(db):
    if not db.in_nested_transaction():
        db.info.pop('class_cleanup', None)


@event.listens_for(Session, 'after_commit')
def cleanup(db):
    if db.in_nested_transaction():
        return
    pending = db.info.pop('class_cleanup', [])
    for uid in {row[0] for row in pending}:
        try:
            redis_cache.invalidate_user_search(uid)
        except Exception:
            logger.exception('Could not invalidate class search cache for user %s', uid)
    for _, path, doc_id in pending:
        if path:
            try:
                from routes.context import _storage_key_from_uri
                StorageService.get_storage().delete_file(_storage_key_from_uri(path))
            except Exception:
                logger.exception('Class file cleanup required for ContextHub document %s', doc_id)
