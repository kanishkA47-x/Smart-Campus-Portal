"""Data types shared by the booking UI, service and database adapter."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class Status(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class BookingError(Exception):
    """A message the booking screen can show to the user."""


class InvalidRequest(BookingError):
    pass


class BookingConflict(BookingError):
    pass


class SlotUnavailable(BookingConflict):
    """A room failed the capacity, maintenance or overlap check."""


class BookingMissing(BookingError):
    pass


class BookingForbidden(BookingError):
    pass


@dataclass(frozen=True)
class Society:
    id: str
    name: str


@dataclass(frozen=True)
class Actor:
    id: str
    name: str
    societies: tuple[Society, ...] = ()
    is_admin: bool = False


@dataclass(frozen=True)
class Room:
    id: str
    name: str
    building: str
    capacity: int
    bookable: bool = True
    unavailable_reason: str = ""
    room_number: str = ""

    @property
    def location(self) -> str:
        if self.room_number:
            return f"{self.building} · {self.room_number}"
        return self.building


@dataclass(frozen=True)
class Slot:
    """A half-open time window [start, end), stored in UTC."""
    start: datetime
    end: datetime


@dataclass(frozen=True)
class RequestDetails:
    room_id: str
    slot: Slot
    attendees: int
    title: str
    notes: str


@dataclass(frozen=True)
class Booking:
    id: int
    requester_id: str
    requester_name: str
    society: Society
    details: RequestDetails
    status: Status
    version: int
    review_note: str
    updated_by: str
