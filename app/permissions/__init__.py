from flask import Blueprint

<<<<<<< HEAD
permissions_bp = Blueprint(
    "permissions",
    __name__,
    url_prefix="/permissions",
    template_folder="templates"
)

from app.permissions import routes
=======
permissions_bp = Blueprint('permissions', __name__, url_prefix='/night-permissions',
                           template_folder='templates')

from app.permissions import routes
>>>>>>> 534fece1203aa6bf36b599f7bfae709bdc6f5078
