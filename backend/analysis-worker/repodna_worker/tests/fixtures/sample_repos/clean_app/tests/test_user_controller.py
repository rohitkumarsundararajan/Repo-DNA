from controllers.user_controller import show_user


class EmptyRepository:
    def find_by_id(self, user_id):
        return None


def test_unknown_user_is_404():
    assert show_user(EmptyRepository(), 9) == (404, "not found")
