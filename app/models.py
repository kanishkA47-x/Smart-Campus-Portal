
from datetime import date, datetime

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

    # Existing Google identity fields retained for database compatibility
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


class AccountRecoveryCode(db.Model):
    """One outstanding recovery code per account. Only its digest is stored."""

    __tablename__ = "account_recovery_codes"

    user_id = db.Column(db.Integer, db.ForeignKey("users.user_id", ondelete="CASCADE"),
                        primary_key=True)
    digest = db.Column(db.String(64), nullable=False)
    password_stamp = db.Column(db.String(64), nullable=False)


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

    room_id = db.Column(
        db.Integer,
        primary_key=True
    )

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.organization_id"),
        nullable=False
    )

    room_name = db.Column(
        db.String(100),
        nullable=False
    )

    # Facilities Management fields

    building = db.Column(
        db.String(60),
        nullable=False,
        default="Main Building",
        server_default="Main Building"
    )

    floor = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0"
    )

    room_type = db.Column(
        db.String(40),
        nullable=False,
        default="Classroom",
        server_default="Classroom"
    )

    features = db.Column(
        db.Text,
        nullable=False,
        default="",
        server_default=""
    )

    description = db.Column(
        db.String(400),
        nullable=False,
        default="",
        server_default=""
    )

    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        server_default="1"
    )

    # Existing room booking fields

    capacity = db.Column(
        db.Integer,
        nullable=False
    )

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

    booking_date = db.Column(
        db.Date,
        nullable=False
    )

    start_time = db.Column(
        db.Time,
        nullable=False
    )

    end_time = db.Column(
        db.Time,
        nullable=False
    )

    purpose = db.Column(
        db.String(300),
        nullable=False
    )

    attendees = db.Column(
        db.Integer,
        nullable=False
    )

    status = db.Column(
        db.String(30),
        nullable=False,
        default="PENDING"
    )

    reviewed_by_membership_id = db.Column(
        db.Integer,
        nullable=True
    )

    rejection_reason = db.Column(
        db.String(300)
    )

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


# =====================================================
# 7. FACILITY EQUIPMENT MODEL
# =====================================================

class FacilityEquipment(db.Model):

    __tablename__ = "equipment"

    equipment_id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, nullable=False)
    room_id = db.Column(db.Integer, nullable=True)
    name = db.Column(db.String(60), nullable=False)
    category = db.Column(db.String(40), nullable=False)
    total_quantity = db.Column(db.Integer, nullable=False, default=0)
    notes = db.Column(db.String(200), nullable=False, default="")

    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "equipment_id",
            name="unique_organization_equipment"
        ),

        ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            name="equipment_organization"
        ),

        ForeignKeyConstraint(
            ["organization_id", "room_id"],
            ["rooms.organization_id", "rooms.room_id"],
            name="equipment_organization_room"
        ),

        CheckConstraint(
            "total_quantity >= 0",
            name="nonnegative_equipment_quantity"
        ),
    )

    def __repr__(self):
        return f"<FacilityEquipment {self.name}>"


# =====================================================
# 8. MAINTENANCE TICKET MODEL
# =====================================================

class MaintenanceTicket(db.Model):

    __tablename__ = "maintenance_tickets"

    ticket_id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, nullable=False)
    room_id = db.Column(db.Integer, nullable=True)
    equipment_id = db.Column(db.Integer, nullable=True)

    title = db.Column(db.String(100), nullable=False)
    description = db.Column(db.String(600), nullable=False, default="")
    priority = db.Column(db.String(20), nullable=False, default="MEDIUM")
    status = db.Column(db.String(20), nullable=False, default="REPORTED")
    units_affected = db.Column(db.Integer, nullable=False, default=0)
    blocks_room = db.Column(db.Boolean, nullable=False, default=False)

    # String identifiers follow the partner service's data contract.
    reported_by = db.Column(db.String(40), nullable=False, default="")
    reporter_name = db.Column(db.String(100), nullable=False, default="")
    reported_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    expected_fix = db.Column(db.Date, nullable=True)
    handled_by = db.Column(db.String(40), nullable=False, default="")
    closed_at = db.Column(db.DateTime, nullable=True)
    closing_note = db.Column(db.String(600), nullable=False, default="")

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.organization_id"],
            name="ticket_organization"
        ),

        ForeignKeyConstraint(
            ["organization_id", "room_id"],
            ["rooms.organization_id", "rooms.room_id"],
            name="ticket_organization_room"
        ),

        ForeignKeyConstraint(
            ["organization_id", "equipment_id"],
            ["equipment.organization_id", "equipment.equipment_id"],
            name="ticket_organization_equipment"
        ),

        CheckConstraint(
            "room_id IS NOT NULL OR equipment_id IS NOT NULL",
            name="ticket_must_have_target"
        ),

        CheckConstraint(
            "priority IN ('LOW', 'MEDIUM', 'HIGH', 'URGENT')",
            name="valid_ticket_priority"
        ),

        CheckConstraint(
            "status IN ('REPORTED', 'IN_PROGRESS', 'RESOLVED', 'DISMISSED')",
            name="valid_ticket_status"
        ),

        CheckConstraint(
            "(equipment_id IS NULL AND units_affected = 0) OR "
            "(equipment_id IS NOT NULL AND units_affected > 0 AND blocks_room = 0)",
            name="valid_ticket_affected_units"
        ),

        CheckConstraint(
            "units_affected >= 0",
            name="nonnegative_ticket_units"
        ),
    )

    def __repr__(self):
        return f"<MaintenanceTicket {self.ticket_id}: {self.status}>"


# =====================================================
# 9. ITEM BOOKING MODEL
# =====================================================

class ItemBooking(db.Model):

    __tablename__ = "item_bookings"

    item_booking_id = db.Column(
        db.Integer,
        primary_key=True
    )

    organization_id = db.Column(
        db.Integer,
        nullable=False
    )

    equipment_id = db.Column(
        db.Integer,
        nullable=False
    )

    membership_id = db.Column(
        db.Integer,
        nullable=False
    )

    quantity = db.Column(
        db.Integer,
        nullable=False
    )

    start_date = db.Column(
        db.Date,
        nullable=False
    )

    return_date = db.Column(
        db.Date,
        nullable=False
    )

    purpose = db.Column(
        db.String(300),
        nullable=False
    )

    status = db.Column(
        db.String(30),
        nullable=False,
        default="PENDING"
    )

    reviewed_by_membership_id = db.Column(
        db.Integer,
        nullable=True
    )

    rejection_reason = db.Column(
        db.String(300),
        nullable=True
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "equipment_id"],
            ["equipment.organization_id", "equipment.equipment_id"],
            name="item_booking_organization_equipment"
        ),

        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["memberships.organization_id", "memberships.membership_id"],
            name="item_booking_organization_membership"
        ),

        ForeignKeyConstraint(
            ["organization_id", "reviewed_by_membership_id"],
            ["memberships.organization_id", "memberships.membership_id"],
            name="item_booking_organization_reviewer"
        ),

        CheckConstraint(
            "quantity > 0",
            name="positive_item_booking_quantity"
        ),

        CheckConstraint(
            "start_date <= return_date",
            name="valid_item_booking_dates"
        ),

        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED')",
            name="valid_item_booking_status"
        ),
    )

    def __repr__(self):
        return f"<ItemBooking {self.item_booking_id}: {self.status}>"


# =====================================================
# 10. NIGHT PERMISSION MODEL
# =====================================================

class NightPermission(db.Model):

    __tablename__ = "night_permissions"

    permission_id = db.Column(
        db.Integer,
        primary_key=True
    )

    organization_id = db.Column(
        db.Integer,
        nullable=False
    )

    membership_id = db.Column(
        db.Integer,
        nullable=False
    )

    reason = db.Column(
        db.String(300),
        nullable=False
    )

    destination = db.Column(
        db.String(150),
        nullable=False
    )

    guardian_contact = db.Column(
        db.String(20),
        nullable=False
    )

    planned_exit = db.Column(
        db.DateTime,
        nullable=False
    )

    expected_return = db.Column(
        db.DateTime,
        nullable=False
    )

    status = db.Column(
        db.String(20),
        nullable=False,
        default="PENDING"
    )

    verification_code = db.Column(
        db.String(6),
        nullable=True
    )

    reviewed_by_membership_id = db.Column(
        db.Integer,
        nullable=True
    )

    reviewed_at = db.Column(
        db.DateTime,
        nullable=True
    )

    rejection_reason = db.Column(
        db.String(300),
        nullable=True
    )

    exit_verified_by_membership_id = db.Column(
        db.Integer,
        nullable=True
    )

    actual_exit = db.Column(
        db.DateTime,
        nullable=True
    )

    return_verified_by_membership_id = db.Column(
        db.Integer,
        nullable=True
    )

    actual_return = db.Column(
        db.DateTime,
        nullable=True
    )

    returned_late = db.Column(
        db.Boolean,
        nullable=False,
        default=False
    )

    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    __table_args__ = (

        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["memberships.organization_id", "memberships.membership_id"],
            name="night_permission_applicant"
        ),

        ForeignKeyConstraint(
            ["organization_id", "reviewed_by_membership_id"],
            ["memberships.organization_id", "memberships.membership_id"],
            name="night_permission_reviewer"
        ),

        ForeignKeyConstraint(
            ["organization_id", "exit_verified_by_membership_id"],
            ["memberships.organization_id", "memberships.membership_id"],
            name="night_permission_exit_guard"
        ),

        ForeignKeyConstraint(
            ["organization_id", "return_verified_by_membership_id"],
            ["memberships.organization_id", "memberships.membership_id"],
            name="night_permission_return_guard"
        ),

        CheckConstraint(
            "planned_exit < expected_return",
            name="valid_night_permission_time"
        ),

        CheckConstraint(
            "status IN ('PENDING', 'APPROVED', 'REJECTED', "
            "'CANCELLED', 'EXPIRED', 'OUT', 'RETURNED')",
            name="valid_night_permission_status"
        ),

        UniqueConstraint(
            "organization_id",
            "permission_id",
            name="unique_organization_permission"
        ),
    )

    applicant = db.relationship(
        "Membership",
        foreign_keys=[organization_id, membership_id]
    )

    reviewer = db.relationship(
        "Membership",
        foreign_keys=[organization_id, reviewed_by_membership_id],
        overlaps="applicant"
    )

    def __repr__(self):
        return f"<NightPermission {self.permission_id}: {self.status}>"
