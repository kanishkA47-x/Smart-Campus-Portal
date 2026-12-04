from app import create_app
from app.models import User, Membership, Organization

app = create_app()

with app.app_context():

    email = "ksharma4_be25@thapar.edu"
    user = User.query.filter_by(email=email).first()

    if not user:
        print("USER NOT FOUND")
    else:
        print("USER FOUND:", user.email)

        memberships = Membership.query.filter_by(
            user_id=user.user_id
        ).all()

        print("\nTOTAL MEMBERSHIPS:", len(memberships))

        if not memberships:
            print("This account has no organisation memberships.")

        for membership in memberships:
            organization = db.session.get(
                Organization,
                membership.organization_id
            )

            print("\nMembership ID:", membership.membership_id)
            print("Organisation ID:", membership.organization_id)

            if organization:
                print("Organisation Name:", organization.name)
                print("Organisation Active:", organization.is_active)
            else:
                print("Organisation record not found.")
