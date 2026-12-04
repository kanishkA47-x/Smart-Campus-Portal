# Society Room Booking

Add this Flask Blueprint at `/society-booking/` as a sibling to Facilities, Hostel Night Permissions and the Authority Dashboard. The tab includes room availability, a student’s request history and an administrator review queue. The demo uses fictional users and rooms in a local SQLite file.

## Run it in VS Code

Open this extracted folder, open the VS Code terminal, and run the following with Python 3.10 or newer:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe booking_demo.py
```

On macOS or Linux, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`. Open <http://127.0.0.1:5000/society-booking/> on the computer running the demo.

- **Student.** Choose a date, start and end time, and group size. Pick an available room and enter the society, event title, and any purpose or special requirements. **My requests** shows the decision and review notes. Students can amend their own pending future requests and cancel pending or future approved requests.
- **Administrator.** Use **Review requests** to open, edit, approve, reject, or cancel a request. You can change the room, time, group size, or event details. Rejections require a reason. Use **Manage rooms** to edit demo room names, capacities, and bookable status. The integrated app can send administrators to the existing Facilities editor.
- The demo saves to `instance/booking-demo.sqlite3` and starts on localhost. The role chooser is for local testing. Use the main portal’s real authentication and role checks when registering the Blueprint there.

## Merge into the main app

1. Copy the complete `society_booking/` directory into the project beside the main entry point or inside its application package. Keep its `static/` and `templates/` directories inside the package. Bring the Flask and `tzdata` dependency lines into the root requirements file if needed.
2. Map the signed-in portal user to `Actor`. Use the verified user ID, display name, existing society memberships and administrator capability. Return `None` for signed-out visitors. Supply this mapping as `user_loader`. A student needs a verified society membership to submit a request.
3. Create `BookingService` with your database repository and register the Blueprint. The following goes in your existing app factory. Adjust the layout name and existing portal URLs to match your app.

   ```python
   from society_booking import create_booking_blueprint
   from society_booking.service import BookingService

   booking_service = BookingService(booking_repository, timezone_name="Asia/Kolkata")
   app.register_blueprint(create_booking_blueprint(
       booking_service,
       user_loader=load_booking_actor,
       campus_name="Your College",
       parent_template="base.html",
       login_url="/login",
       manage_rooms_url="/facilities/rooms",
   ))
   ```

   If you put the package inside `app/`, use your application's equivalent imports, such as `from app.society_booking import create_booking_blueprint`. The shared base in this example exposes a `content` block. If it uses a different block name, update that block in `society_booking/templates/society_booking/layout.html`.

4. Add the link alongside Facilities, Hostel Night Permissions, and Authority Dashboard in the existing navigation. Add the conditional stylesheet link inside the shared page’s head.

   ```html
   <a href="{{ url_for('society_booking.index') }}"
      {% if request.blueprint == 'society_booking' %}aria-current="page"{% endif %}>Room Booking</a>
   ```

   ```html
   {% if request.blueprint == 'society_booking' %}
     <link rel="stylesheet" href="{{ url_for('society_booking.static', filename='booking.css') }}">
   {% endif %}
   ```

   The existing Flask session needs the portal’s configured secret key. All booking writes validate a session form token. If the portal uses Flask-WTF, the forms also include its supplied `csrf_token()` field when present.

## Connect your teammate’s database

The package uses the host’s user and society models through `Actor`, and rooms through the repository. The room ID must be the same stable ID used in Facilities. The room catalog should reflect current capacity, inactive rooms and accepted room-blocking maintenance.

### If the shared SQLite database needs a booking table

Run `SCHEMA` from `society_booking.repository` as an explicit migration through your teammate’s migration process. It adds `society_bookings` and indexes to the chosen database. The Blueprint itself runs no migrations.

Pass a factory that opens a fresh connection to the existing database. This implementation closes the connection itself. The example reads the Facilities room catalog from the same connection, so approval and room checks share a transaction.

```python
import sqlite3
from pathlib import Path

from society_booking.facilities_adapter import load_facility_rooms
from society_booking.repository import SQLiteBookingRepository

database_url = Path(app.config["DATABASE"]).resolve().as_uri() + "?mode=rw"


def connect_booking():
    return sqlite3.connect(database_url, uri=True, timeout=8)


booking_repository = SQLiteBookingRepository(connect_booking, load_facility_rooms)
```

`load_facility_rooms` implements the previous Facilities module’s suggested SQL tables `facility_rooms` and `facility_tickets`. If your teammate used different tables, replace the callback with a function that queries the provided connection and returns a list of `Room` values. The connection uses `sqlite3.Row`. For multiple colleges, configure a separate campus database per deployment, or add campus scoping to every room and booking query in a custom repository.

### If the database already stores bookings

Implement the `BookingRepository` and `BookingTransaction` interfaces in `repository.py` using that table. Map IDs, stored statuses and UTC timestamps to the types in `models.py`. Keep approval and approved-request edits in the same transaction as the overlap check. With SQLite, begin a write transaction with `BEGIN IMMEDIATE` before reading records used to decide a write. Preserve the expected version check. Route every booking writer, including the Authority Dashboard, through the same service or equivalent transaction rules.

### Feed approved bookings back to Facilities

When you construct the existing `FacilityService`, its reservation adapter can read this module’s approved bookings. For the previous Facilities implementation, which uses integer room IDs and naive campus-local time, pass the supplied bridge:

```python
from facility_management import Reservation
from society_booking.facilities_adapter import FacilitiesReservationSource

reservation_source = FacilitiesReservationSource(booking_service, Reservation)
# Pass reservations=reservation_source when constructing FacilityService.
```

The Authority Dashboard can link to `url_for("society_booking.review_queue")` or use `booking_service.approved_between(slot)` for its calendar. Keep approval and editing controls connected to the service so reviewers have one consistent booking record.

## Booking rules

The UI displays campus-local time and stores booking times in UTC. Requests use future, same-day windows. Times that meet at the boundary can use the same room, such as 10:00–11:00 and 11:00–12:00. Pending requests can overlap, and approval reserves the room. On approval and on edits to an approved request, the service rechecks room status, capacity, and overlapping approvals. Students can view and act on their own requests. Admins can review all requests. Edits and decisions carry a record version so an older screen cannot overwrite a newer update.

The campus banner includes an illustrative photo from [Unsplash](https://images.unsplash.com/photo-1562774053-701939374585), used under the [Unsplash License](https://unsplash.com/license).
