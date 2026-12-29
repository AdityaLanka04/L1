"""Identify and remove old ContextHub class imports after enrolment ends."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def reconcile(db, apply=False):
    import models as m
    from routes.institution.helpers import _active_section_ids
    from services.class_copies import discard, legacy_origin, marker

    counts = {'retained': 0, 'revoked': 0, 'ambiguous': 0}
    docs = db.query(m.ContextDocument).filter_by(scope='private', source_type=None, status='ready').filter(
        (m.ContextDocument.license == 'Class material') |
        m.ContextDocument.source_url.like('/api/institution/files/sections/%'))
    for doc in docs:
        origin = legacy_origin(db, doc)
        if not origin:
            counts['ambiguous'] += 1
            continue
        user = db.get(m.User, doc.user_id)
        if user and origin[0] in _active_section_ids(db, user):
            counts['retained'] += 1
            if apply:
                doc.source_type = marker(*origin)
        else:
            counts['revoked'] += 1
            if apply:
                discard(db, doc)
    return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Tag active imports and remove confirmed former-class imports.')
    args = parser.parse_args()
    from env_loader import load_backend_env
    load_backend_env()
    from database import SessionLocal
    with SessionLocal() as db:
        result = reconcile(db, args.apply)
        if args.apply:
            db.commit()
        print('Applied' if args.apply else 'Dry run only', result)
