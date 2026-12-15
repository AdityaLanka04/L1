"""Calendar-day boundaries shared by account quota checks and usage reporting."""

import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TOKEN_LIMIT_WINDOW_DAYS = 1
TOKEN_LIMIT_TIMEZONE = os.getenv("AI_TOKEN_LIMIT_TIMEZONE", "Asia/Kolkata")


def account_usage_window(now: datetime | None = None) -> tuple[datetime, datetime]:
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo(TOKEN_LIMIT_TIMEZONE))
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def account_usage_params(db, user_id: int, now: datetime | None = None) -> dict:
    start, end = account_usage_window(now)
    bind = db.get_bind() if hasattr(db, "get_bind") else db.engine
    # SQLite stores UTC as text; PostgreSQL TIMESTAMPTZ needs aware values so
    # its connection timezone cannot move the reset boundary.
    if bind.dialect.name == "sqlite":
        start = start.strftime("%Y-%m-%d %H:%M:%S")
        end = end.strftime("%Y-%m-%d %H:%M:%S")
    return {
        "uid": user_id,
        "since": start,
        "until": end,
    }
