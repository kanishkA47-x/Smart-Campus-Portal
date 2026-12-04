
from uuid import uuid4

from app import create_app
from app.models import db, User, Organization, Membership


# ==========================================
# 1. CREATE TEST APPLICATION
# ==========================================

app = create_app({
    "TESTING": True, "SINGLE_CAMPUS": False,
    "SECRET_KEY": "test-secret-key",
    "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"
})

client = app.test_client()

suffix = uuid4().hex[:8]

admin_email = f"admin_{suffix}@example.com"
student_email = f"student_{suffix}@example.com"


# ==========================================
# 2. CREATE TEST ORGANISATION AND ADMIN
# ==========================================

with app.app_context():

    organization = Organization(
        name="Authentication Demo University",
        code=f"AUTH_{suffix.upper()}"
    )

    admin = User(
        name="Demo Administrator",
        email=admin_email
    )

    admin.set_password("AdminPass123!")

    db.session.add_all([organization, admin])
    db.session.flush()

    membership = Membership(
        organization_id=organization.organization_id,
        user_id=admin.user_id,
        role="org_admin"
    )

    db.session.add(membership)
    db.session.commit()


# ==========================================
# 3. TEST REGISTRATION PAGE
# ==========================================

print("\nTEST 1: REGISTRATION PAGE")

response = client.get("/auth/register")

assert response.status_code == 200

print("Registration page opened successfully!")


# ==========================================
# 4. TEST USER REGISTRATION
# ==========================================

print("\nTEST 2: USER REGISTRATION")

response = client.post(
    "/auth/register",
    data={
        "name": "Demo Student",
        "email": student_email,
        "password": "StudentPass123!",
        "confirm_password": "StudentPass123!"
    }
)

assert response.status_code == 302

with app.app_context():

    student = User.query.filter_by(
        email=student_email
    ).first()

    assert student is not None

    assert student.check_password("StudentPass123!")

    assert student.password_hash != "StudentPass123!"

print("User registered and password hashed successfully!")


# ==========================================
# 5. TEST INCORRECT PASSWORD
# ==========================================

print("\nTEST 3: INCORRECT PASSWORD")

response = client.post(
    "/auth/login",
    data={
        "email": admin_email,
        "password": "WrongPassword123!"
    }
)

assert response.status_code == 401

print("Incorrect password rejected!")


# ==========================================
# 6. TEST LOGIN WITHOUT MEMBERSHIP
# ==========================================

print("\nTEST 4: LOGIN WITHOUT ORGANISATION MEMBERSHIP")

response = client.post(
    "/auth/login",
    data={
        "email": student_email,
        "password": "StudentPass123!"
    },
    follow_redirects=True
)

assert response.status_code == 200

assert b"do not belong to an active organisation" in response.data

print("Login successful, organisation membership required!")


# ==========================================
# 7. TEST LOGOUT
# ==========================================

print("\nTEST 5: LOGOUT")

response = client.post(
    "/auth/logout"
)

assert response.status_code == 302

print("Logout successful!")


# ==========================================
# 8. TEST ADMIN LOGIN
# ==========================================

print("\nTEST 6: ADMIN LOGIN")

response = client.post(
    "/auth/login",
    data={
        "email": admin_email,
        "password": "AdminPass123!"
    },
    follow_redirects=True
)

assert response.status_code == 200

assert b"Authentication Demo University" in response.data

print("Administrator login and dashboard successful!")


# ==========================================
# 9. TEST PROTECTED DASHBOARD
# ==========================================

print("\nTEST 7: PROTECTED DASHBOARD")

response = client.post("/auth/logout")

response = client.get("/auth/dashboard")

assert response.status_code == 302

print("Unauthenticated dashboard access blocked!")


# ==========================================
# FINAL RESULT
# ==========================================

print("\n================================")
print("ALL AUTHENTICATION TESTS PASSED!")
print("================================")
