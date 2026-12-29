"""Online school licence purchases through Stripe Checkout (one-time payments).

The price is computed on the server from SCHOOL_SEAT_PRICE_MINOR (per seat per year, in the
smallest currency unit). A licence only changes after the Checkout Session, re-read from Stripe,
reports payment_status == "paid" for exactly the amount and currency of the stored order.
"""
import calendar
import logging
import os
from datetime import datetime, timezone

import requests
from fastapi import HTTPException

import models

logger = logging.getLogger(__name__)

TERMS = (6, 12)
KIND = "school_licence"


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def api_base():
    return os.getenv("STRIPE_API_BASE", "https://api.stripe.com/v1").rstrip("/")


def settings():
    try:
        price = int(os.getenv("SCHOOL_SEAT_PRICE_MINOR", "0") or 0)
    except ValueError:
        price = 0
    try:
        minimum = max(1, int(os.getenv("SCHOOL_MIN_SEATS", "10") or 10))
    except ValueError:
        minimum = 10
    currency = (os.getenv("SCHOOL_BILLING_CURRENCY", "inr") or "inr").strip().lower()[:3]
    enabled = price > 0 and bool(os.getenv("STRIPE_SECRET_KEY", "").strip())
    return {"enabled": enabled, "seat_price_minor": price, "currency": currency, "min_seats": minimum, "terms": list(TERMS)}


def quote(seats: int, months: int) -> dict:
    s = settings()
    unit = round(s["seat_price_minor"] * months / 12)
    return {"seats": seats, "months": months, "unit_amount_minor": unit, "amount_minor": unit * seats, "currency": s["currency"]}


def add_months(value: datetime, months: int) -> datetime:
    month = value.month - 1 + months
    year, month = value.year + month // 12, month % 12 + 1
    return value.replace(year=year, month=month, day=min(value.day, calendar.monthrange(year, month)[1]))


def _secret():
    key = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if not key:
        raise HTTPException(503, "Online payment is not set up. Contact your Cerbyl operator for an invoice.")
    return key


def create_checkout(db, org, user, seats: int, months: int, app_base: str) -> dict:
    from routes.institution.company import capacity
    s = settings()
    if not s["enabled"]:
        raise HTTPException(503, "Online payment is not set up. Contact your Cerbyl operator for an invoice.")
    if months not in TERMS:
        raise HTTPException(422, "Choose a 6 or 12 month licence.")
    _, active, pending = capacity(db, org.id)
    if seats < max(s["min_seats"], active + pending):
        raise HTTPException(422, f"Buy at least {max(s['min_seats'], active + pending)} seats: your school already uses {active + pending}.")
    if seats > 100000:
        raise HTTPException(422, "For more than 100,000 seats, contact your Cerbyl operator.")
    q = quote(seats, months)
    payment = models.OrganizationPayment(organization_id=org.id, created_by=user.id, seats=seats, months=months,
                                         amount_minor=q["amount_minor"], currency=q["currency"], status="pending")
    db.add(payment); db.flush()
    meta = {"kind": KIND, "payment_id": str(payment.id), "organization_id": str(org.id)}
    form = {
        "mode": "payment",
        "success_url": f"{app_base}/company?billing=success&session_id={{CHECKOUT_SESSION_ID}}",
        "cancel_url": f"{app_base}/company?billing=cancelled",
        "client_reference_id": f"org:{org.id}",
        "line_items[0][quantity]": str(seats),
        "line_items[0][price_data][currency]": q["currency"],
        "line_items[0][price_data][unit_amount]": str(q["unit_amount_minor"]),
        "line_items[0][price_data][product_data][name]": f"Cerbyl school licence · {months} months",
        "line_items[0][price_data][product_data][description]": f"{org.name}: one seat per active student, teacher or owner",
        **{f"metadata[{k}]": v for k, v in meta.items()},
        **{f"payment_intent_data[metadata][{k}]": v for k, v in meta.items()},
    }
    if user.email:
        form["customer_email"] = user.email
    try:
        response = requests.post(f"{api_base()}/checkout/sessions", data=form, headers={"Authorization": f"Bearer {_secret()}"}, timeout=20)
    except requests.RequestException:
        db.rollback()
        raise HTTPException(502, "The payment provider is unreachable. Try again in a minute.")
    if not response.ok:
        logger.error("School checkout creation failed: %s", response.text[:500])
        db.rollback()
        raise HTTPException(502, "Checkout could not be started. Try again in a minute.")
    session = response.json()
    if not session.get("url") or not session.get("id"):
        db.rollback()
        raise HTTPException(502, "Checkout could not be started. Try again in a minute.")
    payment.stripe_session_id = session["id"]
    db.commit()
    return {"checkout_url": session["url"], "payment_id": payment.id}


def fetch_session(session_id: str) -> dict:
    if not isinstance(session_id, str) or not session_id.startswith("cs_") or len(session_id) > 255:
        raise HTTPException(400, "Invalid checkout session.")
    try:
        response = requests.get(f"{api_base()}/checkout/sessions/{session_id}", headers={"Authorization": f"Bearer {_secret()}"}, timeout=20)
    except requests.RequestException:
        raise HTTPException(503, "Payment status could not be checked; retry required.")
    if not response.ok:
        raise HTTPException(503, "Payment status could not be checked; retry required.")
    return response.json()


def apply_session(db, session_id: str, *, org_id: int | None = None) -> models.OrganizationPayment | None:
    """Re-read the Checkout Session from Stripe and, when fully paid, extend the licence once.
    Safe to call repeatedly (webhook retries, the success page, async payment methods)."""
    from routes.institution.company import audit, capacity, locked_company
    payment = db.query(models.OrganizationPayment).filter_by(stripe_session_id=session_id).first()
    if not payment or (org_id is not None and payment.organization_id != org_id):
        return None
    if payment.status == "paid":
        return payment
    session = fetch_session(session_id)
    meta = session.get("metadata") or {}
    if session.get("id") != session_id or meta.get("kind") != KIND or meta.get("payment_id") != str(payment.id) \
            or meta.get("organization_id") != str(payment.organization_id):
        raise HTTPException(400, "Checkout session does not match this school order.")
    if session.get("status") == "expired":
        payment.status = "expired"; db.commit()
        return payment
    if session.get("payment_status") != "paid":
        return payment  # still pending, e.g. a bank transfer that has not cleared
    if int(session.get("amount_total") or -1) != payment.amount_minor or (session.get("currency") or "").lower() != payment.currency:
        logger.error("School payment %s amount mismatch: %s %s", payment.id, session.get("amount_total"), session.get("currency"))
        raise HTTPException(400, "Paid amount does not match the order. Contact Cerbyl support.")
    locked_company(db, payment.organization_id)
    db.refresh(payment)
    if payment.status == "paid":
        return payment
    license = db.get(models.OrganizationLicense, payment.organization_id)
    if not license:
        license = models.OrganizationLicense(organization_id=payment.organization_id, seat_limit=0, plan="pilot")
        db.add(license)
    _, active, pending = capacity(db, payment.organization_id)
    start = max(now(), license.expires_at or now())
    license.expires_at = add_months(start, payment.months)
    license.seat_limit = max(payment.seats, active + pending)
    license.plan = "annual" if payment.months == 12 else "cohort"
    payment.status, payment.paid_at, payment.license_expires_at = "paid", now(), license.expires_at
    payment.stripe_payment_intent = (session.get("payment_intent") or "")[:255] or None
    payer = db.get(models.User, payment.created_by) if payment.created_by else None
    amount = f"{payment.amount_minor / 100:,.2f} {payment.currency.upper()}"
    audit(db, payment.organization_id, payer, "license_paid",
          f"Paid {amount} online for {payment.seats} seats, {payment.months} months. Licence now runs to {license.expires_at.date()}.")
    db.commit()
    return payment


def handle_webhook_event(db, event: dict) -> bool | None:
    """Return None when the event is not a school payment; otherwise whether it was applied."""
    obj = ((event.get("data") or {}).get("object") or {})
    if (obj.get("metadata") or {}).get("kind") != KIND:
        return None
    if event.get("type") not in {"checkout.session.completed", "checkout.session.async_payment_succeeded",
                                 "checkout.session.async_payment_failed", "checkout.session.expired"}:
        return False
    payment = apply_session(db, obj.get("id"))
    if payment and event.get("type") == "checkout.session.async_payment_failed" and payment.status == "pending":
        payment.status = "failed"
    db.add(models.BillingEvent(event_id=event["id"], event_type=event["type"], user_id=payment.created_by if payment else None,
                               provider_created=int(event.get("created") or 0),
                               amount_minor=payment.amount_minor if payment and payment.status == "paid" else 0,
                               currency=payment.currency if payment else None))
    db.commit()
    return bool(payment and payment.status == "paid")


def payment_row(p) -> dict:
    return {"id": p.id, "seats": p.seats, "months": p.months, "amount_minor": p.amount_minor, "currency": p.currency,
            "status": p.status, "created_at": p.created_at, "paid_at": p.paid_at, "license_expires_at": p.license_expires_at}
