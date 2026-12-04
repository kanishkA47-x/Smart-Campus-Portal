from app import create_app
from app.models import db, User, Organization, Membership

app = create_app()

with app.app_context():

    print("\n========== ORGANISATIONS ==========")

    organizations = Organization.query.all()

    for org in organizations:
        print(
            "ID:", org.organization_id,
            "| Name:", org.name,
            "| Active:", org.is_active
        )

    print("\n========== MEMBERSHIP STRUCTURE ==========")
    print("Membership columns:", Membership.__table__.columns.keys())

    print("\n========== EXISTING MEMBERSHIPS ==========")

    for membership in Membership.query.all():
        print({
            column.name: getattr(membership, column.name)
            for column in Membership.__table__.columns
        })
