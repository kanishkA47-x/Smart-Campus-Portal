from flask import Blueprint

permissions_bp = Blueprint(
    "permissions",
    __name__,
    url_prefix="/permissions",
    template_folder="templates"
)

from app.permissions import routes