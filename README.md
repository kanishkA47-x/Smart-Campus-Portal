# Smart-Campus-Portal
A Thapar Institute of Engineering and Technology campus management portal for society room bookings, booking clash detection, facility management and hostel night permissions.

## Run the portal

From the repository root, install the dependencies and start the main app.

```sh
python -m pip install -r requirements.txt
python run.py
```

Open <http://127.0.0.1:5000/>, register or sign in, and go directly to the Thapar dashboard. Room Booking and Night Permissions are enabled automatically. From the dashboard, open **Room Booking → Find a room** to search the live Facilities roster by date, time and attendance. Students can open **My requests** and managers can use **Review requests**. If the organisation has no rooms, use **Manage rooms in Facilities** to add them to the shared roster. Students and society representatives can check a slot, request a room, and edit their own pending requests. Authorities and organization admins can review requests and use **Manage Rooms in Facilities** to edit the shared room catalog.

Pending and approved requests hold their slots. If a room is busy, unavailable, or too small, Room Booking suggests other rooms for the same window and later slots of the same length. Approving a request rechecks the room's status, capacity, and schedule. Times are entered in IST.

The integrated flow uses the portal's SQLite database and the existing organization, room, membership, and booking records. The `society-room-booking/` folder remains available as a standalone demo.

### Campus membership and roles

New accounts automatically receive the student role. Existing users without a campus membership receive one when they next sign in. Existing Thapar roles and record IDs are preserved. There is no organisation selection or public organisation registration in the default portal. The original database filename is retained.

For a new database the app creates a THAPAR campus; for an existing database it reuses THAPAR, a uniquely named Thapar organisation, or the sole existing organisation. If multiple organisations are ambiguous, back up the database and set the `THAPAR_ORGANIZATION_CODE` environment variable to the correct existing code before startup. No other organisation's records are merged or deleted. Do not use the demo seed scripts to represent verified campus inventory.

Both room booking and night permissions are enabled on startup. Login and staff permissions are still required. Public registration is intentionally open for this prototype; before a real campus deployment, verify campus email ownership or use campus SSO. Never expose the development server or its default secret publicly.

A trusted server operator can assign a role to an already registered account (including the first admin of a fresh database):

```sh
python -m flask --app run set-campus-role admin@example.com org_admin
python -m flask --app run set-campus-role guard@example.com security_guard
```

Roles: `student`, `society_rep`, `authority`, `security_guard`, `org_admin`. This command requires terminal access to the app database; users cannot select their own elevated role. The old multi-campus implementation is retained behind `SINGLE_CAMPUS=False` in explicit application configuration for legacy regression tests only.

### Run the single-campus integration checks

```sh
python -m unittest discover -s tests -p 'test_single_campus.py' -v
```

### Run the booking integration checks

```sh
python -m unittest discover -s tests -p 'test_booking_integration.py' -v
```

## Reset a local account password

From the repository root, run the command with the same Python environment you use for `python run.py`.

```sh
python -m flask --app run reset-password
```

Enter the existing portal account email, then type and confirm a new password of at least eight characters. The terminal hides the password as you type. Start the portal and sign in with the new password.

This command needs terminal access to the portal database. It updates the account in that database. Signed-in sessions from before a password change must sign in again. Existing browser sessions will also sign in again once when switching to this version.

## Reset a password in the browser

While signed in, open **Account**, enter your current password, and choose **Generate recovery code**. Save the code privately. The portal displays it once, and generating another code replaces the previous one.

If you forget your password, open **Forgot password?** on the login page. Enter your account email, the saved recovery code, and your new password. After a successful reset, sign back in and generate a fresh code. An administrator can use the terminal reset command above for accounts that have not set up a recovery code.

The app creates the recovery-code table on startup. The browser recovery flow does not require email configuration.
