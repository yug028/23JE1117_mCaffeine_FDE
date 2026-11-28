"""Create the four test users. Run on startup when SEED_USER_PASSWORD is set, or by hand:

    python -m app.seed

AUTH_BACKEND=supabase: each user is created in Supabase Auth (admin API, email pre-confirmed)
and linked to a row in our users table, which holds the roles.
AUTH_BACKEND=local: the bcrypt hash is stored in our users table.
"""
import logging

from sqlalchemy.orm import Session

from . import config, supabase_auth
from .models import User
from .security import hash_password

log = logging.getLogger("po.seed")

USERS = [
    # username, display name, creator, approver
    ("creator1", "Creator One (Ops)", True, False),
    ("creator2", "Creator Two (Ops)", True, False),
    ("approver1", "Approver One (Finance)", False, True),
    ("lead1", "Lead One (Ops + Finance)", True, True),
]


def seed_users(db: Session, password: str) -> None:
    created = 0
    for username, name, is_creator, is_approver in USERS:
        email = f"{username}@{config.SEED_EMAIL_DOMAIN}"
        user = db.query(User).filter_by(username=username).one_or_none()
        if user is None:
            user = User(username=username, email=email, display_name=name,
                        is_creator=is_creator, is_approver=is_approver)
            db.add(user)
            created += 1
        if config.AUTH_BACKEND == "supabase":
            if user.auth_user_id is None:
                # Creates the Supabase Auth user, or finds it if it already exists (password untouched).
                user.auth_user_id = supabase_auth.ensure_user(user.email, password)
        elif not user.password_hash:
            user.password_hash = hash_password(password)
    db.commit()
    log.info("test users ready (%d new, auth=%s)", created, config.AUTH_BACKEND)


if __name__ == "__main__":
    from .db import SessionLocal, init_db

    if not config.SEED_USER_PASSWORD:
        raise SystemExit("Set SEED_USER_PASSWORD first")
    init_db()
    with SessionLocal() as db:
        seed_users(db, config.SEED_USER_PASSWORD)
    print("Users ready:", ", ".join(f"{u[0]} ({u[0]}@{config.SEED_EMAIL_DOMAIN})" for u in USERS))
