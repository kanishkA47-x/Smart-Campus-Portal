# Smart-Campus-Portal
A college campus management portal for society room bookings, booking clash detection, facility management and hostel night permissions.

## Run the portal

From the repository root, install the dependencies and start the main app.

```sh
python -m pip install -r requirements.txt
python run.py
```

Open <http://127.0.0.1:5000/>, sign in, and select an organization with Room Booking enabled. From the dashboard, open **Room Booking**. Students and society representatives can check a slot, request a room, and edit their own pending requests. Authorities and organization admins can review requests and use **Manage Rooms in Facilities** to edit the shared room catalog.

Pending and approved requests hold their slots. If a room is busy, unavailable, or too small, Room Booking suggests other rooms for the same window and later slots of the same length. Approving a request rechecks the room's status, capacity, and schedule. Times are entered in IST.

The integrated flow uses the portal's SQLite database and the existing organization, room, membership, and booking records. The `society-room-booking/` folder remains available as a standalone demo.

### Run the booking integration checks

```sh
python -m unittest discover -s tests -p 'test_booking_integration.py' -v
```

## Password recovery

The login page has a **Forgot password?** link. The app creates the password-reset table when it starts. Existing users, bookings, and organization memberships continue to use the same database.

Set these environment variables before running `python run.py`. For a local PowerShell session, use `$env:VARIABLE_NAME = "value"`. Set production values through the deployment environment.

| Variable | Value |
| --- | --- |
| `PORTAL_PUBLIC_URL` | The HTTPS origin users can reach, such as `https://portal.example.edu`. On your own computer, `http://127.0.0.1:5000` works for local testing. |
| `SMTP_HOST` | The hostname supplied by your college or email provider. |
| `SMTP_PORT` | The provider's port. Defaults to `587`. |
| `SMTP_SECURITY` | `starttls` (default) or `ssl` for implicit TLS, typically on port 465. |
| `SMTP_FROM` | An email address authorized by that provider to send portal email. |
| `SMTP_USERNAME` and `SMTP_PASSWORD` | Provider credentials when the relay requires authentication. |

Use a secret from your provider or an app password and store it in the environment. Configure a deployment-specific `SECRET_KEY` for portal sessions. If email settings are missing, the recovery page directs the user to their portal administrator. Keep recovery URLs out of public access logs.

Recovery links expire after 30 minutes, are usable once, and sign out sessions created before the password change. The request page shows the same response for existing and unknown email addresses. The test suite simulates delivery.

```sh
python -m unittest discover -s tests -p 'test_password_reset.py' -v
```
