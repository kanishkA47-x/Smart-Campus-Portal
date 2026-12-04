
from run import app
from app.models import db, Room, Organization

ORGANIZATION_ID = 1

sample_rooms = [
    {
        "room_name": "Seminar Hall",
        "building": "Academic Block",
        "floor": 1,
        "room_type": "Seminar",
        "features": "Projector, Whiteboard, Air Conditioning",
        "description": "Large seminar space for academic sessions and presentations.",
        "capacity": 100,
        "equipment": "Projector, Speakers, Microphone",
    },
    {
        "room_name": "Conference Room",
        "building": "Administration Block",
        "floor": 2,
        "room_type": "Meeting",
        "features": "Conference Table, WiFi, Air Conditioning",
        "description": "Meeting space for faculty, societies and administrative discussions.",
        "capacity": 20,
        "equipment": "Display Screen, Video Conferencing System",
    },
    {
        "room_name": "Computer Lab",
        "building": "Computer Science Block",
        "floor": 1,
        "room_type": "Laboratory",
        "features": "Computers, WiFi, Air Conditioning",
        "description": "Computer laboratory for technical workshops and practical sessions.",
        "capacity": 40,
        "equipment": "Desktop Computers, Projector",
    },
    {
        "room_name": "Society Activity Room",
        "building": "Student Activity Centre",
        "floor": 1,
        "room_type": "Activity",
        "features": "Open Space, Chairs, Whiteboard",
        "description": "Flexible space for society meetings, planning and activities.",
        "capacity": 30,
        "equipment": "Chairs, Tables, Whiteboard",
    },
    {
        "room_name": "Auditorium",
        "building": "Main Campus",
        "floor": 0,
        "room_type": "Auditorium",
        "features": "Stage, Sound System, Projector, Air Conditioning",
        "description": "Large venue for events, guest lectures and campus programmes.",
        "capacity": 250,
        "equipment": "Projector, Speakers, Microphones",
    },
]

with app.app_context():

    organization = db.session.get(Organization, ORGANIZATION_ID)

    if not organization:
        raise ValueError("Organisation ID 1 was not found.")

    added = 0
    skipped = 0

    for room_data in sample_rooms:

        existing_room = Room.query.filter_by(
            organization_id=ORGANIZATION_ID,
            room_name=room_data["room_name"]
        ).first()

        if existing_room:
            print("Already exists:", room_data["room_name"])
            skipped += 1
            continue

        room = Room(
            organization_id=ORGANIZATION_ID,
            is_active=True,
            maintenance_status="available",
            **room_data
        )

        db.session.add(room)
        added += 1

    try:
        db.session.commit()
        print("\nROOM SETUP COMPLETED")
        print("Rooms added:", added)
        print("Rooms skipped:", skipped)

    except Exception:
        db.session.rollback()
        raise

    print("\nCURRENT ROOM INVENTORY:")

    rooms = Room.query.filter_by(
        organization_id=ORGANIZATION_ID
    ).all()

    for room in rooms:
        print(
            room.room_name,
            "| Building:", room.building,
            "| Capacity:", room.capacity,
            "| Status:", room.maintenance_status
        )
