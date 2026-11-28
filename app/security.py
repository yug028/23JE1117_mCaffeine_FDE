"""Login (Supabase Auth in production, bcrypt locally) and the 'who is calling?' dependency."""
import logging

import bcrypt
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from . import config, supabase_auth
from .db import get_db
from .models import User

log = logging.getLogger("po.auth")


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


# A real hash to compare against when the username does not exist, so a wrong username
# takes as long as a wrong password (no user-enumeration through timing).
_DUMMY_HASH = hash_password("not-a-real-password")


def _find_user(db: Session, identifier: str) -> User | None:
    ident = (identifier or "").strip().lower()
    col = User.email if "@" in ident else User.username
    return db.query(User).filter(col == ident).one_or_none()


def authenticate(db: Session, identifier: str, password: str) -> User | None:
    """Log in with username or email. Returns the user, or None for wrong credentials.

    AUTH_BACKEND=supabase: Supabase Auth checks the password; the user must also exist in our
    users table (that is where roles live), so a Supabase account alone grants nothing.
    """
    user = _find_user(db, identifier)
    if config.AUTH_BACKEND == "supabase":
        if user is None or not password:
            return None
        try:
            auth_id = supabase_auth.sign_in(user.email, password)
        except supabase_auth.AuthServiceError as e:
            log.error("login: Supabase Auth problem: %s", e)
            raise HTTPException(status_code=503, detail="The login service is not reachable right now. Try again shortly.")
        if auth_id is None:
            return None
        if user.auth_user_id is None:  # first login after seeding by email: link the accounts
            user.auth_user_id = auth_id
            db.commit()
        return user if user.auth_user_id == auth_id else None

    if user is None or not user.password_hash:
        verify_password(password or "", _DUMMY_HASH)
        return None
    return user if verify_password(password or "", user.password_hash) else None


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    uid = request.session.get("uid")
    if uid is None:
        return None
    return db.get(User, uid)


def require_user(user: User | None = Depends(optional_user)) -> User:
    """Rule 1: a request with no valid login is refused with 401."""
    if user is None:
        raise HTTPException(status_code=401, detail="Please log in.")
    return user
