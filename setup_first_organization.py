from app import create_app
from app.models import (
    db,
    User,
    Organization,
    Membership,
    OrganizationModule
)

app = create_app()

with app.app_context():

    email = "ksharma4_be25@thapar.edu"
    organization_name = "Thapar Institute of Engineering and Technology"
    organization_code = "THAPAR"

    try:
        print("\n========== ORGANISATION SETUP ==========")

        # Find your existing account
        user = User.query.filter_by(email=email).first()

        if user is None:
            raise Exception("Your existing user account was not found.")

        print("EXISTING USER:", user.email)

        # Check whether the organisation already exists
        organization = Organization.query.filter_by(
            code=organization_code
        ).first()

        if organization is None:

            # Avoid accidentally creating a duplicate by name
            same_name = Organization.query.filter_by(
                name=organization_name
            ).first()

            if same_name:
                raise Exception(
                    "An organisation with this name already exists "
                    "under another code. Setup stopped."
                )

            organization = Organization(
                name=organization_name,
                code=organization_code
            )

            db.session.add(organization)
            db.session.flush()

            print("ORGANISATION CREATED:", organization.name)

        else:

            if organization.name != organization_name:
                raise Exception(
                    "The code THAPAR already belongs to another "
                    "organisation. Setup stopped."
                )

            print("ORGANISATION ALREADY EXISTS:", organization.name)

        if not organization.is_active:
            raise Exception(
                "The organisation is inactive. Setup stopped."
            )

        # Check existing membership
        membership = Membership.query.filter_by(
            organization_id=organization.organization_id,
            user_id=user.user_id
        ).first()

        if membership is None:

            membership = Membership(
                organization_id=organization.organization_id,
                user_id=user.user_id,
                role="org_admin"
            )

            db.session.add(membership)

            print("ADMIN MEMBERSHIP CREATED")

        elif membership.role != "org_admin":

            raise Exception(
                "Your account already has a different role "
                "in this organisation. Setup stopped."
            )

        else:
            print("ADMIN MEMBERSHIP ALREADY EXISTS")

        # Enable both project modules
        modules = ["room_booking", "night_permissions"]

        for module_key in modules:

            module = OrganizationModule.query.filter_by(
                organization_id=organization.organization_id,
                module_key=module_key
            ).first()

            if module is None:
                module = OrganizationModule(
                    organization_id=organization.organization_id,
                    module_key=module_key,
                    is_enabled=True
                )

                db.session.add(module)

            else:
                module.is_enabled = True

        db.session.commit()

        print("\n========== SETUP SUCCESSFUL ==========")
        print("Organisation:", organization.name)
        print("Organisation code:", organization.code)
        print("Organisation ID:", organization.organization_id)
        print("Admin:", user.email)
        print("Role:", membership.role)
        print("Enabled modules:", modules)

    except Exception as error:

        db.session.rollback()

        print("\nSETUP STOPPED:", error)

