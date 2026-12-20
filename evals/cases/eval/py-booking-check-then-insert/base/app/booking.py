import sqlite3


class SlotTaken(Exception):
    pass


def book(conn, room_id, slot, user_id):
    try:
        with conn:
            conn.execute("INSERT INTO bookings(room_id, slot, user_id) VALUES (?, ?, ?)", (room_id, slot, user_id))
    except sqlite3.IntegrityError:
        raise SlotTaken(slot) from None
