
import sqlite3
from pathlib import Path

# ==========================================
# DATABASE CONFIGURATION
# ==========================================

BASE_DIR = Path(__file__).resolve().parent

# This is a separate demonstration database.
DB_PATH = BASE_DIR / "instance" / "multi_tenant_demo.db"

DB_PATH.parent.mkdir(parents=True, exist_ok=True)

# Reset ONLY the demonstration database when rerunning.
if DB_PATH.exists():
    DB_PATH.unlink()


# ==========================================
# CREATE DATABASE TABLES
# ==========================================

with sqlite3.connect(DB_PATH) as conn:

    conn.execute("PRAGMA foreign_keys = ON")

    conn.executescript("""

    CREATE TABLE organizations (
        organization_id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        code TEXT NOT NULL UNIQUE
    );


    CREATE TABLE users (
        user_id INTEGER PRIMARY KEY AUTOINCREMENT,
        full_name TEXT NOT NULL,
        email TEXT NOT NULL UNIQUE
    );


    CREATE TABLE memberships (
        membership_id INTEGER PRIMARY KEY AUTOINCREMENT,
        organization_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        role TEXT NOT NULL,

        FOREIGN KEY (organization_id)
            REFERENCES organizations(organization_id),

        FOREIGN KEY (user_id)
            REFERENCES users(user_id),

        UNIQUE (organization_id, user_id),
        UNIQUE (organization_id, membership_id),

        CHECK (
            role IN (
                'student',
                'society_rep',
                'authority',
                'security_guard',
                'org_admin'
            )
        )
    );


    CREATE TABLE organization_modules (
        organization_id INTEGER NOT NULL,
        module_key TEXT NOT NULL,
        is_enabled INTEGER NOT NULL DEFAULT 1,

        PRIMARY KEY (organization_id, module_key),

        FOREIGN KEY (organization_id)
            REFERENCES organizations(organization_id),

        CHECK (module_key IN ('room_booking', 'night_permissions')),
        CHECK (is_enabled IN (0, 1))
    );


    CREATE TABLE rooms (
        room_id INTEGER PRIMARY KEY AUTOINCREMENT,
        organization_id INTEGER NOT NULL,
        room_name TEXT NOT NULL,
        capacity INTEGER NOT NULL,
        equipment TEXT,
        maintenance_status TEXT NOT NULL DEFAULT 'available',

        FOREIGN KEY (organization_id)
            REFERENCES organizations(organization_id),

        UNIQUE (organization_id, room_name),
        UNIQUE (organization_id, room_id),

        CHECK (capacity > 0),
        CHECK (maintenance_status IN ('available', 'maintenance'))
    );


    CREATE TABLE bookings (
        booking_id INTEGER PRIMARY KEY AUTOINCREMENT,
        organization_id INTEGER NOT NULL,
        room_id INTEGER NOT NULL,
        membership_id INTEGER NOT NULL,

        booking_date TEXT NOT NULL,
        start_time TEXT NOT NULL,
        end_time TEXT NOT NULL,

        purpose TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING',

        FOREIGN KEY (organization_id, room_id)
            REFERENCES rooms(organization_id, room_id),

        FOREIGN KEY (organization_id, membership_id)
            REFERENCES memberships(organization_id, membership_id),

        CHECK (start_time < end_time),

        CHECK (
            status IN (
                'PENDING',
                'APPROVED',
                'REJECTED',
                'CANCELLED'
            )
        )
    );


    CREATE TABLE night_permissions (
        permission_id INTEGER PRIMARY KEY AUTOINCREMENT,
        organization_id INTEGER NOT NULL,
        student_membership_id INTEGER NOT NULL,

        reason TEXT NOT NULL,
        destination TEXT NOT NULL,
        planned_exit TEXT NOT NULL,
        expected_return TEXT NOT NULL,

        status TEXT NOT NULL DEFAULT 'PENDING',

        FOREIGN KEY (organization_id, student_membership_id)
            REFERENCES memberships(organization_id, membership_id)
    );

    """)

    # ==========================================
    # ADD TWO ORGANISATIONS
    # ==========================================

    cur = conn.execute(
        "INSERT INTO organizations (name, code) VALUES (?, ?)",
        ("Thapar Institute - Demo", "THAPAR_DEMO")
    )
    org_a = cur.lastrowid

    cur = conn.execute(
        "INSERT INTO organizations (name, code) VALUES (?, ?)",
        ("Example University - Demo", "EXAMPLE_DEMO")
    )
    org_b = cur.lastrowid


    # ==========================================
    # ADD ONE USER
    # ==========================================

    cur = conn.execute(
        "INSERT INTO users (full_name, email) VALUES (?, ?)",
        ("Kanishka Sharma", "kanishka@example.com")
    )
    user_id = cur.lastrowid


    # ==========================================
    # USER MEMBERSHIPS
    # ==========================================

    cur = conn.execute(
        """INSERT INTO memberships
           (organization_id, user_id, role)
           VALUES (?, ?, ?)""",
        (org_a, user_id, "society_rep")
    )
    member_a = cur.lastrowid

    cur = conn.execute(
        """INSERT INTO memberships
           (organization_id, user_id, role)
           VALUES (?, ?, ?)""",
        (org_b, user_id, "society_rep")
    )
    member_b = cur.lastrowid


    # ==========================================
    # ACTIVATE DIFFERENT SERVICES
    # ==========================================

    conn.executemany(
        """INSERT INTO organization_modules
           (organization_id, module_key, is_enabled)
           VALUES (?, ?, ?)""",
        [
            (org_a, "room_booking", 1),
            (org_a, "night_permissions", 1),
            (org_b, "room_booking", 1),
            (org_b, "night_permissions", 0)
        ]
    )


    # ==========================================
    # CREATE IDENTICAL ROOM NAMES
    # IN DIFFERENT ORGANISATIONS
    # ==========================================

    cur = conn.execute(
        """INSERT INTO rooms
           (organization_id, room_name, capacity, equipment)
           VALUES (?, ?, ?, ?)""",
        (org_a, "Seminar Hall", 100, "Projector, Speakers")
    )
    room_a = cur.lastrowid

    cur = conn.execute(
        """INSERT INTO rooms
           (organization_id, room_name, capacity, equipment)
           VALUES (?, ?, ?, ?)""",
        (org_b, "Seminar Hall", 80, "Projector")
    )
    room_b = cur.lastrowid


    # ==========================================
    # SAME BOOKING TIME IN BOTH ORGANISATIONS
    # ==========================================

    conn.execute(
        """INSERT INTO bookings
           (organization_id, room_id, membership_id,
            booking_date, start_time, end_time, purpose, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (org_a, room_a, member_a,
         "2026-12-05", "14:00", "15:00",
         "Society Meeting", "APPROVED")
    )

    conn.execute(
        """INSERT INTO bookings
           (organization_id, room_id, membership_id,
            booking_date, start_time, end_time, purpose, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (org_b, room_b, member_b,
         "2026-12-05", "14:00", "15:00",
         "Department Meeting", "APPROVED")
    )

    conn.commit()


    # ==========================================
    # DISPLAY ORGANISATION DATA
    # ==========================================

    print("\n========== ORGANISATIONS ==========")

    organizations = conn.execute(
        "SELECT organization_id, name, code FROM organizations"
    ).fetchall()

    for organisation in organizations:
        print(organisation)


    print("\n========== ENABLED SERVICES ==========")

    modules = conn.execute("""
        SELECT o.name, m.module_key, m.is_enabled
        FROM organization_modules m
        JOIN organizations o
        ON o.organization_id = m.organization_id
        ORDER BY o.organization_id
    """).fetchall()

    for module in modules:
        status = "ENABLED" if module[2] else "DISABLED"
        print(module[0], "-", module[1], "-", status)


    # ==========================================
    # SHOW BOOKINGS OF EACH ORGANISATION
    # ==========================================

    def show_bookings(organisation_id):

        rows = conn.execute("""
            SELECT
                r.room_name,
                u.full_name,
                b.booking_date,
                b.start_time,
                b.end_time,
                b.purpose,
                b.status

            FROM bookings b

            JOIN rooms r
              ON r.room_id = b.room_id
             AND r.organization_id = b.organization_id

            JOIN memberships m
              ON m.membership_id = b.membership_id
             AND m.organization_id = b.organization_id

            JOIN users u
              ON u.user_id = m.user_id

            WHERE b.organization_id = ?

        """, (organisation_id,)).fetchall()

        for row in rows:
            print(row)


    print("\n========== THAPAR BOOKINGS ==========")
    show_bookings(org_a)

    print("\n========== EXAMPLE UNIVERSITY BOOKINGS ==========")
    show_bookings(org_b)


    # ==========================================
    # TEST CROSS-ORGANISATION PROTECTION
    # ==========================================

    print("\n========== SECURITY TEST ==========")

    try:

        conn.execute("""
            INSERT INTO bookings
            (organization_id, room_id, membership_id,
             booking_date, start_time, end_time, purpose)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            org_a,
            room_b,
            member_a,
            "2026-12-05",
            "16:00",
            "17:00",
            "Invalid Cross Organisation Booking"
        ))

        conn.commit()

        print("ERROR: Cross-organisation booking was accepted!")

    except sqlite3.IntegrityError:
        conn.rollback()
        print("SUCCESS: Cross-organisation booking was BLOCKED!")


    print("\nDatabase demonstration completed.")
    print("Database location:", DB_PATH)
