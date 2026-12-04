
from datetime import date, datetime, time

from flask import (
    render_template, request, redirect, url_for,
    session, flash, abort
)

from app.models import (
    db, Booking, Room, Membership, OrganizationModule
)
from app.auth.routes import login_required
from app.bookings import bookings_bp


MANAGER_ROLES = ("authority", "org_admin")
REQUESTER_ROLES = ("student", "society_rep")


def current_membership():
    """Return the active user's membership in the selected organisation."""
    user_id = session.get("user_id")
    org_id = session.get("organization_id")
    membership_id = session.get("membership_id")

    if not user_id or not org_id or not membership_id:
        return None

    membership = Membership.query.filter_by(
        user_id=user_id,
        organization_id=org_id,
        membership_id=membership_id
    ).first()

    if not membership or not membership.organization.is_active:
        return None

    return membership


def booking_module_enabled(org_id):
    module = OrganizationModule.query.filter_by(
        organization_id=org_id,
        module_key="room_booking",
        is_enabled=True
    ).first()
    return module is not None


def has_conflict(org_id, room_id, booking_date, start_time,
                 end_time, exclude_booking_id=None):
    """Check overlapping pending or approved bookings."""
    query = Booking.query.filter(
        Booking.organization_id == org_id,
        Booking.room_id == room_id,
        Booking.booking_date == booking_date,
        Booking.status.in_(("PENDING", "APPROVED")),
        Booking.start_time < end_time,
        Booking.end_time > start_time
    )

    if exclude_booking_id is not None:
        query = query.filter(
            Booking.booking_id != exclude_booking_id
        )

    return query.first() is not None


@bookings_bp.route("/")
@login_required
def index():
    membership = current_membership()

    if membership is None:
        session.pop("organization_id", None)
        session.pop("membership_id", None)
        flash("Please select an active organisation.", "warning")
        return redirect(url_for("auth.select_organization"))

    org_id = membership.organization_id

    if not booking_module_enabled(org_id):
        flash("Room Booking is not enabled for this organisation.", "warning")
        return redirect(url_for("auth.dashboard"))

    query = Booking.query.filter_by(organization_id=org_id)

    if membership.role not in MANAGER_ROLES:
        query = query.filter_by(membership_id=membership.membership_id)

    bookings = query.order_by(
        Booking.booking_date.desc(),
        Booking.start_time.desc()
    ).all()

    rooms = Room.query.filter_by(
        organization_id=org_id,
        is_active=True,
        maintenance_status="available"
    ).order_by(Room.room_name).all()

    return render_template(
        "bookings/list.html",
        bookings=bookings,
        rooms=rooms,
        membership=membership,
        today=date.today()
    )


@bookings_bp.route("/new", methods=["GET", "POST"])
@login_required
def create():
    membership = current_membership()

    if membership is None:
        flash("Please select an active organisation.", "warning")
        return redirect(url_for("auth.select_organization"))

    if membership.role not in REQUESTER_ROLES:
        abort(403)

    org_id = membership.organization_id

    if not booking_module_enabled(org_id):
        flash("Room Booking is not enabled for this organisation.", "warning")
        return redirect(url_for("auth.dashboard"))

    rooms = Room.query.filter_by(
        organization_id=org_id,
        is_active=True,
        maintenance_status="available"
    ).order_by(Room.room_name).all()

    if request.method == "POST":
        room_id = request.form.get("room_id", type=int)
        booking_date_text = request.form.get("booking_date", "").strip()
        start_text = request.form.get("start_time", "").strip()
        end_text = request.form.get("end_time", "").strip()
        purpose = request.form.get("purpose", "").strip()
        attendees = request.form.get("attendees", type=int)

        if not all([
            room_id, booking_date_text, start_text,
            end_text, purpose, attendees
        ]):
            flash("Please complete all booking fields.", "error")
            return render_template(
                "bookings/request.html", rooms=rooms
            ), 400

        if len(purpose) > 300 or attendees < 1:
            flash("Please check the purpose and attendee count.", "error")
            return render_template(
                "bookings/request.html", rooms=rooms
            ), 400

        try:
            booking_date = date.fromisoformat(booking_date_text)
            start_time = time.fromisoformat(start_text)
            end_time = time.fromisoformat(end_text)
        except ValueError:
            flash("Please enter a valid date and time.", "error")
            return render_template(
                "bookings/request.html", rooms=rooms
            ), 400

        if booking_date < date.today():
            flash("You cannot book a room for a past date.", "error")
            return render_template(
                "bookings/request.html", rooms=rooms
            ), 400

        if start_time >= end_time:
            flash("End time must be later than start time.", "error")
            return render_template(
                "bookings/request.html", rooms=rooms
            ), 400

        room = Room.query.filter_by(
            organization_id=org_id,
            room_id=room_id,
            is_active=True,
            maintenance_status="available"
        ).first()

        if room is None:
            flash("That room is unavailable. Please choose another.", "error")
            return redirect(url_for("bookings.create"))

        if attendees > room.capacity:
            flash(
                f"This room can accommodate only {room.capacity} people.",
                "error"
            )
            return render_template(
                "bookings/request.html", rooms=rooms
            ), 400

        if has_conflict(
            org_id, room_id, booking_date, start_time, end_time
        ):
            flash(
                "This room already has a pending or approved booking "
                "during that time. Please choose another slot.",
                "error"
            )
            return render_template(
                "bookings/request.html", rooms=rooms
            ), 409

        booking = Booking(
            organization_id=org_id,
            room_id=room_id,
            membership_id=membership.membership_id,
            booking_date=booking_date,
            start_time=start_time,
            end_time=end_time,
            purpose=purpose,
            attendees=attendees,
            status="PENDING"
        )

        try:
            db.session.add(booking)
            db.session.commit()
            flash("Room booking request submitted successfully.", "success")
            return redirect(url_for("bookings.index"))
        except Exception:
            db.session.rollback()
            flash("Unable to submit the booking. Please try again.", "error")

    return render_template("bookings/request.html", rooms=rooms)


@bookings_bp.route("/<int:booking_id>/decision", methods=["POST"])
@login_required
def decision(booking_id):
    membership = current_membership()

    if membership is None:
        abort(403)

    if membership.role not in MANAGER_ROLES:
        abort(403)

    org_id = membership.organization_id

    if not booking_module_enabled(org_id):
        abort(403)

    booking = Booking.query.filter_by(
        booking_id=booking_id,
        organization_id=org_id
    ).first_or_404()

    if booking.status != "PENDING":
        flash("Only pending bookings can be reviewed.", "warning")
        return redirect(url_for("bookings.index"))

    action = request.form.get("action", "").upper()
    reason = request.form.get("rejection_reason", "").strip()

    if action == "APPROVE":
        room = Room.query.filter_by(
            room_id=booking.room_id,
            organization_id=org_id,
            is_active=True,
            maintenance_status="available"
        ).first()

        if room is None:
            flash("This room is no longer available.", "error")
            return redirect(url_for("bookings.index"))

        if has_conflict(
            org_id,
            booking.room_id,
            booking.booking_date,
            booking.start_time,
            booking.end_time,
            exclude_booking_id=booking.booking_id
        ):
            flash(
                "Another booking conflicts with this request. "
                "It cannot be approved.",
                "error"
            )
            return redirect(url_for("bookings.index"))

        booking.status = "APPROVED"
        booking.rejection_reason = None
        message = "Booking approved successfully."

    elif action == "REJECT":
        if not reason:
            flash("Please provide a reason for rejection.", "error")
            return redirect(url_for("bookings.index"))

        if len(reason) > 300:
            flash("The rejection reason is too long.", "error")
            return redirect(url_for("bookings.index"))

        booking.status = "REJECTED"
        booking.rejection_reason = reason
        message = "Booking rejected."

    else:
        abort(400)

    booking.reviewed_by_membership_id = membership.membership_id

    try:
        db.session.commit()
        flash(message, "success")
    except Exception:
        db.session.rollback()
        flash("Unable to update the booking.", "error")

    return redirect(url_for("bookings.index"))


@bookings_bp.route("/<int:booking_id>/cancel", methods=["POST"])
@login_required
def cancel(booking_id):
    membership = current_membership()

    if membership is None:
        abort(403)

    booking = Booking.query.filter_by(
        booking_id=booking_id,
        organization_id=membership.organization_id
    ).first_or_404()

    if (
        booking.membership_id != membership.membership_id
        or booking.status not in ("PENDING", "APPROVED")
    ):
        abort(403)

    booking.status = "CANCELLED"

    try:
        db.session.commit()
        flash("Booking cancelled successfully.", "success")
    except Exception:
        db.session.rollback()
        flash("Unable to cancel the booking.", "error")

    return redirect(url_for("bookings.index"))
