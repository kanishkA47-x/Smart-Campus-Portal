import re
import unittest

from app import create_app
from app.models import AccountRecoveryCode, User, db

EMAIL = "student@example.test"
OLD_PASSWORD = "Original test password"
NEW_PASSWORD = "Replacement test password"
ACCOUNT = "/auth/account/security"
RECOVER = "/auth/forgot-password"


class BrowserRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.app = create_app({
            "TESTING": True, "SECRET_KEY": "test-account-recovery-key",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        })
        with self.app.app_context():
            for email in (EMAIL, "other@example.test"):
                user = User(name="Sample user", email=email)
                user.set_password(OLD_PASSWORD)
                db.session.add(user)
            db.session.commit()
        self.owner = self.app.test_client()
        self.guest = self.app.test_client()

    def login(self, client, password):
        return client.post("/auth/login", data={"email": EMAIL, "password": password})

    def form_token(self, client, path):
        page = client.get(path)
        match = re.search(rb'name="form_token" value="([^"]+)"', page.data)
        return match[1].decode()

    def generate(self):
        token = self.form_token(self.owner, ACCOUNT)
        result = self.owner.post(ACCOUNT, data={"form_token": token, "current_password": OLD_PASSWORD})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        return re.search(rb'id="saved-recovery-code" type="text" value="([^"]+)"', result.data)[1].decode()

    def recover(self, code, email=EMAIL):
        token = self.form_token(self.guest, RECOVER)
        return self.guest.post(RECOVER, data={
            "form_token": token, "email": email, "recovery_code": code,
            "password": NEW_PASSWORD, "confirm_password": NEW_PASSWORD,
        })

    def test_issue_replace_and_redeem_one_time_code(self):
        self.assertEqual(self.guest.get(ACCOUNT).location, "/auth/login")
        self.assertIn(b"Forgot password?", self.guest.get("/auth/login").data)
        self.assertEqual(self.login(self.owner, OLD_PASSWORD).status_code, 302)
        code_old = self.generate()
        code = self.generate()
        self.assertNotEqual(code, code_old)
        self.assertNotIn(code.encode(), self.owner.get(ACCOUNT).data)

        with self.app.app_context():
            self.assertNotEqual(AccountRecoveryCode.query.one().digest, code)

        self.assertEqual(self.recover(code_old).status_code, 400)
        self.assertEqual(self.recover(code, "other@example.test").status_code, 400)
        self.assertEqual(self.recover(code, "unknown@example.test").status_code, 400)
        self.assertEqual(self.recover(code).location, "/auth/login")
        self.assertEqual(self.recover(code).status_code, 400)
        self.assertEqual(self.owner.get(ACCOUNT).location, "/auth/login")
        self.assertEqual(self.login(self.guest, OLD_PASSWORD).status_code, 401)
        self.assertEqual(self.login(self.guest, NEW_PASSWORD).status_code, 302)

    def test_forms_require_verification_and_terminal_reset_invalidates_old_codes(self):
        self.assertEqual(self.login(self.owner, OLD_PASSWORD).status_code, 302)
        token = self.form_token(self.owner, ACCOUNT)
        self.assertEqual(self.owner.post(ACCOUNT, data={"current_password": OLD_PASSWORD}).status_code, 400)
        self.assertEqual(self.owner.post(ACCOUNT, data={
            "form_token": token, "current_password": "incorrect",
        }).status_code, 403)
        self.assertEqual(self.guest.post(RECOVER, data={"email": EMAIL}).status_code, 400)
        code = self.generate()

        result = self.app.test_cli_runner().invoke(
            args=["reset-password"], input=f"{EMAIL}\nNew terminal password\nNew terminal password\n",
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self.recover(code).status_code, 400)


if __name__ == "__main__":
    unittest.main()
