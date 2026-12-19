from app.users import UserNotFound, find_user


def send_receipt(db, mailer, order):
    try:
        user = find_user(db, order.user_id)
    except UserNotFound:
        return False
    mailer.send(user.email, f"Receipt for order {order.id}")
    return True
