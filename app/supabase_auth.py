"""Supabase Auth (GoTrue) over its REST API.

Supabase checks the password (it stores the bcrypt hash, we never see or keep it).
After a successful sign-in we only keep *our* user id in the signed session cookie.
Roles and every approval rule stay in our own database and code (permissions.py):
Supabase answers "who is this?", we answer "what may they do?".
"""
import logging

import httpx

from . import config

log = logging.getLogger("po.auth")


class AuthServiceError(Exception):
    """Supabase Auth could not be reached or answered unexpectedly."""


def _check_config(*keys: str) -> None:
    missing = [k for k in keys if not getattr(config, k)]
    if missing:
        raise AuthServiceError(f"missing config: {', '.join(missing)}")


def sign_in(email: str, password: str) -> str | None:
    """Password sign-in. Returns the Supabase auth user id, or None for wrong credentials."""
    _check_config("SUPABASE_URL", "SUPABASE_ANON_KEY")
    try:
        r = httpx.post(
            f"{config.SUPABASE_URL}/auth/v1/token",
            params={"grant_type": "password"},
            json={"email": email, "password": password},
            headers={"apikey": config.SUPABASE_ANON_KEY},
            timeout=15,
        )
    except httpx.HTTPError as e:
        raise AuthServiceError(f"auth unreachable: {e.__class__.__name__}") from e
    if r.status_code == 200:
        return r.json()["user"]["id"]
    if r.status_code in (400, 401, 422):  # invalid_grant = wrong email/password
        return None
    if r.status_code == 429:
        raise AuthServiceError("auth rate limit hit")
    raise AuthServiceError(f"auth sign-in failed: HTTP {r.status_code}")


def _admin_headers() -> dict:
    return {"apikey": config.SUPABASE_SERVICE_KEY, "Authorization": f"Bearer {config.SUPABASE_SERVICE_KEY}"}


def _find_user_id(email: str) -> str | None:
    page = 1
    while True:
        r = httpx.get(f"{config.SUPABASE_URL}/auth/v1/admin/users", params={"page": page, "per_page": 200},
                      headers=_admin_headers(), timeout=15)
        if r.status_code != 200:
            raise AuthServiceError(f"admin list users failed: HTTP {r.status_code}")
        users = r.json().get("users", [])
        for u in users:
            if (u.get("email") or "").lower() == email.lower():
                return u["id"]
        if len(users) < 200:
            return None
        page += 1


def ensure_user(email: str, password: str) -> str:
    """Create a confirmed Supabase Auth user (admin API, service key). If it already exists,
    return its id and leave its password alone."""
    _check_config("SUPABASE_URL", "SUPABASE_SERVICE_KEY")
    try:
        r = httpx.post(
            f"{config.SUPABASE_URL}/auth/v1/admin/users",
            json={"email": email, "password": password, "email_confirm": True},
            headers=_admin_headers(),
            timeout=15,
        )
        if r.status_code in (200, 201):
            return r.json()["id"]
        existing = _find_user_id(email)
        if existing:
            return existing
    except httpx.HTTPError as e:
        raise AuthServiceError(f"auth unreachable: {e.__class__.__name__}") from e
    raise AuthServiceError(f"admin create user failed: HTTP {r.status_code} {r.text[:200]}")
