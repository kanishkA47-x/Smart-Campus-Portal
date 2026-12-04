from datetime import datetime
from tempfile import TemporaryDirectory
import unittest
import re

from app import create_app
from app.models import db, User, Organization, Membership, OrganizationModule


class NightPermissionsIntegration(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clock = datetime(2026, 12, 4, 20, 0)
        self.app = create_app({'TESTING': True, 'SINGLE_CAMPUS': False, 'SECRET_KEY': 'test',
            'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:', 'NIGHT_PERMISSIONS_DIR': self.temp.name,
            'NIGHT_PERMISSIONS_CLOCK': lambda: self.clock})
        self.client = self.app.test_client()
        self.identities = {}
        with self.app.app_context():
            for org_index in (1, 2):
                org = Organization(name=f'Test {org_index}', code=f'ORG{org_index}')
                db.session.add(org); db.session.flush()
                db.session.add(OrganizationModule(organization_id=org.organization_id, module_key='night_permissions', is_enabled=True))
                for role in ('student', 'authority', 'security_guard'):
                    user = User(name=role, email=f'{role}{org_index}@test.example', password_hash='test')
                    db.session.add(user); db.session.flush()
                    member = Membership(user_id=user.user_id, organization_id=org.organization_id, role=role)
                    db.session.add(member); db.session.flush()
                    self.identities[(org_index,role)] = (user.user_id, org.organization_id, member.membership_id)
            db.session.commit()

    def login(self, role, org=1):
        uid, oid, mid = self.identities[(org,role)]
        from app.auth.routes import password_stamp
        with self.app.app_context():
            stamp = password_stamp(db.session.get(User, uid))
        with self.client.session_transaction() as s:
            s.clear(); s.update(user_id=uid, organization_id=oid, membership_id=mid,
                                night_csrf='test-token', password_stamp=stamp)

    def post(self, path, **form):
        return self.client.post('/night-permissions/'+path, data={'night_csrf':'test-token', **form}, follow_redirects=True)

    def test_lifecycle_and_role_isolation(self):
        self.login('student')
        self.assertEqual(self.client.get('/night-permissions/', follow_redirects=True).status_code, 200)
        self.assertEqual(self.client.get('/night-permissions/review').status_code, 403)
        fields = dict(reason='Family event', destination='City venue', guardian_contact='9876543210',
            planned_exit='2026-12-04T22:30', expected_return='2026-12-05T01:00')
        self.assertIn(b'Pending', self.post('request', **fields).data)
        self.assertEqual(self.post('request', **fields).status_code, 400)
        self.assertEqual(self.client.post('/night-permissions/1/cancel').status_code, 400)
        self.login('authority', 2)
        self.assertNotIn(b'City venue', self.client.get('/night-permissions/review').data)
        self.assertEqual(self.post('1/approve').status_code, 404)
        self.login('authority')
        self.assertIn(b'Approved', self.post('1/approve').data)
        self.login('student')
        page = self.client.get('/night-permissions/my-requests')
        self.assertEqual(page.headers['Cache-Control'], 'no-store')
        code = re.search(rb'<strong>(\d{6})</strong>', page.data).group(1).decode()
        self.login('security_guard')
        self.clock = datetime(2026,12,4,22,25)
        wrong = '000000' if code != '000000' else '111111'
        self.assertIn(b'Invalid verification code', self.post('1/exit',code=wrong).data)
        self.assertIn(b'Exit verified', self.post('1/exit',code=code).data)
        self.clock = datetime(2026,12,5,1,30)
        self.assertIn(b'Return recorded', self.post('1/return').data)
        self.login('student')
        self.assertIn(b'(late)', self.client.get('/night-permissions/my-requests').data)

if __name__ == '__main__': unittest.main()
