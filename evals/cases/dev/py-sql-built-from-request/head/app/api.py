from flask import Blueprint, g, jsonify, request

from app.repo import list_payments

bp = Blueprint("payments", __name__)


@bp.get("/payments")
def payments():
    rows = list_payments(g.db, g.customer_id, request.args.get("sort", "created"), request.args.get("direction", "desc"), request.args.get("status"))
    return jsonify([dict(r) for r in rows])
