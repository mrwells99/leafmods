from leafmods.db import get_db
from flask_login import UserMixin

from .extensions import login_manager


class User(UserMixin):
    def __init__(self, id, username, email, is_admin=False):
        self.id = id
        self.username = username
        self.email = email
        self.is_admin = is_admin



@login_manager.user_loader
def load_user(user_id):
    with get_db() as (_, cursor):
        cursor.execute(
            "SELECT id, username, email, is_admin FROM users WHERE id = %s", (user_id,)
        )
        row = cursor.fetchone()
    if row:
        return User(row["id"], row["username"], row["email"], row["is_admin"])
    return None
