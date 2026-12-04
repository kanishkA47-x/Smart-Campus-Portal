"""Launch the standalone local demo with python booking_demo.py."""

import os
import sqlite3
from collections import defaultdict
from collections.abc import Mapping
from contextlib import closing
from datetime import datetime, time, timedelta
from pathlib import Path
from secrets import token_hex
from uuid import uuid4

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for

from society_booking import check_form_token, create_booking_blueprint, form_token
from society_booking.models import Actor, Booking, InvalidRequest, RequestDetails, Room, Slot, Society, Status
from society_booking.repository import SCHEMA, SQLiteBookingRepository
from society_booking.service import UTC, BookingService

DEMO_USERS = {
    "student": Actor("demo-001", "Aarav · Student", (Society("drama", "Drama Society"),
                                                    Society("film", "Film Society"))),
    "admin": Actor("demo-002", "Meera · Administrator", is_admin=True),
}
DEMO_ROOMS = [
    ("101", "Seminar Hall A", "Main Block", 120, 1, ""),
    ("102", "Collaboration Studio", "Learning Centre", 36, 1, ""),
    ("103", "Society Meeting Room", "Student Centre", 24, 1, ""),
    ("104", "Main Auditorium", "Main Block", 500, 1, ""),
    ("105", "Rehearsal Studio", "Arts Block", 30, 0, "Closed for sound system maintenance."),
    ("106", "Board Room", "Admin Block", 12, 1, ""),
]


def save_demo_room(conn: sqlite3.Connection, form: Mapping[str, str], now: datetime) -> None:
    """Validate and insert or update one room inside the demo write transaction."""
    room_id = form.get("room_id", "")
    name = " ".join(form.get("name", "").split())
    building = " ".join(form.get("building", "").split())
    room_number = " ".join(form.get("room_number", "").split())
    reason = form.get("reason", "").strip()
    bookable = form.get("bookable") == "1"
    raw_capacity = form.get("capacity", "").strip()
    if not (1 <= len(name) <= 80 and 1 <= len(building) <= 80):
        raise InvalidRequest("Enter a room name and building of up to 80 characters each.")
    if not (raw_capacity.isascii() and raw_capacity.isdigit() and len(raw_capacity) <= 6):
        raise InvalidRequest("Enter a whole-number capacity from 1 to 999999.")
    capacity = int(raw_capacity)
    if capacity < 1:
        raise InvalidRequest("Enter a whole-number capacity from 1 to 999999.")
    if len(room_number) > 30 or len(reason) > 160:
        raise InvalidRequest("Use up to 30 characters for the room number and 160 for the closure note.")

    catalog = list(conn.execute("SELECT id, name, building, room_number FROM demo_rooms"))
    for row in catalog:
        if row["building"].casefold() != building.casefold():
            continue
        # Use the roster's existing spelling so e.g. Main Block and main block group together.
        building = row["building"]
        if row["id"] == room_id:
            continue
        other_number = row["room_number"]
        same_number = room_number and room_number.casefold() == other_number.casefold()
        ambiguous_name = name.casefold() == row["name"].casefold() and not (room_number and other_number)
        if same_number or ambiguous_name:
            raise InvalidRequest("A room with that number or name already exists in this building. Edit its existing entry or use a distinct room number.")

    if room_id:
        needed = conn.execute(
            """SELECT MAX(attendees) FROM society_bookings
               WHERE room_id = ? AND status = 'approved' AND ends_at > ?""",
            (room_id, now.isoformat()),
        ).fetchone()[0]
        if needed and (not bookable or capacity < needed):
            raise InvalidRequest("An approved booking still uses this room. Move or cancel it before making that change.")
        updated = conn.execute(
            """UPDATE demo_rooms SET name = ?, building = ?, capacity = ?, bookable = ?,
               reason = ?, room_number = ? WHERE id = ?""",
            (name, building, capacity, bookable, reason, room_number, room_id),
        )
        if updated.rowcount != 1:
            abort(404)
    else:
        conn.execute(
            """INSERT INTO demo_rooms (name, building, capacity, bookable, reason, room_number, id)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (name, building, capacity, bookable, reason, room_number, uuid4().hex),
        )


def create_app(database_path: str | None = None) -> Flask:
    # Use the package's namespaced templates in both the demo and the main portal.
    app = Flask(__name__, static_folder=None)
    app.secret_key = os.environ.get("SECRET_KEY") or token_hex(32)
    db_path = Path(database_path) if database_path else Path(app.instance_path) / "booking-demo.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)

    def connect():
        return sqlite3.connect(db_path, timeout=8)

    def rooms(conn):
        return [Room(row["id"], row["name"], row["building"], row["capacity"],
                     bool(row["bookable"]), row["reason"], row["room_number"]) for row in conn.execute(
                         "SELECT id, name, building, capacity, bookable, reason, room_number FROM demo_rooms"
                     )]

    with closing(connect()) as conn, conn:
        conn.executescript(SCHEMA + """
            CREATE TABLE IF NOT EXISTS demo_rooms (
                id TEXT PRIMARY KEY, name TEXT, building TEXT, capacity INTEGER,
                bookable INTEGER, reason TEXT, room_number TEXT NOT NULL DEFAULT ''
            );
        """)
        conn.execute("BEGIN IMMEDIATE")
        columns = {column[1] for column in conn.execute("PRAGMA table_info(demo_rooms)")}
        if "room_number" not in columns:
            conn.execute("ALTER TABLE demo_rooms ADD COLUMN room_number TEXT NOT NULL DEFAULT ''")
        conn.executemany(
            """INSERT OR IGNORE INTO demo_rooms (id, name, building, capacity, bookable, reason)
               VALUES (?, ?, ?, ?, ?, ?)""",
            DEMO_ROOMS,
        )

    repo = SQLiteBookingRepository(connect, rooms)
    service = BookingService(repo)
    day = service.now().astimezone(service.campus_timezone).date() + timedelta(days=1)
    slot = Slot(
        datetime.combine(day, time(10), service.campus_timezone).astimezone(UTC),
        datetime.combine(day, time(11, 30), service.campus_timezone).astimezone(UTC),
    )
    with repo.transaction(write=True) as tx:
        if not tx.list_bookings(None, None):
            tx.insert(Booking(0, "demo-seed", "Campus Programming", Society("events", "Events Society"),
                              RequestDetails("101", slot, 70, "Campus showcase rehearsal", ""),
                              Status.APPROVED, 1, "", "demo-002"))
            tx.insert(Booking(0, "demo-001", "Aarav · Student", DEMO_USERS["student"].societies[0],
                              RequestDetails("102", slot, 28, "Drama society rehearsal",
                                             "We need space to rehearse scenes and arrange chairs."),
                              Status.PENDING, 1, "", "demo-001"))

    app.register_blueprint(create_booking_blueprint(
        service, lambda: DEMO_USERS.get(session.get("booking_demo_role")),
        login_url="/demo/sign-in", manage_rooms_url="/demo/rooms", demo=True,
    ))

    @app.get("/")
    def home():
        return redirect(url_for("society_booking.index"))

    @app.route("/demo/sign-in", methods=["GET", "POST"])
    def demo_login():
        if request.method == "POST":
            check_form_token()
            role = request.form.get("role")
            if role not in DEMO_USERS:
                abort(400)
            session.clear()
            session["booking_demo_role"] = role
            return redirect(url_for("society_booking.index"), code=303)
        return render_template("society_booking/demo_login.html", token=form_token)

    @app.post("/demo/sign-out")
    def demo_logout():
        check_form_token()
        session.clear()
        return redirect(url_for("demo_login"), code=303)

    def room_roster(form=None, error=""):
        with repo.transaction() as tx:
            catalog = tx.rooms()
        buildings = defaultdict(list)
        for room in sorted(catalog, key=lambda room: (
            room.building.casefold(), room.name.casefold(), room.room_number.casefold(),
        )):
            buildings[room.building].append(room)
        return render_template("society_booking/demo_rooms.html", buildings=buildings,
                               count=len(catalog), token=form_token, form=form, error=error)

    @app.route("/demo/rooms", methods=["GET", "POST"])
    def demo_rooms():
        if session.get("booking_demo_role") != "admin":
            abort(403)
        if request.method == "GET":
            return room_roster()

        check_form_token()
        form = request.form
        room_id = form.get("room_id", "")
        try:
            with closing(connect()) as conn, conn:
                conn.row_factory = sqlite3.Row
                # Lock before reading so roster changes and approvals validate against the same data.
                conn.execute("BEGIN IMMEDIATE")
                save_demo_room(conn, form, service.now())
        except InvalidRequest as error:
            return room_roster(form, str(error)), 422

        flash("Room settings saved." if room_id else "Room added to the roster.", "demo-room-ok")
        return redirect(url_for("demo_rooms"), code=303)

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000)
