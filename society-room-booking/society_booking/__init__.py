"""Flask entry point for the Society Room Booking tab."""

import json
import re
import sqlite3
from collections.abc import Callable
from datetime import timedelta
from secrets import compare_digest, token_urlsafe

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for

from .clashes import find_alternatives
from .models import (Actor, BookingError, BookingForbidden, BookingMissing,
                     InvalidRequest, SlotUnavailable, Status)
from .service import BookingService


def form_token() -> str:
    if "_society_booking_csrf" not in session:
        session["_society_booking_csrf"] = token_urlsafe(32)
    return session["_society_booking_csrf"]


def check_form_token() -> None:
    token = session.get("_society_booking_csrf", "")
    sent = request.form.get("booking_csrf", "")
    if not token or not compare_digest(token.encode(), sent.encode()):
        abort(400, description="This form has expired. Reload the page and try again.")


SLOT_FIELDS = ("room_id", "date", "start", "end")


def _alternative_form(form):
    """Apply a clicked suggestion to the draft. Saving still runs the full validation."""
    try:
        choice = json.loads(form.get("pick_alternative", ""))
    except (ValueError, RecursionError):
        abort(400)
    if not isinstance(choice, dict) or set(choice) != set(SLOT_FIELDS):
        abort(400)
    if any(not isinstance(value, str) for value in choice.values()):
        abort(400)
    return {**form.to_dict(), **choice}


def _version() -> int:
    value = request.form.get("version", "")
    if not re.fullmatch(r"[0-9]{1,18}", value):
        raise InvalidRequest("Reload the request before saving.")
    return int(value)


def create_booking_blueprint(
    service: BookingService,
    user_loader: Callable[[], Actor | None],
    *,
    campus_name: str = "Smart Campus",
    parent_template: str = "society_booking/standalone.html",
    login_url: str = "/login",
    manage_rooms_url: str | None = None,
    demo: bool = False,
) -> Blueprint:
    """Attach the feature to a portal with an existing user session and room catalog."""
    bp = Blueprint("society_booking", __name__, url_prefix="/society-booking",
                   template_folder="templates", static_folder="static", static_url_path="/assets")

    @bp.before_request
    def authorize():
        if request.endpoint == "society_booking.static":
            return None
        g.booking_actor = user_loader()
        if g.booking_actor is None:
            return redirect(login_url, code=303)
        if request.method == "POST":
            check_form_token()
        return None

    @bp.context_processor
    def context():
        return {
            "booking_actor": g.get("booking_actor"), "booking_parent": parent_template,
            "booking_campus": campus_name, "booking_demo": demo,
            "booking_form_token": form_token, "booking_manage_rooms_url": manage_rooms_url,
            "booking_timezone": service.campus_timezone.key.replace("_", " "),
            "booking_statuses": Status,
        }

    @bp.app_template_filter("booking_local")
    def local_datetime(value):
        return value.astimezone(service.campus_timezone)

    def show(template, **values):
        return render_template(f"society_booking/{template}.html", **values)

    @bp.errorhandler(BookingMissing)
    def missing(error):
        return show("error", heading="Request not found", message=str(error)), 404

    @bp.errorhandler(BookingForbidden)
    def forbidden(error):
        return show("error", heading="Access restricted", message=str(error)), 403

    @bp.errorhandler(sqlite3.OperationalError)
    def database_error(error):
        # A transient database failure leaves the transaction rolled back.
        # Keep database details in server logs.
        current_app.logger.exception("Society booking database unavailable")
        return show("error", heading="Booking temporarily unavailable",
                    message="The booking database could not be reached. Try again shortly."), 503

    def alternatives_for(slot, attendees, room_id, *, ignore_id=0):
        return find_alternatives(service.repository, slot, attendees, room_id,
                                 service.now(), service.campus_timezone, ignore_id=ignore_id)

    def alternatives_for_form(form, *, ignore_id=0):
        try:
            slot = service.slot_from_form(form)
            attendees = service.attendees_from_form(form)
        except InvalidRequest:
            return None
        return alternatives_for(slot, attendees, form.get("room_id", ""), ignore_id=ignore_id)

    @bp.app_template_filter("booking_alternative_fields")
    def alternative_fields(alternative):
        start = local_datetime(alternative.slot.start)
        end = local_datetime(alternative.slot.end)
        return {"room_id": alternative.room.id, "date": start.date().isoformat(),
                "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M")}

    def check_draft(form, *, ignore_id=0):
        try:
            service.check_selection(form, ignore_id=ignore_id)
        except SlotUnavailable as exc:
            return str(exc), "", alternatives_for_form(form, ignore_id=ignore_id)
        except InvalidRequest as exc:
            return str(exc), "", None
        return "", "This room is available for the current draft.", None

    @bp.get("/")
    def index():
        tomorrow = service.now().astimezone(service.campus_timezone).date() + timedelta(days=1)
        defaults = {"date": tomorrow.isoformat(), "start": "10:00", "end": "11:30", "attendees": "20"}
        filters = {name: request.args.get(name, default) for name, default in defaults.items()}
        preferred_id = request.args.get("room_id", "")
        error, rooms, alternatives, preferred_room = "", [], None, None
        try:
            slot = service.slot_from_form(filters)
            attendees = service.attendees_from_form(filters)
            rooms = service.availability(slot, attendees)
            preferred_room = next((room for room, reason in rooms if room.id == preferred_id and reason), None)
            if preferred_room or (rooms and all(reason for _, reason in rooms)):
                alternatives = alternatives_for(slot, attendees, preferred_id)
        except InvalidRequest as exc:
            error = str(exc)
        return show("availability", filters=filters, rooms=rooms, error=error,
                    alternatives=alternatives, preferred_room=preferred_room,
                    preferred_id=preferred_id, available_count=sum(not reason for _, reason in rooms))

    @bp.route("/requests/new", methods=["GET", "POST"])
    def new():
        actor = g.booking_actor
        if not actor.societies:
            raise BookingForbidden("Your portal account needs a society membership to request a room.")
        form = request.form if request.method == "POST" else request.args
        error, notice, alternatives = "", "", None
        if request.method == "POST":
            if "pick_alternative" in form:
                form = _alternative_form(form)
                notice = "Alternative selected. Review your request before submitting."
            elif "check_slot" in form:
                error, notice, alternatives = check_draft(form)
            else:
                try:
                    booking_id = service.submit(actor, form)
                except BookingForbidden:
                    raise
                except SlotUnavailable as exc:
                    error, alternatives = str(exc), alternatives_for_form(form)
                except BookingError as exc:
                    error = str(exc)
                else:
                    flash("Request submitted for review.", "booking-ok")
                    return redirect(url_for(".detail", booking_id=booking_id), code=303)
        with service.repository.transaction() as tx:
            rooms = tx.rooms()
        return show("form", form=form, rooms=rooms, error=error, booking=None,
                    notice=notice, alternatives=alternatives), 422 if error else 200

    @bp.get("/requests")
    def my_requests():
        actor = g.booking_actor
        requests, rooms = service.list_page(actor)
        return show("list", requests=requests, rooms=rooms, review=False, selected_status="")

    @bp.get("/review")
    def review_queue():
        value = request.args.get("status", "pending")
        if value != "all" and value not in {status.value for status in Status}:
            abort(400)
        status = None if value == "all" else Status(value)
        requests, rooms = service.list_page(g.booking_actor, review=True, status=status)
        return show("list", requests=requests, rooms=rooms, review=True, selected_status=value)

    def render_detail(booking_id, *, error="", result=200, decision=None, suggest=False):
        actor = g.booking_actor
        booking, rooms = service.detail(actor, booking_id)
        room = next((item for item in rooms if item.id == booking.details.room_id), None)
        can_edit = service.can_edit(actor, booking)
        alternatives = None
        if suggest and can_edit:
            details = booking.details
            alternatives = alternatives_for(details.slot, details.attendees, details.room_id, ignore_id=booking.id)
        return show("detail", booking=booking, room=room, error=error, decision=decision,
                    can_edit=can_edit, can_cancel=service.can_cancel(actor, booking),
                    alternatives=alternatives), result

    @bp.get("/requests/<int:booking_id>")
    def detail(booking_id: int):
        return render_detail(booking_id)

    @bp.route("/requests/<int:booking_id>/edit", methods=["GET", "POST"])
    def edit(booking_id: int):
        actor = g.booking_actor
        booking, rooms = service.detail(actor, booking_id)
        if not service.can_edit(actor, booking):
            raise BookingForbidden("This request can no longer be edited.")
        details = booking.details
        start = local_datetime(details.slot.start)
        end = local_datetime(details.slot.end)
        form = {"room_id": details.room_id, "attendees": str(details.attendees),
                "date": start.date().isoformat(), "start": start.strftime("%H:%M"),
                "end": end.strftime("%H:%M"), "title": details.title, "notes": details.notes,
                "version": str(booking.version)}
        error, notice, alternatives = "", "", None
        if request.method == "GET" and all(field in request.args for field in SLOT_FIELDS):
            form.update({field: request.args[field] for field in SLOT_FIELDS})
            notice = "Alternative selected. Save changes, then review the updated request."
        if request.method == "POST":
            form = request.form
            if "pick_alternative" in form:
                form = _alternative_form(form)
                notice = "Alternative selected. Review your changes before saving."
            elif "check_slot" in form:
                error, notice, alternatives = check_draft(form, ignore_id=booking_id)
            else:
                try:
                    service.revise(actor, booking_id, _version(), form)
                except (BookingMissing, BookingForbidden):
                    raise
                except SlotUnavailable as exc:
                    error, alternatives = str(exc), alternatives_for_form(form, ignore_id=booking_id)
                except BookingError as exc:
                    error = str(exc)
                else:
                    flash("Request updated.", "booking-ok")
                    return redirect(url_for(".detail", booking_id=booking_id), code=303)
        return show("form", booking=booking, form=form, rooms=rooms, error=error,
                    notice=notice, alternatives=alternatives), 422 if error else 200

    @bp.post("/requests/<int:booking_id>/decision")
    def decide(booking_id: int):
        actor, action = g.booking_actor, request.form.get("action", "")
        try:
            service.decide(actor, booking_id, _version(), action, request.form.get("note", ""))
        except (BookingMissing, BookingForbidden):
            raise
        except BookingError as exc:
            return render_detail(booking_id, error=str(exc), result=422, decision=request.form,
                                 suggest=isinstance(exc, SlotUnavailable))
        flash("Request " + {"approve": "approved", "reject": "rejected", "cancel": "cancelled"}[action] + ".",
              "booking-ok")
        return redirect(url_for(".detail", booking_id=booking_id), code=303)

    return bp
