# HTTP-facing layer: turns a request into a response.
from services.user_service import display_name


def show_user(repository, user_id):
    # Unknown users give a 404 instead of an error.
    name = display_name(repository, user_id)
    if name is None:
        return 404, "not found"
    return 200, name
