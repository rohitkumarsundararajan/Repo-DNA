# Business rules for users.
from repositories.user_repository import UserRepository


def display_name(repository: UserRepository, user_id):
    # Names are shown without surrounding spaces.
    row = repository.find_by_id(user_id)
    if row is None:
        return None
    return row[0].strip()
