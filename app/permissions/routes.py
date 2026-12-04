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
