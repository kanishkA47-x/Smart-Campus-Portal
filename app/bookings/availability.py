"""Availability and alternatives backed by the portal's room and booking tables."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import exists

from app.models import Booking, MaintenanceTicket, Room

CAMPUS_TIMEZONE = timezone(timedelta(hours=5, minutes=30), "IST")
BLOCKING_STATUSES = ("PENDING", "APPROVED")
SUGGESTION_DAYS = 3
SUGGESTION_OPEN = time(8)
SUGGESTION_CLOSE = time(20)
SUGGESTION_STEP = timedelta(minutes=15)
MAX_SUGGESTIONS = 3


def campus_now() -> datetime:
    """The portal stores campus-local dates and times in separate columns."""
    return datetime.now(CAMPUS_TIMEZONE).replace(tzinfo=None)


def bookable_rooms(organization_id):
    active_maintenance = exists().where(
        MaintenanceTicket.organization_id == Room.organization_id,
        MaintenanceTicket.room_id == Room.room_id,
        MaintenanceTicket.equipment_id.is_(None),
        MaintenanceTicket.status == "IN_PROGRESS",
        MaintenanceTicket.blocks_room.is_(True),
    )
    return Room.query.filter(
        Room.organization_id == organization_id,
        Room.is_active.is_(True),
        Room.maintenance_status == "available",
        ~active_maintenance,
    )


def blocking_bookings(organization_id, exclude_booking_id=None):
    query = Booking.query.filter(
        Booking.organization_id == organization_id,
        Booking.status.in_(BLOCKING_STATUSES),
    )
    if exclude_booking_id is not None:
        query = query.filter(Booking.booking_id != exclude_booking_id)
    return query


def has_conflict(organization_id, room_id, booking_date, start_time, end_time,
                 exclude_booking_id=None):
    return blocking_bookings(organization_id, exclude_booking_id).filter(
        Booking.room_id == room_id,
        Booking.booking_date == booking_date,
        Booking.start_time < end_time,
        Booking.end_time > start_time,
    ).first() is not None


def campus_room_availability(organization_id, day, start, end, attendees):
    """Use the same booking holds and Facilities closures as request submission."""
    operational = {room_id for (room_id,) in bookable_rooms(organization_id).with_entities(Room.room_id)}
    held = {room_id for (room_id,) in blocking_bookings(organization_id).filter(
        Booking.booking_date == day, Booking.start_time < end, Booking.end_time > start,
    ).with_entities(Booking.room_id)}
    rooms = Room.query.filter_by(organization_id=organization_id).order_by(
        Room.building, Room.room_name,
    ).all()
    result = []
    for room in rooms:
        if room.room_id not in operational:
            reason = "Inactive room" if not room.is_active else "Under maintenance"
        elif room.capacity < attendees:
            reason = f"Too small for {attendees} attendees"
        elif room.room_id in held:
            reason = "Held for this time"
        else:
            reason = ""
        result.append((room, reason))
    return sorted(result, key=lambda item: bool(item[1]))


@dataclass(frozen=True)
class Alternative:
    room: Room
    day: date
    start: time
    end: time

    @property
    def fields(self):
        return {
            "room_id": str(self.room.room_id),
            "booking_date": self.day.isoformat(),
            "start_time": self.start.isoformat(),
            "end_time": self.end.isoformat(),
        }


def find_alternatives(organization_id, room_id, day, start, end, attendees,
                      exclude_booking_id=None):
    """Suggest other rooms at the same time and later slots of the same length."""
    preferred = Room.query.filter_by(organization_id=organization_id, room_id=room_id).first()
    eligible = bookable_rooms(organization_id).filter(Room.capacity >= attendees).all()
    eligible.sort(key=lambda room: (
        preferred is None or room.building.casefold() != preferred.building.casefold(),
        room.capacity, room.building.casefold(), room.room_name.casefold(),
    ))
    horizon = min(SUGGESTION_DAYS, (date.max - day).days + 1)
    days = [day + timedelta(days=offset) for offset in range(horizon)]
    busy = defaultdict(list)
    for booking in blocking_bookings(organization_id, exclude_booking_id).filter(
        Booking.booking_date.between(days[0], days[-1])
    ).with_entities(Booking.room_id, Booking.booking_date, Booking.start_time, Booking.end_time):
        busy[booking.room_id, booking.booking_date].append((booking.start_time, booking.end_time))

    def is_free(room, candidate_day, candidate_start, candidate_end):
        # Touching boundaries are valid, including a booking beginning when another ends.
        return all(candidate_start >= booked_end or candidate_end <= booked_start
                   for booked_start, booked_end in busy[room.room_id, candidate_day])

    same_time = [
        Alternative(room, day, start, end) for room in eligible
        if room.room_id != room_id and is_free(room, day, start, end)
    ][:MAX_SUGGESTIONS]

    earliest = max(campus_now(), datetime.combine(day, start))
    duration = datetime.combine(day, end) - datetime.combine(day, start)

    def later_in(rooms):
        result = []
        if not rooms:
            return result
        for candidate_day in days:
            cursor = datetime.combine(candidate_day, SUGGESTION_OPEN)
            closing = datetime.combine(candidate_day, SUGGESTION_CLOSE)
            while duration <= closing - cursor:
                if cursor > earliest:
                    candidate_start, candidate_end = cursor.time(), (cursor + duration).time()
                    room = next((room for room in rooms if
                                 is_free(room, candidate_day, candidate_start, candidate_end)), None)
                    if room is not None:
                        result.append(Alternative(room, candidate_day, candidate_start, candidate_end))
                        if len(result) == MAX_SUGGESTIONS:
                            return result
                cursor += SUGGESTION_STEP
        return result

    preferred_only = [room for room in eligible if room.room_id == room_id]
    other_rooms = [room for room in eligible if room.room_id != room_id]
    later = later_in(preferred_only) or later_in(other_rooms)
    return {"same_time": same_time, "later": later}
