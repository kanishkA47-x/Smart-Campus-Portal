"""Optional bridge for the earlier Facilities module and its suggested SQLite schema."""

import sqlite3
from collections.abc import Callable
from datetime import datetime
from typing import Generic, TypeVar

from .models import Room, Slot
from .service import UTC, BookingService

Reservation = TypeVar("Reservation")


def load_facility_rooms(conn: sqlite3.Connection) -> list[Room]:
    """Use the existing Facilities room IDs and see maintenance in the same transaction."""
    rows = conn.execute("""
        SELECT r.room_id, r.name, r.building, r.capacity, r.is_active,
               EXISTS (
                   SELECT 1 FROM facility_tickets AS t
                   WHERE t.room_id = r.room_id AND t.equipment_id IS NULL
                     AND t.status = 'IN_PROGRESS' AND t.blocks_room = 1
               ) AS maintenance
        FROM facility_rooms AS r
        ORDER BY r.building, r.name
    """)
    rooms = []
    for row in rows:
        reason = ""
        if not row["is_active"]:
            reason = "The Facilities team has made this room inactive."
        elif row["maintenance"]:
            reason = "This room is closed for maintenance."
        rooms.append(Room(str(row["room_id"]), row["name"], row["building"],
                          row["capacity"], not reason, reason))
    return rooms


class FacilitiesReservationSource(Generic[Reservation]):
    """Convert approved bookings to the older Facilities Reservation representation."""

    def __init__(self, service: BookingService,
                 reservation_factory: Callable[[int, datetime, datetime], Reservation]):
        self._service = service
        self._reservation_factory = reservation_factory

    def reservations_between(self, start: datetime, end: datetime) -> list[Reservation]:
        # Facilities currently supplies and expects naive campus-local datetimes and integer IDs.
        campus = self._service.campus_timezone
        window = Slot(start.replace(tzinfo=campus).astimezone(UTC),
                      end.replace(tzinfo=campus).astimezone(UTC))
        return [
            self._reservation_factory(
                int(booking.details.room_id),
                booking.details.slot.start.astimezone(campus).replace(tzinfo=None),
                booking.details.slot.end.astimezone(campus).replace(tzinfo=None),
            )
            for booking in self._service.approved_between(window)
        ]
