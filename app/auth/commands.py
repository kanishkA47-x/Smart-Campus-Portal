"""Account maintenance commands for operators with access to the portal database."""

import click
from flask.cli import with_appcontext

from app.models import User, db


@click.command("reset-password")
@with_appcontext
def reset_password():
    """Set a new password for an existing account in this portal database."""
    email = click.prompt("Portal account email").strip().lower()
    user = User.query.filter_by(email=email).first()
    if user is None:
        raise click.ClickException("No account with that email exists in this portal database.")

    password = click.prompt("New password", hide_input=True, confirmation_prompt=True)
    if len(password) < 8:
        raise click.ClickException("The password must contain at least 8 characters.")

    user.set_password(password)
    db.session.commit()
    click.echo("Password updated. You can now sign in with the new password.")
