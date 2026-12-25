"""Loopback-only study demo using real routes, DB and worker.
Uses a separate SQLite database. --enable-ai enables configured providers; no AI is simulated.
"""

import argparse, json, os, secrets, sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / ".local/study-demo"
LOCAL.mkdir(parents=True, exist_ok=True)
LOCAL.chmod(0o700)
sys.path.insert(0, str(ROOT / "backend"))
parser = argparse.ArgumentParser()
parser.add_argument("--port", type=int, default=4176)
parser.add_argument("--build-dir", default="/tmp/cerbyl-study-build")
parser.add_argument("--enable-ai", action="store_true")
parser.add_argument("--worker", action="store_true")
args = parser.parse_args()
if args.enable_ai:
    from env_loader import load_backend_env

    load_backend_env()
os.environ["CERBYL_NO_ENV_FILES"] = "1"
os.environ["DATABASE_URL"] = "sqlite:///" + str(LOCAL / "study.db")
os.environ["REDIS_URL"] = "redis://127.0.0.1:6387/0"
os.environ["AI_JOB_QUEUE_NAME"] = "cerbyl:study-demo:jobs"
os.environ["STORAGE_TYPE"] = "local"
os.environ["UPLOAD_DIR"] = str(LOCAL / "uploads")
secret = LOCAL / "session.key"
if not secret.exists():
    secret.write_text(secrets.token_urlsafe(48))
    secret.chmod(0o600)
os.environ["SECRET_KEY"] = secret.read_text().strip()
from fastapi import FastAPI, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
import models as m
from database import Base, engine, SessionLocal, get_db
from deps import get_current_user
from services.auth_tokens import create_user_access_token
from services.study import seed_catalog
from routes import study, chat, learningpath, flashcards, notes, ai_jobs, context, questions, roadmaps, weakness
from worker import process_job

Base.metadata.create_all(engine)
# These analytics tables are migration-owned rather than ORM-mapped.
import importlib.util
from alembic.migration import MigrationContext
from alembic.operations import Operations

migration_path = next((ROOT / "backend/alembic/versions").glob("8daf5b6d92ed*.py"))
spec = importlib.util.spec_from_file_location("demo_analytics_schema", migration_path)
raw_schema = importlib.util.module_from_spec(spec)
spec.loader.exec_module(raw_schema)
with engine.begin() as connection:
    with Operations.context(MigrationContext.configure(connection)):
        raw_schema.upgrade()
with SessionLocal() as db:
    user = db.query(m.User).filter_by(username="study.demo").first()
    if not user:
        password = secrets.token_urlsafe(18)
        user = m.User(
            username="study.demo",
            email="study-demo@example.test",
            first_name="Aarav",
            last_name="Demo",
            hashed_password=PasswordHasher().hash(password),
        )
        db.add(user)
        db.commit()
        (LOCAL / "credentials.json").write_text(
            json.dumps({"username": user.username, "password": password})
        )
        (LOCAL / "credentials.json").chmod(0o600)
    seed_catalog(db)
app = FastAPI(title="Cerbyl isolated study demo")
for module in (study, chat, learningpath, flashcards, notes, ai_jobs, context, questions, roadmaps, weakness):
    app.include_router(module.router)


@app.post("/api/demo-session")
def demo_session(db: Session = Depends(get_db)):
    user = db.query(m.User).filter_by(username="study.demo").one()
    return {"access_token": create_user_access_token(user), "username": user.username}


@app.post("/api/token")
def token(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(m.User).filter_by(username=form.username).first()
    valid = False
    if user:
        try:
            valid = PasswordHasher().verify(user.hashed_password, form.password)
        except (VerificationError, InvalidHashError):
            pass
    if not valid:
        raise HTTPException(401, "Incorrect username or password")
    return {"access_token": create_user_access_token(user), "token_type": "bearer"}


@app.get("/api/me")
def me(user=Depends(get_current_user)):
    return {
        k: getattr(user, k)
        for k in ("id", "username", "email", "first_name", "last_name", "account_role")
    }


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "isolated_study_demo", "ai_enabled": args.enable_ai}


@app.get("/workflow", response_class=HTMLResponse)
def workflow():
    return """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Cerbyl · Study workflow</title><style>body{font:16px/1.7 system-ui;background:#181917;color:#eee9df;max-width:760px;margin:8vh auto;padding:24px}h1{font-size:40px;line-height:1.15;letter-spacing:-1px}p,li{color:#b8b2a9}a{color:#dfbf96}button{background:#dfbf96;border:0;border-radius:7px;padding:15px 24px;font:600 15px system-ui;cursor:pointer}li{margin:14px 0}small{color:#c9aa80}</style><small>CERBYL / ISOLATED LOCAL DEMO</small><h1>From a school paper<br>to your next learning step.</h1><p>CBSE Classes 10–12, NEET (UG) and custom syllabuses. This uses a separate demo account and database.</p><ol><li>Open the workspace, select CBSE Class 10 and choose Mathematics → Probability.</li><li>Upload the <a href="/sample-paper.json" download>original sample paper</a> from this demo. Review its questions, marks and chapter tags, then confirm.</li><li>Attempt the paper. Choose some wrong answers, save, reload, and submit.</li><li>Use the results to create mistake flashcards, open a chapter-bound AI conversation, and create a learning path.</li><li>Open My syllabus to create your own subjects and chapters.</li></ol><p>The automated browser walkthrough and screenshots are saved in <code>artifacts/study-workflow/</code>. AI features use configured providers when this server starts with --enable-ai; no generated response is simulated.</p><button onclick="start()">Open the study workspace →</button><p id="error"></p><script>async function start(){try{const r=await fetch('/api/demo-session',{method:'POST'});if(!r.ok)throw Error('Could not open demo');const d=await r.json();localStorage.setItem('token',d.access_token);localStorage.setItem('username',d.username);sessionStorage.setItem('safetyAccepted','true');location.href='/study';}catch(e){document.querySelector('#error').textContent=e.message;}}</script></html>"""


@app.get("/sample-paper.json")
def sample():
    return FileResponse(
        ROOT / "backend/data/study/sample-paper.json",
        filename="cerbyl-original-probability.json",
    )


build = Path(args.build_dir).resolve()


@app.get("/{path:path}")
def frontend(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Endpoint outside this isolated study demo")
    candidate = (build / path).resolve()
    if not candidate.is_relative_to(build):
        raise HTTPException(404)
    if candidate.is_file():
        return FileResponse(candidate, headers={"Cache-Control": "no-store"})
    if path.startswith("static/"):
        raise HTTPException(404)
    return FileResponse(build / "index.html", headers={"Cache-Control": "no-store"})


def local_worker():
    while True:
        with SessionLocal() as db:
            ids = [
                x.id
                for x in db.query(m.AIJob)
                .filter(m.AIJob.status.in_(["queued", "retrying"]))
                .order_by(m.AIJob.id)
                .limit(5)
            ]
        for jid in ids:
            process_job(jid)
        time.sleep(1)


if __name__ == "__main__":
    if args.worker:
        local_worker()
    else:
        import uvicorn, subprocess, atexit

        child = subprocess.Popen(
            [sys.executable, __file__, "--worker"]
            + (["--enable-ai"] if args.enable_ai else [])
        )
        atexit.register(child.terminate)
        uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
