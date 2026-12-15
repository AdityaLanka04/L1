from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

import models
from services.subscription_catalog import get_plan
from services.token_usage_filters import BILLABLE_AI_USAGE_WHERE
from services.token_usage_window import (
    TOKEN_LIMIT_WINDOW_DAYS, TOKEN_LIMIT_TIMEZONE, account_usage_window, account_usage_params,
)


DEFAULT_UNLIMITED_IDENTIFIERS = ""


def _identifiers_from_csv(raw: str | None) -> set[str]:
    return {
        item.strip().lower()
        for item in (raw or "").split(",")
        if item.strip()
    }


def _unlimited_identifiers() -> set[str]:
    return (
        _identifiers_from_csv(DEFAULT_UNLIMITED_IDENTIFIERS)
        | _identifiers_from_csv(os.getenv("RATE_LIMIT_UNLIMITED_EMAILS"))
        | _identifiers_from_csv(os.getenv("ADMIN_EMAILS"))
        | _identifiers_from_csv(os.getenv("API_USAGE_ADMIN_EMAILS"))
    )


def is_unlimited_user(user: models.User | None) -> bool:
    if not user:
        return False
    identifiers = _unlimited_identifiers()
    return any(
        value and value.strip().lower() in identifiers
        for value in (getattr(user, "email", None),)
    )


def get_user_token_usage(db: Session, user_id: int, *, now: datetime | None = None) -> int:
    row = db.execute(
        text(
            """
            SELECT COALESCE(SUM(tokens_used), 0) AS total_tokens
            FROM user_activity_log
            WHERE user_id = :uid AND timestamp >= :since AND timestamp < :until
            {billable_filter}
            """.format(billable_filter=BILLABLE_AI_USAGE_WHERE)
        ),
        account_usage_params(db, user_id, now),
    ).mappings().first()
    return int((row or {}).get("total_tokens") or 0)


def get_user_token_reset_at(
    db: Session,
    user_id: int,
    included_tokens: int,
    *,
    now: datetime | None = None,
) -> str | None:
    if included_tokens <= 0:
        return None
    return account_usage_window(now)[1].isoformat()


def _seconds_until(reset_at: str | None, now: datetime | None = None) -> int | None:
    if not reset_at:
        return None
    try:
        target = datetime.fromisoformat(str(reset_at).replace("Z", "+00:00"))
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return max(0, int((target.astimezone(timezone.utc) - (now or datetime.now(timezone.utc))).total_seconds()))
    except Exception:
        return None


def get_user_plan_id(db: Session, user: models.User) -> str:
    if is_unlimited_user(user):
        return "unlimited"
    from services.entitlements import effective_plan
    profile = db.query(models.ComprehensiveUserProfile).filter(models.ComprehensiveUserProfile.user_id == user.id).first()
    return effective_plan(profile)


def get_token_limit_state(db: Session, user: models.User) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    plan_id = get_user_plan_id(db, user)
    plan = get_plan(plan_id)
    included_tokens = int(plan.get("included_tokens_daily") or 0)
    unlimited = bool(plan.get("unlimited")) or included_tokens <= 0
    if unlimited:
        return {
            "allowed": True,
            "plan_id": plan_id,
            "plan_name": plan.get("name") or plan_id.title(),
            "included_tokens": included_tokens,
            "used_tokens": 0,
            "remaining_tokens": None,
            "unlimited": True,
            "window_days": TOKEN_LIMIT_WINDOW_DAYS,
            "timezone": TOKEN_LIMIT_TIMEZONE,
            "reset_at": None,
            "reset_after_seconds": None,
            "reset_after_hours": None,
        }

    used_tokens = get_user_token_usage(db, user.id, now=now)
    remaining_tokens = None if unlimited else max(0, included_tokens - used_tokens)
    allowed = unlimited or used_tokens < included_tokens
    reset_at = None if unlimited else get_user_token_reset_at(
        db,
        user.id,
        included_tokens,
        now=now,
    )
    reset_after_seconds = _seconds_until(reset_at, now)

    return {
        "allowed": allowed,
        "plan_id": plan_id,
        "plan_name": plan.get("name") or plan_id.title(),
        "included_tokens": included_tokens,
        "used_tokens": used_tokens,
        "remaining_tokens": remaining_tokens,
        "unlimited": unlimited,
        "window_days": TOKEN_LIMIT_WINDOW_DAYS,
        "timezone": TOKEN_LIMIT_TIMEZONE,
        "reset_at": reset_at,
        "reset_after_seconds": reset_after_seconds,
        "reset_after_hours": (
            round(reset_after_seconds / 3600, 1)
            if reset_after_seconds is not None
            else None
        ),
    }


def token_limit_error_payload(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "detail": (
            f"You have reached the {state.get('plan_name', 'current plan')} AI token limit "
            "for today. Your allowance resets at midnight "
            f"({TOKEN_LIMIT_TIMEZONE})."
        ),
        "code": "ai_token_limit_exceeded",
        "current_plan_id": state.get("plan_id"),
        "current_plan_name": state.get("plan_name"),
        "used_tokens": state.get("used_tokens", 0),
        "included_tokens": state.get("included_tokens", 0),
        "remaining_tokens": state.get("remaining_tokens", 0),
        "window_days": state.get("window_days", TOKEN_LIMIT_WINDOW_DAYS),
        "reset_at": state.get("reset_at"),
        "reset_after_seconds": state.get("reset_after_seconds"),
        "reset_after_hours": state.get("reset_after_hours"),
    }


def get_token_usage_snapshot(db: Session, user_pk: int, included_tokens: int = 0) -> dict:
    now = datetime.now(timezone.utc)
    snapshot = {
        "window_days": TOKEN_LIMIT_WINDOW_DAYS,
        "timezone": TOKEN_LIMIT_TIMEZONE,
        "total_tokens": 0,
        "ai_requests": 0,
        "top_tools": [],
        "reset_at": None,
        "reset_after_seconds": None,
        "reset_after_hours": None,
    }
    params = account_usage_params(db, user_pk, now)
    totals = db.execute(
        text(
            """
            SELECT
                COALESCE(SUM(tokens_used), 0) AS total_tokens,
                COALESCE(SUM(CASE WHEN tokens_used > 0 THEN 1 ELSE 0 END), 0) AS ai_requests
            FROM user_activity_log
            WHERE user_id = :uid AND timestamp >= :since AND timestamp < :until
            {billable_filter}
            """
            .format(billable_filter=BILLABLE_AI_USAGE_WHERE)
        ),
        params,
    ).mappings().first()
    if totals:
        snapshot["total_tokens"] = int(totals.get("total_tokens") or 0)
        snapshot["ai_requests"] = int(totals.get("ai_requests") or 0)

    top_rows = db.execute(
        text(
            """
            SELECT
                tool_name,
                COUNT(*) AS usage_count,
                COALESCE(SUM(tokens_used), 0) AS tokens_used
            FROM user_activity_log
            WHERE user_id = :uid AND timestamp >= :since AND timestamp < :until
            {billable_filter}
            GROUP BY tool_name
            ORDER BY tokens_used DESC, usage_count DESC
            LIMIT 6
            """
            .format(billable_filter=BILLABLE_AI_USAGE_WHERE)
        ),
        params,
    ).mappings().all()
    snapshot["top_tools"] = [
        {
            "tool_name": row.get("tool_name") or "unknown",
            "usage_count": int(row.get("usage_count") or 0),
            "tokens_used": int(row.get("tokens_used") or 0),
        }
        for row in top_rows
    ]

    if included_tokens > 0:
        reset_at = get_user_token_reset_at(db, user_pk, included_tokens, now=now)
        reset_after_seconds = _seconds_until(reset_at, now)
        snapshot["reset_at"] = reset_at
        snapshot["reset_after_seconds"] = reset_after_seconds
        snapshot["reset_after_hours"] = (
            round(reset_after_seconds / 3600, 1)
            if reset_after_seconds is not None
            else None
        )
    return snapshot
