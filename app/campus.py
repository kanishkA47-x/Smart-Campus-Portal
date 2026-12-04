"""Single-campus provisioning; retain existing membership IDs and role checks."""
import click
from flask import current_app, session, abort
from flask.cli import with_appcontext
from sqlalchemy import text
from sqlalchemy.dialects.sqlite import insert

from app.models import db, Organization, OrganizationModule, Membership, User

CAMPUS_NAME = 'Thapar Institute of Engineering and Technology'
CAMPUS_CODE = 'THAPAR'
CAMPUS_MODULES = ('room_booking', 'night_permissions')
ROLES = ('student', 'society_rep', 'authority', 'security_guard', 'org_admin')


def initialize_campus():
    """Choose the existing campus without moving or deleting any stored records."""
    try:
        # The main portal uses SQLite. Serialize startup provisioning across workers.
        db.session.execute(text('BEGIN IMMEDIATE'))
        organizations = Organization.query.order_by(Organization.organization_id).all()
        configured = current_app.config.get('THAPAR_ORGANIZATION_CODE')
        if configured:
            matches = [o for o in organizations if o.code.casefold() == configured.casefold()]
            if len(matches) != 1:
                raise RuntimeError('THAPAR_ORGANIZATION_CODE must identify one existing organisation.')
            campus = matches[0]
        else:
            matches = [o for o in organizations if o.code.casefold() == CAMPUS_CODE.casefold()]
            if not matches:
                matches = [o for o in organizations if 'thapar' in o.name.casefold()]
            if len(matches) == 1:
                campus = matches[0]
            elif not organizations:
                campus = Organization(name=CAMPUS_NAME, code=CAMPUS_CODE, is_active=True)
                db.session.add(campus)
                db.session.flush()
            elif len(organizations) == 1:
                # Adopt the sole legacy campus to preserve its rooms, requests and admins.
                campus = organizations[0]
            else:
                raise RuntimeError('Multiple legacy organisations found. Set THAPAR_ORGANIZATION_CODE to the correct existing campus code before starting.')
        if not campus.is_active:
            raise RuntimeError('The selected Thapar campus is inactive. Review the existing database before enabling it.')
        campus.name = CAMPUS_NAME
        for key in CAMPUS_MODULES:
            module = db.session.get(OrganizationModule, (campus.organization_id, key))
            if module is None:
                db.session.add(OrganizationModule(organization_id=campus.organization_id,
                                                  module_key=key, is_enabled=True))
            else:
                module.is_enabled = True
        campus_id = campus.organization_id
        db.session.commit()
        current_app.config['CAMPUS_ORGANIZATION_ID'] = campus_id
    except Exception:
        db.session.rollback()
        raise


def campus_organization():
    campus = db.session.get(Organization, current_app.config['CAMPUS_ORGANIZATION_ID'])
    if campus is None or not campus.is_active:
        abort(503, description='The Thapar campus is unavailable.')
    return campus


def ensure_campus_membership(user_id, *, commit=True):
    """New users get student access; never replace an existing staff role."""
    campus_id = campus_organization().organization_id
    member = Membership.query.filter_by(organization_id=campus_id, user_id=user_id).first()
    if member is not None:
        return member
    # The unique constraint makes concurrent logins safe and prevents duplicates.
    stmt = insert(Membership.__table__).values(organization_id=campus_id, user_id=user_id, role='student')
    db.session.execute(stmt.on_conflict_do_nothing(index_elements=['organization_id', 'user_id']))
    member = Membership.query.filter_by(organization_id=campus_id, user_id=user_id).one()
    if commit:
        db.session.commit()
    return member


def activate_campus(user_id):
    member = ensure_campus_membership(user_id)
    session['organization_id'] = member.organization_id
    session['membership_id'] = member.membership_id
    return member


@click.command('set-campus-role')
@click.argument('email')
@click.argument('role', type=click.Choice(ROLES))
@with_appcontext
def set_campus_role(email, role):
    """Assign an existing account a campus role from a trusted server terminal."""
    if not current_app.config['SINGLE_CAMPUS']:
        raise click.ClickException('This command is for the Thapar-only portal.')
    user = User.query.filter_by(email=email.strip().lower()).first()
    if user is None:
        raise click.ClickException('Account not found. Register the account first.')
    member = ensure_campus_membership(user.user_id, commit=False)
    member.role = role
    db.session.commit()
    click.echo(f'Campus role for {user.email}: {role}')
