"""Launch the local Facilities demo with python facility_app.py."""

import os
from secrets import token_hex

from flask import Flask, redirect, render_template, request, session, url_for

from facility_blueprint import (check_facility_csrf, create_facilities_blueprint,
                                facility_csrf_token)
from facility_management import (DemoReservationSource, FacilityConfig, FacilityService,
                                 InMemoryFacilityRepository, ist_now, seed_demo_data)

COLLEGE = FacilityConfig(college_name=os.environ.get("COLLEGE_NAME", "Smart Campus College"))


class DemoUser:
    def __init__(self, user_id: str, name: str, role: str):
        self.user_id = user_id
        self.name = name
        self.role = role


DEMO_USERS = {
    "student": DemoUser("1025250199", "Demo Student", "student"),
    "manager": DemoUser("MGR01", "Facilities Officer", "manager"),
}


def create_app() -> Flask:
    """Set up fictional data and a role picker for local development."""
    app = Flask(__name__)
    app.secret_key = os.environ.get("SECRET_KEY") or token_hex(32)

    repo = InMemoryFacilityRepository()
    seed_demo_data(repo, ist_now())
    service = FacilityService(
        repo, manager_check=lambda user: getattr(user, "role", "") == "manager",
        config=COLLEGE, reservations=DemoReservationSource(repo),
    )

    def current_user():
        return DEMO_USERS.get(session.get("role", ""))

    app.register_blueprint(create_facilities_blueprint(
        service, user_loader=current_user, demo=True,
    ))

    @app.get("/")
    def home():
        return redirect(url_for("facilities.rooms"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            check_facility_csrf()
            role = request.form.get("role")
            if role not in DEMO_USERS:
                return render_template("facilities/demo_login.html", college=COLLEGE.college_name,
                                       csrf_token=facility_csrf_token, invalid_role=True), 400
            session.clear()
            session["role"] = role
            return redirect(url_for("facilities.rooms"))
        return render_template("facilities/demo_login.html", college=COLLEGE.college_name,
                               csrf_token=facility_csrf_token)

    @app.post("/logout")
    def logout():
        check_facility_csrf()
        session.clear()
        return redirect(url_for("login"))

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
