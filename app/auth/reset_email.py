"""Send a password reset link through the portal's configured SMTP relay."""

import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit

from flask import current_app


def recovery_origin() -> str:
    origin = current_app.config["PORTAL_PUBLIC_URL"].strip().rstrip("/")
    parsed = urlsplit(origin)
    if (not parsed.hostname or parsed.username is not None or parsed.password is not None
            or parsed.path or parsed.query or parsed.fragment):
        raise ValueError("PORTAL_PUBLIC_URL must be an origin without a path.")
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError("PORTAL_PUBLIC_URL must use HTTPS outside localhost.")
    return origin


def email_available() -> bool:
    config = current_app.config
    try:
        recovery_origin()
        port = int(config["SMTP_PORT"])
    except (ValueError, TypeError):
        return False
    return bool(
        config["SMTP_HOST"] and config["SMTP_FROM"]
        and 1 <= port <= 65535 and config["SMTP_SECURITY"] in {"starttls", "ssl"}
        and bool(config["SMTP_USERNAME"]) == bool(config["SMTP_PASSWORD"])
    )


def send_reset_email(recipient: str, link: str, expires_in_minutes: int) -> None:
    config = current_app.config
    message = EmailMessage()
    message["From"] = config["SMTP_FROM"]
    message["To"] = recipient
    message["Subject"] = "Reset your Smart Campus Portal password"
    message.set_content(
        f"Use this link to set a new password. It expires in {expires_in_minutes} minutes:\n\n"
        f"{link}\n\nIf you did not request a reset, you can ignore this email.\n"
    )

    context = ssl.create_default_context()
    host, port = config["SMTP_HOST"], int(config["SMTP_PORT"])
    if config["SMTP_SECURITY"] == "ssl":
        connection = smtplib.SMTP_SSL(host, port, timeout=8, context=context)
    else:
        connection = smtplib.SMTP(host, port, timeout=8)

    with connection as smtp:
        if config["SMTP_SECURITY"] == "starttls":
            smtp.starttls(context=context)
        if config["SMTP_USERNAME"]:
            smtp.login(config["SMTP_USERNAME"], config["SMTP_PASSWORD"])
        smtp.send_message(message)
