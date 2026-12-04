import re
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit

from app import create_app
from app.auth.password_reset import utc_now
from app.models import PasswordResetToken, User, db

EMAIL = "student@example.test"
OLD_PASSWORD = "Original test password"
NEW_PASSWORD = "Replacement test password"
FORGOT = "/auth/forgot-password"


class PasswordResetTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = {
            "TESTING": True, "SECRET_KEY": "local-test-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{Path(tmp.name) / 'recovery.sqlite3'}",
            "PORTAL_PUBLIC_URL": "https://campus.example.test", "SMTP_HOST": "relay.example.test",
            "SMTP_FROM": "portal@example.test", "SMTP_PORT": "587", "SMTP_SECURITY": "starttls",
            "SMTP_USERNAME": "", "SMTP_PASSWORD": "",
        }
        self.app = create_app(self.config)
        with self.app.app_context():
            user = User(name="Test Student", email=EMAIL)
            user.set_password(OLD_PASSWORD)
            db.session.add(user)
            db.session.commit()

    def csrf(self, client, route=FORGOT, headers=None):
        page = client.get(route, headers=headers)
        return re.search(rb'name="reset_csrf" value="([^"]+)"', page.data)[1].decode()

    def issue(self, client, headers=None):
        csrf = self.csrf(client, headers=headers)
        with patch("app.auth.password_reset.send_reset_email") as send:
            response = client.post(FORGOT, data={"email": EMAIL, "reset_csrf": csrf}, headers=headers)
            self.assertEqual(response.status_code, 303)
            send.assert_called_once()
        recipient, url, minutes = send.call_args.args
        self.assertEqual((recipient, minutes), (EMAIL, 30))
        self.assertEqual(urlsplit(url).netloc, "campus.example.test")
        return urlsplit(url).path

    def test_existing_database_users_can_reset_and_old_sessions_are_revoked(self):
        with self.app.app_context():
            PasswordResetToken.__table__.drop(db.engine)
        self.app = create_app(self.config)

        other_browser = self.app.test_client()
        self.assertEqual(other_browser.post("/auth/login", data={
            "email": EMAIL, "password": OLD_PASSWORD,
        }).status_code, 302)
        client = self.app.test_client()
        route = self.issue(client, headers={"Host": "forwarded.example.test"})
        with self.app.app_context():
            self.assertNotEqual(PasswordResetToken.query.one().digest, route.rsplit("/", 1)[1])

        page = client.get(route)
        self.assertEqual(page.headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        csrf = self.csrf(client, route)
        self.assertEqual(client.post(route, data={"password": NEW_PASSWORD}).status_code, 400)
        self.assertEqual(client.post(route, data={
            "reset_csrf": csrf, "password": NEW_PASSWORD, "confirm_password": "different",
        }).status_code, 422)
        self.assertEqual(client.post(route, data={
            "reset_csrf": csrf, "password": NEW_PASSWORD, "confirm_password": NEW_PASSWORD,
        }).location, "/auth/login")
        self.assertEqual(client.get(route).status_code, 400)
        self.assertEqual(other_browser.get("/auth/dashboard").location, "/auth/login")

        self.assertEqual(client.post("/auth/login", data={"email": EMAIL, "password": OLD_PASSWORD}).status_code, 401)
        self.assertEqual(client.post("/auth/login", data={"email": EMAIL, "password": NEW_PASSWORD}).status_code, 302)
        self.assertEqual(client.get("/auth/select-organization").status_code, 200)

    def test_expired_links_rate_limit_and_same_response_for_unknown_email(self):
        client = self.app.test_client()
        route = self.issue(client)
        csrf = self.csrf(client)
        replies = []
        with patch("app.auth.password_reset.send_reset_email") as send:
            for address in (EMAIL, "unknown@example.test"):
                response = client.post(FORGOT, data={"email": address, "reset_csrf": csrf}, follow_redirects=True)
                replies.append(response.data)
            self.assertEqual(replies[0], replies[1])
            send.assert_not_called()

        with self.app.app_context():
            record = PasswordResetToken.query.one()
            record.expires_at = utc_now() - timedelta(seconds=1)
            db.session.commit()
        self.assertEqual(client.get(route).status_code, 400)
        self.assertEqual(client.post(route, data={
            "reset_csrf": csrf, "password": NEW_PASSWORD, "confirm_password": NEW_PASSWORD,
        }).status_code, 400)
        self.assertEqual(client.post("/auth/login", data={"email": EMAIL, "password": OLD_PASSWORD}).status_code, 302)

    def test_missing_email_configuration_disables_the_form(self):
        self.app.config["SMTP_HOST"] = ""
        client = self.app.test_client()
        page = client.get(FORGOT)
        self.assertIn(b"Email recovery is unavailable", page.data)
        self.assertNotIn(b"Send reset link", page.data)


if __name__ == "__main__":
    unittest.main()
