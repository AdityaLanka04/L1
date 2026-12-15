"""Account quota regressions using a real database and a clock crossing midnight."""
import importlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services import token_limits, token_usage_window
from services.subscription_catalog import get_plan


@pytest.fixture
def clock(monkeypatch):
    class Clock(datetime):
        current = datetime(2026, 12, 15, 18, 29, 59, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)

    monkeypatch.setattr(token_limits, 'datetime', Clock)
    monkeypatch.setattr(token_usage_window, 'datetime', Clock)
    monkeypatch.setattr(token_usage_window, 'TOKEN_LIMIT_TIMEZONE', 'Asia/Kolkata')
    monkeypatch.setattr(token_limits, 'TOKEN_LIMIT_TIMEZONE', 'Asia/Kolkata')
    return Clock


@pytest.fixture
def db():
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
    with engine.begin() as conn:
        conn.execute(text('''CREATE TABLE user_activity_log (
            user_id INTEGER, tool_name TEXT, action TEXT, tokens_used INTEGER,
            timestamp TIMESTAMP, metadata TEXT
        )'''))
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()


def log_usage(db, when, tokens, user_id=1, source='model_usage'):
    db.execute(text('''INSERT INTO user_activity_log
        (user_id, tool_name, action, tokens_used, timestamp, metadata)
        VALUES (:uid, 'ai_chat', 'ai_generate', :tokens, :timestamp, :metadata)'''), {
        'uid': user_id, 'tokens': tokens,
        'timestamp': when.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M:%S.%f'),
        'metadata': json.dumps({'event_type': 'ai_usage', 'token_source': source}),
    })
    db.commit()


@pytest.mark.parametrize('plan_id', ['starter', 'pro', 'power'])
def test_exhausted_account_resets_exactly_at_ist_midnight(db, clock, monkeypatch, plan_id):
    monkeypatch.setattr(token_limits, 'get_user_plan_id', lambda *_: plan_id)
    user = SimpleNamespace(id=1)
    allowance = get_plan(plan_id)['included_tokens_daily']
    log_usage(db, clock.current, allowance)
    before = token_limits.get_token_limit_state(db, user)
    assert before['allowed'] is False
    assert before['remaining_tokens'] == 0
    assert before['reset_after_seconds'] == 1
    assert before['reset_at'] == '2026-12-15T18:30:00+00:00'

    clock.current += timedelta(seconds=1)
    after = token_limits.get_token_limit_state(db, user)
    assert after['allowed'] is True
    assert after['used_tokens'] == 0
    assert after['remaining_tokens'] == allowance
    assert after['reset_after_seconds'] == 86400
    assert after['window_days'] == 1
    assert after['reset_at'] == '2026-12-16T18:30:00+00:00'

    log_usage(db, clock.current, 250)
    assert token_limits.get_token_limit_state(db, user)['used_tokens'] == 250
    clock.current += timedelta(days=3)
    assert token_limits.get_token_limit_state(db, user)['used_tokens'] == 0
    assert db.execute(text('SELECT COUNT(*) FROM user_activity_log')).scalar_one() == 2


def test_usage_boundaries_filters_and_overview_agree(db, clock, monkeypatch):
    clock.current += timedelta(seconds=1)
    start, end = token_usage_window.account_usage_window()
    log_usage(db, start - timedelta(microseconds=1), 100000)
    log_usage(db, start, 600)
    log_usage(db, start, 5000, source='estimated')
    log_usage(db, start, 5000, user_id=2)
    log_usage(db, end, 100000)
    monkeypatch.setattr(token_limits, 'get_user_plan_id', lambda *_: 'starter')
    state = token_limits.get_token_limit_state(db, SimpleNamespace(id=1))
    overview = token_limits.get_token_usage_snapshot(db, 1, included_tokens=100000)
    assert state['used_tokens'] == overview['total_tokens'] == 600
    assert overview['ai_requests'] == 1
    assert overview['top_tools'] == [{'tool_name': 'ai_chat', 'usage_count': 1, 'tokens_used': 600}]
    assert overview['reset_at'] == state['reset_at']
    assert overview['timezone'] == 'Asia/Kolkata'


def test_empty_account_still_has_reset_time(db, clock):
    overview = token_limits.get_token_usage_snapshot(db, 1, included_tokens=100000)
    assert overview['total_tokens'] == 0
    assert overview['reset_after_seconds'] == 1


def test_unlimited_account_stays_unlimited(db, clock, monkeypatch):
    monkeypatch.setattr(token_limits, 'get_user_plan_id', lambda *_: 'unlimited')
    log_usage(db, clock.current, 10000000)
    state = token_limits.get_token_limit_state(db, SimpleNamespace(id=1))
    assert state['allowed'] and state['unlimited']
    assert state['remaining_tokens'] is None
    assert state['reset_at'] is None


@pytest.mark.parametrize('instant,expected_hours', [
    ('2026-03-08T12:00:00+00:00', 23),
    ('2026-11-01T12:00:00+00:00', 25),
])
def test_configured_calendar_day_handles_dst(monkeypatch, instant, expected_hours):
    monkeypatch.setattr(token_usage_window, 'TOKEN_LIMIT_TIMEZONE', 'America/New_York')
    start, end = token_usage_window.account_usage_window(datetime.fromisoformat(instant))
    assert (end - start).total_seconds() == expected_hours * 3600


def test_daily_warning_can_be_sent_again_after_reset(db, clock, monkeypatch):
    import activity_logger
    monkeypatch.setattr(activity_logger, 'engine', db.get_bind())
    monkeypatch.setattr(activity_logger, 'datetime', clock)
    monkeypatch.setattr(activity_logger, '_ACTIVITY_TABLE_READY', False)
    with db.get_bind().begin() as conn:
        conn.execute(text('CREATE TABLE users (id INTEGER PRIMARY KEY)'))
        conn.execute(text('CREATE TABLE comprehensive_user_profiles (user_id INTEGER, subscription_tier TEXT)'))
        conn.execute(text('INSERT INTO users VALUES (1)'))
        conn.execute(text("INSERT INTO comprehensive_user_profiles VALUES (1, 'starter')"))
    sent = []
    monkeypatch.setattr(activity_logger, '_token_notification_exists',
                        lambda conn, uid, kind, start: any(t == kind and stamp >= start for t, stamp, _ in sent))
    monkeypatch.setattr(activity_logger, '_insert_token_notification',
                        lambda conn, uid, kind, title, message: sent.append((kind, clock.current, message)))
    log_usage(db, clock.current, 100000)
    activity_logger._maybe_create_token_usage_notifications(1, 100000)
    activity_logger._maybe_create_token_usage_notifications(1, 100000)
    assert len(sent) == 1
    assert 'daily AI tokens' in sent[0][2]
    clock.current += timedelta(seconds=1)
    assert activity_logger.get_user_token_usage(1) == 0
    log_usage(db, clock.current, 100000)
    activity_logger._maybe_create_token_usage_notifications(1, 100000)
    assert len(sent) == 2


def test_http_request_unblocks_after_midnight(db, clock, monkeypatch):
    # Isolate unrelated provider initialization; exercise the real quota middleware.
    deps = ModuleType('deps')
    for key, value in {'ALGORITHM': 'HS256', 'JWT_AUDIENCE': 'test',
                       'JWT_ISSUER': 'test', 'SECRET_KEY': 'test'}.items():
        setattr(deps, key, value)
    monkeypatch.setitem(sys.modules, 'deps', deps)
    middleware = importlib.import_module('middleware.token_limit')
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    user = SimpleNamespace(id=1, email='learner@example.test')
    monkeypatch.setattr(middleware, 'SessionLocal', sessionmaker(bind=db.get_bind()))
    monkeypatch.setattr(middleware, '_request_subject', lambda request: 'learner')
    monkeypatch.setattr(middleware, '_find_user', lambda *args: user)
    monkeypatch.setattr(middleware, '_subject_bypasses_token_limit', lambda *args: False)
    monkeypatch.setattr(token_limits, 'get_user_plan_id', lambda *args: 'starter')
    app = FastAPI()
    app.add_middleware(middleware.TokenLimitMiddleware)

    @app.post('/api/ask')
    def ask():
        return {'answer': 'ok'}

    log_usage(db, clock.current, 100000)
    with TestClient(app) as client:
        blocked = client.post('/api/ask')
        assert blocked.status_code == 429
        assert blocked.json()['window_days'] == 1
        assert blocked.headers['X-TokenLimit-Reset-After'] == '1'
        clock.current += timedelta(seconds=1)
        allowed = client.post('/api/ask')
        assert allowed.status_code == 200
        assert allowed.headers['X-TokenLimit-Used'] == '0'
        assert allowed.headers['X-TokenLimit-Remaining'] == '100000'


def test_postgres_boundaries_keep_explicit_utc_timezone(clock):
    db = SimpleNamespace(engine=SimpleNamespace(dialect=SimpleNamespace(name='postgresql')))
    params = token_usage_window.account_usage_params(db, 1)
    assert params['since'] == datetime(2026, 12, 14, 18, 30, tzinfo=timezone.utc)
    assert params['until'] == datetime(2026, 12, 15, 18, 30, tzinfo=timezone.utc)
