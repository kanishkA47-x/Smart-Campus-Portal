"""
SQLAlchemy adapter for the partner Facilities domain service.
All database access is scoped to the active organization in the Flask session.
"""
from datetime import datetime

from flask import session

from app.models import (
    db, Room as RoomModel, Booking,
    FacilityEquipment as EquipmentModel,
    MaintenanceTicket as TicketModel,
)
from .facility_management import (
    Room as FacilityRoom, Equipment, MaintenanceTicket as FacilityTicket,
    Priority, TicketStatus, Reservation, FacilityAccessError,
    FacilityNotFoundError, FacilityValidationError,
)


class SQLAlchemyFacilityRepository:
    def _organization_id(self):
        value = session.get("organization_id")
        if not value:
            raise FacilityAccessError("Select an organization before opening Facilities.")
        return int(value)

    @staticmethod
    def _features_to_text(features):
        return ", ".join(features or ())

    @staticmethod
    def _features_from_text(value):
        return tuple(part.strip() for part in (value or "").split(",") if part.strip())

    def _room_domain(self, row):
        return FacilityRoom(
            room_id=row.room_id, name=row.room_name,
            building=row.building or "Main Building", floor=row.floor or 0,
            room_type=row.room_type or "Classroom", capacity=row.capacity,
            features=self._features_from_text(row.features),
            description=row.description or "", is_active=bool(row.is_active),
        )

    def list_rooms(self):
        rows = RoomModel.query.filter_by(
            organization_id=self._organization_id()
        ).order_by(RoomModel.building, RoomModel.floor, RoomModel.room_name).all()
        return [self._room_domain(row) for row in rows]

    def get_room(self, room_id):
        row = RoomModel.query.filter_by(
            organization_id=self._organization_id(), room_id=room_id
        ).first()
        return self._room_domain(row) if row else None

    def save_room(self, room):
        org_id = self._organization_id()
        try:
            if room.room_id is None:
                row = RoomModel(organization_id=org_id)
                db.session.add(row)
            else:
                row = RoomModel.query.filter_by(
                    organization_id=org_id, room_id=room.room_id
                ).first()
                if row is None:
                    raise FacilityNotFoundError("Room not found in this organization.")
            row.room_name = room.name
            row.building = room.building
            row.floor = room.floor
            row.room_type = room.room_type
            row.capacity = room.capacity
            row.features = self._features_to_text(room.features)
            row.description = room.description
            row.is_active = room.is_active
            row.maintenance_status = "available"
            db.session.commit()
            return self._room_domain(row)
        except Exception:
            db.session.rollback()
            raise

    @staticmethod
    def _equipment_domain(row):
        return Equipment(
            equipment_id=row.equipment_id, room_id=row.room_id, name=row.name,
            category=row.category, total_quantity=row.total_quantity,
            notes=row.notes or "",
        )

    def list_equipment(self):
        rows = EquipmentModel.query.filter_by(
            organization_id=self._organization_id()
        ).order_by(EquipmentModel.name).all()
        return [self._equipment_domain(row) for row in rows]

    def get_equipment(self, equipment_id):
        row = EquipmentModel.query.filter_by(
            organization_id=self._organization_id(), equipment_id=equipment_id
        ).first()
        return self._equipment_domain(row) if row else None

    def save_equipment(self, equipment):
        org_id = self._organization_id()
        try:
            if equipment.room_id is not None and not RoomModel.query.filter_by(
                organization_id=org_id, room_id=equipment.room_id
            ).first():
                raise FacilityNotFoundError("Room not found in this organization.")
            if equipment.equipment_id is None:
                row = EquipmentModel(organization_id=org_id)
                db.session.add(row)
            else:
                row = EquipmentModel.query.filter_by(
                    organization_id=org_id, equipment_id=equipment.equipment_id
                ).first()
                if row is None:
                    raise FacilityNotFoundError("Equipment not found in this organization.")
            row.room_id = equipment.room_id
            row.name = equipment.name
            row.category = equipment.category
            row.total_quantity = equipment.total_quantity
            row.notes = equipment.notes
            db.session.commit()
            return self._equipment_domain(row)
        except Exception:
            db.session.rollback()
            raise

    def delete_equipment(self, equipment_id):
        row = EquipmentModel.query.filter_by(
            organization_id=self._organization_id(), equipment_id=equipment_id
        ).first()
        if row is None:
            return
        try:
            if TicketModel.query.filter_by(
                organization_id=row.organization_id, equipment_id=equipment_id
            ).first():
                raise FacilityValidationError(
                    "This equipment has maintenance history and cannot be deleted."
                )
            db.session.delete(row)
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

    @staticmethod
    def _ticket_domain(row):
        return FacilityTicket(
            ticket_id=row.ticket_id, room_id=row.room_id, title=row.title,
            description=row.description or "", priority=Priority(row.priority),
            status=TicketStatus(row.status), equipment_id=row.equipment_id,
            units_affected=row.units_affected, blocks_room=bool(row.blocks_room),
            reported_by=row.reported_by or "", reporter_name=row.reporter_name or "",
            reported_at=row.reported_at, expected_fix=row.expected_fix,
            handled_by=row.handled_by or "", closed_at=row.closed_at,
            closing_note=row.closing_note or "",
        )

    def list_tickets(self):
        rows = TicketModel.query.filter_by(
            organization_id=self._organization_id()
        ).order_by(TicketModel.reported_at.desc()).all()
        return [self._ticket_domain(row) for row in rows]

    def get_ticket(self, ticket_id):
        row = TicketModel.query.filter_by(
            organization_id=self._organization_id(), ticket_id=ticket_id
        ).first()
        return self._ticket_domain(row) if row else None

    def save_ticket(self, ticket):
        org_id = self._organization_id()
        try:
            if ticket.room_id is not None and not RoomModel.query.filter_by(
                organization_id=org_id, room_id=ticket.room_id
            ).first():
                raise FacilityNotFoundError("Room not found in this organization.")
            if ticket.equipment_id is not None and not EquipmentModel.query.filter_by(
                organization_id=org_id, equipment_id=ticket.equipment_id
            ).first():
                raise FacilityNotFoundError("Equipment not found in this organization.")
            if ticket.ticket_id is None:
                row = TicketModel(organization_id=org_id)
                db.session.add(row)
            else:
                row = TicketModel.query.filter_by(
                    organization_id=org_id, ticket_id=ticket.ticket_id
                ).first()
                if row is None:
                    raise FacilityNotFoundError("Maintenance ticket not found.")
            row.room_id = ticket.room_id
            row.equipment_id = ticket.equipment_id
            row.title = ticket.title
            row.description = ticket.description
            row.priority = ticket.priority.value
            row.status = ticket.status.value
            row.units_affected = ticket.units_affected
            row.blocks_room = ticket.blocks_room
            row.reported_by = str(ticket.reported_by or "")
            row.reporter_name = ticket.reporter_name
            row.reported_at = ticket.reported_at or datetime.utcnow()
            row.expected_fix = ticket.expected_fix
            row.handled_by = str(ticket.handled_by or "")
            row.closed_at = ticket.closed_at
            row.closing_note = ticket.closing_note
            db.session.commit()
            return self._ticket_domain(row)
        except Exception:
            db.session.rollback()
            raise


class SQLAlchemyReservationSource:
    """Read APPROVED room bookings from the existing booking table."""

    def reservations_between(self, start, end):
        org_id = session.get("organization_id")
        if not org_id:
            return []
        rows = Booking.query.filter(
            Booking.organization_id == int(org_id),
            Booking.status == "APPROVED",
            Booking.booking_date >= start.date(),
            Booking.booking_date <= end.date(),
        ).all()

        result = []
        for booking in rows:
            booking_start = datetime.combine(booking.booking_date, booking.start_time)
            booking_end = datetime.combine(booking.booking_date, booking.end_time)
            if booking_start < end and booking_end > start:
                result.append(Reservation(
                    room_id=booking.room_id, start=booking_start, end=booking_end,
                    equipment_id=None, quantity=max(1, booking.attendees),
                    label=booking.purpose,
                ))
        return result
