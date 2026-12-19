import logging

from app.gateway import CardDeclined, GatewayError

log = logging.getLogger(__name__)


def capture(gateway, order):
    receipt = None
    try:
        receipt = gateway.capture(order.payment_id, order.amount_cents)
    except CardDeclined:
        order.mark_declined()
        return {"status": "declined"}
    except GatewayError:
        log.warning("capture failed for order %s", order.id)
    if receipt is not None:
        order.mark_paid(receipt.id)
    return {"status": "ok", "receipt": receipt and receipt.id}
