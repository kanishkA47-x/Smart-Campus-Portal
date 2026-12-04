import re
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from app import create_app
from app.campus import ensure_campus_membership
from app.models import db, User, Membership

PASSWORD = 'Test password 123'


class ManageAccountsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret',
            'SQLALCHEMY_DATABASE_URI': f'sqlite:///{Path(temp.name)/"test.db"}',
            'THAPAR_ORGANIZATION_CODE': None, 'NIGHT_PERMISSIONS_DIR': temp.name})
        with self.app.app_context():
            for name, role in [('admin','org_admin'), ('student','student'), ('guard','security_guard'), ('legacy',None)]:
                user = User(name=name, email=f'{name}@example.test'); user.set_password(PASSWORD)
                db.session.add(user); db.session.flush()
                if role:
                    ensure_campus_membership(user.user_id, commit=False).role = role
            db.session.commit()
            self.ids = {u.name:u.user_id for u in User.query.all()}
        self.admin = self.login('admin'); self.student = self.login('student')

    def login(self, name):
        client = self.app.test_client()
        self.assertEqual(client.post('/auth/login', data={'email':f'{name}@example.test','password':PASSWORD}).status_code,302)
        return client

    def change(self, client, name, old, new, csrf=None):
        return client.post(f'/auth/manage-accounts/{self.ids[name]}/role',
            data={'csrf':csrf or '','previous_role':old,'role':new})

    def token(self, client):
        page = client.get('/auth/manage-accounts')
        self.assertEqual(page.status_code,200)
        return re.search(rb'name="csrf" value="([^"]+)"',page.data).group(1).decode()

    def test_access_and_list(self):
        page = self.admin.get('/auth/manage-accounts')
        self.assertEqual(page.status_code,200)
        self.assertEqual(page.headers['Cache-Control'],'no-store')
        for name in self.ids:
            self.assertIn(f'{name}@example.test'.encode(),page.data)
        self.assertNotIn(b'guard@example.test',self.admin.get('/auth/manage-accounts?q=student').data)
        self.assertEqual(self.student.get('/auth/manage-accounts').status_code,403)
        self.assertEqual(self.change(self.student,'student','student','org_admin').status_code,403)
        self.assertIn(b'Manage Accounts',self.admin.get('/auth/dashboard').data)
        self.assertNotIn(b'Manage Accounts',self.student.get('/auth/dashboard').data)

    def test_change_and_live_permissions(self):
        token = self.token(self.admin)
        self.assertEqual(self.change(self.admin,'student','student','org_admin').status_code,400)
        self.assertEqual(self.change(self.admin,'admin','org_admin','student',token).status_code,403)
        self.assertEqual(self.change(self.admin,'student','student','invalid',token).status_code,400)
        self.assertEqual(self.change(self.admin,'student','student','org_admin',token).status_code,303)
        self.assertEqual(self.student.get('/auth/manage-accounts').status_code,200)
        self.assertEqual(self.change(self.admin,'student','student','security_guard',token).status_code,303)
        self.assertEqual(self.student.get('/auth/manage-accounts').status_code,200) # stale role rejected
        self.assertEqual(self.change(self.admin,'student','org_admin','student',token).status_code,303)
        self.assertEqual(self.student.get('/auth/manage-accounts').status_code,403)
        self.assertEqual(self.change(self.admin,'legacy','student','authority',token).status_code,303)
        with self.app.app_context():
            self.assertEqual(Membership.query.filter_by(user_id=self.ids['legacy']).one().role,'authority')

if __name__ == '__main__': unittest.main()
