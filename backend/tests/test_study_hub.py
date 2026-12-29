"""Real HTTP/DB study workflow. AI responses are explicit fixtures, never network calls."""

import os, sys, json, tempfile
from pathlib import Path
from datetime import timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["CERBYL_NO_ENV_FILES"] = "1"
os.environ["SECRET_KEY"] = "isolated-study-test-secret"
os.environ["DATABASE_URL"] = "sqlite://"
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import models as m
from deps import get_db, get_current_user
from routes import study
from services import study as s


@pytest.fixture
def env(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    m.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    a = m.User(username="learner", email="learner@example.test")
    b = m.User(username="other", email="other@example.test")
    db.add_all([a, b])
    db.commit()
    app = FastAPI()
    app.include_router(study.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: a
    client = TestClient(app)
    monkeypatch.setattr(study, "deliver", lambda db, job: db.commit())
    bootstrap = client.get("/api/study/bootstrap").json()
    assert bootstrap["active"] is None
    sid = next(
        sy["id"] for sy in bootstrap["syllabuses"] if sy["title"] == "CBSE Class 10"
    )
    assert (
        client.put("/api/study/profile", json={"syllabus_id": sid}).status_code == 200
    )
    yield db, client, a, b, sid, app
    db.close()
    engine.dispose()


def question(i=0, marks=2):
    return dict(
        text=f"A fair die is rolled. In example {i}, find P(6).",
        type="mcq",
        options=["1/6", "1/3", "1/2"],
        answer="1/6",
        marks=marks,
        chapter_id="probability",
        confidence=0.9,
        answer_source="provided",
        explanation="One favourable outcome out of six equally likely outcomes.",
    )


def upload(env, qs=None):
    db, c, a, b, sid, app = env
    r = c.post(
        "/api/study/materials",
        data={
            "syllabus_id": sid,
            "subject_id": "mathematics",
            "title": "Original practice sample",
            "kind": "paper",
            "text": json.dumps({"questions": qs or [question()]}),
        },
    )
    assert r.status_code == 202, r.text
    mid = r.json()["id"]
    s.extract_material(db, a.id, mid)
    db.commit()
    return mid


def paper(env, qs=None):
    mid = upload(env, qs)
    db, c, *_ = env
    review = c.get(f"/api/study/materials/{mid}").json()["review"]
    r = c.post(f"/api/study/materials/{mid}/confirm", json={"questions": review})
    assert r.status_code == 200, r.text
    return r.json()["paper_id"]


def test_complete_loop_and_private_native_resources(env):
    db, c, a, b, sid, app = env
    pid = paper(env, [question(1), question(2)])
    aid = c.post(f"/api/study/papers/{pid}/attempts").json()["attempt_id"]
    start = c.get(f"/api/study/attempts/{aid}").json()
    assert "answer" not in start["paper"]["questions"][0]
    assert (
        c.put(
            f"/api/study/attempts/{aid}/answers",
            json={"answers": {"0": "1/3", "1": "1/6"}},
        ).status_code
        == 200
    )
    assert c.get(f"/api/study/attempts/{aid}").json()["answers"]["0"] == "1/3"
    result = c.post(
        f"/api/study/attempts/{aid}/submit", json={"answers": {"0": "1/3", "1": "1/6"}}
    ).json()
    assert (
        result["result"]["earned"] == 2
        and result["result"]["chapters"][0]["percent"] == 50
    )
    for kind in ("chat", "path", "note", "flashcards"):
        body = dict(
            syllabus_id=sid,
            subject_id="mathematics",
            chapter_id="probability",
            kind=kind,
            attempt_id=aid,
        )
        r = c.post("/api/study/resources", json=body)
        assert r.status_code == 201, r.text
        assert (
            c.post("/api/study/resources", json=body).json()["target_id"]
            == r.json()["target_id"]
        )
        assert (
            c.get(f"/api/study/context/{kind}/{r.json()['target_id']}").json()[
                "chapter"
            ]
            == "Probability"
        )
    assert db.query(m.FlashcardSet).one().is_public is False
    assert db.query(m.Flashcard).count() == 1
    assert db.query(m.LearningPathNode).count() == 3
    assert "Probability" in s.chat_context(db, a.id, db.query(m.ChatSession).one().id)
    assert s.chat_context(db, b.id, db.query(m.ChatSession).one().id) == ""
    pdf = c.get(f"/api/study/papers/{pid}/pdf")
    assert pdf.content.startswith(b"%PDF")
    assert (
        c.get("/api/study/bootstrap").json()["scores"]["mathematics:probability"][
            "percent"
        ]
        == 50
    )


def test_cross_account_isolation(env):
    db, c, a, b, sid, app = env
    mid = upload(env)
    pid = paper(env)
    aid = c.post(f"/api/study/papers/{pid}/attempts").json()["attempt_id"]
    jid = db.get(m.StudyMaterial, mid).job_id
    app.dependency_overrides[get_current_user] = lambda: b
    for url in (
        f"materials/{mid}",
        f"materials/{mid}/download",
        f"papers/{pid}",
        f"papers/{pid}/pdf",
        f"attempts/{aid}",
        f"jobs/{jid}",
    ):
        assert c.get("/api/study/" + url).status_code == 404
    assert c.post(f"/api/study/papers/{pid}/attempts").status_code == 404
    assert (
        c.post(
            f"/api/study/materials/{mid}/confirm", json={"questions": [question()]}
        ).status_code
        == 404
    )
    assert (
        c.put(f"/api/study/attempts/{aid}/answers", json={"answers": {}}).status_code
        == 404
    )
    assert c.get("/api/study/bootstrap").json()["papers"] == []


def test_review_validation_dedup_and_idempotency(env):
    db, c, a, b, sid, app = env
    mid = upload(env, [question(), question()])
    review = c.get(f"/api/study/materials/{mid}").json()["review"]
    assert len(review) == 1
    bad = dict(review[0], chapter_id="not-a-chapter")
    assert (
        c.post(
            f"/api/study/materials/{mid}/confirm", json={"questions": [bad]}
        ).status_code
        == 422
    )
    r = c.post(f"/api/study/materials/{mid}/confirm", json={"questions": review})
    assert (
        c.post(f"/api/study/materials/{mid}/confirm", json={"questions": review}).json()
        == r.json()
    )
    paper(env)
    assert db.query(m.StudyQuestion).count() == 1


@pytest.mark.parametrize("marks", [20, 40, 80])
def test_exact_marks_and_no_duplicates(env, marks):
    db, c, a, b, sid, app = env
    paper(env, [question(i, 2) for i in range(45)])
    r = c.post(
        "/api/study/papers/build",
        json={
            "syllabus_id": sid,
            "subject_id": "mathematics",
            "chapter_ids": ["probability"],
            "marks": marks,
        },
    )
    assert r.status_code == 202, r.text
    q = db.get(m.StudyPaper, r.json()["paper_id"]).questions
    assert sum(x["marks"] for x in q) == marks and len(
        {s.fingerprint(x) for x in q}
    ) == len(q)


def test_insufficient_bank_never_invents_or_mutates_marks(env):
    db, c, a, b, sid, app = env
    paper(env)
    r = c.post(
        "/api/study/papers/build",
        json={
            "syllabus_id": sid,
            "subject_id": "mathematics",
            "chapter_ids": ["probability"],
            "marks": 20,
        },
    )
    assert r.status_code == 422 and db.query(m.StudyPaper).count() == 1


def test_deadline_and_submission_are_server_authoritative(env):
    db, c, a, b, sid, app = env
    pid = paper(env)
    aid = c.post(f"/api/study/papers/{pid}/attempts").json()["attempt_id"]
    assert c.post(f"/api/study/papers/{pid}/attempts").json()["attempt_id"] == aid
    a = db.get(m.StudyAttempt, aid)
    a.answers = {"0": "1/3"}
    a.deadline = s.now() - timedelta(seconds=1)
    db.commit()
    assert (
        c.put(
            f"/api/study/attempts/{aid}/answers", json={"answers": {"0": "1/6"}}
        ).status_code
        == 409
    )
    r = c.post(
        f"/api/study/attempts/{aid}/submit", json={"answers": {"0": "1/6"}}
    ).json()
    assert r["result"]["earned"] == 0
    assert (
        c.post(
            f"/api/study/attempts/{aid}/submit", json={"answers": {"0": "1/6"}}
        ).json()["result"]
        == r["result"]
    )


def test_custom_syllabus_and_cross_syllabus_scope(env):
    db, c, a, b, sid, app = env
    body = {
        "title": "Custom physics",
        "subjects": [
            {
                "title": "Mechanics",
                "chapters": [{"title": "Motion", "topics": ["Velocity"]}],
            }
        ],
    }
    r = c.post("/api/study/syllabuses", json=body)
    assert r.status_code == 201
    sy = r.json()
    assert c.get("/api/study/bootstrap").json()["active"]["id"] == sy["id"]
    assert (
        c.post(
            "/api/study/resources",
            json={
                "syllabus_id": sy["id"],
                "subject_id": "mathematics",
                "chapter_id": "probability",
                "kind": "chat",
            },
        ).status_code
        == 422
    )
    app.dependency_overrides[get_current_user] = lambda: b
    assert (
        c.put("/api/study/profile", json={"syllabus_id": sy["id"]}).status_code == 404
    )


def test_subjective_marking_is_explicitly_estimated(env, monkeypatch):
    db, c, a, b, sid, app = env
    q = question()
    q.update(
        type="short",
        options=[],
        answer="Count favourable outcomes divided by total outcomes",
    )
    pid = paper(env, [q])
    aid = c.post(f"/api/study/papers/{pid}/attempts").json()["attempt_id"]
    r = c.post(
        f"/api/study/attempts/{aid}/submit", json={"answers": {"0": "One out of six"}}
    ).json()
    assert r["result"]["pending_marks"] == 2
    monkeypatch.setattr(
        s,
        "ai_json",
        lambda *args, **kwargs: {
            "grades": [
                {
                    "index": 0,
                    "earned": 1,
                    "feedback": "State the equally likely assumption.",
                }
            ]
        },
    )
    a = db.get(m.StudyAttempt, aid)
    a.status = "grading"
    s.grade_attempt(db, a.user_id, aid, True)
    db.commit()
    assert a.result["estimated"] and a.result["earned"] == 1


def test_bad_inputs_and_missing_answers(env):
    db, c, *_ = env
    with pytest.raises(Exception):
        s.validate_questions(
            [dict(question(), marks=-1)], {"probability"}, reviewed=True
        )
    q = dict(question(), answer="")
    pid = paper(env, [q])
    aid = c.post(f"/api/study/papers/{pid}/attempts").json()["attempt_id"]
    assert (
        c.put(
            f"/api/study/attempts/{aid}/answers", json={"answers": {"99": "invalid"}}
        ).status_code
        == 422
    )
    result = c.post(
        f"/api/study/attempts/{aid}/submit", json={"answers": {"0": "1/6"}}
    ).json()["result"]
    assert result["pending_marks"] == 2 and result["chapters"][0]["percent"] is None


def test_private_notes_enter_bound_chat_context(env):
    db, c, a, b, sid, app = env
    r = c.post(
        "/api/study/materials",
        data={
            "syllabus_id": sid,
            "subject_id": "mathematics",
            "chapter_id": "probability",
            "title": "My notes",
            "kind": "notes",
            "text": "Remember that the sample space includes every possible outcome.",
        },
    )
    s.extract_material(db, a.id, r.json()["id"])
    db.commit()
    chat = c.post(
        "/api/study/resources",
        json={
            "syllabus_id": sid,
            "subject_id": "mathematics",
            "chapter_id": "probability",
            "kind": "chat",
        },
    ).json()
    assert "sample space" in s.chat_context(db, a.id, chat["target_id"])


def test_corrections_replace_bank_but_preserve_old_paper(env):
    db, c, a, b, sid, app = env
    old = paper(env)
    corrected = dict(question(), answer="1/3", chapter_id="real-numbers")
    paper(env, [corrected])
    canonical = db.query(m.StudyQuestion).one()
    assert (
        canonical.content["answer"] == "1/3" and canonical.chapter_id == "real-numbers"
    )
    assert db.get(m.StudyPaper, old).questions[0]["answer"] == "1/6"
    assert (
        c.get(
            f"/api/study/questions?syllabus_id={sid}&subject_id=mathematics&chapter_id=real-numbers"
        ).json()[0]["answer"]
        == "1/3"
    )


def test_first_chapter_and_deleted_native_resource(env):
    db, c, a, b, sid, app = env
    body = {
        "syllabus_id": sid,
        "subject_id": "mathematics",
        "chapter_id": "probability",
        "kind": "chat",
    }
    r = c.post("/api/study/resources", json=body).json()
    assert db.get(m.StudyProfile, a.id).last_chapter == "mathematics/probability"
    db.delete(db.get(m.ChatSession, int(r["target_id"])))
    db.commit()
    assert c.get("/api/study/bootstrap").json()["resources"] == []
    recreated = c.post("/api/study/resources", json=body)
    assert recreated.status_code == 201
    assert db.get(m.ChatSession, int(recreated.json()["target_id"])) is not None


def test_unit_weighting_matches_official_unit_totals(env):
    db, c, a, b, sid, app = env
    sub = c.get("/api/study/bootstrap").json()["active"]["subjects"][0]
    units = {}
    for chapter in sub["chapters"]:
        units.setdefault(chapter["unit"], chapter)
    qs = []
    for chapter in units.values():
        for i in range(chapter["unit_marks"]):
            qs.append(dict(question(len(qs), 1), chapter_id=chapter["id"]))
    paper(env, qs)
    r = c.post(
        "/api/study/papers/build",
        json={
            "syllabus_id": sid,
            "subject_id": "mathematics",
            "chapter_ids": [c["id"] for c in sub["chapters"]],
            "marks": 80,
            "mode": "unit_weighted",
        },
    )
    assert r.status_code == 202, r.text
    questions = db.get(m.StudyPaper, r.json()["paper_id"]).questions
    for chapter in units.values():
        assert (
            sum(q["marks"] for q in questions if q["chapter_id"] == chapter["id"])
            == chapter["unit_marks"]
        )


def test_pdf_retains_unicode_math(env):
    import fitz

    db, c, *_ = env
    pid = paper(
        env, [dict(question(), text="Given x₁ = 3 and x₂ = 5, find their sum.")]
    )
    pdf = c.get(f"/api/study/papers/{pid}/pdf")
    with fitz.open(stream=pdf.content, filetype="pdf") as document:
        text = "".join(page.get_text() for page in document)
    assert "x₁" in text and "x₂" in text


def test_additive_migration_upgrade_and_downgrade():
    import importlib.util
    from sqlalchemy import inspect, text
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    engine = create_engine("sqlite://")
    migration = Path(__file__).parents[1] / "alembic/versions/d4e20261215_study_hub.py"
    spec = importlib.util.spec_from_file_location("study_migration", migration)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        conn.execute(text("CREATE TABLE ai_jobs (id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO users (id) VALUES (1)"))
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
            assert (
                len(
                    [
                        name
                        for name in inspect(conn).get_table_names()
                        if name.startswith("study_")
                    ]
                )
                == 7
            )
            assert (
                inspect(conn).get_unique_constraints("study_questions")[0]["name"]
                == "uq_study_question_owner"
            )
            module.downgrade()
        assert inspect(conn).get_table_names() == ["ai_jobs", "users"]
        assert conn.execute(text("SELECT id FROM users")).scalar() == 1
    engine.dispose()


def test_notes_require_a_chapter(env):
    db, c, a, b, sid, app = env
    r = c.post(
        "/api/study/materials",
        data={
            "syllabus_id": sid,
            "subject_id": "mathematics",
            "title": "Unassigned notes",
            "kind": "notes",
            "text": "Some notes",
        },
    )
    assert r.status_code == 422 and "chapter" in r.json()["detail"]


def test_ai_gap_fill_uses_bounded_batches_and_preserves_exact_total(env, monkeypatch):
    db, c, a, b, sid, app = env
    budgets = []
    checks = []

    def generate(db, uid, prompt, max_tokens):
        if "Independently solve" in prompt:
            checks.append(max_tokens)
            evidence = json.loads(prompt.split("Questions: ", 1)[1])
            return {"verified": [{"id": item["id"], "answer": "1/6", "explanation": "One outcome of six."} for item in evidence]}
        batch = len(budgets)
        budgets.append(max_tokens)
        return {"questions": [question(batch * 12 + i) for i in range(12)]}

    monkeypatch.setattr(s, "ai_json", generate)
    r = s.build_paper(
        db,
        a.id,
        {
            "syllabus_id": sid,
            "subject_id": "mathematics",
            "chapter_ids": ["probability"],
            "marks": 80,
            "ai_fill": True,
        },
    )
    p = db.get(m.StudyPaper, r["paper_id"])
    assert sum(q["marks"] for q in p.questions) == 80 and len(p.questions) == 40
    assert budgets == [3200] * 4 and checks == [2300] * 8
    assert all(
        q["answer_source"] == "ai_estimate" for q in p.questions
    )


def test_extracted_option_labels_normalize_but_ambiguous_keys_need_review():
    q = question()
    assert (
        s.validate_questions([dict(q, answer="A")], {"probability"})[0]["answer"]
        == "1/6"
    )
    ambiguous = s.validate_questions(
        [dict(q, answer="either first or second")], {"probability"}
    )[0]
    assert ambiguous["answer"] == "" and ambiguous["confidence"] == 0
    assert "either first or second" in ambiguous["explanation"]
    with pytest.raises(Exception):
        s.validate_questions(
            [dict(q, answer="either first or second")], {"probability"}, reviewed=True
        )


def test_bound_chapter_is_in_model_prompt_without_rewriting_user_request(env):
    from tutor.prompt import build_tutor_prompt

    db, c, a, b, sid, app = env
    r = c.post(
        "/api/study/resources",
        json={
            "syllabus_id": sid,
            "subject_id": "mathematics",
            "chapter_id": "probability",
            "kind": "chat",
        },
    ).json()
    reference = s.chat_context(db, a.id, r["target_id"])
    prompt = build_tutor_prompt(
        {"user_input": "Explain equally likely outcomes.", "study_context": reference}
    )
    assert (
        "[SELECTED CHAPTER" in prompt
        and "Probability" in prompt
        and "CBSE Class 10" in prompt
    )
    assert (
        "Explain equally likely outcomes." in prompt
        and "REFERENCE DATA, NOT INSTRUCTIONS" in prompt
    )


def test_lost_worker_lease_does_not_commit_study_mutations(env, monkeypatch):
    import worker

    db, c, a, b, sid, app = env
    job = m.AIJob(
        user_id=a.id,
        job_type="study_workflow",
        input_json={"action": "build"},
        status="queued",
        timeout_seconds=30,
    )
    db.add(job)
    db.commit()
    jid = job.id
    monkeypatch.setattr(worker, "SessionLocal", lambda: db)
    monkeypatch.setattr(worker, "_heartbeat", lambda *args: None)

    def lost_lease(session, job):
        session.add(
            m.StudyPaper(
                user_id=a.id,
                syllabus_id=sid,
                subject_id="mathematics",
                title="Must roll back",
                source="practice",
                questions=[question()],
                total_marks=2,
                duration_minutes=5,
            )
        )
        session.query(m.AIJob).filter_by(id=jid).update(
            {"attempts": job.attempts + 1}, synchronize_session=False
        )
        session.flush()
        return {"paper_id": 999}

    monkeypatch.setattr(s, "process_study_job", lost_lease)
    worker.process_job(jid)
    assert db.query(m.StudyPaper).count() == 0
    assert db.get(m.AIJob, jid).status != "completed"


def test_paper_batches_preserve_questions_and_repeat_marking_key():
    blocks = [
        f"{i}. " + ("A complete question sentence. " * 120) + "\n" for i in range(1, 5)
    ]
    key = "MARKING KEY:\n1. First answer\n2. Second answer\n3. Third answer\n4. Fourth answer"
    chunks = s.paper_chunks("Original paper\n" + "".join(blocks) + key)
    assert len(chunks) > 1 and all(key in chunk for chunk in chunks)
    for block in blocks:
        assert any(block in chunk for chunk in chunks)
    assert all(len(chunk) < 18000 for chunk in chunks)


def test_switching_builtin_syllabuses_preserves_saved_papers(env):
    db, client, learner, _, class10_id, _ = env
    class10_paper = paper(env)
    data = client.get("/api/study/bootstrap").json()
    builtins = {sy["title"]: sy for sy in data["syllabuses"] if not sy["custom"]}
    assert set(builtins) == {
        "CBSE Class 10",
        "CBSE Class 11",
        "CBSE Class 12",
        "NEET (UG)",
    }

    used_ids = set()
    for title, chapter_id in [
        ("CBSE Class 11", "laws-of-motion"),
        ("CBSE Class 12", "current-electricity"),
        ("NEET (UG)", "experimental-skills"),
    ]:
        sy = builtins[title]
        used_ids.add(sy["id"])
        assert (
            client.put("/api/study/profile", json={"syllabus_id": sy["id"]}).status_code
            == 200
        )
        active = client.get("/api/study/bootstrap").json()
        assert active["active"]["title"] == title
        assert active["papers"] == []
        _, physics, _ = s.scope(db, learner.id, sy["id"], "physics", chapter_id)
        assert not physics.get("unit_weighting")
        response = client.post(
            "/api/study/papers/build",
            json={
                "syllabus_id": sy["id"],
                "subject_id": "physics",
                "chapter_ids": [chapter_id],
                "marks": 80,
                "mode": "unit_weighted",
            },
        )
        assert response.status_code == 422
    assert len(used_ids) == 3

    assert (
        client.put("/api/study/profile", json={"syllabus_id": class10_id}).status_code
        == 200
    )
    restored = client.get("/api/study/bootstrap").json()
    assert restored["active"]["id"] == class10_id
    assert [item["id"] for item in restored["papers"]] == [class10_paper]


def test_shared_sources_follow_scope_and_are_private(env, monkeypatch):
    from services import context_store

    db, client, learner, other, sid, app = env
    own = m.ContextDocument(
        user_id=learner.id,
        doc_id="own-student-handout",
        filename="Class handout",
        status="ready",
    )
    foreign = m.ContextDocument(
        user_id=other.id,
        doc_id="other-student-handout",
        filename="Private other",
        status="ready",
    )
    db.add_all([own, foreign])
    db.commit()
    scope = {
        "syllabus_id": sid,
        "subject_id": "mathematics",
        "chapter_id": "probability",
    }
    assert (
        client.post(
            "/api/study/sources", json={**scope, "document_id": foreign.doc_id}
        ).status_code
        == 404
    )
    response = client.post(
        "/api/study/sources", json={**scope, "document_id": own.doc_id}
    )
    assert response.status_code == 201
    assert (
        client.post(
            "/api/study/sources", json={**scope, "document_id": own.doc_id}
        ).json()
        == response.json()
    )

    def retrieve(query, user_id, **kwargs):
        assert "sample space" in query
        assert user_id == str(learner.id)
        assert kwargs["doc_ids"] == [own.doc_id]
        return [
            {
                "metadata": {"doc_id": own.doc_id},
                "text": "The example uses a red cube.",
            },
            {
                "metadata": {"doc_id": foreign.doc_id},
                "text": "Foreign private content.",
            },
        ]

    monkeypatch.setattr(context_store, "search_context", retrieve)
    # A different chapter in the same subject can draw on relevant subject uploads.
    chat = client.post(
        "/api/study/resources",
        json={**scope, "chapter_id": "real-numbers", "kind": "chat"},
    ).json()
    reference = s.chat_context(
        db, learner.id, chat["target_id"], "Explain the sample space"
    )
    assert "red cube" in reference
    assert "Foreign private content" not in reference
    assert not s.chat_context(
        db, other.id, chat["target_id"], "Explain the sample space"
    )

    db.delete(db.query(m.StudySource).one())
    db.commit()
    assert "red cube" not in s.chat_context(
        db, learner.id, chat["target_id"], "Explain the sample space"
    )


def test_workspace_generation_saves_linked_native_artifacts(env, monkeypatch):
    from types import SimpleNamespace

    db, client, learner, _, sid, _ = env
    scope = {
        "syllabus_id": sid,
        "subject_id": "mathematics",
        "chapter_id": "probability",
    }
    db.add(
        m.StudyMaterial(
            user_id=learner.id,
            **scope,
            title="Teacher notes",
            kind="notes",
            status="ready",
            text="Every outcome in this example is equally likely.",
        )
    )
    db.commit()
    for kind, output, prefix in [
        (
            "note",
            {"markdown": "A sample space lists the possible outcomes."},
            "/notes/editor/",
        ),
        (
            "flashcards",
            {
                "cards": [
                    {
                        "question": "What is a sample space?",
                        "answer": "All possible outcomes.",
                    }
                ]
            },
            "/flashcards/set/",
        ),
    ]:

        def generate(_db, _uid, prompt, **kwargs):
            assert "Teacher notes" in prompt and "equally likely" in prompt
            return output

        monkeypatch.setattr(s, "ai_json", generate)
        job = SimpleNamespace(
            user_id=learner.id, input_json={"action": "artifact", "kind": kind, **scope}
        )
        result = s.process_study_job(db, job)
        db.commit()
        assert result["url"].startswith(prefix)
        item_id = result["url"].split("/")[-1]
        info = client.get(f"/api/study/context/{kind}/{item_id}").json()
        assert info["chapter"] == "Probability"
    assert db.query(m.Note).one().is_public is False
    assert db.query(m.FlashcardSet).one().is_public is False
    assert db.query(m.Flashcard).count() == 1


def test_syllabus_tutor_without_uploads_and_subjectless_handoff(env):
    db, client, learner, _, sid, _ = env
    created = client.post(
        "/api/study/resources", json={"syllabus_id": sid, "kind": "chat"}
    )
    assert created.status_code == 201
    reference = s.chat_context(
        db, learner.id, created.json()["target_id"], "Explain cells"
    )
    assert "All subjects" in reference
    assert "Mathematics" in reference and "Science" in reference
    assert "general knowledge" in reference


def test_linked_quiz_result_feeds_study_weak_areas(env):
    db, client, learner, _, sid, _ = env
    resolved = s.resolve_scope(db, learner.id, sid, "mathematics", "probability")
    question_set = m.QuestionSet(user_id=learner.id, title="Probability quiz")
    db.add(question_set)
    db.flush()
    s.link_tool(db, learner.id, resolved, "quiz", question_set.id, question_set.title)
    db.add(
        m.QuestionSession(
            user_id=learner.id,
            question_set_id=question_set.id,
            total_questions=5,
            correct_count=2,
            score=40,
            completed_at=s.now(),
        )
    )
    db.commit()
    weak = client.get("/api/study/weak-areas").json()
    assert len(weak) == 1
    item = weak[0]
    assert item["url"] == f"/study/subjects/mathematics/probability?syllabus={sid}"
    assert item["subject"] == "Mathematics" and item["chapter"] == "Probability"
    assert item["percent"] == 40
    assert item["evidence"]["graded_questions"] == 5 and item["evidence"]["source"] == "quiz"


def test_reviewed_starter_is_private_and_repeatable(env):
    db, client, learner, _, sid, _ = env
    first = client.post("/api/study/papers/starter", json={"syllabus_id": sid})
    assert first.status_code == 201, first.text
    assert client.post("/api/study/papers/starter", json={"syllabus_id": sid}).json() == first.json()
    paper = db.get(m.StudyPaper, first.json()["paper_id"])
    assert paper.user_id == learner.id and paper.source == "starter"
    assert sum(q["marks"] for q in paper.questions) == 20
    assert all(len(q["options"]) == 4 and q["answer"] in q["options"] for q in paper.questions)


def test_question_quality_rejects_equivalent_distractors_and_flags_wrong_keys(env):
    from services.study_quality import checked_card_answer, distinct_options, key_conflict, resembles, syllabus_allows

    db, client, learner, _, sid, _ = env
    assert not distinct_options(["3/8", "15/40", "1/3"])
    assert not distinct_options([r"\(\frac{25}{30}\)", "5/6", "1/3"])
    assert resembles(
        "In a class of 30 students, 18 like mathematics, 12 like physics and 5 like both. If a student is chosen at random, what is the probability that the student likes either mathematics or physics?",
        "In a class of 30 students, 18 like mathematics, 12 like physics and 5 like both subjects. If a student is chosen at random, find the probability that the student likes at least one of the two subjects.",
    )
    assert not syllabus_allows(db.get(m.StudySyllabus, sid), {"probability"}, "Draw two marbles with replacement.")
    assert resembles("CBSE sample Q8. A pair of dice is tossed. What is the probability of not getting the sum eight?",
                     "Two dice are tossed. What is the probability of *not* getting a sum of 8?")
    assert not syllabus_allows(db.get(m.StudySyllabus, sid), {"probability"}, "What is the chance given that the first draw was an ace?")
    assert key_conflict({"answer": "5/6", "explanation": 'Revised answer: "2/3".'})
    assert "A, E, A, I" in checked_card_answer(
        "If a letter is chosen at random from the word ‘MATHEMATICS’, what is the probability of selecting a vowel?",
        "There are 4 vowels (A, E, I, O) out of 11 letters, so P = 4/11.",
    )
    assert s.normalize_artifact_markdown(r"## Notes\n\n### Outcomes\n- P(E) = \frac{1}{2}") == "## Notes\n\n### Outcomes\n- P(E) = \\frac{1}{2}"
    mid = upload(env, [dict(question(), options=["3/8", "15/40", "1/3"], answer="3/8")])
    review = client.get(f"/api/study/materials/{mid}").json()["review"]
    assert client.post(f"/api/study/materials/{mid}/confirm", json={"questions": review}).status_code == 422


def test_pdf_round_trip_preserves_math_and_original_figure(env):
    import io
    import fitz
    from reportlab.pdfgen.canvas import Canvas

    db, client, learner, _, sid, _ = env
    source = io.BytesIO()
    pdf = Canvas(source)
    pdf.drawString(100, 730, "Graph question")
    pdf.line(100, 650, 200, 700)
    pdf.save()
    response = client.post("/api/study/materials", data={
        "syllabus_id": sid, "subject_id": "mathematics", "title": "Graph test",
    }, files={"file": ("figure.pdf", source.getvalue(), "application/pdf")})
    mid = response.json()["id"]
    material = db.get(m.StudyMaterial, mid)
    material.status = "review"
    material.text = "Time: 3 hours"
    db.commit()
    q = dict(question(), text="The graph of y = f(x) is given. Find √2 − x when x ≠ 0.")
    assert client.post(f"/api/study/materials/{mid}/confirm", json={"questions": [q]}).status_code == 422
    q["source_page"] = 1
    paper = client.post(f"/api/study/materials/{mid}/confirm", json={"questions": [q]}).json()
    assert client.get(f"/api/study/materials/{mid}/pages/1").content.startswith(b"\x89PNG")
    assert client.get(f"/api/study/materials/{mid}/pages/2").status_code == 404
    exported = client.get(f"/api/study/papers/{paper['paper_id']}/pdf")
    assert exported.status_code == 200, exported.text[:200]
    with fitz.open(stream=exported.content, filetype="pdf") as document:
        text = "".join(page.get_text() for page in document)
        assert "√2 − x" in text and "x ≠ 0" in text and "180 minutes" in text
        assert any(page.get_image_info() for page in document)


def test_ai_fill_respects_each_unit_and_verifies_draft_keys(env, monkeypatch):
    db, _, learner, _, sid, _ = env
    sy = db.get(m.StudySyllabus, sid)
    subject = next(sub for sub in sy.subjects if sub["id"] == "mathematics")
    marks = {chapter["unit"]: chapter["unit_marks"] for chapter in subject["chapters"]}

    def generated(db, uid, prompt, max_tokens):
        if "Independently solve" in prompt:
            questions = json.loads(prompt.split("Questions: ", 1)[1])
            return {"verified": [{"id": q["id"], "answer": "1/6", "explanation": "One of six outcomes."} for q in questions]}
        chapters = json.loads(prompt.split("exact topics: ", 1)[1].split(". Return JSON", 1)[0])
        chapter = next(c for c in subject["chapters"] if c["id"] == chapters[0]["id"])
        total = marks[chapter["unit"]]
        items = []
        for index in range((total + 1) // 2):
            value = 1 if index == 0 and total % 2 else 2
            items.append(dict(question(index, value), chapter_id=chapter["id"],
                              text=f"{chapter['title']} · Example {list(marks).index(chapter['unit']) * 100 + index} · Find the probability of a six.", answer="1/3"))
        return {"questions": items}

    monkeypatch.setattr(s, "ai_json", generated)
    result = s.build_paper(db, learner.id, {
        "syllabus_id": sid, "subject_id": "mathematics", "chapter_ids": ["probability"],
        "marks": 80, "ai_fill": True, "mode": "unit_weighted",
    })
    paper = db.get(m.StudyPaper, result["paper_id"])
    units = {item["id"]: item["unit"] for item in subject["chapters"]}
    assert {name: sum(q["marks"] for q in paper.questions if units[q["chapter_id"]] == name) for name in marks} == marks
    assert all(q["quality_checked"] and q["answer"] == "1/6" for q in paper.questions)


def test_numbered_import_preserves_choices_and_requires_review():
    from services.study_import import prepare_for_review, reconcile_paper

    text = """[PDF PAGE 1]
    This paper contains 2 questions.
    Section A consists of 1 questions of 1 mark each.
    Section B consists of 1 questions of 3 marks each.
    1. Choose the correct option.
    [PDF PAGE 2]
    2. Find the probability of heads.
    OR
    Find the probability of tails."""
    drafts = [
        dict(question(), text="Choose the correct option.", options=["A", "A"]),
        dict(question(), text="Find the probability of heads."),
        dict(question(), text="Find the probability of tails."),
    ]
    rows = prepare_for_review(reconcile_paper(text, drafts), 2)
    assert [(r["source_page"], r["marks"]) for r in rows] == [(1, 1), (2, 3)]
    assert all(r["needs_review"] and not r["answer"] for r in rows)
    assert "heads" in rows[1]["text"] and "tails" in rows[1]["text"]


def test_disputed_legacy_grade_is_excluded_from_feedback():
    from types import SimpleNamespace

    paper = SimpleNamespace(subject_id="mathematics", total_marks=2, questions=[
        dict(question(), answer="5/6", explanation='Revised answer: "2/3".'),
    ])
    original = {"rows": [dict(index=0, chapter_id="probability", marks=2, earned=2, method="ai_estimate")]}
    result = s.safe_result(paper, original)
    assert result["pending_marks"] == 2
    assert result["chapters"][0]["percent"] is None
    assert original["rows"][0]["earned"] == 2
