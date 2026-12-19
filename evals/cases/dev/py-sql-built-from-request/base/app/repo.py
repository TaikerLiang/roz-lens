ALLOWED_SORT = {"created": "created_at", "amount": "amount_cents"}


def list_payments(conn, customer_id, sort="created"):
    column = ALLOWED_SORT.get(sort, "created_at")
    return conn.execute(
        f"SELECT id, amount_cents, created_at FROM payments WHERE customer_id = ? ORDER BY {column} DESC",
        (customer_id,),
    ).fetchall()
