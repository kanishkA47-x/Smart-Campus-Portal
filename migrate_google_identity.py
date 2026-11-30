
from sqlalchemy import inspect, text

from app import create_app
from app.models import db


app = create_app()

with app.app_context():

    inspector = inspect(db.engine)

    existing_columns = {
        column["name"]
        for column in inspector.get_columns("users")
    }

    with db.engine.begin() as connection:

        # Add Google account identifier
        if "google_sub" not in existing_columns:

            connection.execute(text(
                "ALTER TABLE users ADD COLUMN google_sub VARCHAR(255)"
            ))

            connection.execute(text(
                "CREATE UNIQUE INDEX uq_users_google_sub "
                "ON users (google_sub)"
            ))

            print("Added google_sub column.")

        # Add email verification status
        if "email_verified" not in existing_columns:

            connection.execute(text(
                "ALTER TABLE users ADD COLUMN "
                "email_verified BOOLEAN NOT NULL DEFAULT 0"
            ))

            print("Added email_verified column.")

    print("Google identity database migration completed!")
