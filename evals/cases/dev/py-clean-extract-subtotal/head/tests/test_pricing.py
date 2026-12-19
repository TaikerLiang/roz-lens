from decimal import Decimal

from app.pricing import subtotal, total


def test_total_rounds_half_up():
    items = [{"price": "10.005", "quantity": 1}]
    assert subtotal(items) == Decimal("10.005")
    assert total(items, "0") == Decimal("10.01")
