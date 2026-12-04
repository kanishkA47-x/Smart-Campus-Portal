
import re

from flask import request, jsonify, session, render_template, current_app
from sqlalchemy.exc import IntegrityError

from . import organizations_bp
from app.models import (
    db,
    Organization,
    User,
    Membership,
    OrganizationModule
)


# =====================================================
# CONFIGURATION
# =====================================================

ALLOWED_ROLES = {
    "student",
    "society_rep",
    "authority",
    "security_guard",
    "org_admin"
}

ALLOWED_MODULES = {
    "room_booking",
    "night_permissions"
}


# =====================================================
# HELPER: READ REQUEST DATA
# =====================================================

def get_request_data():

    data = request.get_json(silent=True)

    if isinstance(data, dict):
        return data

    return request.form


# =====================================================
# HELPER: CHECK ORGANISATION MEMBERSHIP
# =====================================================

def require_membership(organization_id, admin_only=False):

    user_id = session.get("user_id")

    if not user_id:
        return None, (
            jsonify({"error": "Please log in first."}),
            401
        )

    user = db.session.get(User, user_id)

    if user is None:
        session.clear()

        return None, (
            jsonify({"error": "User account not found. Please log in again."}),
            401
        )

    if (current_app.config["SINGLE_CAMPUS"] and
            organization_id != current_app.config["CAMPUS_ORGANIZATION_ID"]):
        return None, (jsonify({"error": "Campus not found."}), 404)

    organization = db.session.get(Organization, organization_id)

    if organization is None:
        return None, (
            jsonify({"error": "Organisation not found."}),
            404
        )

    if not organization.is_active:
        return None, (
            jsonify({"error": "This organisation is inactive."}),
            403
        )

    membership = Membership.query.filter_by(
        organization_id=organization_id,
        user_id=user.user_id
    ).first()

    if membership is None:
        return None, (
            jsonify({"error": "You do not belong to this organisation."}),
            403
        )

    if admin_only and membership.role != "org_admin":
        return None, (
            jsonify({"error": "Only organisation administrators can perform this action."}),
            403
        )

    return membership, None


# =====================================================
# 1. REGISTER AN ORGANISATION
# =====================================================

@organizations_bp.route("/register", methods=["POST"])
def register_organization():
    if current_app.config["SINGLE_CAMPUS"]:
        return jsonify({"error": "This portal is dedicated to Thapar. Register a user account instead."}), 403

    data = get_request_data()

    organization_name = str(
        data.get("organization_name", "")
    ).strip()

    organization_code = str(
        data.get("organization_code", "")
    ).strip().upper()

    admin_name = str(
        data.get("admin_name", "")
    ).strip()

    admin_email = str(
        data.get("admin_email", "")
    ).strip().lower()

    password = data.get("password", "")

    enabled_modules = data.get(
        "enabled_modules",
        ["room_booking"]
    )

    # Validate required fields
    if not all([
        organization_name,
        organization_code,
        admin_name,
        admin_email,
        password
    ]):
        return jsonify({
            "error": "All organisation and administrator fields are required."
        }), 400

    if len(organization_name) > 150 or len(admin_name) > 100:
        return jsonify({
            "error": "Organisation name or administrator name is too long."
        }), 400

    # Validate organisation code
    if not re.fullmatch(
        r"[A-Z0-9_-]{3,50}",
        organization_code
    ):
        return jsonify({
            "error": "Organisation code must contain 3-50 letters, numbers, hyphens or underscores."
        }), 400

    # Basic email validation
    if len(admin_email) > 120 or not re.fullmatch(
        r"[^@\s]+@[^@\s]+\.[^@\s]+",
        admin_email
    ):
        return jsonify({
            "error": "Enter a valid email address."
        }), 400

    # Password validation
    if not isinstance(password, str) or len(password) < 8:
        return jsonify({
            "error": "Password must contain at least 8 characters."
        }), 400

    # Validate enabled services
    if (
        not isinstance(enabled_modules, list)
        or len(enabled_modules) == 0
        or not all(
            isinstance(module, str)
            for module in enabled_modules
        )
        or not set(enabled_modules).issubset(ALLOWED_MODULES)
    ):
        return jsonify({
            "error": "Select at least one valid service."
        }), 400

    # Check duplicate organisation code
    existing_organization = Organization.query.filter_by(
        code=organization_code
    ).first()

    if existing_organization:
        return jsonify({
            "error": "This organisation code is already registered."
        }), 409

    # Check duplicate email
    existing_user = User.query.filter_by(
        email=admin_email
    ).first()

    if existing_user:
        return jsonify({
            "error": "An account with this email already exists."
        }), 409

    try:

        # Create organisation
        organization = Organization(
            name=organization_name,
            code=organization_code
        )

        # Create first administrator account
        admin = User(
            name=admin_name,
            email=admin_email
        )

        admin.set_password(password)

        db.session.add(organization)
        db.session.add(admin)

        # Generate database IDs
        db.session.flush()

        # Make the creator the organisation administrator
        membership = Membership(
            organization_id=organization.organization_id,
            user_id=admin.user_id,
            role="org_admin"
        )

        db.session.add(membership)

        # Add all available services.
        # Only selected services are enabled.
        for module_key in ALLOWED_MODULES:

            module = OrganizationModule(
                organization_id=organization.organization_id,
                module_key=module_key,
                is_enabled=(module_key in enabled_modules)
            )

            db.session.add(module)

        # Save everything together
        db.session.commit()

        return jsonify({
            "message": "Organisation registered successfully.",

            "organization": {
                "organization_id": organization.organization_id,
                "name": organization.name,
                "code": organization.code,
                "is_active": organization.is_active
            },

            "admin": {
                "user_id": admin.user_id,
                "name": admin.name,
                "email": admin.email,
                "role": membership.role
            },

            "enabled_modules": enabled_modules

        }), 201

    except IntegrityError:

        db.session.rollback()

        return jsonify({
            "error": "Registration failed because a record already exists."
        }), 409

    except Exception:

        db.session.rollback()

        return jsonify({
            "error": "An unexpected error occurred during registration."
        }), 500


# =====================================================
# 2. VIEW ORGANISATION DETAILS
# =====================================================

@organizations_bp.route("/<int:organization_id>", methods=["GET"])
def get_organization(organization_id):

    membership, error = require_membership(
        organization_id
    )

    if error:
        return error

    organization = membership.organization

    modules = []

    for module in organization.modules:

        modules.append({
            "module_key": module.module_key,
            "is_enabled": module.is_enabled
        })

    return jsonify({
        "organization_id": organization.organization_id,
        "name": organization.name,
        "code": organization.code,
        "is_active": organization.is_active,
        "your_role": membership.role,
        "modules": modules
    }), 200


# =====================================================
# 3. VIEW ORGANISATION MEMBERS
# =====================================================

@organizations_bp.route(
    "/<int:organization_id>/members",
    methods=["GET"]
)
def get_organization_members(organization_id):

    membership, error = require_membership(
        organization_id,
        admin_only=True
    )

    if error:
        return error

    members = Membership.query.filter_by(
        organization_id=organization_id
    ).all()

    result = []

    for member in members:

        result.append({
            "membership_id": member.membership_id,
            "user_id": member.user_id,
            "name": member.user.name,
            "email": member.user.email,
            "role": member.role
        })

    return jsonify({
        "organization_id": organization_id,
        "members": result
    }), 200


# =====================================================
# 4. ADD AN EXISTING USER TO AN ORGANISATION
# =====================================================

@organizations_bp.route(
    "/<int:organization_id>/members",
    methods=["POST"]
)
def add_organization_member(organization_id):

    membership, error = require_membership(
        organization_id,
        admin_only=True
    )

    if error:
        return error

    data = get_request_data()

    email = str(
        data.get("email", "")
    ).strip().lower()

    role = str(
        data.get("role", "")
    ).strip().lower()

    if not email or not role:
        return jsonify({
            "error": "Email and role are required."
        }), 400

    if role not in ALLOWED_ROLES:
        return jsonify({
            "error": "Invalid role."
        }), 400

    # The new member must already have an account.
    user = User.query.filter_by(email=email).first()

    if user is None:
        return jsonify({
            "error": "User account not found. Register the user first."
        }), 404

    existing_membership = Membership.query.filter_by(
        organization_id=organization_id,
        user_id=user.user_id
    ).first()

    if existing_membership:
        return jsonify({
            "error": "This user already belongs to the organisation."
        }), 409

    new_membership = Membership(
        organization_id=organization_id,
        user_id=user.user_id,
        role=role
    )

    try:

        db.session.add(new_membership)
        db.session.commit()

        return jsonify({
            "message": "Member added successfully.",

            "membership": {
                "membership_id": new_membership.membership_id,
                "user_id": user.user_id,
                "name": user.name,
                "email": user.email,
                "role": role
            }

        }), 201

    except IntegrityError:

        db.session.rollback()

        return jsonify({
            "error": "Could not add this member."
        }), 409


# =====================================================
# 5. ENABLE OR DISABLE ORGANISATION SERVICES
# =====================================================

@organizations_bp.route(
    "/<int:organization_id>/modules/<string:module_key>",
    methods=["PATCH"]
)
def update_organization_module(
    organization_id,
    module_key
):

    membership, error = require_membership(
        organization_id,
        admin_only=True
    )

    if error:
        return error

    if current_app.config["SINGLE_CAMPUS"]:
        return jsonify({"error": "Campus services are enabled by default and cannot be changed here."}), 403

    if module_key not in ALLOWED_MODULES:
        return jsonify({
            "error": "Unknown service."
        }), 400

    data = get_request_data()

    is_enabled = data.get("is_enabled")

    if type(is_enabled) is not bool:
        return jsonify({
            "error": "is_enabled must be true or false."
        }), 400

    module = OrganizationModule.query.filter_by(
        organization_id=organization_id,
        module_key=module_key
    ).first()

    if module is None:

        module = OrganizationModule(
            organization_id=organization_id,
            module_key=module_key
        )

        db.session.add(module)

    module.is_enabled = is_enabled

    try:

        db.session.commit()

        return jsonify({
            "message": "Organisation service updated successfully.",
            "module": module_key,
            "is_enabled": module.is_enabled
        }), 200

    except Exception:

        db.session.rollback()

        return jsonify({
            "error": "Could not update the service."
        }), 500
