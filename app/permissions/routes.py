from datetime import datetime, timedelta, time, timezone
import re
import secrets

from flask import (
    render_template, request, redirect, url_for,
    session, flash, abort
)

from app.models import (
    db, User, Membership, OrganizationModule, NightPermission
)
from . import permissions_bp as bp


# =====================================================
# NIGHT PERMISSION POLICY
# =====================================================

IST = timezone(timedelta(hours=5, minutes=30))

CURFEW = time(22, 0)
NIGHT_END = time(6, 0)
MAX_ADVANCE_DAYS = 7
MAX_DURATION_HOURS = 8
EARLY_EXIT_MINUTES = 30
RETURN_GRACE_MINUTES = 15


def ist_now():
    return datetime.now(IST).replace(tzinfo=None)


# =====================================================
# COMMON HELPERS
# =====================================================

def current_membership():
    user_id = session.get("user_id")
    org_id = session.get("organization_id")
    membership_id = session.get("membership_id")

    if not user_id or not org_id or not membership_id:
        return None

    membership = Membership.query.filter_by(
        membership_id=membership_id,
        user_id=user_id,
        organization_id=org_id
    ).first()

    if not membership or not membership.organization.is_active:
        return None

    return membership


def require_membership():
    membership = current_membership()

    if membership is None:
        session.pop("organization_id", None)
        session.pop("membership_id", None)
        flash("Please log in and select an active organisation.", "warning")
        abort(403)

    enabled = OrganizationModule.query.filter_by(
        organization_id=membership.organization_id,
        module_key="night_permissions",
        is_enabled=True
    ).first()

    if not enabled:
        abort(403, description="Night Permissions is not enabled for this organisation.")

    return membership


def expire_stale_permissions(organization_id):
    now = ist_now()

    stale = NightPermission.query.filter(
        NightPermission.organization_id == organization_id,
        NightPermission.status == "APPROVED",
        NightPermission.expected_return < now
    ).all()

    for permission in stale:
        permission.status = "EXPIRED"
        permission.verification_code = None

    if stale:
        db.session.commit()


def parse_datetime(value):
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return None


def get_permission(permission_id, organization_id):
    permission = NightPermission.query.filter_by(
        permission_id=permission_id,
        organization_id=organization_id
    ).first_or_404()

    return permission


def can_manage(membership):
    return membership.role in ("authority", "org_admin")


# =====================================================
# MAIN NIGHT PERMISSIONS PAGE
# =====================================================

@bp.route("/")
def index():
    membership = require_membership()
    expire_stale_permissions(membership.organization_id)

    role = membership.role

    if role in ("student", "society_rep"):
        permissions = NightPermission.query.filter_by(
            organization_id=membership.organization_id,
            membership_id=membership.membership_id
        ).order_by(NightPermission.planned_exit.desc()).all()

    elif can_manage(membership):
        permissions = NightPermission.query.filter_by(
            organization_id=membership.organization_id
        ).order_by(NightPermission.created_at.desc()).all()

    elif role == "security_guard":
        permissions = NightPermission.query.filter(
            NightPermission.organization_id == membership.organization_id,
            NightPermission.status.in_(["APPROVED", "OUT"])
        ).order_by(NightPermission.planned_exit.asc()).all()

    else:
        abort(403)

    return render_template(
        "permissions/index.html",
        membership=membership,
        permissions=permissions,
        now=ist_now(),
        role=role
    )


# =====================================================
# STUDENT / SOCIETY REP: APPLY
# =====================================================

@bp.route("/apply", methods=["GET", "POST"])
def apply():
    membership = require_membership()

    if membership.role not in ("student", "society_rep"):
        abort(403)

    if request.method == "POST":
        reason = request.form.get("reason", "").strip()
        destination = request.form.get("destination", "").strip()
        guardian_contact = request.form.get("guardian_contact", "").strip().replace(" ", "")

        planned_exit = parse_datetime(request.form.get("planned_exit"))
        expected_return = parse_datetime(request.form.get("expected_return"))

        now = ist_now()

        if len(reason) < 5:
            flash("Please provide a reason of at least 5 characters.", "error")
        elif not destination or len(destination) > 150:
            flash("Please enter a valid destination.", "error")
        elif not re.fullmatch(r"\+?\d{10,13}", guardian_contact):
            flash("Enter a valid guardian contact number (10–13 digits).", "error")
        elif not planned_exit or not expected_return:
            flash("Please enter valid exit and return dates/times.", "error")
        elif planned_exit <= now:
            flash("Planned exit must be in the future.", "error")
        elif planned_exit > now + timedelta(days=MAX_ADVANCE_DAYS):
            flash("Requests can only be made up to 7 days in advance.", "error")
        elif not (planned_exit.time() >= CURFEW or planned_exit.time() < NIGHT_END):
            flash("Night permission is only required for exits from 10 PM to 6 AM.", "error")
        elif expected_return <= planned_exit:
            flash("Return time must be after the planned exit.", "error")
        elif expected_return - planned_exit > timedelta(hours=MAX_DURATION_HOURS):
            flash("Maximum permitted time outside is 8 hours.", "error")
        else:
            overlap = NightPermission.query.filter(
                NightPermission.organization_id == membership.organization_id,
                NightPermission.membership_id == membership.membership_id,
                NightPermission.status.in_(["PENDING", "APPROVED", "OUT"]),
                NightPermission.planned_exit < expected_return,
                NightPermission.expected_return > planned_exit
            ).first()

            if overlap:
                flash("This request overlaps with one of your existing active requests.", "error")
            else:
                permission = NightPermission(
                    organization_id=membership.organization_id,
                    membership_id=membership.membership_id,
                    reason=reason,
                    destination=destination,
                    guardian_contact=guardian_contact,
                    planned_exit=planned_exit,
                    expected_return=expected_return,
                    status="PENDING"
                )

                db.session.add(permission)
                db.session.commit()

                flash("Night permission request submitted successfully.", "success")
                return redirect(url_for("permissions.index"))

        return render_template("permissions/apply.html")

    return render_template("permissions/apply.html")


# =====================================================
# AUTHORITY: APPROVE / REJECT
# =====================================================

@bp.route("/<int:permission_id>/decision", methods=["POST"])
def decision(permission_id):
    membership = require_membership()

    if not can_manage(membership):
        abort(403)

    permission = get_permission(permission_id, membership.organization_id)

    if permission.status != "PENDING":
        flash("Only pending requests can be reviewed.", "warning")
        return redirect(url_for("permissions.index"))

    action = request.form.get("action", "").lower()

    if action == "approve":
        if permission.expected_return <= ist_now():
            permission.status = "EXPIRED"
            db.session.commit()
            flash("This request has already passed and cannot be approved.", "error")
        else:
            permission.status = "APPROVED"
            permission.verification_code = f"{secrets.randbelow(1000000):06d}"
            permission.reviewed_by_membership_id = membership.membership_id
            permission.reviewed_at = ist_now()
            permission.rejection_reason = None
            db.session.commit()
            flash("Request approved. A verification code has been generated.", "success")

    elif action == "reject":
        rejection_reason = request.form.get("rejection_reason", "").strip()

        if not rejection_reason:
            flash("Please provide a reason for rejection.", "error")
        else:
            permission.status = "REJECTED"
            permission.reviewed_by_membership_id = membership.membership_id
            permission.reviewed_at = ist_now()
            permission.rejection_reason = rejection_reason[:300]
            permission.verification_code = None
            db.session.commit()
            flash("Request rejected.", "success")

    else:
        abort(400)

    return redirect(url_for("permissions.index"))


# =====================================================
# STUDENT: CANCEL REQUEST
# =====================================================

@bp.route("/<int:permission_id>/cancel", methods=["POST"])
def cancel(permission_id):
    membership = require_membership()

    if membership.role not in ("student", "society_rep"):
        abort(403)

    permission = get_permission(permission_id, membership.organization_id)

    if permission.membership_id != membership.membership_id:
        abort(403)

    if permission.status not in ("PENDING", "APPROVED"):
        flash("This request can no longer be cancelled.", "warning")
    else:
        permission.status = "CANCELLED"
        permission.verification_code = None
        db.session.commit()
        flash("Request cancelled.", "success")

    return redirect(url_for("permissions.index"))


# =====================================================
# SECURITY GUARD: VERIFY EXIT
# =====================================================

@bp.route("/verify-exit", methods=["POST"])
def verify_exit():
    membership = require_membership()

    if membership.role != "security_guard":
        abort(403)

    permission_id = request.form.get("permission_id", type=int)
    code = request.form.get("verification_code", "").strip()

    if not permission_id or not re.fullmatch(r"\d{6}", code):
        flash("Enter a valid permission ID and six-digit code.", "error")
        return redirect(url_for("permissions.index"))

    permission = get_permission(permission_id, membership.organization_id)
    now = ist_now()

    if permission.status != "APPROVED":
        flash("This permission is not approved or is no longer active.", "error")
    elif now < permission.planned_exit - timedelta(minutes=EARLY_EXIT_MINUTES):
        flash("Exit verification is available only 30 minutes before the planned exit.", "error")
    elif now > permission.expected_return:
        permission.status = "EXPIRED"
        permission.verification_code = None
        db.session.commit()
        flash("This permission has expired.", "error")
    elif not secrets.compare_digest(code, permission.verification_code or ""):
        flash("Incorrect verification code.", "error")
    else:
        permission.status = "OUT"
        permission.actual_exit = now
        permission.exit_verified_by_membership_id = membership.membership_id
        permission.verification_code = None
        db.session.commit()
        flash("Exit verified successfully. Student marked as OUT.", "success")

    return redirect(url_for("permissions.index"))


# =====================================================
# SECURITY GUARD: VERIFY RETURN
# =====================================================

@bp.route("/verify-return", methods=["POST"])
def verify_return():
    membership = require_membership()

    if membership.role != "security_guard":
        abort(403)

    permission_id = request.form.get("permission_id", type=int)

    if not permission_id:
        flash("Enter a valid permission ID.", "error")
        return redirect(url_for("permissions.index"))

    permission = get_permission(permission_id, membership.organization_id)

    if permission.status != "OUT":
        flash("This student does not have an active OUT record.", "error")
    else:
        now = ist_now()
        permission.status = "RETURNED"
        permission.actual_return = now
        permission.return_verified_by_membership_id = membership.membership_id
        permission.returned_late = (
            now > permission.expected_return + timedelta(minutes=RETURN_GRACE_MINUTES)
        )
        db.session.commit()

        if permission.returned_late:
            flash("Return recorded. Warning: student returned late.", "warning")
        else:
            flash("Return recorded successfully.", "success")

    return redirect(url_for("permissions.index"))
@bp.route("/debug-session")
def debug_session():
    membership = current_membership()

    return {
        "session_user_id": session.get("user_id"),
        "session_organization_id": session.get("organization_id"),
        "session_membership_id": session.get("membership_id"),
        "actual_membership_id": membership.membership_id if membership else None,
        "actual_role": membership.role if membership else None
    }