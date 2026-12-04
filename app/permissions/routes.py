<<<<<<< HEAD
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
=======
"""Authenticated portal adapter for the existing night_permissions service."""
import sqlite3
from datetime import datetime
from pathlib import Path
from secrets import compare_digest, token_urlsafe

from flask import abort, current_app, flash, g, redirect, render_template, request, session, url_for
from app.auth.routes import login_required
from app.models import Membership, OrganizationModule
from app.permissions import permissions_bp
from night_permissions import (
    Authority, Student, SecurityGuard, NightPermissionService, NightPermissionRepository,
    NightPolicy, PermissionStatus, NightPermissionError, AuthorizationError, NotFoundError,
    ValidationError, ist_now,
)

ROLE_MAP = {'student': Student, 'society_rep': Student, 'authority': Authority,
            'org_admin': Authority, 'security_guard': SecurityGuard}


class TransactionRepository(NightPermissionRepository):
    """Use the original SQLite schema, but commit the whole service operation at once."""
    def save(self, permission):
        record = permission.to_record()
        if record['id'] is None:
            names = ', '.join(self._COLS)
            marks = ', '.join(':' + c for c in self._COLS)
            cursor = self._conn.execute(
                f'INSERT INTO night_permissions ({names}) VALUES ({marks})', record)
            permission.attach_id(cursor.lastrowid)
        else:
            assignments = ', '.join(f'{c} = :{c}' for c in self._COLS)
            self._conn.execute(f'UPDATE night_permissions SET {assignments} WHERE id = :id', record)


class PortalNightService(NightPermissionService):
    def __init__(self, path, clock):
        self.policy = NightPolicy()
        self._clock = clock
        self.repo = TransactionRepository(str(path), self.policy)


@permissions_bp.before_request
@login_required
def load_context():
    member = Membership.query.filter_by(
        user_id=session.get('user_id'), organization_id=session.get('organization_id'),
        membership_id=session.get('membership_id')).first()
    if member is None or not member.organization.is_active:
        flash('Please select an active organisation.', 'warning')
        return redirect(url_for('auth.select_organization'))
    if not OrganizationModule.query.filter_by(organization_id=member.organization_id,
            module_key='night_permissions', is_enabled=True).first():
        flash('Night Permissions is not enabled for this organisation.', 'warning')
        return redirect(url_for('auth.dashboard'))
    actor_type = ROLE_MAP.get(member.role)
    if actor_type is None:
        abort(403)
    if request.method == 'POST':
        key = session.get('night_csrf', '')
        sent = request.form.get('night_csrf', '')
        if not key or not compare_digest(key.encode(), sent.encode()):
            abort(400, description='Reload Night Permissions before submitting this form.')
    if 'night_csrf' not in session:
        session['night_csrf'] = token_urlsafe(32)
    g.night_actor = actor_type(str(member.user_id), member.user.name)
    # Separate organisation database; user IDs and request IDs never cross tenants.
    directory = Path(current_app.config.get('NIGHT_PERMISSIONS_DIR') or
                     Path(current_app.instance_path) / 'night_permissions')
    directory.mkdir(parents=True, exist_ok=True)
    g.night_service = PortalNightService(directory / f'org-{member.organization_id}.sqlite3',
        current_app.config.get('NIGHT_PERMISSIONS_CLOCK', ist_now))
    # Serialize read-modify-write (including expiry) across threads and processes.
    g.night_service.repo._conn.execute('BEGIN IMMEDIATE')
    g.night_service.expire_stale()


@permissions_bp.teardown_request
def close_service(error):
    service = g.pop('night_service', None)
    if service is not None:
        connection = service.repo._conn
        try:
            connection.rollback()  # harmless after a successful explicit commit
        finally:
            connection.close()


def commit():
    g.night_service.repo._conn.commit()


def require(role):
    if not isinstance(g.night_actor, role):
        abort(403)


@permissions_bp.context_processor
def common_context():
    actor = g.night_actor
    return dict(night_csrf=session['night_csrf'], night_student=isinstance(actor, Student),
                night_manager=isinstance(actor, Authority), night_guard=isinstance(actor, SecurityGuard),
                night_policy=g.night_service.policy, night_now=g.night_service.now())


@permissions_bp.route('/')
def index():
    if isinstance(g.night_actor, Student):
        return redirect(url_for('permissions.submit'))
    if isinstance(g.night_actor, Authority):
        return redirect(url_for('permissions.review'))
    return redirect(url_for('permissions.gate'))


def local_datetime(value):
    try:
        result = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValidationError('Choose valid exit and return dates and times.') from None
    if result.tzinfo is not None:
        raise ValidationError('Enter local Indian Standard Time.')
    return result


@permissions_bp.route('/request', methods=['GET', 'POST'])
def submit():
    require(Student)
    service = g.night_service
    if request.method == 'POST':
        try:
            service.submit_request(g.night_actor, request.form.get('reason', ''),
                request.form.get('destination', ''), local_datetime(request.form.get('planned_exit', '')),
                local_datetime(request.form.get('expected_return', '')), request.form.get('guardian_contact', ''))
        except NightPermissionError as error:
            flash(str(error), 'error')
            return render_template('permissions/request.html', form=request.form), 400
        commit()
        flash('Night permission request submitted.', 'success')
        return redirect(url_for('permissions.mine'))
    commit()
    return render_template('permissions/request.html', form={})


@permissions_bp.route('/my-requests')
def mine():
    require(Student)
    service = g.night_service
    rows = service.my_requests(g.night_actor)
    codes = {p.id: service.get_my_code(g.night_actor, p.id) for p in rows
             if p.status == PermissionStatus.APPROVED}
    commit()
    response = current_app.make_response(render_template('permissions/requests.html', rows=rows, codes=codes))
    response.headers['Cache-Control'] = 'no-store'
    return response


@permissions_bp.route('/review')
def review():
    require(Authority)
    service = g.night_service
    pending = service.pending_requests(g.night_actor)
    history = service.repo.by_status(*(s for s in PermissionStatus if s != PermissionStatus.PENDING))
    commit()
    return render_template('permissions/requests.html', rows=pending + history, codes={})


@permissions_bp.route('/gate')
def gate():
    require(SecurityGuard)
    service = g.night_service
    # Include still-valid approvals from the previous night and upcoming early exits.
    expected = service.repo.by_status(PermissionStatus.APPROVED)
    outside = service.students_outside(g.night_actor)
    overdue = {p.id for p in service.overdue(g.night_actor)}
    commit()
    return render_template('permissions/gate.html', expected=expected, outside=outside, overdue=overdue)


@permissions_bp.route('/<int:permission_id>/<action>', methods=['POST'])
def act(permission_id, action):
    service, actor = g.night_service, g.night_actor
    operations = {
        'cancel': (Student, 'mine', lambda: service.cancel_request(actor, permission_id)),
        'approve': (Authority, 'review', lambda: service.approve(actor, permission_id)),
        'reject': (Authority, 'review', lambda: service.reject(actor, permission_id, request.form.get('remarks', ''))),
        'exit': (SecurityGuard, 'gate', lambda: service.verify_exit(actor, permission_id, request.form.get('code', ''))),
        'return': (SecurityGuard, 'gate', lambda: service.verify_return(actor, permission_id)),
    }
    if action not in operations:
        abort(404)
    role, target, operation = operations[action]
    require(role)
    try:
        operation()
    except NotFoundError:
        abort(404)
    except NightPermissionError as error:
        flash(str(error), 'error')
    else:
        commit()
        flash({'cancel': 'Request cancelled.', 'approve': 'Request approved; student code generated.',
               'reject': 'Request rejected.', 'exit': 'Exit verified.', 'return': 'Return recorded.'}[action], 'success')
    return redirect(url_for('permissions.' + target))


@permissions_bp.errorhandler(sqlite3.Error)
def database_error(error):
    current_app.logger.exception('Night Permissions database operation failed')
    flash('Night Permissions could not complete that operation. Please try again.', 'error')
    return redirect(url_for('auth.dashboard'))
>>>>>>> 534fece1203aa6bf36b599f7bfae709bdc6f5078
