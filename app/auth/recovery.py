"""Browser recovery using a code saved by the signed-in account owner."""

import re
from hashlib import sha256
from secrets import compare_digest, token_urlsafe

from flask import abort, flash, make_response, redirect, render_template, request, session, url_for
from sqlalchemy import text

from app.models import AccountRecoveryCode, User, db
from . import auth_bp
from .routes import login_required, password_stamp

INVALID_CODE = "The email and recovery code did not match. Check them and try again."


def code_digest(value):
    return sha256(value.encode("ascii")).hexdigest()


def begin_write():
    # Read the code again after acquiring SQLite's write lock to prevent double redemption.
    db.session.rollback()
    db.session.execute(text("BEGIN IMMEDIATE"))


def render_recovery(template, status=200, **values):
    if "account_form_token" not in session:
        session["account_form_token"] = token_urlsafe(32)
    response = make_response(
        render_template(f"auth/{template}.html",
                        form_token=session["account_form_token"], **values), status,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def validate_form():
    expected = session.get("account_form_token", "")
    supplied = request.form.get("form_token", "")
    if not expected or not compare_digest(expected.encode(), supplied.encode()):
        abort(400, description="Reload the page and try again.")


def active_code(user):
    record = db.session.get(AccountRecoveryCode, user.user_id)
    if record and compare_digest(record.password_stamp, password_stamp(user)):
        return record
    return None


@auth_bp.route("/account/security", methods=["GET", "POST"])
@login_required
def account_security():
    user_id = session["user_id"]
    user = db.session.get(User, user_id)
    has_code = active_code(user) is not None
    if request.method == "GET":
        return render_recovery("account_security", has_code=has_code)

    validate_form()
    password = request.form.get("current_password", "")
    if not user.check_password(password):
        return render_recovery("account_security", 403, has_code=has_code,
                               error="Enter your current password to generate a recovery code.")

    checked_stamp = password_stamp(user)
    begin_write()
    user = db.session.get(User, user_id)
    if user is None or not compare_digest(checked_stamp, password_stamp(user)):
        db.session.rollback()
        session.clear()
        return redirect(url_for("auth.login"), code=303)

    code = token_urlsafe(32)
    record = db.session.get(AccountRecoveryCode, user_id)
    if record is None:
        record = AccountRecoveryCode(user_id=user_id)
        db.session.add(record)
    record.digest = code_digest(code)
    record.password_stamp = checked_stamp
    db.session.commit()
    return render_recovery("account_security", has_code=True, code=code)


def find_recovery(email, code):
    if not (0 < len(email) <= 120 and re.fullmatch(r"[A-Za-z0-9_-]{43}", code)):
        return None, None
    user = User.query.filter_by(email=email).first()
    record = active_code(user) if user else None
    if record and compare_digest(record.digest, code_digest(code)):
        return user, record
    return None, None


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "GET":
        return render_recovery("recover_password")

    validate_form()
    email = request.form.get("email", "").strip().lower()
    code = request.form.get("recovery_code", "").strip()
    password = request.form.get("password", "")
    if not 8 <= len(password) <= 128:
        return render_recovery("recover_password", 422, email=email,
                               error="Use a password between 8 and 128 characters.")
    if password != request.form.get("confirm_password", ""):
        return render_recovery("recover_password", 422, email=email,
                               error="The passwords must match.")

    user, _ = find_recovery(email, code)
    if user is None:
        return render_recovery("recover_password", 400, email=email, error=INVALID_CODE)
    begin_write()
    user, record = find_recovery(email, code)
    if user is None:
        db.session.rollback()
        return render_recovery("recover_password", 400, email=email, error=INVALID_CODE)

    user.set_password(password)
    db.session.delete(record)
    db.session.commit()
    session.clear()
    flash("Password updated. Sign in with your new password.", "success")
    return redirect(url_for("auth.login"), code=303)
