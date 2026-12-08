# Data access. Queries always use parameters, never string building.
class UserRepository:
    def __init__(self, connection):
        self.connection = connection

    def find_by_id(self, user_id):
        cursor = self.connection.cursor()
        cursor.execute("SELECT name FROM users WHERE id = %s", (user_id,))
        return cursor.fetchone()

    def delete_by_id(self, user_id):
        # Same rule for writes: the value is a parameter.
        cursor = self.connection.cursor()
        cursor.execute("DELETE FROM users WHERE id = %s", (user_id,))
