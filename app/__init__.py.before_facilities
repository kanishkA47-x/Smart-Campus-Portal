
import os
import sqlite3

from flask import Flask, redirect, url_for, session
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.models import db


# Enable foreign key support in SQLite
@event.listens_for(Engine, "connect")
def enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def create_app(test_config=None):

    app = Flask(__name__)

    # Application configuration
    app.config["SECRET_KEY"] = os.environ.get(
        "SECRET_KEY",
        "development-key-change-before-deployment"
    )

    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///campus_multi_tenant.db"

    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    # Google OAuth configuration
    app.config["GOOGLE_CLIENT_ID"] = os.environ.get("GOOGLE_CLIENT_ID")

    # Apply testing configuration if provided
    if test_config is not None:
        app.config.update(test_config)

    # Initialize database
    db.init_app(app)

    # Register authentication blueprint
    from app.auth import auth_bp
    from app.auth import routes as auth_routes

    app.register_blueprint(auth_bp)

    # Register organization blueprint
    from app.organizations import organizations_bp
    from app.organizations import routes as organization_routes

    app.register_blueprint(organizations_bp)

    # Make Google Client ID available in HTML templates
    @app.context_processor
    def inject_google_client_id():
        return {
            "google_client_id": app.config.get("GOOGLE_CLIENT_ID")
        }

    # Create database tables
    with app.app_context():
        db.create_all()

    # Homepage
    @app.route("/")
    def home():

        if session.get("user_id"):
            return redirect(url_for("auth.dashboard"))

        return redirect(url_for("auth.login"))

    return app
