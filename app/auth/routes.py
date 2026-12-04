
from functools import wraps
from hashlib import sha256
from secrets import compare_digest

from flask import (
    current_app,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash
)

from sqlalchemy.exc import IntegrityError

from . import auth_bp
from app.campus import activate_campus, ensure_campus_membership

from app.models import (
    db,
    User,
    Membership,
    Organization,
    OrganizationModule
)


def password_stamp(user):
    return sha256(user.password_hash.encode("utf-8")).hexdigest()


@auth_bp.before_app_request
def check_password_stamp():
    user_id = session.get("user_id")
    if not user_id or (request.endpoint or "").endswith("static"):
        return None
    user = db.session.get(User, user_id)
    if user is None or not compare_digest(session.get("password_stamp", ""), password_stamp(user)):
        session.clear()
        flash("Please sign in again to continue.", "warning")
        return redirect(url_for("auth.login"))
    if current_app.config["SINGLE_CAMPUS"]:
        activate_campus(user_id)
    return None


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
        confirm_password = request.form.get("confirm_password", "")

        if not name or not email or not password:
            flash("Please fill in all the required fields.", "error")
            return render_template("auth/register.html"), 400

        if len(name) > 100 or len(email) > 120:
            flash("Name or email is too long.", "error")
            return render_template("auth/register.html"), 400

        if "@" not in email or "." not in email.split("@")[-1]:
            flash("Please enter a valid email address.", "error")
            return render_template("auth/register.html"), 400

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return render_template("auth/register.html"), 400

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("auth/register.html"), 400

        existing_user = User.query.filter_by(email=email).first()

        if existing_user:
            flash("An account with this email already exists.", "error")
            return render_template("auth/register.html"), 409

        try:

            user = User(
                name=name,
                email=email
            )

            user.set_password(password)

            db.session.add(user)
            if current_app.config["SINGLE_CAMPUS"]:
                db.session.flush()
                ensure_campus_membership(user.user_id, commit=False)
            db.session.commit()

            flash(
                ("Account created successfully! Sign in to access the Thapar campus."
                 if current_app.config["SINGLE_CAMPUS"] else
                 "Account created successfully! Ask your organisation administrator to add you to their organisation before accessing its services."),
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

        user = User.query.filter_by(email=email).first()

        if user is None or not user.check_password(password):
            flash("Incorrect email or password.", "error")
            return render_template("auth/login.html"), 401

        session.clear()
        session["user_id"] = user.user_id
        session["password_stamp"] = password_stamp(user)

        if current_app.config["SINGLE_CAMPUS"]:
            activate_campus(user.user_id)
            return redirect(url_for("auth.dashboard"))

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

        if not memberships:

            flash(
                "Login successful, but you do not belong to an active organisation yet. Contact an organisation administrator.",
                "warning"
            )

            return redirect(url_for("auth.select_organization"))

        if len(memberships) == 1:

            membership = memberships[0]

            session["organization_id"] = membership.organization_id
            session["membership_id"] = membership.membership_id

            return redirect(url_for("auth.dashboard"))

        return redirect(url_for("auth.select_organization"))

    return render_template("auth/login.html")


# =====================================================
# 4. ORGANISATION SELECTION
# =====================================================

@auth_bp.route("/select-organization", methods=["GET", "POST"])
@login_required
def select_organization():
    if current_app.config["SINGLE_CAMPUS"]:
        return redirect(url_for("auth.dashboard"))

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
            return redirect(url_for("auth.select_organization"))

        membership = Membership.query.filter_by(
            organization_id=organization_id,
            user_id=user_id
        ).first()

        if membership is None:
            flash("You do not belong to this organisation.", "error")
            return redirect(url_for("auth.select_organization"))

        if not membership.organization.is_active:
            flash("This organisation is currently inactive.", "error")
            return redirect(url_for("auth.select_organization"))

        session["organization_id"] = membership.organization_id
        session["membership_id"] = membership.membership_id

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
        return redirect(url_for("auth.select_organization"))

    membership = Membership.query.filter_by(
        user_id=user_id,
        organization_id=organization_id
    ).first()

    if membership is None or not membership.organization.is_active:

        session.pop("organization_id", None)
        session.pop("membership_id", None)

        flash("Please select an active organisation.", "warning")

        return redirect(url_for("auth.select_organization"))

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
