"""Isolated local B2B demo: real institution routes and a separate SQLite DB.
Run: python backend/scripts/b2b_demo.py --build-dir /tmp/cerbyl-b2b-build
Use --tools for personal tools. --enable-ai also enables configured provider keys and a local worker.
"""
import argparse
import json
import os
import secrets
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCAL = Path(os.environ.get('CERBYL_B2B_DEMO_DIR', ROOT / '.local' / 'b2b-demo')).resolve()
LOCAL.mkdir(parents=True, exist_ok=True)
os.chmod(LOCAL, 0o700)
ENABLE_AI = '--enable-ai' in sys.argv
TOOLS = ENABLE_AI or '--tools' in sys.argv
if ENABLE_AI:
    from dotenv import dotenv_values
    for path in (ROOT / '.env', ROOT / 'backend/.env', ROOT / 'backend/.env.ai.local'):
        for key, value in dotenv_values(path).items():
            if value and key.startswith(('GROQ_', 'GOOGLE_GENERATIVE_AI_', 'GEMINI_', 'OPENAI_', 'MISTRAL_', 'CEREBRAS_')) and 'KEY' in key:
                os.environ[key] = value
os.environ['REDIS_URL'] = 'redis://127.0.0.1:6388/0'
os.environ['AI_JOB_QUEUE_NAME'] = 'cerbyl:b2b-local:' + LOCAL.name
os.environ['CERBYL_NO_ENV_FILES'] = '1'
os.environ['DATABASE_URL'] = 'sqlite:///' + str(LOCAL / 'classroom.db')
os.environ['STORAGE_TYPE'] = 'local'
os.environ['UPLOAD_DIR'] = str(LOCAL / 'uploads')
secret_file = LOCAL / 'session.key'
if not secret_file.exists():
    secret_file.write_text(secrets.token_urlsafe(48)); secret_file.chmod(0o600)
os.environ['SECRET_KEY'] = secret_file.read_text().strip()
sys.path.insert(0,str(ROOT/'backend'))
import models
from database import Base, engine, SessionLocal, get_db
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import FastAPI, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from routes.institution import router
from routes.product import router as product_router
from deps import get_current_user
from services.auth_tokens import create_user_access_token

CREDENTIALS = LOCAL / 'credentials.json'

def upgrade_demo_schema():
    # create_all skips existing tables in older, persistent SQLite demos.
    with engine.begin() as conn:
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        for table, fields in (
            ("class_sections", (
                ("group_id", "INTEGER REFERENCES organization_groups(id) ON DELETE SET NULL"),
            )),
            ("organization_invites", (
                ("delivery", "VARCHAR(20) NOT NULL DEFAULT 'link'"),
                ("delivered_at", "DATETIME"), ("delivery_error", "VARCHAR(200)"),
            )),
            ("reminders", (
                ("timezone_name", "VARCHAR(64)"),
                ("due_at_utc", "DATETIME"), ("notify_at_utc", "DATETIME"),
            )),
            ("learning_checkpoints", (
                ("material_id", "INTEGER REFERENCES course_materials(id) ON DELETE SET NULL"),
                ("due_at", "DATETIME"), ("written_prompt", "TEXT"), ("written_rubric", "TEXT"),
                ("launch_key", "VARCHAR(36)"),
            )),
            ("checkpoint_attempts", (
                ("written_response", "TEXT"), ("estimate_job_id", "INTEGER REFERENCES ai_jobs(id) ON DELETE SET NULL"),
            )),
        ):
            existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            for name, definition in fields:
                if name not in existing:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_class_sections_group_id ON class_sections(group_id)")
        conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_reminders_notify_at_utc ON reminders(notify_at_utc)")
        conn.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS uq_checkpoint_launch ON learning_checkpoints(section_id, launch_key)")
        columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(notifications)")}
        for name, definition in (
            ("source_id", "INTEGER"),
            ("occurrence_key", "VARCHAR(160)"),
            ("due_at", "DATETIME"),
            ("action_url", "VARCHAR(500)"),
            ("cancelled", "BOOLEAN NOT NULL DEFAULT 0"),
        ):
            if name not in columns:
                conn.exec_driver_sql(f"ALTER TABLE notifications ADD COLUMN {name} {definition}")
        conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_notifications_source_id ON notifications(source_id)")
        if "occurrence_key" not in columns:
            conn.exec_driver_sql("CREATE UNIQUE INDEX uq_notifications_occurrence_key ON notifications(occurrence_key)")

def seed():
    Base.metadata.create_all(engine)
    upgrade_demo_schema()
    if TOOLS:
        from services.study import seed_catalog
        import importlib.util
        from alembic.migration import MigrationContext
        from alembic.operations import Operations
        # These tables are managed by Alembic outside the ORM metadata.
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                for revision in ('8daf5b6d92ed', '461b429293bf'):
                    path = next((ROOT / 'backend/alembic/versions').glob(f'{revision}*.py'))
                    spec = importlib.util.spec_from_file_location(f'demo_schema_{revision}', path)
                    schema = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(schema)
                    schema.upgrade()
        with SessionLocal() as db:
            seed_catalog(db)
    current = datetime.now(timezone.utc).replace(tzinfo=None)
    if CREDENTIALS.exists():
        credentials = json.loads(CREDENTIALS.read_text())
        with SessionLocal() as db:
            expired = db.query(models.OrganizationLicense).join(models.Organization).filter(
                models.Organization.slug.in_(('northstar-b2b-demo', 'meridian-b2b-demo')),
                models.OrganizationLicense.plan == 'demo',
                models.OrganizationLicense.expires_at <= current,
            )
            for license in expired:
                license.expires_at = current + timedelta(days=90)
            db.commit()
        return credentials
    db=SessionLocal(); credentials=[]; ph=PasswordHasher()
    for slug, name, course_title in [('northstar','Northstar Coaching · Demo','Probability foundations'),('meridian','Meridian Training · Demo','Workplace numeracy')]:
        if db.query(models.Organization).filter_by(slug=slug+'-b2b-demo').first():
            raise RuntimeError('Demo already exists but credentials are missing. Use the existing database credentials or a new demo directory; users were not overwritten.')
        org=models.Organization(name=name,slug=slug+'-b2b-demo',institution_type='coaching' if slug=='northstar' else 'training');db.add(org);db.flush()
        db.add(models.OrganizationLicense(organization_id=org.id,plan='demo',seat_limit=25,expires_at=current+timedelta(days=90)))
        people={}
        for role,first in [('owner','Alex'),('educator','Maya'),('student','Aarav'),('student2','Riya')]:
            label={'educator':'teacher','student2':'student2'}.get(role,role)
            password=secrets.token_urlsafe(14)+'!7'
            user=models.User(username=f'{slug}.{label}',email=f'{slug}.{label}@example.com',first_name=first,last_name=name.split()[0],account_role='educator' if role in {'owner','educator'} else 'student',hashed_password=ph.hash(password),school_university=name)
            db.add(user);db.flush();people[role]=user
            db.add(models.OrganizationMembership(organization_id=org.id,user_id=user.id,role='student' if role=='student2' else role))
            credentials.append({'company':name,'role':label,'username':user.username,'email':user.email,'password':password,'portal':'/company' if role=='owner' else '/educator' if role=='educator' else '/student'})
        term=models.AcademicTerm(organization_id=org.id,name='September cohort',starts_on=date.today()-timedelta(days=7),ends_on=date.today()+timedelta(days=90),is_current=True);db.add(term);db.flush()
        course=models.Course(organization_id=org.id,code='FOUND101',title=course_title,description='Fictional demonstration course.',created_by=people['owner'].id);db.add(course);db.flush()
        section=models.ClassSection(course_id=course.id,academic_term_id=term.id,name='Evening cohort',instructor_id=people['educator'].id,schedule_text='Tue & Thu · 6 pm IST',room='Online classroom');db.add(section);db.flush()
        for role in ['student','student2']:db.add(models.Enrollment(section_id=section.id,student_id=people[role].id))
        lesson=models.LearningLesson(section_id=section.id,title='Count every possible outcome',objective='Explain why probability uses all equally likely outcomes.',content='A bag contains three blue counters and one gold counter.\n\nThere are four counters altogether. Each is equally likely to be selected. The probability of gold is the number of gold counters divided by the number of all counters: 1 / 4.\n\nA common error is dividing by only the three blue counters. That excludes the gold counter from the total.\n\nTry a fresh example: if the bag contains two gold and three blue counters, the probability of gold is 2 / 5.\n\nThis lesson is prepared demonstration content reviewed for this sample.',position=1,minutes=5,status='published',created_by=people['educator'].id);db.add(lesson)
        questions=[{'prompt':'Three blue counters and one gold: what is the probability of gold?', 'options':['1/3','1/4','3/4','1/2'],'correct_index':1,'explanation':'One favourable outcome divided by four equally likely outcomes gives 1/4.','source':'Count every possible outcome · paragraphs 1–2'}, {'prompt':'Two gold and three blue counters: what is the probability of gold?', 'options':['2/3','3/5','2/5','1/5'],'correct_index':2,'explanation':'There are two gold counters out of five total counters, so the probability is 2/5.','source':'Count every possible outcome · fresh example'}]
        check=models.LearningCheckpoint(section_id=section.id,title='Probability: check your reasoning',concept='Counting outcomes',questions=questions,status='published',approved_by=people['educator'].id,approved_at=datetime.now(),created_by=people['educator'].id);db.add(check);db.flush()
        results=[{**q,'chosen_index':i,'confidence':3,'is_correct':i==q['correct_index']} for q,i in zip(questions,[0,2])]
        db.add(models.CheckpointAttempt(checkpoint_id=check.id,student_id=people['student2'].id,answers=[0,2],confidence=[3,3],results=results,score_percent=50))
        assignment=models.Assignment(section_id=section.id,title='Explain the denominator',description='A bag has three blue counters and one gold. Explain your answer in your own words and give a second example.',points_possible=10,rubric_text='4 points: counts all outcomes. 4 points: correct probability. 2 points: a clear explanation.',estimated_minutes=10,created_by=people['educator'].id,due_at=datetime.now()+timedelta(days=3));db.add(assignment);db.flush()
        db.add(models.Submission(assignment_id=assignment.id,student_id=people['student2'].id,status='submitted',content_text='I think the probability is one third, because there are three blue counters.',submitted_at=datetime.now()))
        db.add(models.LearningIntervention(section_id=section.id,student_id=people['student'].id,created_by=people['educator'].id,title='Explain your reasoning before we meet',instructions='Read the lesson and explain why every counter belongs in the denominator. Then give a new example using two gold counters and three blue counters.',evidence={'basis':'teacher_observation'},due_at=datetime.now()+timedelta(days=2)))
        db.add(models.Announcement(section_id=section.id,author_id=people['educator'].id,title='Welcome to your cohort',body='Start with your learning plan. Read the lesson, try the checkpoint, and ask your teacher privately if you need help.'))
        db.add(models.OrganizationAudit(organization_id=org.id,actor_id=people['owner'].id,action='demo_created',detail='Fictional company, people and coursework created for local product testing.'))
    visitor_password = secrets.token_urlsafe(14) + '!7'
    visitor = models.User(username='pilot.invitee', email='pilot.invitee@example.com', first_name='Isha',
                          account_role='learner', hashed_password=ph.hash(visitor_password))
    db.add(visitor)
    credentials.append({'role': 'invitee', 'username': visitor.username, 'email': visitor.email, 'password': visitor_password})
    db.commit();db.close()
    CREDENTIALS.write_text(json.dumps(credentials,indent=2));CREDENTIALS.chmod(0o600)
    return credentials


def make_app(build_dir):
    app=FastAPI(title='Cerbyl isolated B2B demo')
    app.add_middleware(CORSMiddleware,allow_origins=['http://localhost:4174','http://127.0.0.1:4174'],allow_methods=['*'],allow_headers=['*'])
    app.include_router(router)
    app.include_router(product_router)
    if TOOLS:
        from routes import (study, chat, learningpath, flashcards, notes, ai_jobs, context, questions,
                            roadmaps, weakness, analytics, gamification, social, search, searchhub,
                            notifications, friends, playlists, reviews, media, intelligence, knowledge_tracing,
                            battles, sharing, reminders, imports)
        for module in (study, chat, learningpath, flashcards, notes, ai_jobs, context, questions,
                       roadmaps, weakness, analytics, gamification, social, search, searchhub,
                       notifications, friends, playlists, reviews, media, intelligence, knowledge_tracing,
                       battles, sharing, reminders, imports):
            app.include_router(module.router)
        app.include_router(social.ws_router)
        from question_bank import register_question_bank_api
        from flashcard_api_minimal import register_flashcard_api_minimal
        from deps import unified_ai
        register_question_bank_api(app, unified_ai, get_db)
        register_flashcard_api_minimal(app)
    if not ENABLE_AI:
        @app.middleware('http')
        async def disable_generation(request, call_next):
            if request.url.path.endswith('/studio/generate'):
                from fastapi.responses import JSONResponse
                return JSONResponse({'detail':'AI is disabled in this preview. Start the demo with --enable-ai or create a draft manually.'}, status_code=503)
            return await call_next(request)
    @app.post('/api/token')
    def token(form: OAuth2PasswordRequestForm=Depends(),db:Session=Depends(get_db)):
        u=db.query(models.User).filter(models.User.username==form.username.strip()).first()
        valid=False
        if u:
            try:valid=PasswordHasher().verify(u.hashed_password,form.password)
            except (VerificationError,InvalidHashError):pass
        if not valid:raise HTTPException(401,'Incorrect username or password.')
        return {'access_token':create_user_access_token(u),'token_type':'bearer'}
    # Demo-only one-click sign-in for the fictional accounts in credentials.json,
    # so a reviewer can open each role in its own browser origin. Local only.
    demo_users={c['username'] for c in json.loads(CREDENTIALS.read_text())} if CREDENTIALS.exists() else set()
    @app.get('/demo-login')
    def demo_login(user:str,next:str='/',db:Session=Depends(get_db)):
        if user not in demo_users:raise HTTPException(404,'Not a demo account.')
        if not next.startswith('/') or next.startswith('//'):next='/'
        u=db.query(models.User).filter(models.User.username==user).first()
        if not u:raise HTTPException(404,'Not a demo account.')
        js=lambda v:json.dumps(v).replace('<',chr(92)+'u003c')
        page=("<!doctype html><meta charset=utf-8><title>Signing in</title><script>"
              f"localStorage.clear();sessionStorage.clear();localStorage.setItem('token',{js(create_user_access_token(u))});"
              f"localStorage.setItem('username',{js(user)});location.replace({js(next)});</script>")
        return HTMLResponse(page,headers={'Cache-Control':'no-store'})
    @app.get('/api/me')
    def me(user=Depends(get_current_user)):
        return {'id':user.id,'username':user.username,'email':user.email,'first_name':user.first_name,'last_name':user.last_name,'account_role':user.account_role}
    @app.get('/api/health')
    def health():return {'status':'ok','mode':'isolated_local_b2b_demo'}
    @app.get('/{path:path}')
    def frontend(path:str):
        if path.startswith('api/'):raise HTTPException(404,'This endpoint is outside the local B2B demo.')
        candidate=(build_dir/path).resolve()
        if not candidate.is_relative_to(build_dir):raise HTTPException(404)
        # This preview is rebuilt in place. Never reuse an earlier app shell or
        # return HTML for a JavaScript/CSS chunk removed by a newer build.
        if candidate.is_file():return FileResponse(candidate,headers={'Cache-Control':'no-store'})
        if path.startswith('static/'):raise HTTPException(404,'Preview asset no longer exists. Reload the page.')
        return FileResponse(build_dir/'index.html',headers={'Cache-Control':'no-store'})
    return app

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--build-dir',default=str(ROOT/'build'));parser.add_argument('--seed-only',action='store_true');parser.add_argument('--port',type=int,default=4174);parser.add_argument('--tools', action='store_true')
    parser.add_argument('--enable-ai', action='store_true')
    parser.add_argument('--worker', action='store_true')
    args=parser.parse_args()
    if args.worker:
        import time
        from worker import process_job
        while True:
            with SessionLocal() as db:
                ids = [r.id for r in db.query(models.AIJob).filter(models.AIJob.status.in_(['queued','retrying'])).order_by(models.AIJob.id).limit(10)]
            for jid in ids:
                process_job(jid)
            time.sleep(1)
    rows=seed()
    print(f'Demo accounts ready. Private credentials: {CREDENTIALS}')
    if not args.seed_only:
        build=Path(args.build_dir).resolve()
        if not (build/'index.html').exists():raise SystemExit('Build the web app first and pass --build-dir.')
        import uvicorn
        app = make_app(build)
        if ENABLE_AI:
            import subprocess, atexit
            child = subprocess.Popen([sys.executable, __file__, '--worker', '--enable-ai'])
            atexit.register(child.terminate)
        uvicorn.run(app,host='127.0.0.1',port=args.port,access_log=False)
