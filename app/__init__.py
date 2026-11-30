
import os
import sqlite3

from flask import Flask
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
# FLASK APPLICATION FACTORY
# ==========================================

def create_app(test_config=None):

    app = Flask(__name__)

    # Default configuration
    app.config["SECRET_KEY"] = os.environ.get(
        "SECRET_KEY",
        "development-key-change-before-deployment"
    )

    app.config["SQLALCHEMY_DATABASE_URI"] = (
        "sqlite:///campus_multi_tenant.db"
    )

    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    # Override configuration during testing
    if test_config is not None:
        app.config.update(test_config)

    # Initialise database
    db.init_app(app)

    # Register organisation blueprint
    from app.organizations import organizations_bp
    from app.organizations import routes as organization_routes

    app.register_blueprint(organizations_bp)

    # Create database tables
    with app.app_context():
        db.create_all()

    # Home page
    @app.route("/")
    def home():
        return "Welcome to Smart Campus Portal!"

    return app
