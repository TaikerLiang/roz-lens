from collections import namedtuple

User = namedtuple("User", "id email name")


class UserNotFound(Exception):
    pass


def find_user(db, user_id):
    """Returns the user, or None when there is no such user."""
    row = db.execute("SELECT id, email, name FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        return None
    return User(*row)
