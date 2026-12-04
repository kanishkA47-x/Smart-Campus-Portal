
from run import app
from app.models import db, FacilityEquipment, Organization

with app.app_context():

    organization = Organization.query.filter_by(
        code="THAPAR"
    ).first()

    if organization is None:
        print("ERROR: THAPAR organisation not found.")
    else:
        sample_equipment = [
            {
                "name": "Projector",
                "category": "Electronics",
                "total_quantity": 10,
                "notes": "Multimedia projectors for presentations and events.",
            },
            {
                "name": "Laptop",
                "category": "Electronics",
                "total_quantity": 15,
                "notes": "Laptops for workshops and technical activities.",
            },
            {
                "name": "Microphone",
                "category": "Audio Equipment",
                "total_quantity": 12,
                "notes": "Wired microphones for campus events.",
            },
            {
                "name": "Speaker",
                "category": "Audio Equipment",
                "total_quantity": 8,
                "notes": "Portable speakers for meetings and events.",
            },
            {
                "name": "Extension Board",
                "category": "Electrical",
                "total_quantity": 20,
                "notes": "Extension boards for workshops and presentations.",
            },
            {
                "name": "Camera",
                "category": "Photography",
                "total_quantity": 5,
                "notes": "Cameras for society events and campus activities.",
            },
            {
                "name": "Whiteboard",
                "category": "Stationery",
                "total_quantity": 10,
                "notes": "Portable whiteboards for workshops.",
            },
        ]

        added = 0

        for item in sample_equipment:
            existing = FacilityEquipment.query.filter_by(
                organization_id=organization.organization_id,
                name=item["name"],
            ).first()

            if existing:
                print("Already exists:", item["name"])
                continue

            equipment = FacilityEquipment(
                organization_id=organization.organization_id,
                room_id=None,
                name=item["name"],
                category=item["category"],
                total_quantity=item["total_quantity"],
                notes=item["notes"],
            )

            db.session.add(equipment)
            added += 1

        db.session.commit()

        print("\nSAMPLE EQUIPMENT ADDED SUCCESSFULLY")
        print("New items added:", added)

        print("\nCURRENT INVENTORY:")
        items = FacilityEquipment.query.filter_by(
            organization_id=organization.organization_id
        ).all()

        for item in items:
            print(
                item.equipment_id,
                "|",
                item.name,
                "|",
                item.category,
                "| Stock:",
                item.total_quantity,
            )

        print("\nTOTAL EQUIPMENT ITEMS:", len(items))
