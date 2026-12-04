from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app import create_app
from app.models import db, Membership, Organization, OrganizationModule, User, Room

PASSWORD = 'Test password 123'


class SingleCampusTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = {'TESTING': True, 'SECRET_KEY': 'test-only-secret',
                       'SQLALCHEMY_DATABASE_URI': f'sqlite:///{Path(temp.name) / "campus.db"}',
                       'NIGHT_PERMISSIONS_DIR': temp.name, 'THAPAR_ORGANIZATION_CODE': None}
        self.app = create_app(self.config)
        self.client = self.app.test_client()

    def register(self, email='student@example.test', **extra):
        return self.client.post('/auth/register', data=dict(name='Test Student', email=email,
            password=PASSWORD, confirm_password=PASSWORD, **extra))

    def login(self, email='student@example.test'):
        return self.client.post('/auth/login', data=dict(email=email, password=PASSWORD))

    def test_registration_and_all_services(self):
        self.assertEqual(self.register(role='org_admin').status_code, 302)
        with self.app.app_context():
            campus = Organization.query.one()
            self.assertEqual(campus.code, 'THAPAR')
            self.assertEqual(Membership.query.one().role, 'student')
            self.assertEqual({m.module_key for m in OrganizationModule.query.filter_by(is_enabled=True)},
                             {'room_booking', 'night_permissions'})
            campus_id = campus.organization_id
        self.assertEqual(self.login().location, '/auth/dashboard')
        dashboard = self.client.get('/auth/dashboard')
        self.assertEqual(dashboard.status_code, 200)
        self.assertNotIn(b'Switch Organisation', dashboard.data)
        self.assertIn(b'Open Night Permissions', dashboard.data)
        for path in ('/facilities/rooms', '/facilities/equipment', '/facilities/maintenance',
                     '/bookings/', '/night-permissions/'):
            self.assertEqual(self.client.get(path, follow_redirects=True).status_code, 200, path)
        with self.app.test_request_context():
            from flask import url_for
            items = url_for('item_bookings.index')
        self.assertEqual(self.client.get(items).status_code, 200)
        self.assertEqual(self.client.get('/night-permissions/review').status_code, 403)
        self.assertEqual(self.client.get('/night-permissions/gate').status_code, 403)
        self.assertEqual(self.client.post('/organizations/register', json={}).status_code, 403)
        self.assertEqual(self.client.patch(f'/organizations/{campus_id}/modules/night_permissions',
                         json={'is_enabled': False}).status_code, 403)
        self.assertEqual(self.client.post('/auth/select-organization', data={'organization_id': 999}).location,
                         '/auth/dashboard')
        with self.app.app_context():
            self.assertEqual(Membership.query.count(), 1)
        self.assertEqual(self.app.test_client().get('/night-permissions/').location, '/auth/login')

    def test_existing_account_and_staff_role(self):
        with self.app.app_context():
            user = User(name='Existing', email='existing@example.test')
            user.set_password(PASSWORD)
            db.session.add(user)
            db.session.commit()
        self.assertEqual(self.login('existing@example.test').location, '/auth/dashboard')
        with self.app.app_context():
            self.assertEqual(Membership.query.one().role, 'student')
        result = self.app.test_cli_runner().invoke(args=['set-campus-role', 'existing@example.test', 'authority'])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self.client.get('/night-permissions/review').status_code, 200)
        self.client.post('/auth/logout')
        self.assertEqual(self.login('existing@example.test').location, '/auth/dashboard')
        with self.app.app_context():
            self.assertEqual(Membership.query.one().role, 'authority')

    def test_existing_database_is_adopted_without_losing_records(self):
        # Use a separate database with the old multi-campus behaviour to create legacy data.
        config = dict(self.config, SQLALCHEMY_DATABASE_URI=self.config['SQLALCHEMY_DATABASE_URI'] + '.legacy')
        legacy = create_app(dict(config, SINGLE_CAMPUS=False))
        with legacy.app_context():
            old = Organization(name='Thapar University', code='TIET')
            admin = User(name='Old admin', email='admin@example.test')
            admin.set_password(PASSWORD)
            db.session.add_all([old, admin]); db.session.flush()
            member = Membership(organization_id=old.organization_id, user_id=admin.user_id, role='org_admin')
            room = Room(organization_id=old.organization_id, room_name='Old room', capacity=20)
            db.session.add_all([member, room]); db.session.flush()
            ids = (old.organization_id, member.membership_id, room.room_id)
            db.session.add(OrganizationModule(organization_id=old.organization_id, module_key='night_permissions', is_enabled=False))
            db.session.commit()
        upgraded = create_app(config)
        with upgraded.app_context():
            self.assertEqual(Organization.query.one().organization_id, ids[0])
            self.assertEqual(Membership.query.one().membership_id, ids[1])
            self.assertEqual(Membership.query.one().role, 'org_admin')
            self.assertEqual(Room.query.one().room_id, ids[2])
            self.assertTrue(db.session.get(OrganizationModule, (ids[0], 'night_permissions')).is_enabled)
        client = upgraded.test_client()
        self.assertEqual(client.post('/auth/login', data={'email':'admin@example.test','password':PASSWORD}).location,
                         '/auth/dashboard')
        self.assertEqual(client.get('/night-permissions/review').status_code, 200)


if __name__ == '__main__':
    unittest.main()
