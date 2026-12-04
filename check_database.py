from app import create_app
from app.models import db, Organization

app = create_app()

with app.app_context():
    print("DATABASE:", db.engine.url)
    print("\nORGANIZATION TABLE COUNT:", Organization.query.count())
    print("\nALL TABLES:")
    from sqlalchemy import inspect
    print(inspect(db.engine).get_table_names())
