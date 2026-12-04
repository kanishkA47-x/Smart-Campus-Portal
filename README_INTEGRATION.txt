SMART CAMPUS FACILITIES INTEGRATION PATCH

Files in this patch:
- app/models.py                 Complete models.py based on the uploaded project,
                                with FacilityEquipment and MaintenanceTicket added.
- app/facilities/repository.py  SQLAlchemy adapter for the partner Facilities service.
- app/facilities/__init__.py    Package initializer.
- app/__init__.py               Complete Flask app factory with Facilities registered.
- app/templates/base.html      Existing shared layout with a Facilities navigation link.

IMPORTANT:
1. Back up instance/campus_multi_tenant.db before applying.
2. Do not delete the existing database. db.create_all() only creates missing tables;
   it does not migrate existing tables.
3. Keep .env, instance/, and .venv out of Git.
4. This integration redirects unauthenticated users to /auth/login and uses
   /auth/logout, matching the uploaded auth blueprint.
5. Facility manager roles are authority and org_admin. Other logged-in roles
   can view facilities and report issues.

After applying, run:
    python -m py_compile .\app\models.py .\app\facilities\repository.py .\app\__init__.py
Then run the app and test login, organization selection, Facilities pages,
and role permissions before committing.
