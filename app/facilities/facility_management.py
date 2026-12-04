"""
facility_management.py
Smart Campus Resource and Society Management Portal
Feature 4: Facility and Resource Management
        (room capacity, equipment availability, maintenance status)

WHAT THIS FILE DOES
-------------------
  * Rooms        - building, floor, type, capacity, features (AC, Wi-Fi ...), active/inactive.
  * Equipment    - inventory per room or in a shared pool; total / in repair / reserved /
                   available-right-now counts.
  * Maintenance  - anyone can report a problem; facility managers accept, resolve or dismiss it.
                   A room's status (Available / Under maintenance) is CALCULATED from the
                   tickets, so the status and the tickets can never disagree.
  * Search       - find rooms by name, building, type, minimum capacity, status, equipment,
                   or "free right now".
  * Booking API  - is_room_bookable(), equipment_available() for the booking module.

WHAT IT DELIBERATELY DOES NOT DO
--------------------------------
  * Booking creation / clash detection         -> booking module
  * Users and roles                            -> user module (we only ask "is this a manager?")
  * Night permissions / authority dashboard    -> separate modules (nothing imported from them)
  * The database itself                        -> teammate's DB (see FacilityRepository below)

MAKING IT WORK FOR ANY COLLEGE
------------------------------
Everything college-specific lives in FacilityConfig: college name, room types, equipment
categories, maximum capacity. Another college only changes that one object.

INTEGRATION POINTS  (no edits needed in this file)
--------------------------------------------------
  1. FacilityRepository - teammate's database implements the protocol in section 5.
                          SUGGESTED_SQL_SCHEMA shows one possible table layout.
  2. manager_check      - FacilityService(..., manager_check=lambda u: isinstance(u, Authority))
  3. ReservationSource  - optional. The booking module returns reservations for a time window;
                          this unlocks "In use now" and real equipment availability.
  4. service.events     - subscribe to ROOM_STATUS_CHANGED etc. (e.g. to warn the booking module).
  5. ist_now()          - same 3-line helper as the other modules; replace with a shared utils.py.
  6. Authority dashboard (read side), recipe - lets its approval screen see room status:

         class FacilityRoomReader:           # implements the dashboard's RoomGateway (read part)
             def __init__(self, facility): self._f = facility
             def list_rooms(self):
                 return [self._to_info(r) for r in self._f.search_rooms(include_inactive=True)]
             def get_room(self, room_id):
                 try: return self._to_info(self._f.room_detail(room_id))
                 except FacilityNotFoundError: return None
             def save_room(self, room):
                 raise NotImplementedError("Manage rooms in the Facilities tab")
             @staticmethod
             def _to_info(c):
                 status = RoomStatus.MAINTENANCE if c["status"] != "AVAILABLE" else RoomStatus.AVAILABLE
                 return RoomInfo(c["room_id"], c["name"], c["capacity"],
                                 tuple(e["name"] for e in c["equipment"]), status, c["status_reason"])

All times are Indian Standard Time (IST) as plain datetimes, like the rest of the project.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from typing import Any, Callable, Dict, Iterable, List, Optional, Protocol, Tuple

logger = logging.getLogger("facility_management")


# =====================================================================================
# 0. INDIAN STANDARD TIME
# =====================================================================================
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def ist_now() -> datetime:
    """Current Indian time, whatever timezone the server/PC is set to."""
    return datetime.now(IST).replace(tzinfo=None)


# =====================================================================================
# 1. EXCEPTIONS  (all start with "Facility" so they never clash with other modules)
# =====================================================================================
class FacilityError(Exception):
    """Base class for every error raised by this module."""


class FacilityValidationError(FacilityError):
    """Bad input or a rule violation."""


class FacilityAccessError(FacilityError):
    """The user is not allowed to do this (not a facility manager)."""


class FacilityNotFoundError(FacilityError):
    """Room, equipment or ticket does not exist."""


# =====================================================================================
# 2. COLLEGE SETTINGS  (the ONLY thing another college needs to change)
# =====================================================================================
@dataclass(frozen=True)
class FacilityConfig:
    college_name: str = "Smart Campus College"
    room_types: Tuple[str, ...] = ("Classroom", "Seminar Hall", "Auditorium", "Laboratory",
                                   "Meeting Room", "Activity Room", "Outdoor Venue")
    equipment_categories: Tuple[str, ...] = ("Audio / Visual", "Computing", "Furniture",
                                             "Lab Equipment", "Sports", "Stage & Events", "Other")
    max_capacity: int = 5000          # largest room the college has (sanity limit for typos)
    lookahead_hours: int = 24         # how far ahead "next booking" looks


# =====================================================================================
# 3. SMALL VALIDATION HELPERS  (used by the models, so bad data can never be stored)
# =====================================================================================
def clean_text(value: Any, label: str, min_len: int = 1, max_len: int = 100,
               multiline: bool = False) -> str:
    text = str(value if value is not None else "").strip()
    if not multiline:
        text = " ".join(text.split())                 # collapse stray spaces / new lines
    if not min_len <= len(text) <= max_len:
        if min_len == 0:
            raise FacilityValidationError(f"{label} can be at most {max_len} characters.")
        raise FacilityValidationError(f"{label} must be {min_len}-{max_len} characters.")
    return text


def clean_whole_number(value: Any, label: str, minimum: int, maximum: int) -> int:
    """Accepts 40 or '40' (HTML forms send text). Rejects 4.5, 'abc', True, out-of-range."""
    if isinstance(value, bool):
        number = None
    elif isinstance(value, int):
        number = value
    elif isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        number = int(value.strip())
    else:
        number = None
    if number is None or not minimum <= number <= maximum:
        raise FacilityValidationError(f"{label} must be a whole number from {minimum} to {maximum}.")
    return number


def clean_list(items: Any, label: str, max_len: int = 40, max_items: int = 20) -> Tuple[str, ...]:
    """Accepts ['AC', 'Wi-Fi'] or the text 'AC, Wi-Fi'. Removes blanks and duplicates."""
    if items is None:
        return ()
    raw = re.split(r"[,\n]", items) if isinstance(items, str) else list(items)
    cleaned: List[str] = []
    for item in raw:
        if not str(item).strip():
            continue
        text = clean_text(item, label, 1, max_len)
        if text.lower() not in (c.lower() for c in cleaned):
            cleaned.append(text)
    if len(cleaned) > max_items:
        raise FacilityValidationError(f"Please list at most {max_items} items for {label.lower()}.")
    return tuple(cleaned)


def floor_label(floor: int) -> str:
    if floor < 0:
        return "Basement" if floor == -1 else f"Basement {abs(floor)}"
    if floor == 0:
        return "Ground floor"
    suffix = "th" if 10 <= floor % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(floor % 10, "th")
    return f"{floor}{suffix} floor"


# =====================================================================================
# 4. MODELS  (frozen = cannot be changed by accident; use replace() to make a changed copy)
# =====================================================================================
class RoomStatus(Enum):
    AVAILABLE = "AVAILABLE"
    MAINTENANCE = "MAINTENANCE"
    INACTIVE = "INACTIVE"          # switched off by a manager (not bookable)


class Priority(Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    URGENT = "URGENT"


_PRIORITY_RANK = {Priority.LOW: 1, Priority.MEDIUM: 2, Priority.HIGH: 3, Priority.URGENT: 4}


class TicketStatus(Enum):
    REPORTED = "REPORTED"          # raised by someone, waiting for a manager to look at it
    IN_PROGRESS = "IN_PROGRESS"    # accepted: it now affects availability / room status
    RESOLVED = "RESOLVED"          # fixed
    DISMISSED = "DISMISSED"        # not a real problem / duplicate


_TICKET_FLOW = {
    TicketStatus.REPORTED: {TicketStatus.IN_PROGRESS, TicketStatus.DISMISSED},
    TicketStatus.IN_PROGRESS: {TicketStatus.RESOLVED},
    TicketStatus.RESOLVED: set(),
    TicketStatus.DISMISSED: set(),
}


@dataclass(frozen=True)
class Room:
    room_id: Optional[int]                 # None until the database saves it
    name: str
    building: str
    floor: int
    room_type: str
    capacity: int
    features: Tuple[str, ...] = ()         # e.g. ("Air conditioned", "Wi-Fi")
    description: str = ""
    is_active: bool = True

    def __post_init__(self) -> None:
        put = object.__setattr__           # frozen objects are cleaned this way, once, on creation
        put(self, "name", clean_text(self.name, "Room name", 2, 60))
        put(self, "building", clean_text(self.building, "Building", 2, 60))
        put(self, "floor", clean_whole_number(self.floor, "Floor", -3, 60))
        put(self, "room_type", clean_text(self.room_type, "Room type", 2, 40))
        put(self, "capacity", clean_whole_number(self.capacity, "Capacity", 1, 100000))
        put(self, "features", clean_list(self.features, "Feature"))
        put(self, "description", clean_text(self.description, "Description", 0, 400, multiline=True))


@dataclass(frozen=True)
class Equipment:
    equipment_id: Optional[int]
    room_id: Optional[int]                 # None = shared pool (portable items kept in a store)
    name: str
    category: str
    total_quantity: int
    notes: str = ""

    def __post_init__(self) -> None:
        put = object.__setattr__
        put(self, "name", clean_text(self.name, "Equipment name", 2, 60))
        put(self, "category", clean_text(self.category, "Category", 2, 40))
        put(self, "total_quantity", clean_whole_number(self.total_quantity, "Quantity", 0, 100000))
        put(self, "notes", clean_text(self.notes, "Notes", 0, 200, multiline=True))


@dataclass(frozen=True)
class Reservation:
    """One booked time window. Supplied by the booking module (never created here)."""
    room_id: Optional[int]
    start: datetime
    end: datetime
    equipment_id: Optional[int] = None     # None = the whole room is booked
    quantity: int = 1
    label: str = ""


@dataclass(frozen=True)
class MaintenanceTicket:
    ticket_id: Optional[int]
    room_id: Optional[int]                 # None only for shared-pool equipment
    title: str
    description: str = ""
    priority: Priority = Priority.MEDIUM
    status: TicketStatus = TicketStatus.REPORTED
    equipment_id: Optional[int] = None     # None = problem with the room itself
    units_affected: int = 0                # how many units are out of service (equipment only)
    blocks_room: bool = False              # room cannot be used while this is in progress
    reported_by: str = ""
    reporter_name: str = ""
    reported_at: Optional[datetime] = None
    expected_fix: Optional[date] = None
    handled_by: str = ""
    closed_at: Optional[datetime] = None
    closing_note: str = ""

    def __post_init__(self) -> None:
        put = object.__setattr__
        put(self, "title", clean_text(self.title, "Title", 4, 100))
        put(self, "description", clean_text(self.description, "Description", 0, 600, multiline=True))
        if self.room_id is None and self.equipment_id is None:
            raise FacilityValidationError("Choose the room or equipment that has the problem.")
        if self.equipment_id is None:
            put(self, "units_affected", 0)
        else:
            put(self, "blocks_room", False)    # a broken projector never closes a whole room
            put(self, "units_affected",
                clean_whole_number(self.units_affected, "Units affected", 1, 100000))

    @property
    def is_open(self) -> bool:
        return self.status in (TicketStatus.REPORTED, TicketStatus.IN_PROGRESS)

    @property
    def is_active(self) -> bool:
        """Only accepted tickets change availability and room status."""
        return self.status is TicketStatus.IN_PROGRESS

    def _move(self, new_status: TicketStatus, **changes: Any) -> "MaintenanceTicket":
        if new_status not in _TICKET_FLOW[self.status]:
            raise FacilityValidationError(
                f"Ticket #{self.ticket_id} is {self.status.value.replace('_', ' ').lower()} "
                f"and cannot become {new_status.value.replace('_', ' ').lower()}.")
        return replace(self, status=new_status, **changes)

    def accept(self, by: str, blocks_room: Optional[bool] = None,
               expected_fix: Optional[date] = None) -> "MaintenanceTicket":
        return self._move(TicketStatus.IN_PROGRESS, handled_by=by,
                          blocks_room=self.blocks_room if blocks_room is None else blocks_room,
                          expected_fix=expected_fix or self.expected_fix)

    def dismiss(self, by: str, note: str, when: datetime) -> "MaintenanceTicket":
        note = clean_text(note, "Reason", 3, 300)
        return self._move(TicketStatus.DISMISSED, handled_by=by, closed_at=when, closing_note=note)

    def resolve(self, by: str, note: str, when: datetime) -> "MaintenanceTicket":
        note = clean_text(note, "Resolution note", 3, 300)
        return self._move(TicketStatus.RESOLVED, handled_by=by, closed_at=when, closing_note=note)


class UserLike(Protocol):
    """Anything with these two attributes works - the real User classes will."""
    user_id: str
    name: str


# =====================================================================================
# 5. PLUG SOCKETS  (what the database and the booking module must provide)
# =====================================================================================
class FacilityRepository(Protocol):
    """
    The teammate's database implements these 10 methods. Rules:
      * save_*  : id None -> INSERT and return the object WITH its new id; otherwise UPDATE.
      * get_*   : return None when the id does not exist.
      * list_*  : return everything (the service does the filtering).
    """
    def list_rooms(self) -> List[Room]: ...
    def get_room(self, room_id: int) -> Optional[Room]: ...
    def save_room(self, room: Room) -> Room: ...

    def list_equipment(self) -> List[Equipment]: ...
    def get_equipment(self, equipment_id: int) -> Optional[Equipment]: ...
    def save_equipment(self, equipment: Equipment) -> Equipment: ...
    def delete_equipment(self, equipment_id: int) -> None: ...

    def list_tickets(self) -> List[MaintenanceTicket]: ...
    def get_ticket(self, ticket_id: int) -> Optional[MaintenanceTicket]: ...
    def save_ticket(self, ticket: MaintenanceTicket) -> MaintenanceTicket: ...


class ReservationSource(Protocol):
    """
    Optional socket for the booking module. Return APPROVED reservations that overlap
    [start, end). Without it, availability ignores bookings and "In use now" is hidden.
    """
    def reservations_between(self, start: datetime, end: datetime) -> List[Reservation]: ...


# A suggested table layout for the database teammate. Adapt freely - only the
# FacilityRepository methods above are the real contract.
SUGGESTED_SQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS facility_rooms (
    room_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, building TEXT NOT NULL, floor INTEGER NOT NULL DEFAULT 0,
    room_type TEXT NOT NULL, capacity INTEGER NOT NULL CHECK (capacity > 0),
    features TEXT NOT NULL DEFAULT '',            -- comma separated
    description TEXT NOT NULL DEFAULT '', is_active INTEGER NOT NULL DEFAULT 1,
    UNIQUE (building, name));
CREATE TABLE IF NOT EXISTS facility_equipment (
    equipment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER REFERENCES facility_rooms(room_id),    -- NULL = shared pool
    name TEXT NOT NULL, category TEXT NOT NULL,
    total_quantity INTEGER NOT NULL CHECK (total_quantity >= 0),
    notes TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS facility_tickets (
    ticket_id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER REFERENCES facility_rooms(room_id),
    equipment_id INTEGER REFERENCES facility_equipment(equipment_id),
    units_affected INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL, status TEXT NOT NULL, blocks_room INTEGER NOT NULL DEFAULT 0,
    reported_by TEXT NOT NULL, reporter_name TEXT NOT NULL, reported_at TEXT NOT NULL,
    expected_fix TEXT, handled_by TEXT NOT NULL DEFAULT '', closed_at TEXT,
    closing_note TEXT NOT NULL DEFAULT '');
"""


# =====================================================================================
# 6. EVENTS  (other modules listen; this module announces)
# =====================================================================================
class FacilityEvent(Enum):
    ROOM_ADDED = "room_added"
    ROOM_UPDATED = "room_updated"
    ROOM_STATUS_CHANGED = "room_status_changed"     # payload: room_id, old, new
    EQUIPMENT_CHANGED = "equipment_changed"
    TICKET_REPORTED = "ticket_reported"
    TICKET_ACCEPTED = "ticket_accepted"
    TICKET_RESOLVED = "ticket_resolved"
    TICKET_DISMISSED = "ticket_dismissed"


class FacilityEventBus:
    def __init__(self) -> None:
        self._subscribers: Dict[FacilityEvent, List[Callable[[Dict[str, Any]], None]]] = {}

    def subscribe(self, event: FacilityEvent, callback: Callable[[Dict[str, Any]], None]) -> None:
        self._subscribers.setdefault(event, []).append(callback)

    def publish(self, event: FacilityEvent, payload: Dict[str, Any]) -> None:
        for callback in list(self._subscribers.get(event, [])):
            try:
                callback(payload)
            except Exception:                       # a faulty listener must never break us
                logger.exception("Listener failed for event %s", event.value)


# =====================================================================================
# 7. PURE CALCULATIONS  (no database, easy to test)
# =====================================================================================
def room_status_of(room: Room, tickets: Iterable[MaintenanceTicket]) -> RoomStatus:
    """A room is under maintenance when an accepted, room-blocking ticket exists."""
    if not room.is_active:
        return RoomStatus.INACTIVE
    for t in tickets:
        if t.room_id == room.room_id and t.equipment_id is None and t.is_active and t.blocks_room:
            return RoomStatus.MAINTENANCE
    return RoomStatus.AVAILABLE


def units_in_repair(item: Equipment, tickets: Iterable[MaintenanceTicket]) -> int:
    total = sum(t.units_affected for t in tickets
                if t.equipment_id == item.equipment_id and t.is_active)
    return min(total, item.total_quantity)


def peak_reserved(reservations: Iterable[Reservation], start: datetime, end: datetime) -> int:
    """
    Most units needed at the SAME moment inside [start, end). Back-to-back bookings
    (one ends exactly when the next starts) do not add up.
    """
    points: List[Tuple[datetime, int]] = []
    for r in reservations:
        if r.start < end and start < r.end:
            points.append((max(r.start, start), r.quantity))
            points.append((min(r.end, end), -r.quantity))
    points.sort(key=lambda p: (p[0], p[1]))         # at equal times, endings come first
    current = peak = 0
    for _, change in points:
        current += change
        peak = max(peak, current)
    return peak


class _Snapshot:
    """Everything one page needs, read once, so numbers on a page always agree."""

    def __init__(self, now: datetime, rooms: List[Room], equipment: List[Equipment],
                 tickets: List[MaintenanceTicket], reservations: Optional[List[Reservation]]):
        self.now = now
        self.rooms = rooms
        self.equipment = equipment
        self.tickets = tickets
        self.has_booking_data = reservations is not None
        self.reservations: List[Reservation] = reservations or []
        self.rooms_by_id: Dict[int, Room] = {r.room_id: r for r in rooms if r.room_id is not None}
        self.equipment_by_id: Dict[int, Equipment] = {
            e.equipment_id: e for e in equipment if e.equipment_id is not None}


# =====================================================================================
# 8. FACILITY SERVICE  (the one class the web pages and other modules talk to)
# =====================================================================================
class FacilityService:
    NOW_WINDOW = timedelta(minutes=1)      # "right now" = the next minute

    def __init__(self, repo: FacilityRepository, manager_check: Callable[[object], bool],
                 config: Optional[FacilityConfig] = None,
                 reservations: Optional[ReservationSource] = None,
                 clock: Callable[[], datetime] = ist_now):
        self._repo = repo
        self._is_manager = manager_check
        self.config = config or FacilityConfig()
        self._reservations = reservations
        self._clock = clock
        self.events = FacilityEventBus()

    # ---------- basics ----------
    def now(self) -> datetime:
        return self._clock()

    def can_manage(self, user: object) -> bool:
        return bool(self._is_manager(user))

    def _require_manager(self, actor: UserLike, action: str) -> None:
        if not self.can_manage(actor):
            raise FacilityAccessError(f"Only facility managers can {action}.")

    def _reservations_between(self, start: datetime, end: datetime) -> Optional[List[Reservation]]:
        if self._reservations is None:
            return None
        try:
            return self._reservations.reservations_between(start, end)
        except Exception:                           # booking module down? facilities still work
            logger.exception("Could not load reservations")
            return None

    def _snapshot(self) -> _Snapshot:
        now = self.now()
        lookahead = now + timedelta(hours=self.config.lookahead_hours)
        return _Snapshot(now, self._repo.list_rooms(), self._repo.list_equipment(),
                         self._repo.list_tickets(), self._reservations_between(now, lookahead))

    # ---------- view builders (plain dicts, ready for templates) ----------
    def _equipment_view(self, item: Equipment, snap: _Snapshot) -> Dict[str, Any]:
        room = snap.rooms_by_id.get(item.room_id) if item.room_id is not None else None
        repair = units_in_repair(item, snap.tickets)
        reserved = peak_reserved(
            (r for r in snap.reservations if r.equipment_id == item.equipment_id),
            snap.now, snap.now + self.NOW_WINDOW)
        working = max(0, item.total_quantity - repair)
        if item.total_quantity == 0 or repair >= item.total_quantity:
            health = "OUT"
        else:
            health = "PARTIAL" if repair else "GOOD"
        return {
            "equipment_id": item.equipment_id, "room_id": item.room_id,
            "room_name": room.name if room else "Shared pool",
            "building": room.building if room else "",
            "name": item.name, "category": item.category, "notes": item.notes,
            "total": item.total_quantity, "in_repair": repair, "working": working,
            "reserved_now": reserved, "available_now": max(0, working - reserved),
            "has_booking_data": snap.has_booking_data,
            "health": health}

    def _occupancy(self, room: Room, snap: _Snapshot) -> Tuple[str, Optional[datetime], Optional[datetime]]:
        """('IN_USE' | 'FREE' | 'UNKNOWN', busy until, next booking starts)."""
        if not snap.has_booking_data:
            return "UNKNOWN", None, None
        mine = sorted((r for r in snap.reservations
                       if r.room_id == room.room_id and r.equipment_id is None),
                      key=lambda r: r.start)
        for r in mine:
            if r.start <= snap.now < r.end:
                return "IN_USE", r.end, None
        later = [r.start for r in mine if r.start > snap.now]
        return "FREE", None, (later[0] if later else None)

    def _room_card(self, room: Room, equipment: List[Dict[str, Any]], snap: _Snapshot) -> Dict[str, Any]:
        status = room_status_of(room, snap.tickets)
        reason = ""
        if status is RoomStatus.MAINTENANCE:
            blocker = next(t for t in snap.tickets
                           if t.room_id == room.room_id and t.equipment_id is None
                           and t.is_active and t.blocks_room)
            reason = blocker.title + (f" (expected fix {blocker.expected_fix:%d %b})"
                                      if blocker.expected_fix else "")
        elif status is RoomStatus.INACTIVE:
            reason = "Switched off by a facility manager - not bookable."
        occupancy, busy_until, next_start = self._occupancy(room, snap)
        return {
            "room_id": room.room_id, "name": room.name, "building": room.building,
            "floor": room.floor, "floor_label": floor_label(room.floor),
            "room_type": room.room_type, "capacity": room.capacity,
            "features": list(room.features), "description": room.description,
            "status": status.value, "status_reason": reason,
            "bookable": status is RoomStatus.AVAILABLE,
            "occupancy": occupancy, "busy_until": busy_until, "next_booking_at": next_start,
            "equipment": equipment,
            "equipment_units": sum(e["total"] for e in equipment),
            "equipment_with_issues": sum(1 for e in equipment if e["in_repair"] > 0),
            "open_issues": sum(1 for t in snap.tickets if t.is_open and t.room_id == room.room_id)}

    def _room_cards(self, snap: _Snapshot) -> List[Dict[str, Any]]:
        by_room: Dict[Optional[int], List[Dict[str, Any]]] = {}
        for item in snap.equipment:
            by_room.setdefault(item.room_id, []).append(self._equipment_view(item, snap))
        cards = [self._room_card(r, sorted(by_room.get(r.room_id, []), key=lambda e: e["name"].lower()),
                                 snap) for r in snap.rooms]
        return sorted(cards, key=lambda c: (c["building"].lower(), c["floor"], c["name"].lower()))

    def _ticket_dict(self, t: MaintenanceTicket, snap: _Snapshot) -> Dict[str, Any]:
        room = snap.rooms_by_id.get(t.room_id) if t.room_id is not None else None
        item = snap.equipment_by_id.get(t.equipment_id) if t.equipment_id is not None else None
        if t.equipment_id is None:
            subject = "Whole room"
        else:
            subject = item.name if item else "Removed item"
        return {
            "ticket_id": t.ticket_id, "title": t.title, "description": t.description,
            "priority": t.priority.value, "status": t.status.value,
            "room_id": t.room_id, "room_name": room.name if room else "Shared pool",
            "building": room.building if room else "",
            "equipment_id": t.equipment_id, "subject": subject,
            "units_affected": t.units_affected, "blocks_room": t.blocks_room,
            "reported_by": t.reported_by, "reporter_name": t.reporter_name,
            "reported_at": t.reported_at, "expected_fix": t.expected_fix,
            "handled_by": t.handled_by, "closed_at": t.closed_at, "closing_note": t.closing_note,
            "age_days": (snap.now - t.reported_at).days if t.reported_at else 0}

    # ---------- READ API: pages ----------
    def overview(self) -> Dict[str, Any]:
        snap = self._snapshot()
        cards = [c for c in self._room_cards(snap)]
        active = [c for c in cards if c["status"] != RoomStatus.INACTIVE.value]
        items = [self._equipment_view(e, snap) for e in snap.equipment]
        open_tickets = [t for t in snap.tickets if t.is_open]
        return {
            "college_name": self.config.college_name, "generated_at": snap.now,
            "rooms_total": len(active),
            "rooms_available": sum(1 for c in active if c["status"] == RoomStatus.AVAILABLE.value),
            "rooms_in_maintenance": sum(1 for c in active if c["status"] == RoomStatus.MAINTENANCE.value),
            "rooms_inactive": len(cards) - len(active),
            "rooms_in_use_now": sum(1 for c in active if c["occupancy"] == "IN_USE"),
            "total_capacity": sum(c["capacity"] for c in active),
            "equipment_items": len(items),
            "equipment_units": sum(i["total"] for i in items),
            "equipment_units_in_repair": sum(i["in_repair"] for i in items),
            "open_issues": len(open_tickets),
            "urgent_issues": sum(1 for t in open_tickets if t.priority in (Priority.HIGH, Priority.URGENT)),
            "buildings": sorted({c["building"] for c in active}),
            "has_booking_data": snap.has_booking_data}

    def filter_options(self) -> Dict[str, List[str]]:
        snap = self._snapshot()
        types = list(self.config.room_types) + sorted(
            {r.room_type for r in snap.rooms} - set(self.config.room_types))
        cats = list(self.config.equipment_categories) + sorted(
            {e.category for e in snap.equipment} - set(self.config.equipment_categories))
        return {"buildings": sorted({r.building for r in snap.rooms}), "room_types": types,
                "categories": cats,
                "statuses": [RoomStatus.AVAILABLE.value, RoomStatus.MAINTENANCE.value,
                             RoomStatus.INACTIVE.value]}

    @staticmethod
    def _optional_int(value: Any, label: str, low: int, high: int) -> Optional[int]:
        if value is None or str(value).strip() == "":
            return None
        return clean_whole_number(value, label, low, high)

    def search_rooms(self, q: str = "", building: str = "", room_type: str = "",
                     min_capacity: Any = None, status: str = "", equipment: str = "",
                     free_now: bool = False, include_inactive: bool = False) -> List[Dict[str, Any]]:
        """Every filter is optional; filters combine (AND)."""
        needed_seats = self._optional_int(min_capacity, "Minimum capacity", 1, 100000)
        needle, gear = q.strip().lower(), equipment.strip().lower()
        wanted_status = status.strip().upper()
        results: List[Dict[str, Any]] = []
        for c in self._room_cards(self._snapshot()):
            if c["status"] == "INACTIVE" and not (include_inactive or wanted_status == "INACTIVE"):
                continue
            if building and c["building"].lower() != building.strip().lower():
                continue
            if room_type and c["room_type"].lower() != room_type.strip().lower():
                continue
            if needed_seats is not None and c["capacity"] < needed_seats:
                continue
            if wanted_status and c["status"] != wanted_status:
                continue
            if gear and not any(gear in e["name"].lower() and e["working"] > 0 for e in c["equipment"]):
                continue
            if free_now and not (c["bookable"] and c["occupancy"] == "FREE"):
                continue
            if needle:
                haystack = " ".join([c["name"], c["building"], c["room_type"], *c["features"],
                                     *(e["name"] for e in c["equipment"])]).lower()
                if needle not in haystack:
                    continue
            results.append(c)
        return results

    def room_detail(self, room_id: int) -> Dict[str, Any]:
        snap = self._snapshot()
        room = snap.rooms_by_id.get(room_id)
        if room is None:
            raise FacilityNotFoundError(f"Room #{room_id} not found.")
        items = sorted((self._equipment_view(e, snap) for e in snap.equipment if e.room_id == room_id),
                       key=lambda e: e["name"].lower())
        card = self._room_card(room, items, snap)
        mine = sorted((t for t in snap.tickets if t.room_id == room_id),
                      key=lambda t: t.reported_at or datetime.min, reverse=True)
        card["tickets"] = [self._ticket_dict(t, snap) for t in mine]
        return card

    def equipment_inventory(self, q: str = "", category: str = "",
                            attention_only: bool = False) -> List[Dict[str, Any]]:
        snap = self._snapshot()
        needle = q.strip().lower()
        rows = []
        for item in snap.equipment:
            v = self._equipment_view(item, snap)
            if category and v["category"].lower() != category.strip().lower():
                continue
            if attention_only and v["in_repair"] == 0:
                continue
            if needle and needle not in f"{v['name']} {v['room_name']} {v['building']}".lower():
                continue
            rows.append(v)
        return sorted(rows, key=lambda v: (v["category"].lower(), v["name"].lower(), v["room_name"].lower()))

    def maintenance_board(self, status: str = "open", priority: str = "") -> List[Dict[str, Any]]:
        """status: 'open' (reported + in progress), 'closed' (resolved + dismissed) or 'all'."""
        snap = self._snapshot()
        wanted = priority.strip().upper()
        chosen = []
        for t in snap.tickets:
            if status == "open" and not t.is_open:
                continue
            if status == "closed" and t.is_open:
                continue
            if wanted and t.priority.value != wanted:
                continue
            chosen.append(t)
        far_past = datetime.min
        chosen.sort(key=lambda t: (not t.is_open, -_PRIORITY_RANK[t.priority] if t.is_open else 0,
                                   (t.reported_at or far_past) if t.is_open
                                   else (datetime.max - (t.closed_at or far_past))))
        return [self._ticket_dict(t, snap) for t in chosen]

    def report_targets(self) -> List[Dict[str, str]]:
        """Options for the 'What has the problem?' list: whole rooms and individual equipment."""
        snap = self._snapshot()
        options: List[Dict[str, str]] = []
        for r in sorted(snap.rooms, key=lambda r: (r.building.lower(), r.name.lower())):
            if r.is_active:
                options.append({"value": f"room:{r.room_id}", "group": r.building,
                                "label": f"{r.name} - whole room"})
        for e in sorted(snap.equipment, key=lambda e: (e.name.lower())):
            room = snap.rooms_by_id.get(e.room_id) if e.room_id is not None else None
            if e.total_quantity > 0:
                options.append({"value": f"eq:{e.equipment_id}",
                                "group": room.building if room else "Shared pool",
                                "label": f"{e.name} - {room.name if room else 'Shared pool'}"})
        return options

    # ---------- READ API: for the booking module ----------
    def room_status(self, room_id: int) -> RoomStatus:
        room = self._repo.get_room(room_id)
        if room is None:
            raise FacilityNotFoundError(f"Room #{room_id} not found.")
        return room_status_of(room, self._repo.list_tickets())

    def is_room_bookable(self, room_id: int) -> bool:
        return self.room_status(room_id) is RoomStatus.AVAILABLE

    def equipment_available(self, equipment_id: int, start: datetime, end: datetime) -> int:
        """Units that can be given out for the whole window [start, end)."""
        if end <= start:
            raise FacilityValidationError("End time must be after start time.")
        item = self._repo.get_equipment(equipment_id)
        if item is None:
            raise FacilityNotFoundError(f"Equipment #{equipment_id} not found.")
        repair = units_in_repair(item, self._repo.list_tickets())
        booked = self._reservations_between(start, end)
        if booked is None and self._reservations is not None:
            raise FacilityError("Booking availability is temporarily unavailable. Try again shortly.")
        booked = booked or []
        reserved = peak_reserved((r for r in booked if r.equipment_id == equipment_id), start, end)
        return max(0, item.total_quantity - repair - reserved)

    # ---------- WRITE API: rooms (managers) ----------
    @staticmethod
    def _canonical(value: str, allowed: Iterable[str], label: str) -> str:
        for option in allowed:
            if option.lower() == (value or "").strip().lower():
                return option
        raise FacilityValidationError(f"Choose a valid {label}: {', '.join(allowed)}.")

    def _check_capacity(self, capacity: int) -> None:
        if capacity > self.config.max_capacity:
            raise FacilityValidationError(
                f"Capacity cannot be more than {self.config.max_capacity} at this college.")

    def _check_room_name_free(self, name: str, building: str, ignore_id: Optional[int] = None) -> None:
        for r in self._repo.list_rooms():
            if (r.room_id != ignore_id and r.name.lower() == name.lower()
                    and r.building.lower() == building.lower()):
                raise FacilityValidationError(f"{r.building} already has a room called '{r.name}'.")

    def add_room(self, actor: UserLike, name: str, building: str, floor: Any, room_type: str,
                 capacity: Any, features: Any = "", description: str = "") -> Room:
        self._require_manager(actor, "add rooms")
        room = Room(None, name, building, floor, self._canonical(
            room_type, self.config.room_types, "room type"), capacity, features, description)
        self._check_capacity(room.capacity)
        self._check_room_name_free(room.name, room.building)
        saved = self._repo.save_room(room)
        self.events.publish(FacilityEvent.ROOM_ADDED, {"room_id": saved.room_id, "name": saved.name,
                                                       "by": actor.user_id})
        return saved

    def update_room(self, actor: UserLike, room_id: int, name: Optional[str] = None,
                    building: Optional[str] = None, floor: Any = None, room_type: Optional[str] = None,
                    capacity: Any = None, features: Any = None,
                    description: Optional[str] = None) -> Room:
        """Only the fields you pass are changed."""
        self._require_manager(actor, "edit rooms")
        room = self._get_room(room_id)
        changes: Dict[str, Any] = {}
        if name is not None: changes["name"] = name
        if building is not None: changes["building"] = building
        if floor is not None: changes["floor"] = floor
        if room_type is not None:
            changes["room_type"] = self._canonical(room_type, self.config.room_types, "room type")
        if capacity is not None: changes["capacity"] = capacity
        if features is not None: changes["features"] = features
        if description is not None: changes["description"] = description
        updated = replace(room, **changes)                # re-validates everything
        self._check_capacity(updated.capacity)
        self._check_room_name_free(updated.name, updated.building, ignore_id=room_id)
        saved = self._repo.save_room(updated)
        self.events.publish(FacilityEvent.ROOM_UPDATED, {"room_id": room_id, "by": actor.user_id})
        return saved

    def set_room_active(self, actor: UserLike, room_id: int, active: bool, force: bool = False) -> Room:
        """Switch a room off (or on). Switching off is refused if bookings are coming up."""
        self._require_manager(actor, "switch rooms on or off")
        room = self._get_room(room_id)
        if not active and room.is_active and not force:
            now = self.now()
            reservations = self._reservations_between(now, now + timedelta(days=7))
            if reservations is None and self._reservations is not None:
                raise FacilityError("Could not check upcoming bookings. Try again shortly.")
            upcoming = [r for r in (reservations or [])
                        if r.room_id == room_id and r.equipment_id is None]
            if upcoming:
                raise FacilityValidationError(
                    f"{len(upcoming)} booking(s) in the next 7 days use {room.name}. "
                    "Move them first, or confirm to switch it off anyway.")
        before = self._room_status(room_id)
        saved = self._repo.save_room(replace(room, is_active=active))
        self.events.publish(FacilityEvent.ROOM_UPDATED, {"room_id": room_id, "by": actor.user_id})
        self._announce_status_change(room_id, before)
        return saved

    # ---------- WRITE API: equipment (managers) ----------
    def _get_room(self, room_id: int) -> Room:
        room = self._repo.get_room(room_id)
        if room is None:
            raise FacilityNotFoundError(f"Room #{room_id} not found.")
        return room

    def _get_equipment(self, equipment_id: int) -> Equipment:
        item = self._repo.get_equipment(equipment_id)
        if item is None:
            raise FacilityNotFoundError(f"Equipment #{equipment_id} not found.")
        return item

    def _check_equipment_unique(self, item: Equipment, ignore_id: Optional[int] = None) -> None:
        for other in self._repo.list_equipment():
            if (other.equipment_id != ignore_id and other.room_id == item.room_id
                    and other.name.lower() == item.name.lower()):
                where = "this room" if item.room_id is not None else "the shared pool"
                raise FacilityValidationError(
                    f"'{other.name}' already exists in {where}. Update its quantity instead.")

    def _open_tickets_for(self, equipment_id: int) -> List[MaintenanceTicket]:
        return [t for t in self._repo.list_tickets() if t.equipment_id == equipment_id and t.is_open]

    def add_equipment(self, actor: UserLike, name: str, category: str, total_quantity: Any,
                      room_id: Optional[int] = None, notes: str = "") -> Equipment:
        self._require_manager(actor, "add equipment")
        if room_id is not None:
            self._get_room(room_id)
        item = Equipment(None, room_id, name,
                         self._canonical(category, self.config.equipment_categories, "category"),
                         total_quantity, notes)
        self._check_equipment_unique(item)
        saved = self._repo.save_equipment(item)
        self.events.publish(FacilityEvent.EQUIPMENT_CHANGED, {"equipment_id": saved.equipment_id,
                                                              "room_id": room_id, "by": actor.user_id})
        return saved

    def update_equipment(self, actor: UserLike, equipment_id: int, name: Optional[str] = None,
                         category: Optional[str] = None, total_quantity: Any = None,
                         notes: Optional[str] = None) -> Equipment:
        self._require_manager(actor, "edit equipment")
        item = self._get_equipment(equipment_id)
        changes: Dict[str, Any] = {}
        if name is not None: changes["name"] = name
        if category is not None:
            changes["category"] = self._canonical(category, self.config.equipment_categories, "category")
        if total_quantity is not None: changes["total_quantity"] = total_quantity
        if notes is not None: changes["notes"] = notes
        updated = replace(item, **changes)
        broken = units_in_repair(item, self._repo.list_tickets())
        if updated.total_quantity < broken:
            raise FacilityValidationError(
                f"{broken} unit(s) are under repair, so the total cannot be lower than {broken}.")
        self._check_equipment_unique(updated, ignore_id=equipment_id)
        saved = self._repo.save_equipment(updated)
        self.events.publish(FacilityEvent.EQUIPMENT_CHANGED, {"equipment_id": equipment_id,
                                                              "room_id": item.room_id, "by": actor.user_id})
        return saved

    def move_equipment(self, actor: UserLike, equipment_id: int, room_id: Optional[int]) -> Equipment:
        """Move an item to another room, or to the shared pool (room_id=None)."""
        self._require_manager(actor, "move equipment")
        item = self._get_equipment(equipment_id)
        if room_id is not None:
            self._get_room(room_id)
        if self._open_tickets_for(equipment_id):
            raise FacilityValidationError("Resolve or dismiss this item's open issues before moving it.")
        moved = replace(item, room_id=room_id)
        self._check_equipment_unique(moved, ignore_id=equipment_id)
        saved = self._repo.save_equipment(moved)
        self.events.publish(FacilityEvent.EQUIPMENT_CHANGED, {"equipment_id": equipment_id,
                                                              "room_id": room_id, "by": actor.user_id})
        return saved

    def remove_equipment(self, actor: UserLike, equipment_id: int) -> None:
        self._require_manager(actor, "remove equipment")
        item = self._get_equipment(equipment_id)
        if self._open_tickets_for(equipment_id):
            raise FacilityValidationError("This item has open issues. Resolve or dismiss them first.")
        self._repo.delete_equipment(equipment_id)
        self.events.publish(FacilityEvent.EQUIPMENT_CHANGED, {"equipment_id": equipment_id,
                                                              "room_id": item.room_id, "by": actor.user_id})

    # ---------- WRITE API: maintenance tickets ----------
    @staticmethod
    def _parse_priority(value: Any) -> Priority:
        if isinstance(value, Priority):
            return value
        try:
            return Priority(str(value).strip().upper())
        except ValueError:
            raise FacilityValidationError("Priority must be Low, Medium, High or Urgent.") from None

    def _check_fix_date(self, value: Optional[date]) -> Optional[date]:
        if value is not None and value < self.now().date():
            raise FacilityValidationError("Expected fix date cannot be in the past.")
        return value

    def _room_status(self, room_id: Optional[int]) -> Optional[RoomStatus]:
        if room_id is None:
            return None
        room = self._repo.get_room(room_id)
        return room_status_of(room, self._repo.list_tickets()) if room else None

    def _announce_status_change(self, room_id: Optional[int], before: Optional[RoomStatus]) -> None:
        after = self._room_status(room_id)
        if before is not None and after is not None and before is not after:
            self.events.publish(FacilityEvent.ROOM_STATUS_CHANGED,
                                {"room_id": room_id, "old": before.value, "new": after.value,
                                 "at": self.now()})

    def _get_ticket(self, ticket_id: int) -> MaintenanceTicket:
        ticket = self._repo.get_ticket(ticket_id)
        if ticket is None:
            raise FacilityNotFoundError(f"Ticket #{ticket_id} not found.")
        return ticket

    def report_issue(self, actor: UserLike, title: str, description: str = "",
                     priority: Any = "MEDIUM", room_id: Optional[int] = None,
                     equipment_id: Optional[int] = None, units_affected: Any = 1,
                     blocks_room: bool = False, expected_fix: Optional[date] = None) -> MaintenanceTicket:
        """
        Anyone can report. A manager's report goes straight to IN_PROGRESS; everyone else's
        waits as REPORTED and changes nothing until a manager accepts it.
        """
        is_manager = self.can_manage(actor)
        if blocks_room and not is_manager:
            raise FacilityAccessError("Only facility managers can block a room.")
        units = 0
        if equipment_id is not None:
            item = self._get_equipment(equipment_id)
            if room_id is not None and item.room_id != room_id:
                raise FacilityValidationError("That equipment is not in the selected room.")
            if item.total_quantity < 1:
                raise FacilityValidationError("That item has no units in stock.")
            room_id = item.room_id
            units = clean_whole_number(units_affected, "Units affected", 1, item.total_quantity)
        if room_id is not None:
            self._get_room(room_id)
        before = self._room_status(room_id)
        ticket = MaintenanceTicket(
            ticket_id=None, room_id=room_id, title=title, description=description,
            priority=self._parse_priority(priority),
            status=TicketStatus.IN_PROGRESS if is_manager else TicketStatus.REPORTED,
            equipment_id=equipment_id, units_affected=units, blocks_room=blocks_room,
            reported_by=actor.user_id, reporter_name=actor.name, reported_at=self.now(),
            expected_fix=self._check_fix_date(expected_fix) if is_manager else None,
            handled_by=actor.user_id if is_manager else "")
        saved = self._repo.save_ticket(ticket)
        self.events.publish(FacilityEvent.TICKET_REPORTED, {"ticket_id": saved.ticket_id,
                                                            "room_id": room_id, "by": actor.user_id})
        self._announce_status_change(room_id, before)
        return saved

    def accept_ticket(self, actor: UserLike, ticket_id: int, blocks_room: Optional[bool] = None,
                      expected_fix: Optional[date] = None) -> MaintenanceTicket:
        self._require_manager(actor, "accept maintenance tickets")
        ticket = self._get_ticket(ticket_id)
        before = self._room_status(ticket.room_id)
        saved = self._repo.save_ticket(
            ticket.accept(actor.user_id, blocks_room, self._check_fix_date(expected_fix)))
        self.events.publish(FacilityEvent.TICKET_ACCEPTED, {"ticket_id": ticket_id, "by": actor.user_id})
        self._announce_status_change(ticket.room_id, before)
        return saved

    def dismiss_ticket(self, actor: UserLike, ticket_id: int, note: str) -> MaintenanceTicket:
        self._require_manager(actor, "dismiss maintenance tickets")
        ticket = self._get_ticket(ticket_id)
        saved = self._repo.save_ticket(ticket.dismiss(actor.user_id, note, self.now()))
        self.events.publish(FacilityEvent.TICKET_DISMISSED, {"ticket_id": ticket_id, "by": actor.user_id})
        return saved

    def resolve_ticket(self, actor: UserLike, ticket_id: int, note: str) -> MaintenanceTicket:
        self._require_manager(actor, "resolve maintenance tickets")
        ticket = self._get_ticket(ticket_id)
        before = self._room_status(ticket.room_id)
        saved = self._repo.save_ticket(ticket.resolve(actor.user_id, note, self.now()))
        self.events.publish(FacilityEvent.TICKET_RESOLVED, {"ticket_id": ticket_id, "by": actor.user_id})
        self._announce_status_change(ticket.room_id, before)
        return saved


# =====================================================================================
# 9. STAND-INS  (so everything runs today - DELETE once the real database is connected)
# =====================================================================================
class InMemoryFacilityRepository:
    """Keeps everything in Python dictionaries. Resets when the program stops."""

    def __init__(self) -> None:
        self._rooms: Dict[int, Room] = {}
        self._equipment: Dict[int, Equipment] = {}
        self._tickets: Dict[int, MaintenanceTicket] = {}
        self._next = {"room": 1, "equipment": 1, "ticket": 1}

    def _take_id(self, kind: str) -> int:
        number = self._next[kind]
        self._next[kind] += 1
        return number

    def list_rooms(self) -> List[Room]:
        return list(self._rooms.values())

    def get_room(self, room_id: int) -> Optional[Room]:
        return self._rooms.get(room_id)

    def save_room(self, room: Room) -> Room:
        saved = room if room.room_id is not None else replace(room, room_id=self._take_id("room"))
        assert saved.room_id is not None
        self._rooms[saved.room_id] = saved
        return saved

    def list_equipment(self) -> List[Equipment]:
        return list(self._equipment.values())

    def get_equipment(self, equipment_id: int) -> Optional[Equipment]:
        return self._equipment.get(equipment_id)

    def save_equipment(self, equipment: Equipment) -> Equipment:
        saved = (equipment if equipment.equipment_id is not None
                 else replace(equipment, equipment_id=self._take_id("equipment")))
        assert saved.equipment_id is not None
        self._equipment[saved.equipment_id] = saved
        return saved

    def delete_equipment(self, equipment_id: int) -> None:
        self._equipment.pop(equipment_id, None)

    def list_tickets(self) -> List[MaintenanceTicket]:
        return list(self._tickets.values())

    def get_ticket(self, ticket_id: int) -> Optional[MaintenanceTicket]:
        return self._tickets.get(ticket_id)

    def save_ticket(self, ticket: MaintenanceTicket) -> MaintenanceTicket:
        saved = (ticket if ticket.ticket_id is not None
                 else replace(ticket, ticket_id=self._take_id("ticket")))
        assert saved.ticket_id is not None
        self._tickets[saved.ticket_id] = saved
        return saved


def seed_demo_data(repo: InMemoryFacilityRepository, now: datetime) -> None:
    """Realistic sample data so the pages look alive on first run."""
    def room(name: str, building: str, floor: int, kind: str, seats: int, feats: str, text: str = "") -> int:
        saved = repo.save_room(Room(None, name, building, floor, kind, seats,
                                    clean_list(feats, "Feature"), text))
        assert saved.room_id is not None
        return saved.room_id

    def gear(room_id: Optional[int], name: str, category: str, qty: int, notes: str = "") -> int:
        saved = repo.save_equipment(Equipment(None, room_id, name, category, qty, notes))
        assert saved.equipment_id is not None
        return saved.equipment_id

    auditorium = room("Main Auditorium", "Main Block", 0, "Auditorium", 500,
                      "Air conditioned, Stage, Green room, Wheelchair access",
                      "Tiered seating with a full stage and backstage area.")
    hall = room("Seminar Hall A", "Main Block", 1, "Seminar Hall", 120,
                "Air conditioned, Wi-Fi, Podium", "Ideal for talks, panel discussions and society meets.")
    lab1 = room("CS Lab 1", "Tech Block", 2, "Laboratory", 60, "Air conditioned, Wi-Fi")
    lab2 = room("CS Lab 2", "Tech Block", 2, "Laboratory", 60, "Air conditioned, Wi-Fi")
    r204 = room("Room 204", "Tech Block", 2, "Classroom", 40, "Wi-Fi")
    board = room("Board Room", "Admin Block", 1, "Meeting Room", 20, "Air conditioned, Wi-Fi, Video calling")
    theatre = room("Open Air Theatre", "Campus Grounds", 0, "Outdoor Venue", 800, "Stage, Floodlights")

    gear(auditorium, "LED stage lights", "Stage & Events", 12)
    gear(auditorium, "Sound system", "Audio / Visual", 1, "Mixer, 4 speakers, subwoofer")
    gear(auditorium, "Wireless microphone", "Audio / Visual", 6)
    gear(hall, "Projector", "Audio / Visual", 2)
    gear(hall, "Wireless microphone", "Audio / Visual", 4)
    gear(hall, "Podium", "Furniture", 1)
    gear(lab1, "Desktop PC", "Computing", 60)
    gear(lab2, "Desktop PC", "Computing", 60)
    projector_204 = gear(r204, "Ceiling projector", "Audio / Visual", 1)
    gear(r204, "Whiteboard", "Furniture", 2)
    gear(board, "Smart TV", "Audio / Visual", 1)
    gear(theatre, "Floodlight", "Stage & Events", 8)
    pa = gear(None, "Portable PA system", "Audio / Visual", 2, "Kept in the Student Activity store")
    port_proj = gear(None, "Portable projector", "Audio / Visual", 3)
    gear(None, "Folding chairs", "Furniture", 200)
    gear(None, "Extension board", "Other", 15)
    gear(None, "Football kit", "Sports", 4)

    def ticket(room_id: Optional[int], title: str, who: str, status: TicketStatus,
               priority: Priority, equipment_id: Optional[int] = None, units: int = 0,
               blocks: bool = False, days_ago: int = 1, fix: Optional[date] = None,
               note: str = "") -> None:
        when = now - timedelta(days=days_ago)
        repo.save_ticket(MaintenanceTicket(
            None, room_id, title, "", priority, status, equipment_id, units, blocks,
            "MGR01" if who == "mgr" else "1025250199",
            "Facilities Officer" if who == "mgr" else "Demo Student", when, fix,
            "MGR01" if status is not TicketStatus.REPORTED else "",
            when + timedelta(hours=5) if status in (TicketStatus.RESOLVED, TicketStatus.DISMISSED) else None,
            note))

    ticket(lab2, "Air conditioning not cooling - technician called", "mgr", TicketStatus.IN_PROGRESS,
           Priority.HIGH, blocks=True, days_ago=1, fix=now.date() + timedelta(days=2))
    ticket(r204, "Projector lamp flickering", "mgr", TicketStatus.IN_PROGRESS, Priority.MEDIUM,
           projector_204, 1, days_ago=2)
    ticket(None, "One portable projector will not power on", "mgr", TicketStatus.IN_PROGRESS,
           Priority.MEDIUM, port_proj, 1, days_ago=3)
    ticket(hall, "Podium microphone crackles at high volume", "student", TicketStatus.REPORTED,
           Priority.LOW, days_ago=0)
    ticket(auditorium, "Stage curtain rail loose", "student", TicketStatus.REPORTED, Priority.HIGH,
           days_ago=0)
    ticket(board, "Smart TV remote battery replaced", "mgr", TicketStatus.RESOLVED, Priority.LOW,
           days_ago=6, note="Replaced batteries and re-paired the remote.")
    ticket(None, "PA system hum", "student", TicketStatus.RESOLVED, Priority.MEDIUM, pa, 1,
           days_ago=9, note="Loose cable re-seated and tested.")


class DemoReservationSource:
    """Stands in for the booking module: invents a few bookings around 'now'."""

    def __init__(self, repo: InMemoryFacilityRepository, clock: Callable[[], datetime] = ist_now):
        self._repo, self._clock = repo, clock

    def _id(self, name: str) -> int:
        match = [r.room_id for r in self._repo.list_rooms() if r.name == name]
        return match[0] or 0

    def _eq(self, name: str, room_id: Optional[int]) -> int:
        match = [e.equipment_id for e in self._repo.list_equipment()
                 if e.name == name and e.room_id == room_id]
        return match[0] or 0

    def reservations_between(self, start: datetime, end: datetime) -> List[Reservation]:
        now = self._clock()
        today_6pm = now.replace(hour=18, minute=0, second=0, microsecond=0)
        hall = self._id("Seminar Hall A")
        everything = [
            Reservation(hall, now - timedelta(minutes=30), now + timedelta(minutes=90), None, 1, "Drama Society"),
            Reservation(hall, now - timedelta(minutes=30), now + timedelta(minutes=90),
                        self._eq("Projector", hall), 1, "Drama Society"),
            Reservation(self._id("Main Auditorium"), today_6pm, today_6pm + timedelta(hours=3), None, 1, "Music Society"),
            Reservation(None, now - timedelta(hours=1), now + timedelta(hours=2),
                        self._eq("Portable projector", None), 2, "Debate Club"),
        ]
        return [r for r in everything if r.start < end and start < r.end]


class _StubUser:
    def __init__(self, user_id: str, name: str):
        self.user_id, self.name = user_id, name


class _StubManager(_StubUser):
    """Placeholder for the real Authority / facility-manager class."""


class _StubStudent(_StubUser):
    """Placeholder for the real Student class."""


# =====================================================================================
# 10. DEMO  -  run:  python facility_management.py
# =====================================================================================
class _DemoClock:
    def __init__(self, start: datetime):
        self.t = start

    def __call__(self) -> datetime:
        return self.t


def _demo() -> None:
    clock = _DemoClock(datetime(2026, 11, 30, 11, 0))
    repo = InMemoryFacilityRepository()
    seed_demo_data(repo, clock())
    service = FacilityService(repo, manager_check=lambda u: isinstance(u, _StubManager),
                              config=FacilityConfig(college_name="Demo College"),
                              reservations=DemoReservationSource(repo, clock), clock=clock)
    manager, student = _StubManager("MGR01", "Facilities Officer"), _StubStudent("1025250199", "Demo Student")

    for event in FacilityEvent:
        service.events.subscribe(event, lambda p, e=event: print(f"     [event] {e.value}: {p}"))

    def attempt(label: str, fn: Callable[[], Any]) -> None:
        try:
            fn()
            print(f"   OK      {label}")
        except FacilityError as e:
            print(f"   BLOCKED {label} -> {e}")

    o = service.overview()
    print(f"1) {o['college_name']}: {o['rooms_total']} rooms, {o['total_capacity']} seats, "
          f"{o['rooms_available']} available, {o['rooms_in_maintenance']} under maintenance, "
          f"{o['rooms_in_use_now']} in use now, {o['equipment_units_in_repair']} equipment units in repair, "
          f"{o['open_issues']} open issues")

    print("\n2) Find a room: seats >= 100, free right now:")
    for c in service.search_rooms(min_capacity=100, free_now=True):
        print(f"   {c['name']} ({c['building']}, {c['capacity']} seats) - {c['status']}")
    print("   Rooms with a working projector:",
          ", ".join(c["name"] for c in service.search_rooms(equipment="projector")))

    print("\n3) Equipment needing attention:")
    for e in service.equipment_inventory(attention_only=True):
        print(f"   {e['name']} @ {e['room_name']}: total {e['total']}, repair {e['in_repair']}, "
              f"available now {e['available_now']}")

    print("\n4) Maintenance workflow:")
    hall = next(c for c in service.search_rooms() if c["name"] == "Seminar Hall A")
    reported = service.report_issue(student, "Power socket sparking near stage", "Row 1, left side",
                                    "HIGH", room_id=hall["room_id"])
    tid = reported.ticket_id or 0
    print(f"   OK      student reported ticket #{tid} (status {reported.status.value}; "
          f"room still {service.room_status(hall['room_id']).value})")
    attempt("student tries to block the room", lambda: service.report_issue(
        student, "Please close this room", room_id=hall["room_id"], blocks_room=True))
    attempt("student tries to accept a ticket", lambda: service.accept_ticket(student, tid))
    attempt(f"manager accepts #{tid} and blocks the room", lambda: service.accept_ticket(manager, tid, True))
    print("   Seminar Hall A is now:", service.room_status(hall["room_id"]).value,
          "| bookable:", service.is_room_bookable(hall["room_id"]))
    attempt(f"manager resolves #{tid}", lambda: service.resolve_ticket(manager, tid, "Socket replaced"))
    print("   Seminar Hall A is now:", service.room_status(hall["room_id"]).value)
    attempt(f"manager resolves #{tid} again", lambda: service.resolve_ticket(manager, tid, "Again"))

    print("\n5) Equipment rules:")
    attempt("add 'Whiteboard' to Room 204 again", lambda: service.add_equipment(
        manager, "whiteboard", "Furniture", 1, room_id=next(c for c in service.search_rooms() if c["name"] == "Room 204")["room_id"]))
    attempt("add room with capacity 99999", lambda: service.add_room(
        manager, "Giant Hall", "Main Block", 1, "Auditorium", 99999))
    attempt("add 'Seminar Hall A' twice", lambda: service.add_room(
        manager, "seminar hall a", "Main Block", 1, "Seminar Hall", 50))

    print("\n6) For the booking module - projector in Seminar Hall A, 11:30-12:30 (bookings exist):")
    projector = next(e for e in service.equipment_inventory() if e["name"] == "Projector")
    print("   units free for the whole window:",
          service.equipment_available(projector["equipment_id"], datetime(2026, 11, 30, 11, 30),
                                      datetime(2026, 11, 30, 12, 30)))


if __name__ == "__main__":
    _demo()
