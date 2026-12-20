import logging

from app.gateway import CardDeclined, GatewayError

log = logging.getLogger(__name__)


def capture(gateway, order):
    try:
        receipt = gateway.capture(order.payment_id, order.amount_cents)
    except CardDeclined:
        order.mark_declined()
        return {"status": "declined"}
    order.mark_paid(receipt.id)
    return {"status": "ok", "receipt": receipt.id}
