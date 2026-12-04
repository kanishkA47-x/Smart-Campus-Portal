from flask import Blueprint

item_bookings_bp = Blueprint(
    "item_bookings",
    __name__,
    url_prefix="/item-bookings",
    template_folder="templates"
)

from app.item_bookings import routes