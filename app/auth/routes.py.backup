import hmac
import secrets

from flask import current_app

from google.oauth2 import id_token
from google.auth.transport.requests import Request as GoogleRequest
from functools import wraps

from flask import (
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash
)

from sqlalchemy.exc import IntegrityError

from . import auth_bp

from app.models import (
    db,
    User,
    Membership,
    Organization,
    OrganizationModule
)


# =====================================================
# 1. LOGIN REQUIRED DECORATOR
# =====================================================

def login_required(function):

    @wraps(function)
    def wrapper(*args, **kwargs):

        if not session.get("user_id"):

            flash("Please log in to continue.", "warning")

            return redirect(url_for("auth.login"))

        return function(*args, **kwargs)

    return wrapper


# =====================================================
# 2. USER REGISTRATION
# =====================================================

@auth_bp.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()

        email = request.form.get("email", "").strip().lower()

        password = request.form.get("password", "")

        confirm_password = request.form.get(
            "confirm_password", ""
        )

        # Validate fields
        if not name or not email or not password:

            flash("Please fill in all the required fields.", "error")

            return render_template("auth/register.html"), 400

        if len(name) > 100 or len(email) > 120:

            flash("Name or email is too long.", "error")

            return render_template("auth/register.html"), 400

        # Basic email validation
        if "@" not in email or "." not in email.split("@")[-1]:

            flash("Please enter a valid email address.", "error")

            return render_template("auth/register.html"), 400

        if len(password) < 8:

            flash("Password must contain at least 8 characters.", "error")

            return render_template("auth/register.html"), 400

        if password != confirm_password:

            flash("Passwords do not match.", "error")

            return render_template("auth/register.html"), 400

        # Check duplicate account
        existing_user = User.query.filter_by(
            email=email
        ).first()

        if existing_user:

            flash("An account with this email already exists.", "error")

            return render_template("auth/register.html"), 409

        try:

            # Create user account
            user = User(
                name=name,
                email=email
            )

            user.set_password(password)

            db.session.add(user)

            db.session.commit()

            flash(
                "Account created successfully! Ask your organisation administrator to add you to their organisation before accessing its services.",
                "success"
            )

            return redirect(url_for("auth.login"))

        except IntegrityError:

            db.session.rollback()

            flash("This email is already registered.", "error")

            return render_template("auth/register.html"), 409

    return render_template("auth/register.html")


# =====================================================
# 3. USER LOGIN
# =====================================================

@auth_bp.route("/login", methods=["GET", "POST"])
def login():

    if session.get("user_id"):

        if session.get("organization_id"):

            return redirect(url_for("auth.dashboard"))

        return redirect(url_for("auth.select_organization"))

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()

        password = request.form.get("password", "")

        if not email or not password:

            flash("Enter both email and password.", "error")

            return render_template("auth/login.html"), 400

        # Find user
        user = User.query.filter_by(
            email=email
        ).first()

        # Verify password
        if user is None or not user.check_password(password):

            flash("Incorrect email or password.", "error")

            return render_template("auth/login.html"), 401

        # Clear old session to prevent session fixation
        session.clear()

        session["user_id"] = user.user_id

        # Find active organisation memberships
        memberships = (
            Membership.query
            .join(
                Organization,
                Membership.organization_id
                == Organization.organization_id
            )
            .filter(
                Membership.user_id == user.user_id,
                Organization.is_active.is_(True)
            )
            .all()
        )

        # No organisation memberships
        if not memberships:

            flash(
                "Login successful, but you do not belong to an active organisation yet. Contact an organisation administrator.",
                "warning"
            )

            return redirect(
                url_for("auth.select_organization")
            )

        # Automatically select organisation if there is only one
        if len(memberships) == 1:

            membership = memberships[0]

            session["organization_id"] = (
                membership.organization_id
            )

            session["membership_id"] = (
                membership.membership_id
            )

            return redirect(url_for("auth.dashboard"))

        # Multiple organisations: ask user to choose
        return redirect(
            url_for("auth.select_organization")
        )

    return render_template("auth/login.html")


# =====================================================
# 4. ORGANISATION SELECTION
# =====================================================

@auth_bp.route(
    "/select-organization",
    methods=["GET", "POST"]
)
@login_required
def select_organization():

    user_id = session["user_id"]

    memberships = (
        Membership.query
        .join(
            Organization,
            Membership.organization_id
            == Organization.organization_id
        )
        .filter(
            Membership.user_id == user_id,
            Organization.is_active.is_(True)
        )
        .all()
    )

    if request.method == "POST":

        organization_id = request.form.get(
            "organization_id",
            type=int
        )

        if organization_id is None:

            flash("Please select a valid organisation.", "error")

            return redirect(
                url_for("auth.select_organization")
            )

        membership = Membership.query.filter_by(
            organization_id=organization_id,
            user_id=user_id
        ).first()

        if membership is None:

            flash(
                "You do not belong to this organisation.",
                "error"
            )

            return redirect(
                url_for("auth.select_organization")
            )

        if not membership.organization.is_active:

            flash(
                "This organisation is currently inactive.",
                "error"
            )

            return redirect(
                url_for("auth.select_organization")
            )

        session["organization_id"] = (
            membership.organization_id
        )

        session["membership_id"] = (
            membership.membership_id
        )

        return redirect(url_for("auth.dashboard"))

    return render_template(
        "auth/select_organization.html",
        memberships=memberships
    )


# =====================================================
# 5. USER DASHBOARD
# =====================================================

@auth_bp.route("/dashboard")
@login_required
def dashboard():

    user_id = session["user_id"]

    organization_id = session.get("organization_id")

    if not organization_id:

        return redirect(
            url_for("auth.select_organization")
        )

    membership = Membership.query.filter_by(
        user_id=user_id,
        organization_id=organization_id
    ).first()

    if membership is None or not membership.organization.is_active:

        session.pop("organization_id", None)
        session.pop("membership_id", None)

        flash("Please select an active organisation.", "warning")

        return redirect(
            url_for("auth.select_organization")
        )

    user = db.session.get(User, user_id)

    organization = membership.organization

    modules = OrganizationModule.query.filter_by(
        organization_id=organization_id,
        is_enabled=True
    ).all()

    return render_template(
        "auth/dashboard.html",
        user=user,
        organization=organization,
        membership=membership,
        modules=modules
    )


# =====================================================
# 6. LOGOUT
# =====================================================

@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():

    session.clear()

    flash("You have been logged out successfully.", "success")

    return redirect(url_for("auth.login"))

# =====================================================
# GOOGLE SIGN-IN
# =====================================================

@auth_bp.route("/google", methods=["POST"])
def google_login():

    # 1. Check Google's double-submit CSRF protection
    cookie_token = request.cookies.get("g_csrf_token")
    form_token = request.form.get("g_csrf_token")

    if (
        not cookie_token
        or not form_token
        or not hmac.compare_digest(cookie_token, form_token)
    ):
        return "Invalid Google sign-in request.", 400

    # 2. Get Google Client ID
    client_id = current_app.config.get("GOOGLE_CLIENT_ID")

    if not client_id:
        flash("Google sign-in is not configured.", "error")
        return redirect(url_for("auth.login"))

    # 3. Receive Google's ID token
    credential = request.form.get("credential")

    if not credential:
        flash("Google did not provide an ID token.", "error")
        return redirect(url_for("auth.login"))

    # 4. Verify token with Google
    try:

        google_user = id_token.verify_oauth2_token(
            credential,
            GoogleRequest(),
            client_id
        )

    except ValueError:

        flash("Google account verification failed.", "error")
        return redirect(url_for("auth.login"))

    except Exception:

        current_app.logger.exception(
            "Google token verification service failed."
        )

        flash("Google sign-in is temporarily unavailable.", "error")
        return redirect(url_for("auth.login"))

    # 5. Validate token claims
    if google_user.get("iss") not in (
        "accounts.google.com",
        "https://accounts.google.com"
    ):
        flash("Invalid Google token issuer.", "error")
        return redirect(url_for("auth.login"))

    if google_user.get("aud") != client_id:
        flash("Google token was issued for another application.", "error")
        return redirect(url_for("auth.login"))

    email = google_user.get("email", "").strip().lower()
    google_sub = google_user.get("sub")
    email_verified = google_user.get("email_verified") is True
    hosted_domain = google_user.get("hd")

    if not email or not google_sub or not email_verified:

        flash("Your Google email must be verified.", "error")
        return redirect(url_for("auth.login"))

    # Google is authoritative for Gmail addresses and
    # verified Google Workspace addresses.
    is_gmail = email.endswith("@gmail.com")
    is_workspace = bool(hosted_domain)

    if not (is_gmail or is_workspace):

        flash(
            "Please use a Gmail or Google Workspace account.",
            "error"
        )

        return redirect(url_for("auth.login"))

    # 6. Find existing account by stable Google ID
    user = User.query.filter_by(
        google_sub=google_sub
    ).first()

    if user is None:

        # Check whether an account with this email already exists
        user = User.query.filter_by(
            email=email
        ).first()

        if user is not None:

            # Do not overwrite a different Google identity
            if user.google_sub and user.google_sub != google_sub:

                flash(
                    "This email is linked to another Google account.",
                    "error"
                )

                return redirect(url_for("auth.login"))

            # Link this verified Google identity
            user.google_sub = google_sub

        else:

            # 7. Create a new Google-based account
            user = User(
                name=google_user.get("name") or email.split("@")[0],
                email=email,
                google_sub=google_sub
            )

            # Create an unknown random password so that
            # the existing non-null password_hash field works.
            user.set_password(secrets.token_urlsafe(48))

            db.session.add(user)

    user.email_verified = True

    try:

        db.session.commit()

    except Exception:

        db.session.rollback()

        current_app.logger.exception(
            "Could not save Google account."
        )

        flash("Could not create or link your Google account.", "error")
        return redirect(url_for("auth.login"))

    # 8. Create Flask session
    session.clear()

    session["user_id"] = user.user_id

    # 9. Check organisation memberships
    memberships = (
        Membership.query
        .join(
            Organization,
            Membership.organization_id == Organization.organization_id
        )
        .filter(
            Membership.user_id == user.user_id,
            Organization.is_active.is_(True)
        )
        .all()
    )

    if not memberships:

        flash(
            "Google sign-in successful. Ask an organisation administrator to add you.",
            "warning"
        )

        return redirect(url_for("auth.select_organization"))

    if len(memberships) == 1:

        membership = memberships[0]

        session["organization_id"] = membership.organization_id
        session["membership_id"] = membership.membership_id

        return redirect(url_for("auth.dashboard"))

    return redirect(url_for("auth.select_organization"))
