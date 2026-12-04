"""Booking rules. Request ownership, checks and transitions live here."""

import re
from dataclasses import replace
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .models import (Actor, Booking, BookingConflict, BookingForbidden, BookingMissing,
                     InvalidRequest, RequestDetails, Room, Slot, SlotUnavailable, Status)
from .repository import BookingRepository, BookingTransaction

UTC = timezone.utc


class BookingService:
    def __init__(self, repository: BookingRepository, timezone_name: str = "Asia/Kolkata",
                 clock: Callable[[], datetime] | None = None):
        self.repository = repository
        self.campus_timezone = ZoneInfo(timezone_name)
        self._clock = clock or (lambda: datetime.now(UTC))

    def now(self) -> datetime:
        return self._clock()

    def slot_from_form(self, form: Mapping[str, str]) -> Slot:
        day = form.get("date", "")
        start, end = form.get("start", ""), form.get("end", "")
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day) or any(
            not re.fullmatch(r"[0-9]{2}:[0-9]{2}", value) for value in (start, end)
        ):
            raise InvalidRequest("Choose a date, start time and end time.")
        try:
            start_time = self._campus_to_utc(datetime.fromisoformat(f"{day}T{start}"))
            end_time = self._campus_to_utc(datetime.fromisoformat(f"{day}T{end}"))
        except (ValueError, OverflowError):
            raise InvalidRequest("Choose a valid date and time.") from None
        if end_time <= start_time:
            raise InvalidRequest("The end time must be after the start time on the same date.")
        if start_time <= self.now():
            raise InvalidRequest("Choose a start time in the future.")
        return Slot(start_time, end_time)

    def _campus_to_utc(self, local: datetime) -> datetime:
        # Across clock changes, two possible times or a skipped time require a different slot.
        first = local.replace(tzinfo=self.campus_timezone, fold=0)
        second = local.replace(tzinfo=self.campus_timezone, fold=1)
        if first.utcoffset() != second.utcoffset():
            raise InvalidRequest("Choose a time outside the campus clock-change period.")
        return first.astimezone(UTC)

    @staticmethod
    def attendees_from_form(form: Mapping[str, str]) -> int:
        raw = form.get("attendees", "").strip()
        if not re.fullmatch(r"[0-9]{1,6}", raw) or int(raw) < 1:
            raise InvalidRequest("Enter a positive number of attendees.")
        return int(raw)

    def _details(self, form: Mapping[str, str]) -> RequestDetails:
        title, notes = form.get("title", "").strip(), form.get("notes", "").strip()
        if not 4 <= len(title) <= 100:
            raise InvalidRequest("Enter an event title between 4 and 100 characters.")
        if len(notes) > 800:
            raise InvalidRequest("Keep the request notes within 800 characters.")
        return RequestDetails(form.get("room_id", ""), self.slot_from_form(form),
                              self.attendees_from_form(form), title, notes)

    @staticmethod
    def _room_issue(room: Room, attendees: int, occupied: set[str]) -> str:
        if not room.bookable:
            return room.unavailable_reason or "Room unavailable for booking."
        if room.capacity < attendees:
            return f"Capacity is {room.capacity} for a group of {attendees}."
        if room.id in occupied:
            return "An approved booking overlaps this time."
        return ""

    def availability(self, slot: Slot, attendees: int) -> list[tuple[Room, str]]:
        with self.repository.transaction() as tx:
            busy = {booking.details.room_id for booking in tx.approved_overlaps(slot)}
            results = [(room, self._room_issue(room, attendees, busy)) for room in tx.rooms()]
        return sorted(results, key=lambda row: (bool(row[1]), row[0].building.casefold(),
                                                row[0].name.casefold()))

    def check_selection(self, form: Mapping[str, str], *, ignore_id: int = 0) -> None:
        """Check a draft's room and time without creating or updating a request."""
        slot, attendees = self.slot_from_form(form), self.attendees_from_form(form)
        with self.repository.transaction() as tx:
            self._check_slot(tx, form.get("room_id", ""), slot, attendees, ignore_id=ignore_id)

    def _check_slot(self, tx: BookingTransaction, room_id: str, slot: Slot, attendees: int,
                    *, ignore_id: int = 0) -> None:
        if slot.start <= self.now():
            raise InvalidRequest("Choose a start time in the future.")
        room = next((room for room in tx.rooms() if room.id == room_id), None)
        if room is None:
            raise InvalidRequest("Choose a room from the current campus catalog.")
        occupied = {booking.details.room_id for booking in tx.approved_overlaps(slot)
                    if booking.id != ignore_id}
        reason = self._room_issue(room, attendees, occupied)
        if reason:
            raise SlotUnavailable(reason)

    def _get(self, tx: BookingTransaction, actor: Actor, booking_id: int) -> Booking:
        booking = tx.get(booking_id)
        if booking is None or (not actor.is_admin and actor.id != booking.requester_id):
            raise BookingMissing("Booking request not found.")
        return booking

    @staticmethod
    def _check_version(booking: Booking, version: int) -> None:
        if booking.version != version:
            raise BookingConflict("This request changed. Reload the page and try again.")

    def can_edit(self, actor: Actor, booking: Booking) -> bool:
        if booking.details.slot.start <= self.now():
            return False
        if actor.is_admin:
            return booking.status in (Status.PENDING, Status.APPROVED)
        return (booking.requester_id == actor.id and booking.status is Status.PENDING
                and any(society.id == booking.society.id for society in actor.societies))

    def can_cancel(self, actor: Actor, booking: Booking) -> bool:
        has_access = actor.is_admin or booking.requester_id == actor.id
        return has_access and (booking.status is Status.PENDING or (
            booking.status is Status.APPROVED and booking.details.slot.start > self.now()
        ))

    def submit(self, actor: Actor, form: Mapping[str, str]) -> int:
        society = next((item for item in actor.societies if item.id == form.get("society_id")), None)
        if society is None:
            raise BookingForbidden("Choose a society you are allowed to represent.")
        details = self._details(form)
        booking = Booking(0, actor.id, actor.name, society, details, Status.PENDING, 1, "", actor.id)
        with self.repository.transaction(write=True) as tx:
            self._check_slot(tx, details.room_id, details.slot, details.attendees)
            if tx.duplicate(booking):
                raise BookingConflict("You already have a request for that room and time.")
            return tx.insert(booking)

    def revise(self, actor: Actor, booking_id: int, version: int, form: Mapping[str, str]) -> None:
        with self.repository.transaction(write=True) as tx:
            booking = self._get(tx, actor, booking_id)
            self._check_version(booking, version)
            if not self.can_edit(actor, booking):
                raise BookingForbidden("This request can no longer be edited.")
            details = self._details(form)
            self._check_slot(tx, details.room_id, details.slot, details.attendees, ignore_id=booking.id)
            revised = replace(booking, details=details, updated_by=actor.id)
            if tx.duplicate(revised):
                raise BookingConflict("An active request already uses that room and time.")
            tx.replace(revised, version)

    def decide(self, actor: Actor, booking_id: int, version: int, action: str, note: str) -> None:
        note = note.strip()
        if action not in {"approve", "reject", "cancel"}:
            raise InvalidRequest("Choose a valid action.")
        if action != "cancel" and not actor.is_admin:
            raise BookingForbidden("Only administrators can approve or reject requests.")
        if len(note) > 400 or (action == "reject" and not note):
            raise InvalidRequest("Enter a reason for rejection and keep review notes within 400 characters.")
        with self.repository.transaction(write=True) as tx:
            booking = self._get(tx, actor, booking_id)
            self._check_version(booking, version)
            if action == "cancel":
                if not self.can_cancel(actor, booking):
                    raise InvalidRequest("This request can no longer be cancelled.")
                status = Status.CANCELLED
            else:
                if booking.status is not Status.PENDING:
                    raise InvalidRequest("Only pending requests can be reviewed.")
                if action == "approve":
                    self._check_slot(tx, booking.details.room_id, booking.details.slot,
                                     booking.details.attendees, ignore_id=booking.id)
                    status = Status.APPROVED
                else:
                    status = Status.REJECTED
            tx.replace(replace(booking, status=status, review_note=note, updated_by=actor.id), version)

    def list_page(self, actor: Actor, *, review: bool = False, status: Status | None = None):
        if review and not actor.is_admin:
            raise BookingForbidden("Only administrators can review requests.")
        with self.repository.transaction() as tx:
            return tx.list_bookings(None if review else actor.id, status), {
                room.id: room for room in tx.rooms()
            }

    def detail(self, actor: Actor, booking_id: int):
        with self.repository.transaction() as tx:
            return self._get(tx, actor, booking_id), tx.rooms()

    def approved_between(self, slot: Slot) -> list[Booking]:
        """Read-only feed for the Authority Dashboard and Facilities reservation adapter."""
        with self.repository.transaction() as tx:
            return tx.approved_overlaps(slot)
