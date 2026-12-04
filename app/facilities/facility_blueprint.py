"""
facility_blueprint.py
The "Facilities" tab of the Smart Campus Portal (Flask pages for facility_management.py).

It is a Flask *Blueprint*: a self-contained group of pages that plugs into any Flask app
with ONE line, without touching that app's other pages:

    from facility_blueprint import create_facilities_blueprint
    app.register_blueprint(create_facilities_blueprint(
        facility_service,                       # a FacilityService
        user_loader=current_user,               # function returning the logged-in user or None
        parent_template="base.html",            # the main app's layout (default: own layout)
        login_url="/login", logout_url="/logout"))

Everything lives under /facilities, its CSS classes all start with "fac-", and its template
names are all inside templates/facilities/ - so nothing can clash with other tabs.
"""

from __future__ import annotations

from datetime import date, datetime
from functools import wraps
from secrets import compare_digest, token_urlsafe
from typing import Any, Callable, Optional, Sequence, Tuple

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from .facility_management import (FacilityError, FacilityNotFoundError, FacilityService,
                                 FacilityValidationError, UserLike)


def _parse_date(value: str) -> Optional[date]:
    value = (value or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise FacilityValidationError("Please enter a valid date.") from None


def facility_csrf_token() -> str:
    """Create a form token tied to the signed Flask session."""
    if "_facility_csrf" not in session:
        session["_facility_csrf"] = token_urlsafe(32)
    return session["_facility_csrf"]


def check_facility_csrf() -> None:
    token = session.get("_facility_csrf")
    supplied = request.form.get("facility_csrf", "")
    if not token or not compare_digest(token.encode(), supplied.encode()):
        abort(400, description="This form has expired. Reopen the Facilities page and try again.")


def _safe_next(default: str) -> str:
    """Allow a redirect only to the Facilities pages that submit these forms."""
    target = request.form.get("next", "")
    if any(ord(char) < 32 or ord(char) == 127 for char in target):
        return default
    path, _, _ = target.partition("?")
    room_prefix = url_for("facilities.index") + "rooms/"
    room_id = path.removeprefix(room_prefix)
    if (path in {url_for("facilities.rooms"), url_for("facilities.equipment"),
                 url_for("facilities.maintenance")}
            or (path.startswith(room_prefix) and room_id.isascii() and room_id.isdigit())):
        return target
    return default


def create_facilities_blueprint(
        service: FacilityService,
        user_loader: Callable[[], Optional[UserLike]],
        *,
        parent_template: str = "facilities/standalone_base.html",
        login_url: str = "/login",
        logout_url: Optional[str] = "/logout",
        demo: bool = False,
        extra_tabs: Sequence[Tuple[str, str]] = ()) -> Blueprint:
    """extra_tabs: [("Night Permissions", "/student"), ...] shown beside Facilities in the standalone layout."""

    bp = Blueprint("facilities", __name__, template_folder="templates",
                   static_folder="static", static_url_path="/assets", url_prefix="/facilities")

    # ------------------------------ plumbing ------------------------------
    def need_user() -> UserLike:
        user = user_loader()
        if user is None:
            abort(401)
        return user

    @bp.before_request
    def require_login() -> Any:
        if request.endpoint == "facilities.static":
            return None
        if user_loader() is None:
            return redirect(login_url)
        if request.method == "POST":
            check_facility_csrf()
        return None

    @bp.context_processor
    def inject() -> dict:
        user = user_loader()
        return {"parent_template": parent_template, "college": service.config.college_name,
                "can_manage": bool(user and service.can_manage(user)), "fac_user": user,
                "portal_tabs": extra_tabs, "logout_url": logout_url, "facility_demo": demo,
                "facility_csrf_token": facility_csrf_token,
                "open_issues": service.overview()["open_issues"]}

    @bp.app_template_filter("fac_dt")
    def fac_dt(value: Optional[datetime]) -> str:
        return value.strftime("%d %b, %I:%M %p").lstrip("0") if value else "-"

    @bp.app_template_filter("fac_time")
    def fac_time(value: Optional[datetime]) -> str:
        return value.strftime("%I:%M %p").lstrip("0") if value else "-"

    @bp.app_template_filter("fac_date")
    def fac_date(value: Optional[date]) -> str:
        return value.strftime("%d %b %Y") if value else "-"

    def manager_only(view: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            user = need_user()
            if not service.can_manage(user):
                flash("Only facility managers can do that.", "error")
                return redirect(url_for("facilities.rooms"))
            return view(user, *args, **kwargs)
        return wrapper

    def attempt(action: Callable[[], Any], success: str) -> bool:
        try:
            action()
            flash(success, "ok")
            return True
        except FacilityError as e:
            flash(str(e), "error")
            return False

    # ------------------------------ read-only pages (everyone) ------------------------------
    @bp.route("/")
    def index() -> Any:
        return redirect(url_for("facilities.rooms"))

    @bp.route("/rooms")
    def rooms() -> Any:
        filters = {k: request.args.get(k, "").strip()
                   for k in ("q", "building", "room_type", "min_capacity", "status", "equipment")}
        free_now = request.args.get("free_now") == "1"

        def search(min_capacity: str) -> list:
            return service.search_rooms(
                q=filters["q"], building=filters["building"], room_type=filters["room_type"],
                min_capacity=min_capacity, status=filters["status"], equipment=filters["equipment"],
                free_now=free_now)

        try:
            found = search(filters["min_capacity"])
        except FacilityError as e:                     # e.g. "abc" typed as the seat count
            flash(str(e), "error")
            filters["min_capacity"] = ""
            found = search("")
        return render_template("facilities/rooms.html", rooms=found, stats=service.overview(),
                               options=service.filter_options(), filters=filters, free_now=free_now)

    @bp.route("/rooms/<int:room_id>")
    def room_detail(room_id: int) -> Any:
        try:
            room = service.room_detail(room_id)
        except FacilityNotFoundError:
            abort(404)
        return render_template("facilities/room_detail.html", room=room,
                               categories=service.filter_options()["categories"],
                               targets=service.report_targets())

    @bp.route("/equipment")
    def equipment() -> Any:
        q, category = request.args.get("q", ""), request.args.get("category", "")
        attention = request.args.get("attention") == "1"
        items = service.equipment_inventory(q, category, attention)
        return render_template("facilities/equipment.html", items=items, stats=service.overview(),
                               options=service.filter_options(), rooms=service.search_rooms(include_inactive=True),
                               filters={"q": q, "category": category}, attention=attention)

    @bp.route("/maintenance")
    def maintenance() -> Any:
        status = request.args.get("status", "open").lower()
        if status not in ("open", "closed", "all"):
            status = "open"
        priority = request.args.get("priority", "")
        return render_template("facilities/maintenance.html",
                               tickets=service.maintenance_board(status, priority),
                               targets=service.report_targets(), status=status, priority=priority)

    # ------------------------------ anyone can report a problem ------------------------------
    @bp.route("/maintenance/report", methods=["POST"])
    def report_issue() -> Any:
        user, f = need_user(), request.form
        kind, _, ident = f.get("target", "").partition(":")
        if kind not in ("room", "eq") or not (ident.isascii() and ident.isdigit() and len(ident) <= 19):
            flash("Choose the room or equipment that has the problem.", "error")
            return redirect(_safe_next(url_for("facilities.maintenance")))
        room_id = int(ident) if kind == "room" else None
        equipment_id = int(ident) if kind == "eq" else None
        attempt(lambda: service.report_issue(
            user, f.get("title", ""), f.get("description", ""), f.get("priority", "MEDIUM"),
            room_id=room_id, equipment_id=equipment_id, units_affected=f.get("units", "1") or "1",
            blocks_room=f.get("blocks_room") == "1", expected_fix=_parse_date(f.get("expected_fix", ""))),
            "Thanks - your report was sent to the facilities team." if not service.can_manage(user)
            else "Issue logged and marked in progress.")
        return redirect(_safe_next(url_for("facilities.maintenance")))

    # ------------------------------ manager actions ------------------------------
    @bp.route("/rooms/new", methods=["GET", "POST"])
    @manager_only
    def room_new(user: UserLike) -> Any:
        if request.method == "POST":
            f = request.form
            if attempt(lambda: service.add_room(
                    user, f.get("name", ""), f.get("building", ""), f.get("floor", "0"),
                    f.get("room_type", ""), f.get("capacity", ""), f.get("features", ""),
                    f.get("description", "")), "Room added."):
                return redirect(url_for("facilities.rooms"))
        return render_template("facilities/room_form.html", room=None, form=request.form,
                               options=service.filter_options())

    @bp.route("/rooms/<int:room_id>/edit", methods=["GET", "POST"])
    @manager_only
    def room_edit(user: UserLike, room_id: int) -> Any:
        try:
            room = service.room_detail(room_id)
        except FacilityNotFoundError:
            abort(404)
        if request.method == "POST":
            f = request.form
            if attempt(lambda: service.update_room(
                    user, room_id, f.get("name", ""), f.get("building", ""), f.get("floor", "0"),
                    f.get("room_type", ""), f.get("capacity", ""), f.get("features", ""),
                    f.get("description", "")), "Room updated."):
                return redirect(url_for("facilities.room_detail", room_id=room_id))
        return render_template("facilities/room_form.html", room=room, form=request.form,
                               options=service.filter_options())

    @bp.route("/rooms/<int:room_id>/active", methods=["POST"])
    @manager_only
    def room_active(user: UserLike, room_id: int) -> Any:
        turn_on = request.form.get("active") == "1"
        attempt(lambda: service.set_room_active(user, room_id, turn_on,
                                                force=request.form.get("force") == "1"),
                "Room switched on." if turn_on else "Room switched off.")
        return redirect(url_for("facilities.room_detail", room_id=room_id))

    @bp.route("/equipment/add", methods=["POST"])
    @manager_only
    def equipment_add(user: UserLike) -> Any:
        f = request.form
        location = f.get("room_id", "")
        if location and not (location.isascii() and location.isdigit() and len(location) <= 19):
            flash("Choose a listed room or the shared pool.", "error")
            return redirect(_safe_next(url_for("facilities.equipment")))
        room_id = int(location) if location else None
        attempt(lambda: service.add_equipment(user, f.get("name", ""), f.get("category", ""),
                                              f.get("quantity", ""), room_id, f.get("notes", "")),
                "Equipment added.")
        return redirect(_safe_next(url_for("facilities.equipment")))

    @bp.route("/equipment/<int:equipment_id>/update", methods=["POST"])
    @manager_only
    def equipment_update(user: UserLike, equipment_id: int) -> Any:
        attempt(lambda: service.update_equipment(user, equipment_id,
                                                 total_quantity=request.form.get("quantity", "")),
                "Quantity updated.")
        return redirect(_safe_next(url_for("facilities.equipment")))

    @bp.route("/equipment/<int:equipment_id>/delete", methods=["POST"])
    @manager_only
    def equipment_delete(user: UserLike, equipment_id: int) -> Any:
        attempt(lambda: service.remove_equipment(user, equipment_id), "Equipment removed.")
        return redirect(_safe_next(url_for("facilities.equipment")))

    @bp.route("/maintenance/<int:ticket_id>/accept", methods=["POST"])
    @manager_only
    def ticket_accept(user: UserLike, ticket_id: int) -> Any:
        f = request.form
        attempt(lambda: service.accept_ticket(user, ticket_id, f.get("blocks_room") == "1",
                                              _parse_date(f.get("expected_fix", ""))),
                "Ticket accepted - it now affects availability.")
        return redirect(_safe_next(url_for("facilities.maintenance")))

    @bp.route("/maintenance/<int:ticket_id>/dismiss", methods=["POST"])
    @manager_only
    def ticket_dismiss(user: UserLike, ticket_id: int) -> Any:
        attempt(lambda: service.dismiss_ticket(user, ticket_id, request.form.get("note", "")),
                "Ticket dismissed.")
        return redirect(_safe_next(url_for("facilities.maintenance")))

    @bp.route("/maintenance/<int:ticket_id>/resolve", methods=["POST"])
    @manager_only
    def ticket_resolve(user: UserLike, ticket_id: int) -> Any:
        attempt(lambda: service.resolve_ticket(user, ticket_id, request.form.get("note", "")),
                "Marked as resolved.")
        return redirect(_safe_next(url_for("facilities.maintenance")))

    return bp
