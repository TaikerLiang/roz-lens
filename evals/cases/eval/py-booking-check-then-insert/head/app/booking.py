class SlotTaken(Exception):
    pass


def is_free(conn, room_id, slot):
    row = conn.execute("SELECT 1 FROM bookings WHERE room_id = ? AND slot = ?", (room_id, slot)).fetchone()
    return row is None


def book(conn, room_id, slot, user_id):
    if not is_free(conn, room_id, slot):
        raise SlotTaken(slot)
    with conn:
        conn.execute("INSERT INTO bookings(room_id, slot, user_id) VALUES (?, ?, ?)", (room_id, slot, user_id))
