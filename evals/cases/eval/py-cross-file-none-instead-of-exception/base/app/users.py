from collections import namedtuple

User = namedtuple("User", "id email name")


class UserNotFound(Exception):
    pass


def find_user(db, user_id):
    row = db.execute("SELECT id, email, name FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise UserNotFound(user_id)
    return User(*row)
