"""Admin-only account management for the Thapar campus."""
from secrets import compare_digest, token_urlsafe

from flask import abort, current_app, flash, make_response, redirect, render_template, request, session, url_for
from sqlalchemy import and_, func, text
from sqlalchemy.exc import SQLAlchemyError

from app.auth import auth_bp
from app.auth.routes import login_required
from app.campus import ROLES, campus_organization, ensure_campus_membership
from app.models import db, Membership, User

ROLE_LABELS = {'student': 'Student', 'society_rep': 'Society Representative',
               'authority': 'Authority', 'security_guard': 'Security Guard', 'org_admin': 'Admin'}


def require_admin():
    if not current_app.config['SINGLE_CAMPUS']:
        abort(404)
    campus_id = campus_organization().organization_id
    actor = Membership.query.filter_by(organization_id=campus_id,
                                        user_id=session.get('user_id'), role='org_admin').first()
    if actor is None:
        abort(403)
    return campus_id


@auth_bp.get('/manage-accounts')
@login_required
def manage_accounts():
    campus_id = require_admin()
    if 'manage_accounts_csrf' not in session:
        session['manage_accounts_csrf'] = token_urlsafe(32)
    query = request.args.get('q', '').strip()[:120]
    selected = request.args.get('role', '')
    if selected not in ROLES:
        selected = ''
    role = func.coalesce(Membership.role, 'student')
    accounts = db.session.query(User.user_id, User.name, User.email, role.label('role')).outerjoin(
        Membership, and_(Membership.user_id == User.user_id, Membership.organization_id == campus_id))
    counts = dict(accounts.with_entities(role, func.count(User.user_id)).group_by(role).all())
    if query:
        accounts = accounts.filter(db.or_(User.name.icontains(query, autoescape=True),
                                          User.email.icontains(query, autoescape=True)))
    if selected:
        accounts = accounts.filter(role == selected)
    rows = accounts.order_by(func.lower(User.name), User.user_id).all()
    response = make_response(render_template('auth/manage_accounts.html', rows=rows, counts=counts,
        role_labels=ROLE_LABELS, q=query, selected_role=selected, csrf=session['manage_accounts_csrf'],
        current_user_id=session['user_id']))
    response.headers['Cache-Control'] = 'no-store'
    return response


@auth_bp.post('/manage-accounts/<int:user_id>/role')
@login_required
def update_account_role(user_id):
    require_admin()
    expected = session.get('manage_accounts_csrf', '')
    received = request.form.get('csrf', '')
    if not expected or not compare_digest(expected.encode(), received.encode()):
        abort(400, description='Reload Manage Accounts before changing a role.')
    new_role = request.form.get('role', '')
    previous_role = request.form.get('previous_role', '')
    if new_role not in ROLES or previous_role not in ROLES:
        abort(400, description='Invalid account role.')
    if user_id == session['user_id']:
        abort(403, description='You cannot change your own administrator role.')
    try:
        # Serialize changes and recheck privileges after acquiring the database lock.
        db.session.rollback()
        db.session.execute(text('BEGIN IMMEDIATE'))
        require_admin()
        user = db.session.get(User, user_id)
        if user is None:
            abort(404)
        member = ensure_campus_membership(user_id, commit=False)
        if member.role != previous_role:
            db.session.rollback()
            flash('This account role changed since you opened the page. Review it and try again.', 'warning')
        else:
            old_role = member.role
            member.role = new_role
            db.session.commit()
            current_app.logger.info('Campus role change by user %s: account %s, %s -> %s',
                                    session['user_id'], user_id, old_role, new_role)
            flash(f'{user.name}: access updated to {ROLE_LABELS[new_role]}.', 'success')
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception('Unable to update campus account role')
        flash('Could not update the role. Please try again.', 'error')
    return redirect(url_for('auth.manage_accounts', q=request.form.get('q', '')[:120],
                            role=request.form.get('filter_role', '')), code=303)
