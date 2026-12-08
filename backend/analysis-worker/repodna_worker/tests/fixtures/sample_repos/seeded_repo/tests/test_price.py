from utils.price import cart_total


def test_empty_cart():
    assert cart_total([]) == 0
