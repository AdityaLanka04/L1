"""Real authenticated route dependencies and SQLite. Only model output is scripted."""
import base64
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models
from routes import chat, weakness
from services import chat_papers, redis_cache, study
from services.comprehensive_weakness_analyzer import get_comprehensive_weakness_analysis


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(redis_cache, "_redis_client", None)
    monkeypatch.setattr(redis_cache, "_fallback", {})
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    models.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    users = [models.User(username=name, email=name+"@example.test") for name in ("learner", "someone")]
    db.add_all(users)
    db.flush()
    session = models.ChatSession(user_id=users[0].id)
    db.add(session)
    db.commit()
    app = FastAPI()
    app.include_router(chat.router)
    app.include_router(weakness.router)
    app.dependency_overrides[chat.get_db] = lambda: db
    app.dependency_overrides[chat.get_current_user] = lambda: users[0]
    app.dependency_overrides[weakness.verify_token] = lambda: "fixture"
    app.dependency_overrides[weakness.enforce_request_user_scope] = lambda: None
    monkeypatch.setattr(study, "ai_json", lambda *a, **k: pytest.fail("Unexpected provider request"))
    client = TestClient(app)

    def upload(files, **data):
        fields = {"user_id": "learner", "question": "Find my weak topics", "paper_review": "true", "chat_id": session.id}
        return client.post("/api/ask_with_files/", data={**fields, **data}, files=[("files", f) for f in files])

    yield SimpleNamespace(db=db, upload=upload, client=client, app=app, users=users, session=session)
    db.close()
    engine.dispose()


def paper_row(**changes):
    return {"number": "Q1", "question": "Solve x + 2 = 5.", "student": "My answer: 7",
            "topic": "Linear equations", "mark": "Marks: 0/2", "expected": "3",
            "mistake": "Sign error", **changes}


def pdf_file(index):
    fitz = pytest.importorskip("fitz")
    with fitz.open() as doc:
        doc.new_page().insert_text((60, 55), f"Math exam {index}\nQ1. Solve x + 2 = 5.\nMy answer: 7\nMarks: 0/2\nQ2. Find the slope.\nCorrect")
        return (f"Paper {index}.pdf", doc.tobytes(), "application/pdf")


def test_ten_pdfs_real_parsing_same_report_after_reload_and_repeat(env, monkeypatch):
    calls = []

    def extract(db, uid, prompt, **kwargs):
        calls.append(prompt)
        assert kwargs["tool_name"] == "ai_chat"
        assert "Solve x + 2 = 5." in prompt and "Find the slope." in prompt
        return {"questions": [paper_row(topic="Linear equations" if len(calls) == 1 else "linear equations"),
                              paper_row(number="Q2", question="Find the slope.", student="", mark="Correct")]}

    monkeypatch.setattr(study, "ai_json", extract)
    files = [pdf_file(i) for i in range(10)]
    response = env.upload(files)
    assert response.status_code == 200, response.text
    review = response.json()["paper_review"]
    assert review["total"] == review["graded"] == 20
    assert review["missed"] == len(calls) == 10
    assert len(review["topics"]) == 1
    topic = review["topics"][0]
    assert topic["accuracy"] == 50 and topic["papers_missed"] == 10
    assert topic["recurring"] == ["sign error"]
    history = env.client.get("/api/get_chat_messages", params={"chat_id": env.session.id})
    assert history.json()[-1]["paper_review"] == review
    again = env.upload([files[0], ("renamed.pdf", files[0][1], "application/pdf")])
    assert again.json()["paper_review"]["total"] == 2
    assert again.json()["paper_review"]["files"][1]["warning"]
    assert len(calls) == 10
    assert env.db.query(models.WrongAnswerLog).count() == 10
    area = env.db.query(models.UserWeakArea).one()
    assert (area.total_questions, area.incorrect_count, area.accuracy) == (20, 10, 50)
    diagnosis = get_comprehensive_weakness_analysis(env.db, env.users[0].id, models)
    assert any("paper" in a["sources"] for group in diagnosis["weak_areas"].values() for a in group)
    recent = env.client.get("/api/weaknesses/recent_mistakes?user_id=learner&source=paper")
    assert len(recent.json()["mistakes"]) == 10
    assert "Q1" in recent.json()["mistakes"][0]["question_text"]


def test_blank_and_estimates_require_confirmation_and_ownership(env, monkeypatch):
    text = b"Q1. Solve x + 2 = 5.\nMy answer: 7\nQ2. Find the slope.\nAnswer key:\nQ2. 8"
    monkeypatch.setattr(study, "ai_json", lambda *a, **k: {"questions": [
        paper_row(mark="Wrong", estimate="incorrect"),
        paper_row(number="Q2", question="Find the slope.", mark="Wrong", student="Solution: 8", estimate="incorrect"),
    ]})
    response = env.upload([("paper.txt", text, "text/plain")])
    assert response.status_code == 200, response.text
    data = response.json()
    review = data["paper_review"]
    assert review["graded"] == 0 and review["estimates"] == 1
    assert review["topics"][0]["accuracy"] is None
    assert review["topics"][0]["estimated_accuracy"] == 0
    assert env.db.query(models.UserWeakArea).count() == 0
    url = f"/api/chat/paper-reviews/{data['message_id']}/grade"
    choice = {"action": "confirm_estimates"}
    env.app.dependency_overrides[chat.get_current_user] = lambda: env.users[1]
    assert env.client.post(url, json=choice).status_code == 404
    assert env.client.get("/api/get_chat_messages", params={"chat_id": env.session.id}).status_code == 404
    env.app.dependency_overrides[chat.get_current_user] = lambda: env.users[0]
    for _ in range(2):
        updated = env.client.post(url, json=choice).json()["paper_review"]
        assert updated["graded"] == updated["missed"] == 1 and not updated["estimates"]
    q = review["topics"][0]["questions"][1]
    manual = {"action": "missed", "index": q["index"], "paper_id": q["paper_id"]}
    assert env.client.post(url, json={**manual, "paper_id": 999}).status_code == 404
    assert env.client.post(url, json=manual).json()["paper_review"]["missed"] == 2
    assert env.client.post(url, json={**manual, "action": "correct"}).status_code == 409
    assert env.db.query(models.UserWeakArea).one().total_questions == 2
    assert env.db.query(models.WrongAnswerLog).count() == 2


def test_late_questions_and_partial_credit(env, monkeypatch):
    chunks = []
    text = "\n".join(f"Q{i}. {'word ' * 900}" for i in range(1, 5))
    text += "\nQ5. Solve x + 2 = 5. My answer: 7 Marks: 1/2"

    def extract(db, uid, prompt, **kwargs):
        chunks.append(prompt)
        return {"questions": [paper_row(number="Q5", mark="Marks: 1/2")] if "Solve x + 2" in prompt else []}

    monkeypatch.setattr(study, "ai_json", extract)
    result = env.upload([("long.txt", text.encode(), "text/plain")])
    assert result.status_code == 200, result.text
    assert len(chunks) > 2 and "Q5." in chunks[-1]
    assert result.json()["paper_review"]["files"][0]["warning"]
    topic = result.json()["paper_review"]["topics"][0]
    assert topic["accuracy"] == 50 and topic["missed"] == 1


def test_review_list_is_local_ungraded_and_reusable(env):
    row = {"number": "Q10", "text": "Solve 3x = 9", "topic": "Algebra", "note": "Red cross",
           "credit": 0, "estimate": "incorrect", "mark": "Wrong", "applied": True}
    data = json.dumps({"questions": [row, row]}).encode()
    attachment = ("Test.review.txt", data, "text/plain")
    response = env.upload([attachment])
    assert response.status_code == 200, response.text
    body = response.json()
    assert "Imported" in body["answer"]
    review = body["paper_review"]
    assert review["total"] == 1 and not review["graded"] and not review["estimates"]
    question = review["topics"][0]["questions"][0]
    assert question["note"] == "Red cross" and not question["mark"]
    assert env.db.query(models.UserWeakArea).count() == 0
    url = f"/api/chat/paper-reviews/{body['message_id']}/grade"
    assert env.client.post(url, json={"action": "missed", "paper_id": question["paper_id"], "index": 0}).status_code == 200
    assert env.upload([attachment]).json()["paper_review"]["missed"] == 1
    assert env.db.query(models.WrongAnswerLog).count() == 1


def test_review_lists_reject_invalid_or_mixed_uploads_without_provider(env):
    name = "Test.review.txt"
    for data in (b"not JSON", b'{"questions":[]}', b'{"questions":[{"text":"Missing topic"}]}'):
        assert env.upload([(name, data, "text/plain")]).status_code == 422
    assert env.upload([(name, b"{}", "text/plain"), ("photo.jpg", b"img", "image/jpeg")]).status_code == 422
    assert env.db.query(models.ChatPaper).count() == 0


def test_review_list_with_photos_checks_every_batch_without_assigning_grades(env, monkeypatch):
    import deps
    import io
    from PIL import Image

    seen = []
    def inspect(prompt, images, *args):
        seen.append(len(images))
        assert all(im["mime_type"] == "image/png" for im in images)
        return f"Observation {len(seen)}."

    def combine(prompt, **kwargs):
        assert all(f"Observation {n}." in prompt for n in range(1, 10))
        assert "Algebra" in prompt
        return "Review algebra."

    monkeypatch.setattr(deps, "unified_ai", SimpleNamespace(
        vision_image_limit=3, generate_with_images=inspect, generate=combine))
    files = [("test.review.txt", b'{"questions":[{"topic":"Algebra","text":"Solve 2x = 8."}]}', "text/plain")]
    for i in range(25):
        data = io.BytesIO()
        Image.new("RGB", (12, 20), (i, 0, 0)).save(data, format="PNG")
        files.append((f"photo-{i}.png", data.getvalue(), "image/png"))
    response = env.upload(files)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["images_analyzed"] == 25 and result["files_processed"] == 26
    assert seen == [3] * 8 + [1]
    assert "Review algebra." in result["answer"] and not result["paper_review"]["graded"]
    assert env.db.query(models.UserWeakArea).count() == 0
    assert env.client.get("/api/get_chat_messages", params={"chat_id": env.session.id}).json()[-1]["paper_review"] == result["paper_review"]


def test_upload_limit_and_unreadable_files_do_not_write(env):
    assert env.upload([("test.txt", b"question", "text/plain")] * 11).status_code == 422
    assert env.upload([("empty.txt", b" ", "text/plain")]).status_code == 422
    assert not env.db.query(models.ChatMessage).count()


def test_invalid_ai_result_does_not_save_partial_grades(env, monkeypatch):
    answers = iter([{"questions": [paper_row()]}, {"error": "no model output"}])
    monkeypatch.setattr(study, "ai_json", lambda *a, **k: next(answers))
    files = [(f"{i}.txt", f"Solve x + 2 = 5. My answer: 7 Marks: 0/2 {i}".encode(), "text/plain") for i in range(2)]
    assert env.upload(files).status_code == 502
    assert not env.db.query(models.ChatPaper).count()
    assert not env.db.query(models.WrongAnswerLog).count()


def test_grades_are_local_to_one_question(env, monkeypatch):
    text = b"Q1. Solve x + 2 = 5.\nQ2. Find the slope.\nMy answer: 7\nMarks: 0/2"
    monkeypatch.setattr(study, "ai_json", lambda *a, **k: {"questions": [
        paper_row(estimate="incorrect"), paper_row(number="Q2", question="Find the slope.", topic="Slope"),
        paper_row(number="Q3", question="Invented text"),
    ]})
    report = env.upload([("quiz.txt", text, "text/plain")]).json()["paper_review"]
    assert report["files"][0]["warning"]
    assert report["total"] == 2 and report["missed"] == 1 and not report["estimates"]
    assert report["topics"][0]["topic"] == "Slope"
    assert env.db.query(models.UserWeakArea).one().topic == "Slope"


def test_blank_paper_and_answer_key_never_train_mastery(env, monkeypatch):
    monkeypatch.setattr(study, "ai_json", lambda *a, **k: {"questions": [paper_row(estimate="incorrect")]})
    text = b"Q1. Solve x + 2 = 5.\nAnswer key:\nMy answer: 7\nMarks: 0/2"
    report = env.upload([("practice.txt", text, "text/plain")]).json()["paper_review"]
    assert report["graded"] == report["estimates"] == 0
    assert not env.db.query(models.UserWeakArea).count()
    assert not env.db.query(models.WrongAnswerLog).count()


def test_only_perfect_topic_does_not_create_a_weakness(env, monkeypatch):
    monkeypatch.setattr(study, "ai_json", lambda *a, **k: {"questions": [paper_row(mark="Correct", student="")]})
    report = env.upload([("graded.txt", b"Q1. Solve x + 2 = 5.\nCorrect", "text/plain")]).json()["paper_review"]
    assert report["graded"] == 1 and report["missed"] == 0
    assert not env.db.query(models.UserWeakArea).count()


@pytest.mark.parametrize("count", [10, 50])
def test_queued_chat_upload_reaches_paper_review(env, monkeypatch, tmp_path, count):
    import sys
    import worker
    from routes import ai_jobs

    env.app.include_router(ai_jobs.router)
    monkeypatch.setattr(ai_jobs, "AI_JOB_UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(ai_jobs, "enqueue_ai_job", lambda job_id: str(job_id))
    monkeypatch.setattr(ai_jobs.StorageService, "get_storage", staticmethod(lambda: SimpleNamespace(storage_type="local")))
    monkeypatch.setattr(worker, "SessionLocal", sessionmaker(bind=env.db.bind))
    monkeypatch.setitem(sys.modules, "main", SimpleNamespace(app=env.app))
    monkeypatch.setattr(study, "ai_json", lambda *a, **k: {"questions": [paper_row()]})
    body = {"user_id": "learner", "question": "Flag my mistakes", "paper_review": "true", "chat_id": env.session.id}
    data = {"path": "/api/ask_with_files/", "form_body": json.dumps(body)}
    files = [("files", (f"paper{i}.txt", f"Exam {i}\nQ1. Solve x + 2 = 5. My answer: 7 Marks: 0/2".encode(), "text/plain"))
             for i in range(10)]
    if count == 50:
        from services import document_processor
        files = [("files", picture) for picture in pictures(count)]
        monkeypatch.setattr(document_processor, "ai_transcribe_images",
                            lambda batch, **kw: ["Solve x + 2 = 5. My answer: 7 Marks: 0/2"] * len(batch))
    assert env.client.post("/api/ai/file-route-jobs", data=data, files=files + files[:1]).status_code == 422
    queued = env.client.post("/api/ai/file-route-jobs", data=data, files=files)
    assert queued.status_code == 202, queued.text
    job = env.db.query(models.AIJob).one()
    if count == 50:
        # The worker must not overwrite earlier downloads named image.jpg.
        from contextlib import contextmanager
        from pathlib import Path
        from tempfile import TemporaryDirectory

        remote = {}
        for index, f in enumerate(job.input_json["files"]):
            key = f"images/{index}"
            remote[key] = Path(f["path"]).read_bytes()
            f.update(filename="image.jpg", path=f"s3://test/{key}")
        storage = SimpleNamespace(download_file=lambda key, path: Path(path).write_bytes(remote[key]))
        monkeypatch.setattr(worker.StorageService, "get_storage", staticmethod(lambda: storage))

        # Linux allows deleting open files. Check the Windows requirement at
        # the point where the worker is about to remove its downloads.
        handles = []

        def track_open(path, mode):
            handle = open(path, mode)
            handles.append(handle)
            return handle

        @contextmanager
        def checked_directory():
            with TemporaryDirectory() as directory:
                yield directory
                assert len(handles) == count
                assert all(handle.closed for handle in handles)

        monkeypatch.setattr(worker, "open", track_open, raising=False)
        monkeypatch.setattr(worker, "tempfile", SimpleNamespace(TemporaryDirectory=checked_directory))
    result = worker._process_legacy_file_route({**job.input_json, "auth_user_id": job.user_id})
    assert result["route_result"]["paper_review"]["missed"] == count
    assert env.db.query(models.WrongAnswerLog).count() == count


def test_direct_and_queued_uploads_use_the_larger_body_limit(monkeypatch):
    from middleware import body_limit

    app = FastAPI()
    monkeypatch.setattr(body_limit, "_DEFAULT_MAX", 10)
    monkeypatch.setattr(body_limit, "_UPLOAD_MAX", 100)
    app.add_middleware(body_limit.BodySizeLimitMiddleware)

    @app.post("/api/{path:path}")
    def accepted(path: str):
        return {"ok": True}

    client = TestClient(app)
    assert client.post("/api/ask_simple/", content=b"x" * 20).status_code == 413
    for path in ("/api/ask_with_files/", "/api/ai/file-route-jobs"):
        assert client.post(path, content=b"x" * 20).status_code == 200
        assert client.post(path, content=b"x" * 101).status_code == 413


def pictures(count):
    return [(f"photo-{i}.jpg", f"image-{i}".encode(), "image/jpeg") for i in range(1, count + 1)]


@pytest.mark.parametrize("count, sizes", [(25, [3] * 8 + [1]), (50, [3] * 16 + [2])])
def test_groq_pictures_in_one_weakness_report(env, monkeypatch, count, sizes):
    from services import document_processor
    from services.ai_utils import UnifiedAIClient

    batches, prompts = [], []

    def create(**kwargs):
        content = kwargs["messages"][0]["content"]
        batch = [base64.b64decode(part["image_url"]["url"].split(",")[1]) for part in content[1:]]
        batches.append(batch)
        if len(batch) > 3:
            raise ValueError("This model supports up to 3 images")
        text = "\n".join(
            f"=== PAGE {i} ===\nQ1. Solve x + 2 = 5. My answer: 7 Marks: 0/2"
            for i in range(1, len(batch) + 1)
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))], usage=None)

    def extract(db, uid, prompt, **kwargs):
        prompts.append(prompt)
        return {"questions": [paper_row(picture=i) for i in range(1, 5)]}

    groq = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    client = UnifiedAIClient(groq_client=groq)
    monkeypatch.setattr(client, "_log_usage", lambda *a, **k: None)
    monkeypatch.setattr(document_processor, "_vision_client", lambda: client)
    monkeypatch.setattr(study, "ai_json", extract)
    assert env.upload(pictures(51)).status_code == 422
    assert not batches
    response = env.upload(pictures(count))
    assert response.status_code == 200, response.text
    assert list(map(len, batches)) == sizes
    assert [data for batch in batches for data in batch] == [p[1] for p in pictures(count)]
    assert len(prompts) == (count + 3) // 4  # Text extraction has its own grouping.
    result = response.json()
    assert result["images_analyzed"] == result["files_processed"] == count
    topic = result["paper_review"]["topics"][0]
    assert topic["missed"] == topic["papers_missed"] == count
    assert topic["questions"][-1]["filename"] == f"photo-{count}.jpg"
    assert env.db.query(models.WrongAnswerLog).count() == count
    assert env.db.query(models.ChatMessage).count() == 1


@pytest.mark.parametrize("model, count, limit", [
    ("qwen/qwen3.8-27b", 25, 3),
    ("qwen/qwen3.8-27b", 50, 3),
    ("another-vision-model", 50, 5),
])
def test_normal_chat_combines_every_batch_once(env, monkeypatch, model, count, limit):
    import deps
    from services.ai_utils import UnifiedAIClient

    seen, reports = [], []

    def inspect(prompt, images, max_tokens, temperature):
        start = len(seen) + 1
        assert len(images) == min(limit, count - len(seen))
        seen.extend(img["data"] for img in images)
        assert f"images {start} through {len(seen)} of {count}" in prompt
        return f"Processed through photo {len(seen)}."

    def combine(prompt, max_tokens, temperature):
        reports.append(prompt)
        return f"Summary of all {count} pictures."

    client = UnifiedAIClient(groq_client=object(), groq_vision_model=model)
    monkeypatch.setattr(client, "_call_groq_vision", inspect)
    monkeypatch.setattr(client, "generate", combine)
    monkeypatch.setattr(deps, "unified_ai", client)
    monkeypatch.setattr(chat, "_store_chat_upload", lambda *args: "fixture")
    response = env.upload(pictures(count), paper_review="false", question="Compare these pictures.")
    assert response.status_code == 200, response.text
    assert response.json()["images_analyzed"] == count
    assert seen == [p[1] for p in pictures(count)]
    assert len(reports) == 1
    for end in [*range(limit, count, limit), count]:
        assert reports[0].count(f"Processed through photo {end}.") == 1
    assert env.db.query(models.ChatMessage).one().ai_response == f"Summary of all {count} pictures."


def test_mid_review_provider_failure_stops_without_saving_a_partial_report(env, monkeypatch):
    from services import document_processor
    from services.ai_utils import UnifiedAIClient
    from services.api_key_pool import ApiKeyPoolExhausted

    calls = []

    def inspect(prompt, images, max_tokens, temperature):
        calls.append(len(images))
        if len(calls) == 2:
            raise ApiKeyPoolExhausted("quota exceeded", provider="groq")
        return "\n".join(f"=== PAGE {i} ===\nQuestion {i}" for i in range(1, 4))

    client = UnifiedAIClient(groq_client=object())
    monkeypatch.setattr(client, "_call_groq_vision", inspect)
    monkeypatch.setattr(document_processor, "_vision_client", lambda: client)
    response = env.upload(pictures(25))
    assert response.status_code == 429
    assert calls == [3, 3]
    assert env.db.query(models.ChatMessage).count() == 0
    assert env.db.query(models.WrongAnswerLog).count() == 0
    assert env.db.query(models.ChatPaper).count() == 0


def test_review_resumes_after_throttle_during_ocr_and_question_extraction(env, monkeypatch):
    from services import document_processor
    from services.ai_utils import UnifiedAIClient
    from services.api_key_pool import ApiKeyPoolExhausted

    batches, prompts, waits = [], [], []

    def inspect(prompt, images, max_tokens, temperature):
        batches.append([image["data"] for image in images])
        if len(batches) == 2:
            raise ApiKeyPoolExhausted("quota", provider="groq", reset_after_seconds=47)
        if len(batches) == 4:
            raise ApiKeyPoolExhausted("quota", provider="groq", reset_after_seconds=180)
        return "\n".join(
            f"=== PAGE {i} ===\nQ1. Solve x + 2 = 5. My answer: 7 Marks: 0/2"
            for i in range(1, len(images) + 1)
        )

    def extract(db, uid, prompt, **kwargs):
        prompts.append(prompt)
        if len(prompts) == 2:
            raise ApiKeyPoolExhausted("quota", provider="groq", reset_after_seconds=240)
        return {"questions": [paper_row(picture=i) for i in range(1, 5)]}

    client = UnifiedAIClient(groq_client=object())
    monkeypatch.setattr(client, "_call_groq_vision", inspect)
    monkeypatch.setattr(document_processor, "_vision_client", lambda: client)
    monkeypatch.setattr(study, "ai_json", extract)
    monkeypatch.setattr(chat_papers, "time", SimpleNamespace(sleep=waits.append))
    first = env.upload(pictures(8))
    assert first.status_code == 429 and first.headers["retry-after"] == "180"
    assert waits == [47]
    assert [b[0] for b in batches] == [b"image-1", b"image-4", b"image-4", b"image-7"]
    second = env.upload(pictures(8))
    assert second.status_code == 429 and second.headers["retry-after"] == "240"
    assert len(batches) == 5 and batches[-1] == [b"image-7", b"image-8"]
    assert env.db.query(models.ChatMessage).count() == env.db.query(models.WrongAnswerLog).count() == 0

    result = env.upload(pictures(8))
    assert result.status_code == 200, result.text
    assert result.json()["paper_review"]["missed"] == 8
    assert len(batches) == 5 and len(prompts) == 3 and prompts[1] == prompts[2]
    assert env.db.query(models.ChatMessage).count() == 1
    assert env.db.query(models.WrongAnswerLog).count() == 8
    assert not any(key.startswith("bw:paper-batch:") for key in redis_cache._fallback)


def test_review_progress_is_private_to_one_chat_and_expires(env, monkeypatch):
    clock = SimpleNamespace(monotonic=lambda: 100)
    monkeypatch.setattr(redis_cache, "time", clock)
    def read(uid, chat_id, value):
        return chat_papers.ReviewProgress(uid, chat_id).run("ocr", "same image", lambda: value)

    assert read(1, 3, "first") == "first"
    assert read(1, 3, "unused") == "first"
    assert read(2, 3, "different owner") == "different owner"
    assert read(1, 4, "different chat") == "different chat"
    clock.monotonic = lambda: 3701
    assert read(1, 3, "new scan") == "new scan"


def test_missing_ocr_page_is_retried_with_its_original_filename(env, monkeypatch):
    from services import document_processor

    def transcribe(batch, **kwargs):
        return ["" if img["data"] == b"image-3" else "My text" for img in batch]

    monkeypatch.setattr(document_processor, "ai_transcribe_images", transcribe)
    response = env.upload(pictures(4))
    assert response.status_code == 422 and "photo-3.jpg" in response.text
    assert not env.db.query(models.ChatMessage).count()
