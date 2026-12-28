from shop.basket import cheapest, total


def test_total():
    assert total([1, 2]) == 3


def test_discount():
    assert total([10], discount=20) == 8


def test_empty_basket():
    assert total([]) is None


def test_cheapest():
    assert cheapest([3, 1, 2]) == 1
