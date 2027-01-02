"""Battle answers are checked and timed on the server, so the answer key never reaches an active player."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models
from routes import battles
from services.websocket_manager import manager

OPTIONS = ["Alpha", "Beta", "Gamma", "Delta"]


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(manager, "_redis_factory", lambda: None)
    monkeypatch.setattr(manager, "_redis", None)
    monkeypatch.setattr(manager, "_redis_retry_at", 0.0)
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    models.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    challenger = models.User(username="challenger", email="challenger@example.test")
    opponent = models.User(username="opponent", email="opponent@example.test")
    db.add_all([challenger, opponent])
    db.commit()

    acting = {"user": challenger}
    app = FastAPI()
    app.include_router(battles.router)
    app.dependency_overrides[battles.get_db] = lambda: db
    app.dependency_overrides[battles.get_current_user] = lambda: acting["user"]
    app.dependency_overrides[battles.verify_token] = lambda: acting["user"].username
    client = TestClient(app)

    def make_battle(mode="classic", questions=3, correct=(1, 2, 0), time_limit=300):
        battle = models.QuizBattle(
            challenger_id=challenger.id, opponent_id=opponent.id, subject="Chemistry",
            status="active", question_count=questions, time_limit_seconds=time_limit,
            game_mode=mode, question_quality_version=1,
            started_at=datetime.now(timezone.utc),
        )
        db.add(battle)
        db.flush()
        for index in range(questions):
            db.add(models.BattleQuestion(
                battle_id=battle.id, question=f"Question {index}", options=json.dumps(OPTIONS),
                correct_answer=correct[index % len(correct)], explanation=f"Because {index}.",
            ))
        db.commit()
        rows = db.query(models.BattleQuestion).filter_by(battle_id=battle.id).order_by(models.BattleQuestion.id).all()
        return battle, rows

    def as_user(user):
        acting["user"] = user

    def check(battle, question, selected):
        return client.post("/api/submit_battle_answer", json={
            "battle_id": battle.id, "question_id": question.id, "selected_answer": selected,
        })

    def complete(battle, answers=()):
        return client.post("/api/complete_quiz_battle", json={"battle_id": battle.id, "answers": list(answers)})

    yield SimpleNamespace(db=db, client=client, challenger=challenger, opponent=opponent,
                          make_battle=make_battle, as_user=as_user, check=check, complete=complete)
    db.close()
    engine.dispose()


def test_active_player_never_receives_the_answer_key(env):
    battle, _ = env.make_battle()

    detail = env.client.get(f"/api/quiz_battle/{battle.id}").json()
    generated = env.client.post("/api/generate_battle_questions", json={"battle_id": battle.id}).json()

    for question in detail["questions"] + generated["questions"]:
        assert "correct_answer" not in question
        assert "explanation" not in question
    assert detail["battle"]["your_progress"] == []
    assert 295 <= detail["battle"]["time_remaining_seconds"] <= 300
    env.db.refresh(battle)
    assert battle.challenger_started_at is not None and battle.opponent_started_at is None


def test_checked_answer_reveals_only_that_key_and_cannot_be_changed(env):
    battle, questions = env.make_battle()

    first = env.check(battle, questions[0], 3)
    retry = env.check(battle, questions[0], 1)

    assert first.status_code == 200
    assert first.json()["is_correct"] is False
    assert first.json()["correct_answer"] == 1
    assert first.json()["explanation"] == "Because 0."
    assert retry.json()["already_answered"] is True
    assert retry.json()["selected_answer"] == 3
    assert env.db.query(models.BattleAnswer).count() == 1


def test_completion_scores_recorded_answers_and_ignores_client_claims(env):
    battle, questions = env.make_battle()
    env.check(battle, questions[0], 1)  # correct
    env.check(battle, questions[1], 0)  # wrong

    forged = [
        {"question_id": questions[0].id, "selected_answer": 1, "is_correct": True, "time_taken_ms": 1},
        {"question_id": questions[1].id, "selected_answer": 2, "is_correct": True, "time_taken_ms": 1},
        {"question_id": questions[2].id, "selected_answer": 0, "is_correct": True, "time_taken_ms": 1},
    ]
    response = env.complete(battle, forged)

    assert response.status_code == 200
    env.db.refresh(battle)
    # Question 1 stays wrong: the recorded choice wins over the resubmitted one.
    assert battle.challenger_score == 2
    saved = json.loads(battle.challenger_answers)
    assert [a["selected_answer"] for a in saved] == [1, 0, 0]
    assert all(a["time_taken_ms"] != 1 for a in saved[:2])


def test_older_clients_are_still_scored_without_answer_checks(env):
    battle, questions = env.make_battle()
    answers = [{"question_id": q.id, "selected_answer": pick, "is_correct": False}
               for q, pick in zip(questions, (1, 2, 3))]

    assert env.complete(battle, answers).status_code == 200
    env.db.refresh(battle)
    assert battle.challenger_score == 2


def test_speed_tie_uses_server_time_not_client_time(env):
    battle, questions = env.make_battle(mode="speed", questions=1, correct=(1,))
    now = datetime.now(timezone.utc)
    battle.challenger_started_at = now - timedelta(seconds=30)
    battle.opponent_started_at = now - timedelta(seconds=90)
    env.db.commit()

    env.check(battle, questions[0], 1)
    env.complete(battle, [{"question_id": questions[0].id, "selected_answer": 1, "time_taken_ms": 999999}])
    env.as_user(env.opponent)
    env.check(battle, questions[0], 1)
    env.complete(battle, [{"question_id": questions[0].id, "selected_answer": 1, "time_taken_ms": 1}])

    env.db.refresh(battle)
    assert battle.status == "completed"
    assert battle.challenger_score == battle.opponent_score == 1
    assert battles.winner_id_for_battle(battle) == env.challenger.id


def test_answers_after_the_time_limit_are_rejected(env):
    battle, questions = env.make_battle(time_limit=120)
    battle.challenger_started_at = datetime.now(timezone.utc) - timedelta(seconds=200)
    env.db.commit()

    response = env.check(battle, questions[0], 1)

    assert response.status_code == 409
    assert "Time is up" in response.json()["detail"]
    assert env.db.query(models.BattleAnswer).count() == 0


def test_sudden_death_stops_after_the_first_wrong_answer(env):
    battle, questions = env.make_battle(mode="sudden_death")

    assert env.check(battle, questions[0], 0).json()["is_correct"] is False
    blocked = env.check(battle, questions[1], 2)

    assert blocked.status_code == 409
    env.complete(battle, [])
    env.db.refresh(battle)
    assert battle.challenger_score == 0
    assert len(json.loads(battle.challenger_answers)) == 1


def test_blitz_answer_after_the_question_timer_counts_as_missed(env):
    battle, questions = env.make_battle(mode="blitz", time_limit=45)
    battle.challenger_started_at = datetime.now(timezone.utc) - timedelta(seconds=25)
    env.db.commit()

    late = env.check(battle, questions[0], 1).json()

    assert late["timed_out"] is True
    assert late["selected_answer"] == -1
    assert late["is_correct"] is False


def test_reload_resumes_from_recorded_answers_and_reveals_after_finishing(env):
    battle, questions = env.make_battle()
    env.check(battle, questions[0], 1)

    progress = env.client.get(f"/api/quiz_battle/{battle.id}").json()["battle"]["your_progress"]
    assert [(p["question_id"], p["is_correct"], p["correct_answer"]) for p in progress] == [(questions[0].id, True, 1)]

    env.complete(battle, [])
    finished = env.client.get(f"/api/quiz_battle/{battle.id}").json()
    assert [q["correct_answer"] for q in finished["questions"]] == [1, 2, 0]
    assert "your_progress" not in finished["battle"]

    env.as_user(env.opponent)
    still_playing = env.client.get(f"/api/quiz_battle/{battle.id}").json()
    assert all("correct_answer" not in q for q in still_playing["questions"])


def test_a_non_participant_cannot_check_answers(env):
    battle, questions = env.make_battle()
    outsider = models.User(username="outsider", email="outsider@example.test")
    env.db.add(outsider)
    env.db.commit()
    env.as_user(outsider)

    assert env.check(battle, questions[0], 1).status_code == 403
