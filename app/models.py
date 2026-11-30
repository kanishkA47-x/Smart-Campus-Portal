
from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import (
    CheckConstraint,
    ForeignKeyConstraint,
    UniqueConstraint
)
from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

# Initialize SQLAlchemy
db = SQLAlchemy()


# =====================================================
# 1. ORGANIZATION MODEL
# =====================================================

class Organization(db.Model):

    __tablename__ = "organizations"

    organization_id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(150), nullable=False)

    code = db.Column(db.String(50), unique=True, nullable=False)

    is_active = db.Column(db.Boolean, default=True, nullable=False)

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False
    )

    memberships = db.relationship(
        "Membership",
        back_populates="organization",
        cascade="all, delete-orphan"
    )

    modules = db.relationship(
        "OrganizationModule",
        back_populates="organization",
        cascade="all, delete-orphan"
    )

    rooms = db.relationship(
        "Room",
        back_populates="organization",
        cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<Organization {self.name}>"


# =====================================================
# 2. USER MODEL
# =====================================================

class User(db.Model):

    __tablename__ = "users"

    user_id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(100), nullable=False)

    email = db.Column(
        db.String(120),
        unique=True,
        nullable=False
    )

    password_hash = db.Column(db.String(256), nullable=False)

    # Google Sign-In fields
    google_sub = db.Column(
        db.String(255),
        unique=True,
        nullable=True
    )

    email_verified = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False
    )

    memberships = db.relationship(
        "Membership",
        back_populates="user",
        cascade="all, delete-orphan"
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(
            self.password_hash,
            password
        )

    def __repr__(self):
        return f"<User {self.email}>"


# =====================================================
# 3. MEMBERSHIP MODEL
# =====================================================

class Membership(db.Model):

    __tablename__ = "memberships"

    membership_id = db.Column(
        db.Integer,
        primary_key=True
    )

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.organization_id"),
        nullable=False
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.user_id"),
        nullable=False
    )

    role = db.Column(db.String(40), nullable=False)

    __table_args__ = (

        UniqueConstraint(
            "organization_id",
            "user_id",
            name="unique_user_organization"
        ),

        UniqueConstraint(
            "organization_id",
            "membership_id",
            name="unique_organization_membership"
        ),

        CheckConstraint(
            "role IN ('student', 'society_rep', "
            "'authority', 'security_guard', 'org_admin')",
            name="valid_membership_role"
        ),
    )

    organization = db.relationship(
        "Organization",
        back_populates="memberships"
    )

    user = db.relationship(
        "User",
        back_populates="memberships"
    )

    def __repr__(self):
        return f"<Membership {self.user_id}: {self.role}>"


# =====================================================
# 4. ORGANIZATION MODULE MODEL
# =====================================================

class OrganizationModule(db.Model):

    __tablename__ = "organization_modules"

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.organization_id"),
        primary_key=True
    )

    module_key = db.Column(
        db.String(50),
        primary_key=True
    )

    is_enabled = db.Column(
        db.Boolean,
        default=True,
        nullable=False
    )

    __table_args__ = (

        CheckConstraint(
            "module_key IN ('room_booking', 'night_permissions')",
            name="valid_module_key"
        ),
    )

    organization = db.relationship(
        "Organization",
        back_populates="modules"
    )


# =====================================================
# 5. ROOM MODEL
# =====================================================

class Room(db.Model):

    __tablename__ = "rooms"

    room_id = db.Column(db.Integer, primary_key=True)

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.organization_id"),
        nullable=False
    )

    room_name = db.Column(db.String(100), nullable=False)

    capacity = db.Column(db.Integer, nullable=False)

    equipment = db.Column(db.Text)

    maintenance_status = db.Column(
        db.String(30),
        nullable=False,
        default="available"
    )

    __table_args__ = (

        UniqueConstraint(
            "organization_id",
            "room_name",
            name="unique_room_per_organization"
        ),

        UniqueConstraint(
            "organization_id",
            "room_id",
            name="unique_organization_room"
        ),

        CheckConstraint(
            "capacity > 0",
            name="positive_room_capacity"
        ),

        CheckConstraint(
            "maintenance_status IN ('available', 'maintenance')",
            name="valid_maintenance_status"
        ),
    )

    organization = db.relationship(
        "Organization",
        back_populates="rooms"
    )

    def __repr__(self):
        return f"<Room {self.room_name}>"


# =====================================================
# 6. BOOKING MODEL
# =====================================================

class Booking(db.Model):

    __tablename__ = "bookings"

    booking_id = db.Column(
        db.Integer,
        primary_key=True
    )

    organization_id = db.Column(
        db.Integer,
        nullable=False
    )

    room_id = db.Column(
        db.Integer,
        nullable=False
    )

    membership_id = db.Column(
        db.Integer,
        nullable=False
    )

    booking_date = db.Column(db.Date, nullable=False)

    start_time = db.Column(db.Time, nullable=False)

    end_time = db.Column(db.Time, nullable=False)

    purpose = db.Column(db.String(300), nullable=False)

    attendees = db.Column(db.Integer, nullable=False)

    status = db.Column(
        db.String(30),
        nullable=False,
        default="PENDING"
    )

    reviewed_by_membership_id = db.Column(
        db.Integer,
        nullable=True
    )

    rejection_reason = db.Column(db.String(300))

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False
    )

    __table_args__ = (

        ForeignKeyConstraint(
            ["organization_id", "room_id"],
            ["rooms.organization_id", "rooms.room_id"],
            name="booking_organization_room"
        ),

        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            [
                "memberships.organization_id",
                "memberships.membership_id"
            ],
            name="booking_organization_membership"
        ),

        ForeignKeyConstraint(
            ["organization_id", "reviewed_by_membership_id"],
            [
                "memberships.organization_id",
                "memberships.membership_id"
            ],
            name="booking_organization_reviewer"
        ),

        CheckConstraint(
            "start_time < end_time",
            name="valid_booking_time"
        ),

        CheckConstraint(
            "attendees > 0",
            name="positive_attendees"
        ),

        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED')",
            name="valid_booking_status"
        ),
    )

    def __repr__(self):
        return f"<Booking {self.booking_id}: {self.status}>"
