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
    logo = next((name for name in ('thapar-logo.png', 'tietlogo.jpg') if (branding / name).is_file()), None)
    photo = next((name for name in ('thapar-campus.jpg', 'thaparphoto.jpg') if (branding / name).is_file()), None)
    return {'campus_nav_role': role, 'campus_logo': bool(logo), 'campus_photo': bool(photo),
            'campus_logo_file': 'branding/' + logo if logo else None,
            'campus_photo_file': 'branding/' + photo if photo else None}
