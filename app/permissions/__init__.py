from flask import Blueprint

permissions_bp = Blueprint('permissions', __name__, url_prefix='/night-permissions',
                           template_folder='templates')

from app.permissions import routes
