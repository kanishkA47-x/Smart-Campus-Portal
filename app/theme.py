"""Shared navigation context: use database roles, not client-supplied role values."""
from pathlib import Path
from flask import current_app, session
from app.models import Membership


def campus_theme_context():
    role = ''
    if session.get('user_id') and session.get('organization_id') and session.get('membership_id'):
        member = Membership.query.filter_by(user_id=session['user_id'],
            organization_id=session['organization_id'], membership_id=session['membership_id']).first()
        if member and member.organization.is_active:
            role = member.role
    branding = Path(current_app.static_folder) / 'branding'
    return {'campus_nav_role': role, 'campus_logo': (branding / 'thapar-logo.png').is_file(),
            'campus_photo': (branding / 'thapar-campus.jpg').is_file()}
