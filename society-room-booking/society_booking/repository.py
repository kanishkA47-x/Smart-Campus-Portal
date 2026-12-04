"""Repository contract and SQLite implementation for a shared portal database."""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager
from datetime import datetime
from typing import Protocol

from .models import Booking, BookingConflict, RequestDetails, Room, Slot, Society, Status

# The production app runs this migration only if it adopts this table.
SCHEMA = """
CREATE TABLE IF NOT EXISTS society_bookings (
    id INTEGER PRIMARY KEY,
    requester_id TEXT NOT NULL,
    requester_name TEXT NOT NULL,
    society_id TEXT NOT NULL,
    society_name TEXT NOT NULL,
    room_id TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL CHECK (ends_at > starts_at),
    attendees INTEGER NOT NULL CHECK (attendees > 0),
    title TEXT NOT NULL,
    notes TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled')),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
    review_note TEXT NOT NULL DEFAULT '',
    updated_by TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS society_bookings_slots
    ON society_bookings (status, room_id, starts_at, ends_at);
CREATE INDEX IF NOT EXISTS society_bookings_requester
    ON society_bookings (requester_id, starts_at);
"""


class BookingTransaction(Protocol):
    def rooms(self) -> list[Room]: ...
    def approved_overlaps(self, slot: Slot) -> list[Booking]: ...
    def list_bookings(self, requester_id: str | None, status: Status | None) -> list[Booking]: ...
    def get(self, booking_id: int) -> Booking | None: ...
    def duplicate(self, booking: Booking) -> bool: ...
    def insert(self, booking: Booking) -> int: ...
    def replace(self, booking: Booking, expected_version: int) -> None: ...


class BookingRepository(Protocol):
    def transaction(self, *, write: bool = False) -> AbstractContextManager[BookingTransaction]:
        """For writes, serialize availability checks with the updates they protect."""
        ...


class SQLiteBookingRepository:
    def __init__(self, connect: Callable[[], sqlite3.Connection],
                 load_rooms: Callable[[sqlite3.Connection], list[Room]]):
        self._connect = connect
        self._load_rooms = load_rooms

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[BookingTransaction]:
        # The factory returns a fresh connection. The host can use its existing database path.
        with closing(self._connect()) as conn:
            conn.row_factory = sqlite3.Row
            try:
                # Acquire SQLite's write lock before reading any data used to decide a write.
                conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield _SQLiteTransaction(conn, self._load_rooms)
                conn.commit()
            except BaseException:
                conn.rollback()
                raise


def _booking(row: sqlite3.Row) -> Booking:
    return Booking(
        row["id"], row["requester_id"], row["requester_name"],
        Society(row["society_id"], row["society_name"]),
        RequestDetails(
            row["room_id"],
            Slot(datetime.fromisoformat(row["starts_at"]), datetime.fromisoformat(row["ends_at"])),
            row["attendees"], row["title"], row["notes"],
        ),
        Status(row["status"]), row["version"], row["review_note"], row["updated_by"],
    )


def _values(booking: Booking) -> tuple:
    details = booking.details
    return (
        details.room_id, details.slot.start.isoformat(), details.slot.end.isoformat(),
        details.attendees, details.title, details.notes, booking.status.value,
        booking.review_note, booking.updated_by,
    )


class _SQLiteTransaction:
    def __init__(self, conn: sqlite3.Connection,
                 load_rooms: Callable[[sqlite3.Connection], list[Room]]):
        self._conn = conn
        self._load_rooms = load_rooms

    def rooms(self) -> list[Room]:
        return self._load_rooms(self._conn)

    def approved_overlaps(self, slot: Slot) -> list[Booking]:
        # Boundary-touching bookings can use the same room.
        rows = self._conn.execute(
            """SELECT * FROM society_bookings
               WHERE status = 'approved' AND starts_at < ? AND ends_at > ?
               ORDER BY starts_at, id""",
            (slot.end.isoformat(), slot.start.isoformat()),
        )
        return [_booking(row) for row in rows]

    def list_bookings(self, requester_id: str | None, status: Status | None) -> list[Booking]:
        conditions, params = [], []
        if requester_id is not None:
            conditions.append("requester_id = ?")
            params.append(requester_id)
        if status is not None:
            conditions.append("status = ?")
            params.append(status.value)
        sql = "SELECT * FROM society_bookings"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, starts_at DESC, id DESC"
        return [_booking(row) for row in self._conn.execute(sql, params)]

    def get(self, booking_id: int) -> Booking | None:
        row = self._conn.execute(
            "SELECT * FROM society_bookings WHERE id = ?", (booking_id,),
        ).fetchone()
        return _booking(row) if row else None

    def duplicate(self, booking: Booking) -> bool:
        details = booking.details
        return self._conn.execute(
            """SELECT 1 FROM society_bookings
               WHERE requester_id = ? AND society_id = ? AND room_id = ?
                 AND starts_at = ? AND ends_at = ? AND id <> ?
                 AND status IN ('pending', 'approved') LIMIT 1""",
            (booking.requester_id, booking.society.id, details.room_id,
             details.slot.start.isoformat(), details.slot.end.isoformat(), booking.id),
        ).fetchone() is not None

    def insert(self, booking: Booking) -> int:
        cursor = self._conn.execute(
            """INSERT INTO society_bookings
               (requester_id, requester_name, society_id, society_name, room_id,
                starts_at, ends_at, attendees, title, notes, status, review_note, updated_by)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (booking.requester_id, booking.requester_name, booking.society.id,
             booking.society.name, *_values(booking)),
        )
        assert cursor.lastrowid is not None
        return cursor.lastrowid

    def replace(self, booking: Booking, expected_version: int) -> None:
        cursor = self._conn.execute(
            """UPDATE society_bookings
               SET room_id = ?, starts_at = ?, ends_at = ?, attendees = ?, title = ?,
                   notes = ?, status = ?, review_note = ?, updated_by = ?, version = version + 1
               WHERE id = ? AND version = ?""",
            (*_values(booking), booking.id, expected_version),
        )
        if cursor.rowcount != 1:
            raise BookingConflict("This request changed. Reload the page and try again.")
