"""Question "PDF" export returns a real PDF, not an HTML file labelled as one."""
import base64
import json
import sys
from types import ModuleType

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

pytest.importorskip("reportlab")
if "groq" not in sys.modules:
    try:
        import groq  # noqa: F401
    except ImportError:  # The export never calls Groq; the minimal CI environment doesn't install it.
        stub = ModuleType("groq")
        stub.Groq = lambda **kwargs: None
        sys.modules["groq"] = stub

import models  # noqa: E402
from services.import_export_service import ImportExportService  # noqa: E402


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    models.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    owner = models.User(username="owner", email="owner@example.test")
    other = models.User(username="other", email="other@example.test")
    session.add_all([owner, other])
    session.flush()
    sets = []
    for user, title in ((owner, "Inequalities"), (owner, "Fractions"), (other, "Private set")):
        qset = models.QuestionSet(user_id=user.id, title=title)
        session.add(qset)
        session.flush()
        session.add(models.Question(
            question_set_id=qset.id, question_text=f"In {title}, is x < 5 when x = 3?",
            question_type="multiple_choice", difficulty="easy", topic=None,
            correct_answer="A", options=json.dumps(["A) Yes", "B) No"]),
            explanation="3 is less than 5.", order_index=0,
        ))
        sets.append(qset)
    session.commit()
    yield session, owner, sets
    session.close()
    engine.dispose()


def test_export_returns_a_real_pdf_for_several_sets(db):
    session, owner, sets = db

    result = ImportExportService(session).export_questions_to_pdf([s.id for s in sets], owner.id)

    assert result["success"] is True, result
    assert result["encoding"] == "base64"
    assert result["mime_type"] == "application/pdf"
    assert result["filename"].endswith(".pdf")
    assert base64.b64decode(result["content"]).startswith(b"%PDF")
    # Only the owner's two sets are included.
    assert result["question_count"] == 2


def test_export_does_not_write_display_topics_back(db):
    session, owner, sets = db

    ImportExportService(session).export_questions_to_pdf([sets[0].id, sets[1].id], owner.id)
    session.commit()
    session.expire_all()

    assert all(q.topic is None for q in session.query(models.Question).all())


def test_export_of_someone_elses_set_fails(db):
    session, owner, sets = db

    result = ImportExportService(session).export_questions_to_pdf([sets[2].id], owner.id)

    assert result == {"success": False, "error": "No question sets found"}
