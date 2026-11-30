# Facilities & Resources

This is an update to the four uploaded Facilities files. Copy all four files and merge the included `templates/facilities/` and `static/` files into your project. Flask needs the templates and assets alongside the Python modules.

## Run the local demo

Use Python 3.10 or newer. From the folder containing `facility_app.py`, create and activate a virtual environment, then run:

```bash
python -m pip install -r requirements.txt
python facility_app.py
```

Open <http://127.0.0.1:5000/>. The student role can browse rooms, equipment and maintenance, and report a problem. The manager role can also add and edit rooms, adjust equipment inventory, and act on maintenance tickets. Changes in the demo reset when the process stops.

## Changes by file

| File | Changes |
| --- | --- |
| `facility_app.py` | Added an app factory and a dedicated demo sign-in template. The demo binds to localhost and starts with the debugger off. It uses a random per-process session key when `SECRET_KEY` is unset. Demo sign-in and sign-out use protected POST forms. |
| `facility_blueprint.py` | Added a stylesheet and image route under `/facilities/assets/`. Enabled session-based form tokens for POST requests, restricted form return destinations to the Facilities routes, and added validation for room and equipment IDs in forms. The shared-layout and optional tab links still use `parent_template` and `extra_tabs`. |
| `facility_management.py` | Kept the models and repository interface. The Free now filter selects only rooms with confirmed free occupancy. Equipment views distinguish working stock from reservation-adjusted availability. If a configured booking feed fails, equipment availability checks and ordinary room shutdowns report an error. The existing explicit manager override is still available for room shutdown. Older closed tickets with missing dates can be viewed and sort after dated closed tickets. |
| `requirements.txt` | Constrained the tested Flask major version with `Flask>=3.1,<4`. |
| `templates/facilities/` | Added the missing standalone shell, shared Facilities layout, Rooms, Room Details, Room Form, Equipment, Maintenance and Demo Sign-in pages, plus reusable form fields. |
| `static/` | Added responsive, scoped Facilities styles and an illustrative campus photo used under the [Unsplash License](https://unsplash.com/license). [Photo source](https://images.unsplash.com/photo-1562774053-701939374585). |

An operational room can still have a booking. The UI shows operational status and current occupancy separately. When the booking feed is absent or down, the directory displays unknown occupancy and working equipment counts. A service constructed without a booking source still supports the inventory-only quantity API.

## Add the tab to the main portal

Once you have the main app, create `FacilityService` with a repository implementing its existing `FacilityRepository` protocol, a manager-role check, your `FacilityConfig` and the booking module's `ReservationSource`. Reuse the same room IDs in both modules. Register the Blueprint in the main app factory using its existing session key and user loader. The user loader should return `None` for a signed-out visitor.

```python
from facility_blueprint import create_facilities_blueprint

app.register_blueprint(create_facilities_blueprint(
    facility_service,
    user_loader=current_user,
    parent_template="base.html",
    login_url="/login",
))
```

The example assumes the main `base.html` defines a `content` block. Add the stylesheet to the base's head, and add the Facilities link beside the existing Night Permissions and Authority Dashboard links:

```html
{% if request.blueprint == 'facilities' %}
  <link rel="stylesheet" href="{{ url_for('facilities.static', filename='facilities.css') }}">
{% endif %}

<a href="{{ url_for('facilities.rooms') }}"
   {% if request.blueprint == 'facilities' %}aria-current="page"{% endif %}>Facilities</a>
```

If your template uses a different block name, update the block name in `templates/facilities/layout.html`. If you're using the supplied standalone header inside the main portal, pass its sibling links through `extra_tabs`. The real SQLite adapter and navigation changes belong in the main portal. The `facility_app.py` launcher is for the standalone demo.
