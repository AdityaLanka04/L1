"""Conversion dialog settings reach the backend, and conversions stay within the user's own data."""
import asyncio
import json
import sys
from types import ModuleType, SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

if "groq" not in sys.modules:
    try:
        import groq  # noqa: F401
    except ImportError:  # The minimal CI environment doesn't install the Groq SDK.
        stub = ModuleType("groq")
        stub.Groq = lambda **kwargs: None
        sys.modules["groq"] = stub

import models  # noqa: E402
from services import import_export_service as ies  # noqa: E402
from services.conversion_options import (  # noqa: E402
    clamp_count, generation_rules, normalize_depth, normalize_difficulty, normalize_note_format,
)


def test_settings_are_normalised():
    assert normalize_difficulty("HARD") == "hard"
    assert normalize_difficulty("advanced") == "hard"
    assert normalize_difficulty("nonsense") == "medium"
    assert normalize_depth("deep") == "deep"
    assert normalize_depth("very deep") is None
    assert normalize_note_format("study_guide") == "structured"
    assert normalize_note_format("qa") == "qa"
    assert normalize_note_format(None) == "structured"
    assert clamp_count("500", 10) == 50
    assert clamp_count("0", 10) == 1
    assert clamp_count("abc", 10) == 10
    assert clamp_count(None, None) is None
    rules = generation_rules("hard", "deep")
    assert "Hard:" in rules and "Depth: deep" in rules


class FakeGroq:
    def __init__(self, reply):
        self.prompts = []
        self.reply = reply
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.prompts.append(kwargs["messages"][0]["content"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.reply)))])


@pytest.fixture
def env(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    models.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    me = models.User(username="me", email="me@example.test")
    them = models.User(username="them", email="them@example.test")
    db.add_all([me, them])
    db.flush()

    def question_set(owner, title, count):
        qset = models.QuestionSet(user_id=owner.id, title=title)
        db.add(qset)
        db.flush()
        for i in range(count):
            db.add(models.Question(
                question_set_id=qset.id, question_text=f"{title} question {i} <b>?</b>",
                question_type="multiple_choice", correct_answer="A",
                options=json.dumps([f"A) right {i}", f"B) wrong {i}"]),
                explanation=f"Because {i}.", order_index=i,
            ))
        return qset

    mine = question_set(me, "Mine", 3)
    theirs = question_set(them, "Theirs", 2)
    fset = models.FlashcardSet(user_id=me.id, title="Cards")
    db.add(fset)
    db.flush()
    for i in range(30):
        db.add(models.Flashcard(set_id=fset.id, question=f"Card {i:02d}", answer=f"Answer {i}"))
    db.commit()

    service = ies.ImportExportService(db)
    monkeypatch.setattr(service, "_log_groq_usage", lambda *a, **k: None)
    yield SimpleNamespace(db=db, me=me, mine=mine, theirs=theirs, fset=fset, service=service,
                          monkeypatch=monkeypatch)
    db.close()
    engine.dispose()


def run(coro):
    return asyncio.run(coro)


def test_questions_to_flashcards_ignores_sets_the_user_does_not_own(env):
    result = run(env.service.questions_to_flashcards([env.mine.id, env.theirs.id], env.me.id))

    assert result["success"] is True
    cards = env.db.query(models.Flashcard).filter_by(set_id=result["set_id"]).all()
    assert len(cards) == 3
    assert all("Theirs" not in card.question for card in cards)


def test_questions_to_flashcards_honours_the_card_count(env):
    result = run(env.service.questions_to_flashcards([env.mine.id], env.me.id, card_count=2))

    assert result["card_count"] == 2


@pytest.mark.parametrize("note_format, marker", [
    ("structured", "<h3>Question 1</h3>"),
    ("qa", "<strong>Q1:</strong>"),
    ("summary", "<ul>"),
])
def test_questions_to_notes_uses_the_chosen_format(env, note_format, marker):
    result = run(env.service.questions_to_notes([env.mine.id], env.me.id, format_style=note_format))

    note = env.db.get(models.Note, result["note_id"])
    assert marker in note.content
    assert "right 0" in note.content
    # User text is escaped, so stored question markup can't inject HTML into the note.
    assert "&lt;b&gt;?&lt;/b&gt;" in note.content and "<b>?</b>" not in note.content


def test_flashcards_to_questions_uses_every_card_count_and_difficulty(env):
    fake = FakeGroq([{"question": "Q?", "options": ["A) x", "B) y", "C) z", "D) w"],
                      "correct_answer": "A", "explanation": "x"}])
    env.monkeypatch.setattr(ies, "groq_client", fake)

    result = run(env.service.flashcards_to_questions([env.fset.id], env.me.id, question_count=12, difficulty="hard"))

    assert result["success"] is True, result
    prompt = fake.prompts[0]
    assert "into 12 multiple-choice questions" in prompt
    assert "Hard:" in prompt
    assert "Card 29" in prompt  # Previously only the first 20 cards were sent.
    assert result["source_coverage"]["truncated"] is False


def test_notes_and_playlist_prompts_include_depth(env):
    note = models.Note(user_id=env.me.id, title="Cells", content="Mitochondria make ATP.")
    env.db.add(note)
    env.db.commit()
    fake = FakeGroq([{"question": "What makes ATP?", "answer": "Mitochondria"}])
    env.monkeypatch.setattr(ies, "groq_client", fake)

    run(env.service.notes_to_flashcards([note.id], env.me.id, card_count=5, difficulty="easy", depth_level="deep"))

    assert "Easy:" in fake.prompts[0]
    assert "Depth: deep" in fake.prompts[0]


def test_ai_conversion_without_a_groq_key_reports_a_clear_error(env):
    note = models.Note(user_id=env.me.id, title="Cells", content="Mitochondria make ATP.")
    env.db.add(note)
    env.db.commit()
    env.monkeypatch.setattr(ies, "groq_client", None)

    result = run(env.service.notes_to_flashcards([note.id], env.me.id))

    assert result["success"] is False
    assert "GROQ_API_KEY" in result["error"]
