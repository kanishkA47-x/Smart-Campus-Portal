from getpass import getpass
from app import create_app
from app.models import User, db

app = create_app()

with app.app_context():

    email = "ksharma4_be25@thapar.edu"

    user = User.query.filter_by(email=email).first()

    if user is None:
        print("Account not found. No changes made.")

    else:
        new_password = getpass("Enter your new password: ")
        confirm_password = getpass("Confirm your new password: ")

        if len(new_password) < 8:
            print("Password must be at least 8 characters.")

        elif new_password != confirm_password:
            print("Passwords do not match.")

        else:
            user.set_password(new_password)
            db.session.commit()

            print("PASSWORD UPDATED SUCCESSFULLY!")
