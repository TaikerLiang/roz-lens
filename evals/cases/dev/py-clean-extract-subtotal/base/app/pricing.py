from decimal import Decimal, ROUND_HALF_UP


def total(items, tax_rate):
    s = Decimal("0")
    for it in items:
        s += Decimal(it["price"]) * it["quantity"]
    t = s * Decimal(tax_rate)
    return (s + t).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
