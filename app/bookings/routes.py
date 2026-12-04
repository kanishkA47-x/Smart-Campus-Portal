"""Room booking routes for the main portal."""

import hashlib
import json
from datetime import date, datetime, time, timedelta
from secrets import compare_digest, token_urlsafe

from flask import abort, current_app, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth.routes import login_required
from app.bookings import bookings_bp
from app.bookings.availability import (
    bookable_rooms, campus_now, campus_room_availability, find_alternatives, has_conflict,
)
from app.models import Booking, Membership, OrganizationModule, Room, db

MANAGER_ROLES = ("authority", "org_admin")
REQUESTER_ROLES = ("student", "society_rep")
SLOT_FIELDS = ("room_id", "booking_date", "start_time", "end_time")


@bookings_bp.before_request
@login_required
def load_membership():
    membership = Membership.query.filter_by(
        user_id=session.get("user_id"),
        organization_id=session.get("organization_id"),
        membership_id=session.get("membership_id"),
    ).first()
    if membership is None or not membership.organization.is_active:
        session.pop("organization_id", None)
        session.pop("membership_id", None)
        flash("Please select an active organisation.", "warning")
        return redirect(url_for("auth.select_organization"))

    if request.endpoint != "bookings.cancel" and not OrganizationModule.query.filter_by(
        organization_id=membership.organization_id, module_key="room_booking", is_enabled=True,
    ).first():
        flash("Room Booking is not enabled for this organisation.", "warning")
        return redirect(url_for("auth.dashboard"))

    if request.method == "POST":
        key = session.get("booking_csrf", "")
        sent = request.form.get("booking_csrf", "")
        if not key or not compare_digest(key.encode(), sent.encode()):
            abort(400, description="Reload Room Booking before submitting this form.")

    g.booking_membership = membership
    g.booking_org_id = membership.organization_id
    g.booking_membership_id = membership.membership_id
    g.booking_role = membership.role


@bookings_bp.context_processor
def booking_context():
    if "booking_csrf" not in session:
        session["booking_csrf"] = token_urlsafe(32)
    return {"booking_csrf": session["booking_csrf"], "booking_revision": booking_revision,
            "can_edit_booking": can_edit_booking,
            "booking_manager": g.booking_role in MANAGER_ROLES,
            "booking_requester": g.booking_role in REQUESTER_ROLES}


@bookings_bp.errorhandler(SQLAlchemyError)
def database_error(error):
    db.session.rollback()
    current_app.logger.exception("Could not complete a Room Booking operation")
    flash("Room Booking could not complete the last operation. Please try again.", "error")
    return redirect(url_for("auth.dashboard"))


def begin_write():
    # Authorisation already read from the session. Start the write transaction before
    # reading booking/room state, so two submissions or approvals cannot race in SQLite.
    db.session.rollback()
    db.session.execute(text("BEGIN IMMEDIATE"))


def find_booking(booking_id):
    return Booking.query.filter_by(
        organization_id=g.booking_org_id, booking_id=booking_id,
    ).first_or_404()


def booking_revision(booking):
    fields = (booking.status, booking.room_id, booking.booking_date, booking.start_time,
              booking.end_time, booking.attendees, booking.purpose, booking.rejection_reason)
    return hashlib.sha256(repr(fields).encode()).hexdigest()


def can_edit_booking(booking):
    if datetime.combine(booking.booking_date, booking.start_time) <= campus_now():
        return False
    if g.booking_role in MANAGER_ROLES:
        return booking.status in ("PENDING", "APPROVED")
    return (booking.status == "PENDING" and booking.membership_id == g.booking_membership_id
            and g.booking_role in REQUESTER_ROLES)


def check_revision(booking):
    return request.form.get("revision") == booking_revision(booking)


def parse_time_window(form):
    try:
        attendees = int(form.get("attendees", ""))
        day = date.fromisoformat(form.get("booking_date", ""))
        start = time.fromisoformat(form.get("start_time", ""))
        end = time.fromisoformat(form.get("end_time", ""))
    except ValueError:
        raise ValueError("Choose a date, valid time range and attendee count.") from None
    if attendees < 1 or start.tzinfo or end.tzinfo:
        raise ValueError("Enter a positive attendee count and local campus times.")
    if start >= end:
        raise ValueError("End time must be later than start time on the same day.")
    if datetime.combine(day, start) <= campus_now():
        raise ValueError("Choose a start time in the future. Times are in IST.")
    return day, start, end, attendees


def parse_slot(form):
    room_id = parse_room_number(form.get("room_id", ""))
    if room_id is None:
        raise ValueError("Choose a campus room.")
    return room_id, *parse_time_window(form)


def parse_room_number(value):
    try:
        number = int(value)
    except ValueError:
        return None
    return number if 0 < number < 2**63 else None


def slot_issue(room_id, day, start, end, attendees, exclude_id=None):
    room = bookable_rooms(g.booking_org_id).filter_by(room_id=room_id).first()
    if room is None:
        return "This room is unavailable. Choose another room."
    if attendees > room.capacity:
        return f"{room.room_name} seats up to {room.capacity} people."
    if has_conflict(g.booking_org_id, room_id, day, start, end, exclude_id):
        return "A pending or approved request already holds this room during that time."
    return ""


def booking_form(booking):
    if booking is None:
        return {}
    return {
        "room_id": str(booking.room_id), "booking_date": booking.booking_date.isoformat(),
        "start_time": booking.start_time.isoformat(), "end_time": booking.end_time.isoformat(),
        "attendees": str(booking.attendees), "purpose": booking.purpose,
    }


def render_request(form, booking=None, *, error="", notice="", alternatives=None, status=200):
    rooms = bookable_rooms(g.booking_org_id).order_by(Room.building, Room.room_name).all()
    return render_template(
        "bookings/request.html", rooms=rooms, today=campus_now().date(), form=form,
        booking=booking, error=error, notice=notice, alternatives=alternatives,
    ), status


def proposed_slot():
    try:
        choice = json.loads(request.form["use_alternative"])
    except (ValueError, RecursionError):
        abort(400)
    if (not isinstance(choice, dict) or set(choice) != set(SLOT_FIELDS)
            or any(not isinstance(value, str) for value in choice.values())):
        abort(400)
    return choice


@bookings_bp.get("/")
def index():
    today = campus_now().date()
    defaults = {"booking_date": (today + timedelta(days=1)).isoformat(),
                "start_time": "10:00", "end_time": "11:30", "attendees": "20"}
    form = {field: request.args.get(field, value) for field, value in defaults.items()}
    preferred_id = parse_room_number(request.args.get("room_id", ""))
    rooms, error, alternatives, preferred = [], "", None, None
    try:
        day, start, end, attendees = parse_time_window(form)
    except ValueError as exc:
        error = str(exc)
    else:
        rooms = campus_room_availability(g.booking_org_id, day, start, end, attendees)
        preferred = next((room for room, reason in rooms if reason and room.room_id == preferred_id), None)
        if preferred is not None or (rooms and all(reason for _, reason in rooms)):
            alternatives = find_alternatives(
                g.booking_org_id, preferred.room_id if preferred is not None else None,
                day, start, end, attendees,
            )
    return render_template(
        "bookings/availability.html", form=form, today=today, rooms=rooms, error=error,
        preferred=preferred, alternatives=alternatives,
        available_count=sum(not reason for _, reason in rooms),
    )


@bookings_bp.get("/requests")
def requests_list():
    query = Booking.query.filter_by(organization_id=g.booking_org_id)
    if g.booking_role not in MANAGER_ROLES:
        query = query.filter_by(membership_id=g.booking_membership_id)
    statuses = ("PENDING", "APPROVED", "REJECTED", "CANCELLED")
    selected = request.args.get("status", "").upper()
    if selected in statuses:
        query = query.filter_by(status=selected)
    bookings = query.order_by(Booking.booking_date.desc(), Booking.start_time.desc()).all()
    rooms = {room.room_id: room for room in Room.query.filter_by(organization_id=g.booking_org_id)}
    return render_template("bookings/list.html", bookings=bookings, rooms=rooms,
                           selected_status=selected, statuses=statuses,
                           membership=g.booking_membership)


@bookings_bp.route("/new", methods=["GET", "POST"])
def create():
    if g.booking_role not in REQUESTER_ROLES:
        abort(403)
    return edit_request()


@bookings_bp.route("/<int:booking_id>/edit", methods=["GET", "POST"])
def edit(booking_id):
    return edit_request(booking_id)


def edit_request(booking_id=None):
    submitted = request.method == "POST"
    form = request.form.to_dict() if submitted else {}
    writing = submitted and "check_slot" not in form and "use_alternative" not in form
    if writing:
        begin_write()

    booking = find_booking(booking_id) if booking_id is not None else None
    if booking is not None and not can_edit_booking(booking):
        abort(403)
    if not submitted:
        form = booking_form(booking)
        if booking is None:
            for field in (*SLOT_FIELDS, "attendees"):
                if field in request.args:
                    form[field] = request.args[field]
        return render_request(form, booking)
    if booking is not None and not check_revision(booking):
        return render_request(booking_form(booking), booking,
                              error="This request changed. Review the current details before editing again.",
                              status=409)

    if "use_alternative" in form:
        form.update(proposed_slot())
        return render_request(form, booking, notice="Alternative selected. Review the draft before saving.")

    try:
        slot = parse_slot(form)
        purpose = form.get("purpose", "").strip()
        if writing and not 1 <= len(purpose) <= 300:
            raise ValueError("Enter a purpose or special requirements within 300 characters.")
    except ValueError as err:
        if writing:
            db.session.rollback()
        return render_request(form, booking, error=str(err), status=400)

    problem = slot_issue(*slot, exclude_id=booking_id)
    if problem:
        if writing:
            db.session.rollback()
        alternatives = find_alternatives(g.booking_org_id, *slot, exclude_booking_id=booking_id)
        return render_request(form, booking, error=problem, alternatives=alternatives, status=409)
    if not writing:
        return render_request(form, booking, notice="This room is available for the selected slot.")

    room_id, day, start, end, attendees = slot
    if booking is None:
        booking = Booking(organization_id=g.booking_org_id, membership_id=g.booking_membership_id,
                          status="PENDING")
        db.session.add(booking)
        message = "Room booking request submitted successfully."
    else:
        message = "Booking request updated."
    booking.room_id, booking.booking_date = room_id, day
    booking.start_time, booking.end_time = start, end
    booking.purpose, booking.attendees = purpose, attendees
    db.session.commit()
    flash(message, "success")
    return redirect(url_for("bookings.requests_list"), code=303)


@bookings_bp.post("/<int:booking_id>/decision")
def decision(booking_id):
    if g.booking_role not in MANAGER_ROLES:
        abort(403)
    action = request.form.get("action", "").upper()
    reason = request.form.get("rejection_reason", "").strip()
    if action not in ("APPROVE", "REJECT"):
        abort(400)
    if action == "REJECT" and not 1 <= len(reason) <= 300:
        flash("Enter a rejection reason of up to 300 characters.", "error")
        return redirect(url_for("bookings.requests_list"), code=303)

    begin_write()
    booking = find_booking(booking_id)
    if booking.status != "PENDING" or not check_revision(booking):
        db.session.rollback()
        flash("This booking has changed. Review the current request first.", "warning")
        return redirect(url_for("bookings.requests_list"), code=303)
    if action == "APPROVE":
        form = booking_form(booking)
        try:
            slot = parse_slot(form)
        except ValueError as err:
            db.session.rollback()
            flash(str(err), "error")
            return redirect(url_for("bookings.requests_list"), code=303)
        problem = slot_issue(*slot, exclude_id=booking_id)
        if problem:
            db.session.rollback()
            return render_request(
                form, booking, error=problem,
                alternatives=find_alternatives(g.booking_org_id, *slot, exclude_booking_id=booking_id),
                status=409,
            )
        booking.status, booking.rejection_reason = "APPROVED", None
        message = "Booking approved successfully."
    else:
        booking.status, booking.rejection_reason = "REJECTED", reason
        message = "Booking rejected."

    booking.reviewed_by_membership_id = g.booking_membership_id
    db.session.commit()
    flash(message, "success")
    return redirect(url_for("bookings.requests_list"), code=303)


@bookings_bp.post("/<int:booking_id>/cancel")
def cancel(booking_id):
    begin_write()
    booking = find_booking(booking_id)
    if (booking.membership_id != g.booking_membership_id
            or booking.status not in ("PENDING", "APPROVED")):
        abort(403)
    if not check_revision(booking):
        db.session.rollback()
        flash("This booking has changed. Review the current request first.", "warning")
        return redirect(url_for("bookings.requests_list"), code=303)
    booking.status = "CANCELLED"
    db.session.commit()
    flash("Booking cancelled successfully.", "success")
    return redirect(url_for("bookings.requests_list"), code=303)
