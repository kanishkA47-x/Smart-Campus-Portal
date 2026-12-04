
from datetime import date

from flask import (
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.models import (
    db,
    Membership,
    FacilityEquipment,
    ItemBooking,
)

from app.item_bookings import item_bookings_bp as bp


MANAGER_ROLES = ("authority", "org_admin")
REQUESTER_ROLES = ("student", "society_rep")
ACTIVE_STATUSES = ("PENDING", "APPROVED")


def current_membership():
    user_id = session.get("user_id")
    org_id = session.get("organization_id")
    membership_id = session.get("membership_id")

    if not user_id or not org_id or not membership_id:
        return None

    membership = Membership.query.filter_by(
        membership_id=membership_id,
        user_id=user_id,
        organization_id=org_id,
    ).first()

    if membership is None or not membership.organization.is_active:
        return None

    return membership


def available_quantity(
    equipment_id,
    org_id,
    start_date,
    return_date,
    exclude_booking_id=None,
):
    equipment = FacilityEquipment.query.filter_by(
        equipment_id=equipment_id,
        organization_id=org_id,
    ).first()

    if equipment is None:
        return 0

    reserved_query = db.session.query(
        db.func.coalesce(db.func.sum(ItemBooking.quantity), 0)
    ).filter(
        ItemBooking.organization_id == org_id,
        ItemBooking.equipment_id == equipment_id,
        ItemBooking.status.in_(ACTIVE_STATUSES),
        ItemBooking.start_date <= return_date,
        ItemBooking.return_date >= start_date,
    )

    if exclude_booking_id is not None:
        reserved_query = reserved_query.filter(
            ItemBooking.item_booking_id != exclude_booking_id
        )

    reserved = reserved_query.scalar() or 0

    return max(0, equipment.total_quantity - reserved)


@bp.route("/", methods=["GET"])
def index():
    membership = current_membership()

    if membership is None:
        return redirect(url_for("auth.login"))

    org_id = membership.organization_id
    is_manager = membership.role in MANAGER_ROLES

    query = ItemBooking.query.filter_by(
        organization_id=org_id
    )

    if not is_manager:
        query = query.filter_by(
            membership_id=membership.membership_id
        )

    bookings = query.order_by(
        ItemBooking.created_at.desc()
    ).all()

    equipment_items = FacilityEquipment.query.filter_by(
        organization_id=org_id
    ).order_by(
        FacilityEquipment.name
    ).all()

    equipment_by_id = {
        item.equipment_id: item
        for item in equipment_items
    }

    return render_template(
        "item_bookings/list.html",
        bookings=bookings,
        equipment_by_id=equipment_by_id,
        equipment_items=equipment_items,
        membership=membership,
        is_manager=is_manager,
        can_request=membership.role in REQUESTER_ROLES,
    )


@bp.route("/new", methods=["GET", "POST"])
def create():
    membership = current_membership()

    if membership is None:
        return redirect(url_for("auth.login"))

    if membership.role not in REQUESTER_ROLES:
        flash(
            "You are not permitted to request equipment.",
            "error",
        )
        return redirect(url_for("item_bookings.index"))

    equipment_items = FacilityEquipment.query.filter_by(
        organization_id=membership.organization_id
    ).order_by(
        FacilityEquipment.name
    ).all()

    if request.method == "POST":
        try:
            equipment_id = int(request.form.get("equipment_id", ""))
            quantity = int(request.form.get("quantity", ""))
            start_date = date.fromisoformat(
                request.form.get("start_date", "")
            )
            return_date = date.fromisoformat(
                request.form.get("return_date", "")
            )
        except (ValueError, TypeError):
            flash(
                "Please enter valid equipment, quantity and dates.",
                "error",
            )
            return redirect(url_for("item_bookings.create"))

        purpose = request.form.get("purpose", "").strip()

        equipment = FacilityEquipment.query.filter_by(
            equipment_id=equipment_id,
            organization_id=membership.organization_id,
        ).first()

        if equipment is None:
            flash("The selected equipment was not found.", "error")
            return redirect(url_for("item_bookings.create"))

        if quantity <= 0:
            flash("Quantity must be greater than zero.", "error")
            return redirect(url_for("item_bookings.create"))

        if start_date < date.today():
            flash("Collection date cannot be in the past.", "error")
            return redirect(url_for("item_bookings.create"))

        if return_date < start_date:
            flash(
                "Return date cannot be before the collection date.",
                "error",
            )
            return redirect(url_for("item_bookings.create"))

        if not purpose or len(purpose) > 300:
            flash(
                "Please enter a purpose of up to 300 characters.",
                "error",
            )
            return redirect(url_for("item_bookings.create"))

        available = available_quantity(
            equipment_id,
            membership.organization_id,
            start_date,
            return_date,
        )

        if quantity > available:
            flash(
                f"Only {available} unit(s) are available for those dates.",
                "error",
            )
            return redirect(url_for("item_bookings.create"))

        booking = ItemBooking(
            organization_id=membership.organization_id,
            equipment_id=equipment_id,
            membership_id=membership.membership_id,
            quantity=quantity,
            start_date=start_date,
            return_date=return_date,
            purpose=purpose,
            status="PENDING",
        )

        db.session.add(booking)
        db.session.commit()

        flash(
            "Your equipment booking request has been submitted.",
            "success",
        )
        return redirect(url_for("item_bookings.index"))

    return render_template(
        "item_bookings/request.html",
        equipment_items=equipment_items,
    )


@bp.route("/<int:booking_id>/decision", methods=["POST"])
def decision(booking_id):
    membership = current_membership()

    if membership is None:
        return redirect(url_for("auth.login"))

    if membership.role not in MANAGER_ROLES:
        flash(
            "You are not authorised to review requests.",
            "error",
        )
        return redirect(url_for("item_bookings.index"))

    booking = ItemBooking.query.filter_by(
        item_booking_id=booking_id,
        organization_id=membership.organization_id,
    ).first_or_404()

    if booking.status != "PENDING":
        flash(
            "This request has already been reviewed.",
            "error",
        )
        return redirect(url_for("item_bookings.index"))

    action = request.form.get("action", "").strip().lower()
    reason = request.form.get("rejection_reason", "").strip()

    if action == "approve":
        available = available_quantity(
            booking.equipment_id,
            membership.organization_id,
            booking.start_date,
            booking.return_date,
            exclude_booking_id=booking.item_booking_id,
        )

        if booking.quantity > available:
            flash(
                f"Cannot approve: only {available} unit(s) remain "
                "available for those dates.",
                "error",
            )
            return redirect(url_for("item_bookings.index"))

        booking.status = "APPROVED"
        booking.rejection_reason = None

    elif action == "reject":
        if not reason:
            flash(
                "Please provide a reason for rejection.",
                "error",
            )
            return redirect(url_for("item_bookings.index"))

        if len(reason) > 300:
            flash(
                "The rejection reason must be 300 characters or fewer.",
                "error",
            )
            return redirect(url_for("item_bookings.index"))

        booking.status = "REJECTED"
        booking.rejection_reason = reason

    else:
        flash("Invalid review action.", "error")
        return redirect(url_for("item_bookings.index"))

    booking.reviewed_by_membership_id = membership.membership_id

    db.session.commit()

    flash(
        "The equipment booking request has been updated.",
        "success",
    )
    return redirect(url_for("item_bookings.index"))


@bp.route("/<int:booking_id>/cancel", methods=["POST"])
def cancel(booking_id):
    membership = current_membership()

    if membership is None:
        return redirect(url_for("auth.login"))

    booking = ItemBooking.query.filter_by(
        item_booking_id=booking_id,
        organization_id=membership.organization_id,
        membership_id=membership.membership_id,
    ).first_or_404()

    if booking.status not in ACTIVE_STATUSES:
        flash(
            "This request cannot be cancelled.",
            "error",
        )
        return redirect(url_for("item_bookings.index"))

    booking.status = "CANCELLED"
    db.session.commit()

    flash("Your equipment booking has been cancelled.", "success")
    return redirect(url_for("item_bookings.index"))
