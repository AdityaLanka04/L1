"""Outgoing email over the SMTP settings the app already uses for sign-up codes."""
import html
import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def smtp_settings():
    host = os.getenv("SMTP_HOST")
    user = os.getenv("SMTP_USERNAME") or os.getenv("SMTP_USER")
    sender = os.getenv("SMTP_FROM_EMAIL") or os.getenv("SMTP_FROM") or user
    if not host or not sender:
        return None
    return {"host": host, "port": int(os.getenv("SMTP_PORT", "587")), "user": user, "password": os.getenv("SMTP_PASSWORD"),
            "sender": sender, "tls": os.getenv("SMTP_USE_TLS", "true").lower() not in ("0", "false", "no")}


def email_configured() -> bool:
    return smtp_settings() is not None


def app_base_url() -> str:
    """The web app address people open from emails and identity providers."""
    from services.school_sso import is_production
    base = os.getenv("SSO_REDIRECT_BASE_URL") or os.getenv("FRONTEND_URL")
    if not base:
        origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip() and o.strip() != "*"]
        base = origins[0] if origins else ("https://cerbyl.com" if is_production() else "http://localhost:3000")
    return base.rstrip("/")


def _open():
    settings = smtp_settings()
    server = smtplib.SMTP(settings["host"], settings["port"], timeout=10)
    if settings["tls"]:
        server.starttls()
    if settings["user"] and settings["password"]:
        server.login(settings["user"], settings["password"])
    return server, settings["sender"]


def send_batch(messages):
    """Send (to, subject, text, html) tuples over one connection.
    Returns {to: None | error} so callers can record each delivery. Never raises."""
    results = {}
    if not messages:
        return results
    if not email_configured():
        return {m[0]: "Email is not set up on this server." for m in messages}
    try:
        server, sender = _open()
    except Exception as exc:  # network, TLS or login failure
        logger.warning("SMTP connection failed: %s", exc)
        return {m[0]: "The mail server could not be reached." for m in messages}
    try:
        for to, subject, text, body_html in messages:
            message = EmailMessage()
            message["Subject"], message["From"], message["To"] = subject, sender, to
            message.set_content(text)
            if body_html:
                message.add_alternative(body_html, subtype="html")
            try:
                server.send_message(message)
                results[to] = None
            except Exception as exc:
                logger.warning("Email to %s failed: %s", to, exc)
                results[to] = "The mail server refused this address."
    finally:
        try:
            server.quit()
        except Exception:
            pass
    return results


def invitation_email(*, to, school, inviter, role, link, expires_at, class_name=None, school_sign_in=False):
    role_label = "a teacher" if role == "educator" else "a student"
    where = f" in {class_name}" if class_name else ""
    when = expires_at.strftime("%d %B %Y").lstrip("0")
    sign_in = ("Sign in with your school email: choose “Sign in with your school” on the Cerbyl login page."
               if school_sign_in else f"Sign in or create a Cerbyl account with {to}, then open the link.")
    subject = f"{inviter} invited you to {school} on Cerbyl"
    text = (f"{inviter} invited you to join {school} as {role_label}{where}.\n\n"
            f"Accept the invitation:\n{link}\n\n"
            f"{sign_in}\nThe link works only for {to} and expires on {when}.\n\n"
            "If you were not expecting this, you can ignore this email.")
    e = html.escape
    body_html = f"""<!doctype html><html><body style="margin:0;background:#f4f1ec;font-family:Inter,Segoe UI,Arial,sans-serif;color:#1d1915">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:32px 16px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;background:#ffffff;border-radius:14px;border:1px solid #e6dfd4">
<tr><td style="padding:28px 32px 8px;font-size:22px;font-weight:800;letter-spacing:-.02em">cerbyl</td></tr>
<tr><td style="padding:8px 32px 0;font-size:18px;font-weight:700;line-height:1.35">{e(inviter)} invited you to join {e(school)}</td></tr>
<tr><td style="padding:10px 32px 0;font-size:15px;line-height:1.55;color:#4a4339">You&rsquo;ll join as {e(role_label)}{e(where)}.</td></tr>
<tr><td style="padding:22px 32px"><a href="{e(link, quote=True)}" style="display:inline-block;background:#e2b887;color:#17120e;text-decoration:none;font-weight:700;font-size:15px;padding:12px 22px;border-radius:10px">Accept invitation</a></td></tr>
<tr><td style="padding:0 32px 8px;font-size:13px;line-height:1.55;color:#6b6257">{e(sign_in)}<br>The link works only for {e(to)} and expires on {e(when)}.</td></tr>
<tr><td style="padding:12px 32px 28px;font-size:12px;line-height:1.5;color:#8a8175;word-break:break-all">Button not working? Paste this into your browser:<br>{e(link)}</td></tr>
</table><p style="font-size:12px;color:#8a8175;margin:16px 0 0">If you were not expecting this, you can ignore this email.</p></td></tr></table></body></html>"""
    return to, subject, text, body_html
