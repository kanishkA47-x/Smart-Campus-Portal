import html
import re
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from app import create_app
from app.bookings.availability import campus_now
from app.models import Booking, MaintenanceTicket, Membership, Organization, OrganizationModule, Room, User, db


class BookingIntegrationTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "test-portal.sqlite3"
        self.app = create_app({
            "TESTING": True, "SINGLE_CAMPUS": False, "SECRET_KEY": "test-session-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}",
        })
        with self.app.app_context():
            campuses = [Organization(name="Campus One", code="ONE"), Organization(name="Campus Two", code="TWO")]
            db.session.add_all(campuses)
            db.session.flush()
            first, second = (campus.organization_id for campus in campuses)
            for org in (first, second):
                db.session.add(OrganizationModule(organization_id=org, module_key="room_booking"))
            self.accounts = {}
            for label, role, org in (
                ("student", "student", first), ("peer", "society_rep", first),
                ("manager", "authority", first), ("other", "org_admin", second),
            ):
                user = User(name=label, email=f"{label}@example.test")
                user.set_password("Local test password")
                db.session.add(user)
                db.session.flush()
                member = Membership(user_id=user.user_id, organization_id=org, role=role)
                db.session.add(member)
                db.session.flush()
                self.accounts[label] = (user.user_id, org, member.membership_id)
            self.rooms = {}
            for name, capacity, org in (
                ("Main Hall", 40, first), ("Seminar Room", 30, first),
                ("Closed Studio", 80, first), ("Small Office", 5, first),
                ("Other Campus Hall", 50, second),
            ):
                room = Room(room_name=name, capacity=capacity, organization_id=org)
                db.session.add(room)
                db.session.flush()
                self.rooms[name] = room.room_id
            db.session.add(MaintenanceTicket(
                organization_id=first, room_id=self.rooms["Closed Studio"], title="Electrical repair",
                status="IN_PROGRESS", blocks_room=True,
            ))
            db.session.commit()
        self.slot = {
            "room_id": str(self.rooms["Main Hall"]), "booking_date": (campus_now().date() + timedelta(days=1)).isoformat(),
            "start_time": "10:00", "end_time": "11:00", "attendees": "20",
            "purpose": "Society rehearsal and accessible seating",
        }

    def client_for(self, label):
        client = self.app.test_client()
        login = client.post("/auth/login", data={
            "email": f"{label}@example.test", "password": "Local test password",
        })
        self.assertEqual(login.location, "/auth/dashboard")
        self.assertEqual(client.get("/bookings/").status_code, 200)
        return client

    def submit(self, client, path, **fields):
        with client.session_transaction() as state:
            fields["booking_csrf"] = state["booking_csrf"]
        return client.post(path, data=fields)

    def booking_id(self, purpose):
        with self.app.app_context():
            return Booking.query.filter_by(purpose=purpose).one().booking_id

    def revision(self, client, booking_id):
        response = client.get(f"/bookings/{booking_id}/edit")
        self.assertEqual(response.status_code, 200)
        return re.search(r'name="revision" value="([^"]+)"', response.get_data(as_text=True))[1]

    def test_pending_hold_suggestions_and_approval_after_shared_room_closes(self):
        student, peer = self.client_for("student"), self.client_for("peer")
        manager, other = self.client_for("manager"), self.client_for("other")
        self.assertEqual(self.submit(student, "/bookings/new", **self.slot).status_code, 303)
        booking_id = self.booking_id(self.slot["purpose"])
        self.assertEqual(other.get(f"/bookings/{booking_id}/edit").status_code, 404)
        self.assertEqual(peer.get(f"/bookings/{booking_id}/edit").status_code, 403)
        self.assertEqual(other.get("/facilities/rooms").status_code, 200)

        response = self.submit(peer, "/bookings/new", **dict(self.slot, purpose="Film screening"))
        self.assertEqual(response.status_code, 409)
        body = response.get_data(as_text=True)
        self.assertIn("Other rooms at the same time", body)
        self.assertIn("Seminar Room", body)
        self.assertIn("11:00–12:00", body)
        self.assertNotIn("Closed Studio", body)
        self.assertNotIn("Other Campus Hall", body)
        choice = html.unescape(re.search(r'name="use_alternative" value="([^"]+)"', body)[1])
        draft = self.submit(peer, "/bookings/new", **dict(self.slot, purpose="Film screening",
                                                          use_alternative=choice))
        self.assertIn(b"Film screening", draft.data)
        self.assertIn(b"Alternative selected", draft.data)
        with self.app.app_context():
            self.assertEqual(Booking.query.count(), 1)
            db.session.add(MaintenanceTicket(
                organization_id=self.accounts["student"][1], room_id=self.rooms["Main Hall"],
                title="Door repair", status="IN_PROGRESS", blocks_room=True,
            ))
            db.session.commit()

        decision = f"/bookings/{booking_id}/decision"
        approval = self.submit(manager, decision, action="APPROVE", revision=self.revision(manager, booking_id))
        self.assertEqual(approval.status_code, 409)
        self.assertIn(b"Alternative rooms and times", approval.data)
        older_revision = self.revision(manager, booking_id)
        moved = dict(self.slot, room_id=str(self.rooms["Seminar Room"]), revision=older_revision)
        self.assertEqual(self.submit(manager, f"/bookings/{booking_id}/edit", **moved).status_code, 303)
        # Stale reviewer must reload before approving the revised room.
        self.assertEqual(self.submit(manager, decision, action="APPROVE", revision=older_revision).status_code, 303)
        with self.app.app_context():
            self.assertEqual(db.session.get(Booking, booking_id).status, "PENDING")
        self.assertEqual(self.submit(manager, decision, action="APPROVE",
                                     revision=self.revision(manager, booking_id)).status_code, 303)
        with self.app.app_context():
            self.assertEqual(db.session.get(Booking, booking_id).status, "APPROVED")

    def test_shared_module_room_search_and_request_views(self):
        student, manager = self.client_for("student"), self.client_for("manager")
        self.assertEqual(self.submit(student, "/bookings/new", **self.slot).status_code, 303)
        filters = {field: value for field, value in self.slot.items() if field != "purpose"}
        search = manager.get("/bookings/", query_string=filters)
        self.assertIn(b"Alternatives for Main Hall", search.data)
        self.assertIn(b"Held for this time", search.data)
        self.assertIn(b"Under maintenance", search.data)
        self.assertIn(b"Review requests", search.data)
        self.assertNotIn(b"Other Campus Hall", search.data)
        self.assertNotIn(b"Request this room", search.data)
        self.assertIn(b"Request this room", student.get("/bookings/", query_string=filters).data)
        draft = student.get("/bookings/new", query_string=dict(filters, room_id=self.rooms["Seminar Room"]))
        self.assertIn(f'value="{filters["booking_date"]}"'.encode(), draft.data)
        self.assertIn(b'value="20"', draft.data)
        self.assertIn(self.slot["purpose"].encode(), manager.get("/bookings/requests?status=PENDING").data)
        self.assertNotIn(self.slot["purpose"].encode(), manager.get("/bookings/requests?status=APPROVED").data)
        self.assertIn(b"fac-hero", manager.get("/facilities/rooms").data)
        self.assertIn(b"fac-hero", search.data)

        other = self.client_for("other")
        with self.app.app_context():
            db.session.delete(db.session.get(Room, self.rooms["Other Campus Hall"]))
            db.session.commit()
        empty = other.get("/bookings/")
        self.assertIn(b"No rooms have been added for this organisation", empty.data)
        self.assertIn(b'href="/facilities/rooms/new">Add a room in Facilities', empty.data)

    def test_two_concurrent_students_cannot_hold_the_same_slot(self):
        barrier = Barrier(2)

        def attempt(label):
            client = self.client_for(label)
            barrier.wait(timeout=10)
            return self.submit(client, "/bookings/new", **dict(self.slot, purpose=label)).status_code

        with ThreadPoolExecutor(2) as executor:
            self.assertEqual(sorted(executor.map(attempt, ["student", "peer"])), [303, 409])

        peer = self.client_for("peer")
        adjacent = dict(self.slot, start_time="11:00", end_time="12:00", purpose="Adjacent booking")
        self.assertEqual(self.submit(peer, "/bookings/new", **adjacent).status_code, 303)
        self.assertEqual(peer.post("/bookings/new", data=adjacent).status_code, 400)


if __name__ == "__main__":
    unittest.main()
