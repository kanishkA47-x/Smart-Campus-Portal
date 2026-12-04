
import os
import sqlite3

from flask import Flask, redirect, url_for, session
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.models import db


@event.listens_for(Engine, "connect")
def enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def create_app(test_config=None):
    app = Flask(__name__)

    app.config["SECRET_KEY"] = os.environ.get(
        "SECRET_KEY", "development-key-change-before-deployment"
    )
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///campus_multi_tenant.db"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["GOOGLE_CLIENT_ID"] = os.environ.get("GOOGLE_CLIENT_ID")
    app.config.from_mapping(
        PORTAL_PUBLIC_URL=os.environ.get("PORTAL_PUBLIC_URL", ""),
        SMTP_HOST=os.environ.get("SMTP_HOST", ""),
        SMTP_PORT=os.environ.get("SMTP_PORT", "587"),
        SMTP_SECURITY=os.environ.get("SMTP_SECURITY", "starttls"),
        SMTP_USERNAME=os.environ.get("SMTP_USERNAME", ""),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD", ""),
        SMTP_FROM=os.environ.get("SMTP_FROM", ""),
    )

    if test_config is not None:
        app.config.update(test_config)

    db.init_app(app)

    # Authentication
    from app.auth import auth_bp
    from app.auth import password_reset, routes as auth_routes
    app.register_blueprint(auth_bp)

    # Organisation management
    from app.organizations import organizations_bp
    from app.organizations import routes as organization_routes
    app.register_blueprint(organizations_bp)

    # Room booking
    from app.bookings import bookings_bp
    app.register_blueprint(bookings_bp)

    # Item booking
    from app.item_bookings import item_bookings_bp
    app.register_blueprint(item_bookings_bp)

    @app.context_processor
    def inject_google_client_id():
        return {
            "google_client_id": app.config.get("GOOGLE_CLIENT_ID")
        }

    from app.models import User, Membership

    # Facilities
    from app.facilities.repository import (
        SQLAlchemyFacilityRepository,
        SQLAlchemyReservationSource,
    )
    from app.facilities.facility_management import FacilityService
    from app.facilities.facility_blueprint import (
        create_facilities_blueprint,
    )

    def current_facilities_user():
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

        return User.query.filter_by(user_id=user_id).first()

    def can_manage_facilities(user):
        if user is None:
            return False

        membership = Membership.query.filter_by(
            user_id=user.user_id,
            organization_id=session.get("organization_id"),
            membership_id=session.get("membership_id"),
        ).first()

        return bool(
            membership
            and membership.role in ("authority", "org_admin")
            and membership.organization.is_active
        )

    facility_service = FacilityService(
        repo=SQLAlchemyFacilityRepository(),
        manager_check=can_manage_facilities,
        reservations=SQLAlchemyReservationSource(),
    )

    app.register_blueprint(
        create_facilities_blueprint(
            service=facility_service,
            user_loader=current_facilities_user,
            parent_template="base.html",
            login_url="/auth/login",
            logout_url="/auth/logout",
        )
    )

    # Create missing database tables without deleting existing records.
    with app.app_context():
        db.create_all()

    @app.route("/")
    def home():
        if session.get("user_id"):
            return redirect(url_for("auth.dashboard"))

        return redirect(url_for("auth.login"))

    return app
