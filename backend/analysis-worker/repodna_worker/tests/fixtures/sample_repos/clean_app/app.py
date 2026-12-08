# Entry point: connects the layers together.
import psycopg2

from controllers.user_controller import show_user
from repositories.user_repository import UserRepository


def main():
    # The connection is created once and passed down.
    repository = UserRepository(psycopg2.connect("dbname=users"))
    print(show_user(repository, 1))
