from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def subtotal(items):
    """Sum of price times quantity over all items."""
    return sum((Decimal(item["price"]) * item["quantity"] for item in items), Decimal("0"))


def total(items, tax_rate):
    net = subtotal(items)
    tax = net * Decimal(tax_rate)
    return (net + tax).quantize(CENT, rounding=ROUND_HALF_UP)
