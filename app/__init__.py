
import os
import sqlite3

from flask import Flask, redirect, url_for, session
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.models import db


# ==========================================
# ENABLE SQLITE FOREIGN KEYS
# ==========================================

@event.listens_for(Engine, "connect")
def enable_sqlite_foreign_keys(dbapi_connection, connection_record):

    if isinstance(dbapi_connection, sqlite3.Connection):

        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


# ==========================================
# APPLICATION FACTORY
# ==========================================

def create_app(test_config=None):

    app = Flask(__name__)

    app.config["SECRET_KEY"] = os.environ.get(
        "SECRET_KEY",
        "development-key-change-before-deployment"
    )

    app.config["SQLALCHEMY_DATABASE_URI"] = (
        "sqlite:///campus_multi_tenant.db"
    )

    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    # Allow custom test configuration
    if test_config is not None:
        app.config.update(test_config)

    # Initialise SQLAlchemy
    db.init_app(app)

    # Register organisation module
    from app.organizations import organizations_bp
    from app.organizations import routes as organization_routes

    app.register_blueprint(organizations_bp)

    # Register authentication module
    from app.auth import auth_bp
    from app.auth import routes as auth_routes

    app.register_blueprint(auth_bp)

    # Create database tables
    with app.app_context():
        db.create_all()

    # Main homepage
    @app.route("/")
    def home():

        if session.get("user_id"):

            if session.get("organization_id"):
                return redirect(url_for("auth.dashboard"))

            return redirect(
                url_for("auth.select_organization")
            )

        return redirect(url_for("auth.login"))

    return app
