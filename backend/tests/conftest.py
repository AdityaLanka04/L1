"""Keep the backend suite independent of developer credentials and production data."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_tests = tempfile.TemporaryDirectory(prefix="cerbyl-tests-")
# Even a shell used for development must never deliver real invitations during tests.
for name in ("SMTP_HOST", "SMTP_PASSWORD", "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET",
             "SSO_ENCRYPTION_KEY", "SSO_PREVIOUS_ENCRYPTION_KEY", "GROQ_API_KEY", "GROQ_API_KEYS",
             "GOOGLE_GENERATIVE_AI_KEY", "GOOGLE_GENERATIVE_AI_KEYS", "GEMINI_API_KEY", "GEMINI_API_KEYS",
             "OPENAI_API_KEY", "OPENAI_COMPAT_API_KEY", "CANVAS_ALLOWED_HOSTS"):
    os.environ.pop(name, None)
os.environ.update(
    CERBYL_NO_ENV_FILES="1",
    ADMIN_EMAILS="admin@example.test",
    ENVIRONMENT="test",
    DATABASE_URL=f"sqlite:///{_tests.name}/tests.db",
    SECRET_KEY="local-test-key-not-a-deployment",
)
