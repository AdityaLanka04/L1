"""Check or re-encrypt school credentials in one transaction. Run from backend/."""
import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def rotate(db, apply=False):
    from cryptography.fernet import InvalidToken
    from services.school_sso import decrypt_secret, _configured_key
    import models
    if not os.getenv('SSO_ENCRYPTION_KEY'):
        raise ValueError('Set a dedicated SSO_ENCRYPTION_KEY first.')
    current = _configured_key('SSO_ENCRYPTION_KEY')
    count = 0
    for model, field in ((models.OrganizationSSO, 'client_secret_encrypted'),
                         (models.OrganizationLMS, 'token_encrypted'),
                         (models.TeacherLMSGrant, 'credentials')):
        for row in db.query(model).with_for_update():
            token = getattr(row, field)
            if not token:
                continue
            try:
                current.decrypt(token.encode())
            except InvalidToken:
                plain = decrypt_secret(token)
                if apply:
                    setattr(row, field, current.encrypt(plain.encode()).decode())
                count += 1
    return count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Commit the changes after all rows decrypt successfully.')
    args = parser.parse_args()
    from env_loader import load_backend_env
    load_backend_env()
    from database import SessionLocal
    with SessionLocal() as db:
        try:
            count = rotate(db, args.apply)
            if args.apply:
                db.commit()
            print(f'{count} credentials ' + ('re-encrypted.' if args.apply else 'need rotation. Dry run only.'))
        except Exception:
            db.rollback()
            sys.exit('No changes committed. Check migrations, database access and active/previous encryption keys.')
