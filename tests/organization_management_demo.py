
from app import create_app
from app.models import db, User
from uuid import uuid4


# ==========================================
# CREATE TEMPORARY TEST APPLICATION
# ==========================================

app = create_app({
    "TESTING": True, "SINGLE_CAMPUS": False,
    "SECRET_KEY": "test-secret-key",
    "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"
})

client = app.test_client()

suffix = uuid4().hex[:8].upper()

organization_code = f"DEMO_{suffix}"
admin_email = f"admin_{suffix.lower()}@example.com"
member_email = f"student_{suffix.lower()}@example.com"


# ==========================================
# TEST 1: ORGANISATION REGISTRATION
# ==========================================

print("\nTEST 1: ORGANISATION REGISTRATION")

response = client.post(
    "/organizations/register",
    json={
        "organization_name": "Demo University",
        "organization_code": organization_code,
        "admin_name": "Demo Administrator",
        "admin_email": admin_email,
        "password": "AdminPass123!",
        "enabled_modules": ["room_booking"]
    }
)

print("Status:", response.status_code)
print("Response:", response.get_json())

assert response.status_code == 201

result = response.get_json()

organization_id = result["organization"]["organization_id"]
admin_id = result["admin"]["user_id"]

print("Organisation registered successfully!")


# ==========================================
# TEST 2: PREPARE ADMIN SESSION
# ==========================================

print("\nTEST 2: ADMIN SESSION")

# Temporary simulation of successful login.
# Actual login functionality will be connected later.

with client.session_transaction() as session:
    from app.auth.routes import password_stamp
    with app.app_context():
        session["user_id"] = admin_id
        session["password_stamp"] = password_stamp(db.session.get(User, admin_id))

print("Organisation administrator session created!")


# ==========================================
# TEST 3: CREATE ANOTHER USER
# ==========================================

print("\nTEST 3: CREATE A USER ACCOUNT")

with app.app_context():

    user = User(
        name="Demo Student",
        email=member_email
    )

    user.set_password("StudentPass123!")

    db.session.add(user)
    db.session.commit()

    print("Student account created!")


# ==========================================
# TEST 4: ADD MEMBER TO ORGANISATION
# ==========================================

print("\nTEST 4: ADD ORGANISATION MEMBER")

response = client.post(
    f"/organizations/{organization_id}/members",
    json={
        "email": member_email,
        "role": "society_rep"
    }
)

print("Status:", response.status_code)
print("Response:", response.get_json())

assert response.status_code == 201

print("Member added successfully!")


# ==========================================
# TEST 5: ACTIVATE NIGHT PERMISSIONS
# ==========================================

print("\nTEST 5: ENABLE NIGHT PERMISSIONS")

response = client.patch(
    f"/organizations/{organization_id}/modules/night_permissions",
    json={
        "is_enabled": True
    }
)

print("Status:", response.status_code)
print("Response:", response.get_json())

assert response.status_code == 200

print("Night permissions enabled!")


# ==========================================
# TEST 6: VIEW ORGANISATION
# ==========================================

print("\nTEST 6: VIEW ORGANISATION")

response = client.get(
    f"/organizations/{organization_id}"
)

print("Status:", response.status_code)
print("Response:", response.get_json())

assert response.status_code == 200


# ==========================================
# TEST 7: CHECK MEMBER LIST
# ==========================================

print("\nTEST 7: VIEW ORGANISATION MEMBERS")

response = client.get(
    f"/organizations/{organization_id}/members"
)

print("Status:", response.status_code)
print("Response:", response.get_json())

assert response.status_code == 200


# ==========================================
# TEST 8: SECURITY CHECK
# ==========================================

print("\nTEST 8: UNAUTHORISED ACCESS")

anonymous_client = app.test_client()

response = anonymous_client.get(
    f"/organizations/{organization_id}"
)

print("Status:", response.status_code)

assert response.status_code == 401

print("Unauthorised access successfully blocked!")


# ==========================================
# FINAL RESULT
# ==========================================

print("\n================================")
print("ALL ORGANISATION TESTS PASSED!")
print("================================")
