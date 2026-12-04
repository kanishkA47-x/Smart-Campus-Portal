"""Read-only alternatives for reservations that cannot use their requested room or time."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .models import Room, Slot
from .repository import BookingRepository

# These are search bounds for suggestions. Regular bookings can still use other hours.
SUGGESTION_DAYS = 3
SUGGESTION_OPEN = time(8)
SUGGESTION_CLOSE = time(20)
SUGGESTION_STEP = timedelta(minutes=15)
MAX_RESULTS = 3


@dataclass(frozen=True)
class Alternative:
    room: Room
    slot: Slot


@dataclass(frozen=True)
class Alternatives:
    same_time: tuple[Alternative, ...]
    later_times: tuple[Alternative, ...]


def overlaps(first: Slot, second: Slot) -> bool:
    """Half-open intervals allow one reservation to start when another ends."""
    return first.start < second.end and second.start < first.end


def find_alternatives(repository: BookingRepository, requested: Slot, attendees: int,
                      preferred_room_id: str, now: datetime, campus_timezone: ZoneInfo,
                      *, ignore_id: int = 0) -> Alternatives:
    """Find capacity-matched rooms and later slots using one SQLite read snapshot."""
    local_start = requested.start.astimezone(campus_timezone)
    duration = requested.end - requested.start
    horizon = min(SUGGESTION_DAYS, (date.max - local_start.date()).days + 1)
    days = [local_start.date() + timedelta(days=offset) for offset in range(horizon)]
    search_end = datetime.combine(days[-1], SUGGESTION_CLOSE, campus_timezone).astimezone(requested.end.tzinfo)

    with repository.transaction() as tx:
        rooms = tx.rooms()
        approved = tx.approved_overlaps(Slot(requested.start, max(search_end, requested.end)))

    preferred = next((room for room in rooms if room.id == preferred_room_id), None)
    eligible = [room for room in rooms if room.bookable and room.capacity >= attendees]
    eligible.sort(key=lambda room: (
        not (preferred and room.building.casefold() == preferred.building.casefold()),
        room.capacity, room.building.casefold(), room.name.casefold(), room.id,
    ))

    busy_by_room: dict[str, list[Slot]] = defaultdict(list)
    for booking in approved:
        if booking.id != ignore_id:
            busy_by_room[booking.details.room_id].append(booking.details.slot)

    def is_free(room: Room, slot: Slot) -> bool:
        return all(not overlaps(slot, busy) for busy in busy_by_room[room.id])

    same_time = tuple(
        Alternative(room, requested) for room in eligible
        if room.id != preferred_room_id and is_free(room, requested)
    )[:MAX_RESULTS]

    # Keep the preferred room for later suggestions when it still suits the group.
    time_rooms = [preferred] if preferred in eligible else eligible
    later_times = []
    for day in days if time_rooms else ():
        candidate = datetime.combine(day, SUGGESTION_OPEN)
        closing = datetime.combine(day, SUGGESTION_CLOSE, campus_timezone)
        while candidate < closing.replace(tzinfo=None):
            start = candidate.replace(tzinfo=campus_timezone, fold=0)
            candidate += SUGGESTION_STEP
            # Across clock changes skip times with more or less than one interpretation.
            if start.utcoffset() != start.replace(fold=1).utcoffset():
                continue
            start = start.astimezone(requested.start.tzinfo)
            if start <= max(requested.start, now) or duration > closing - start:
                continue
            end = start + duration
            local_end = end.astimezone(campus_timezone)
            if local_end.utcoffset() != local_end.replace(fold=1).utcoffset():
                continue
            slot = Slot(start, end)
            for room in time_rooms:
                if is_free(room, slot):
                    later_times.append(Alternative(room, slot))
                    break
            if len(later_times) == MAX_RESULTS:
                return Alternatives(same_time, tuple(later_times))
    return Alternatives(same_time, tuple(later_times))
