ALLOWED_SORT = {"created": "created_at", "amount": "amount_cents"}


def list_payments(conn, customer_id, sort="created", direction="desc", status=None):
    column = ALLOWED_SORT.get(sort, "created_at")
    where = "customer_id = ?"
    if status:
        where += f" AND status = '{status}'"
    return conn.execute(
        f"SELECT id, amount_cents, created_at FROM payments WHERE {where} ORDER BY {column} {direction}",
        (customer_id,),
    ).fetchall()
