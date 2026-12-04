"""Password recovery for accounts in the main portal."""

import re
import smtplib
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import compare_digest, token_urlsafe

from flask import abort, current_app, flash, make_response, redirect, render_template, request, session, url_for
from sqlalchemy import text

from app.models import PasswordResetToken, User, db
from . import auth_bp
from .reset_email import email_available, recovery_origin, send_reset_email

LINK_MINUTES = 30
SEND_INTERVAL = timedelta(minutes=1)
REQUEST_MESSAGE = "If a matching account exists, look for a password reset link in its email inbox."


def utc_now():
    # SQLite stores these timestamps without a zone. Every comparison uses UTC.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def digest(token: str) -> str:
    return sha256(token.encode("ascii")).hexdigest()


def begin_write():
    db.session.rollback()
    db.session.execute(text("BEGIN IMMEDIATE"))


def form_token():
    if "reset_csrf" not in session:
        session["reset_csrf"] = token_urlsafe(32)
    return session["reset_csrf"]


def validate_form():
    expected = session.get("reset_csrf", "")
    provided = request.form.get("reset_csrf", "")
    if not expected or not compare_digest(expected.encode(), provided.encode()):
        abort(400, description="Reload the password recovery page and try again.")


def render_recovery(template, status=200, **values):
    response = make_response(
        render_template(f"auth/{template}.html", form_token=form_token(), **values), status
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def issue_token(email: str):
    begin_write()
    user = User.query.filter_by(email=email).first()
    if user is None:
        db.session.rollback()
        return None
    now = utc_now()
    recent = PasswordResetToken.query.filter(
        PasswordResetToken.user_id == user.user_id,
        PasswordResetToken.issued_at > now - SEND_INTERVAL,
    ).first()
    if recent:
        db.session.rollback()
        return None

    # Keep consumed records for session invalidation. Remove expired unused links.
    PasswordResetToken.query.filter(
        PasswordResetToken.user_id == user.user_id,
        PasswordResetToken.used_at.is_(None),
        PasswordResetToken.expires_at <= now,
    ).delete(synchronize_session=False)
    token = token_urlsafe(32)
    db.session.add(PasswordResetToken(
        digest=digest(token), user_id=user.user_id, issued_at=now,
        expires_at=now + timedelta(minutes=LINK_MINUTES),
    ))
    recipient = user.email
    db.session.commit()
    return recipient, token


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    available = email_available()
    if request.method == "GET":
        return render_recovery("forgot_password", available=available)

    validate_form()
    if not available:
        return render_recovery("forgot_password", 503, available=False)

    email = request.form.get("email", "").strip().lower()
    issued = issue_token(email) if 0 < len(email) <= 120 and "@" in email else None
    if issued:
        recipient, token = issued
        link = recovery_origin() + url_for("auth.reset_password", token=token)
        try:
            send_reset_email(recipient, link, LINK_MINUTES)
        except (OSError, smtplib.SMTPException, ValueError):
            # Do not log the message, recipient, link or SMTP credentials.
            current_app.logger.warning("The password reset email could not be delivered.")

    flash(REQUEST_MESSAGE, "success")
    return redirect(url_for("auth.forgot_password"), code=303)


def current_token(token: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    return PasswordResetToken.query.filter(
        PasswordResetToken.digest == digest(token), PasswordResetToken.used_at.is_(None),
        PasswordResetToken.expires_at > utc_now(),
    ).first()


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if request.method == "POST":
        validate_form()

    record = current_token(token)
    if record is None:
        return render_recovery("reset_password", 400, valid=False)

    if request.method == "POST":
        password = request.form.get("password", "")
        confirmation = request.form.get("confirm_password", "")
        if not 8 <= len(password) <= 128:
            return render_recovery("reset_password", 422, valid=True,
                                   error="Enter a password between 8 and 128 characters.")
        if password != confirmation:
            return render_recovery("reset_password", 422, valid=True, error="The passwords must match.")

        # Re-read after obtaining the write lock so only one request can redeem this link.
        begin_write()
        record = current_token(token)
        user = db.session.get(User, record.user_id) if record else None
        if user is None:
            db.session.rollback()
            return render_recovery("reset_password", 400, valid=False)
        user.set_password(password)
        record.used_at = utc_now()
        PasswordResetToken.query.filter(
            PasswordResetToken.user_id == user.user_id,
            PasswordResetToken.digest != record.digest,
        ).delete(synchronize_session=False)
        db.session.commit()

        session.clear()
        flash("Your password was updated. Sign in with your new password.", "success")
        response = redirect(url_for("auth.login"), code=303)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    return render_recovery("reset_password", valid=True)


@auth_bp.before_app_request
def invalidate_sessions_after_reset():
    user_id = session.get("user_id")
    if not user_id or request.endpoint == "static":
        return None
    reset = PasswordResetToken.query.with_entities(PasswordResetToken.used_at).filter(
        PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_not(None),
    ).order_by(PasswordResetToken.used_at.desc()).first()
    if reset and reset.used_at.replace(tzinfo=timezone.utc).timestamp() > session.get("authenticated_at", 0):
        session.clear()
        flash("Your password was changed. Sign in again.", "warning")
        return redirect(url_for("auth.login"))
    return None
