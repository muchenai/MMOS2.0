"""Invoice money rules shared by registration and confirmation.

The requirement fixes the arithmetic: net = gross / (1 + rate), tax = gross - net, rounded
to two decimals.  A missing amount or rate is never treated as zero.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

HUNDRED = Decimal("100")
CENT = Decimal("0.01")


def quantize(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def split_gross(gross, tax_rate):
    """Return (net, tax) for a tax-inclusive gross amount.

    ``tax_rate`` is a percentage (6 means 6%).  ``None`` means the rate is unknown, and
    the caller must keep both derived amounts empty instead of guessing.
    """
    gross = Decimal(gross)
    if tax_rate is None:
        return None, None
    rate = Decimal(tax_rate)
    if rate < 0 or rate > HUNDRED:
        raise ValueError("税率须在 0% 至 100% 之间")
    net = quantize(gross / (Decimal(1) + rate / HUNDRED))
    return net, quantize(gross - net)


def invoice_detail_values(payload):
    """Compute derived fields only when their input and tax basis are known."""
    tax_rate = payload.get("tax_rate")
    if tax_rate is not None:
        rate = Decimal(tax_rate)
        if rate < 0 or rate > HUNDRED:
            raise ValueError("税率须在 0% 至 100% 之间")
    net, tax = (
        split_gross(payload["amount"], tax_rate)
        if payload.get("is_tax_inclusive") is True
        else (None, None)
    )
    quantity = payload.get("quantity")
    unit_price = payload.get("unit_price")
    source = "MANUAL" if unit_price is not None else ""
    if unit_price is None and quantity and payload.get("is_tax_inclusive") is True:
        try:
            unit_price = (payload["amount"] / quantity).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
        except InvalidOperation:
            raise ValueError("推算单价超出有效范围") from None
        if unit_price >= Decimal("100000000000000"):
            raise ValueError("推算单价超出有效范围")
        source = "CALCULATED"
    return {
        "invoice_type": payload.get("invoice_type", ""),
        "invoice_serial_number": payload.get("invoice_serial_number", ""),
        "quantity": quantity,
        "unit_price": unit_price,
        "unit_price_source": source,
        "is_tax_inclusive": payload.get("is_tax_inclusive"),
        "is_tax_inclusive_verified": payload.get("is_tax_inclusive") is not None,
        "tax_rate": payload.get("tax_rate"),
        "net_amount": net,
        "tax_amount": tax,
    }
