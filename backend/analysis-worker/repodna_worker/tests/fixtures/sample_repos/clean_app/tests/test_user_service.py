from services.user_service import display_name


class FakeRepository:
    def find_by_id(self, user_id):
        return (" Asha ",)


def test_display_name_is_trimmed():
    assert display_name(FakeRepository(), 1) == "Asha"
