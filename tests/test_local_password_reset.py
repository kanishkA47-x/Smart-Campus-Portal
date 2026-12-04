import unittest

from app import create_app
from app.models import User, db

EMAIL = "student@example.test"
OLD = "Previous test password"
NEW = "Replacement test password"


class LocalPasswordResetTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True, "SECRET_KEY": "local-test-key",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        })
        with self.app.app_context():
            user = User(name="Test student", email=EMAIL)
            user.set_password(OLD)
            db.session.add(user)
            db.session.commit()

    def login(self, client, password):
        return client.post("/auth/login", data={"email": EMAIL, "password": password})

    def test_terminal_reset_and_login(self):
        session = self.app.test_client()
        self.assertEqual(self.login(session, OLD).status_code, 302)

        result = self.app.test_cli_runner().invoke(
            args=["reset-password"], input=f"{EMAIL.upper()}\n{NEW}\n{NEW}\n",
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Password updated", result.output)
        self.assertNotIn(NEW, result.output)
        self.assertEqual(session.get("/auth/dashboard").location, "/auth/login")
        self.assertEqual(self.login(session, OLD).status_code, 401)
        self.assertEqual(self.login(session, NEW).status_code, 302)
        self.assertEqual(session.get("/auth/select-organization").location, "/auth/dashboard")

    def test_invalid_terminal_request_and_unverified_browser_reset(self):
        runner = self.app.test_cli_runner()
        for value, message in (
            ("unknown@example.test\n", "No account"),
            (f"{EMAIL}\nshort\nshort\n", "at least 8 characters"),
        ):
            result = runner.invoke(args=["reset-password"], input=value)
            self.assertEqual(result.exit_code, 1)
            self.assertIn(message, result.output)
        client = self.app.test_client()
        self.assertEqual(client.post("/auth/forgot-password", data={"email": EMAIL}).status_code, 400)
        self.assertEqual(client.post("/auth/reset-password/example", data={"password": NEW}).status_code, 404)
        self.assertEqual(self.login(client, OLD).status_code, 302)


if __name__ == "__main__":
    unittest.main()
