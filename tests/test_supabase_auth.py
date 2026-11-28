"""Supabase Auth path, with Supabase's HTTP API faked (tests stay offline)."""
import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, supabase_auth
from app.db import SessionLocal
from app.main import app
from app.models import User
from app.seed import seed_users

from .conftest import PASSWORD


@pytest.fixture
def supa(monkeypatch):
    monkeypatch.setattr(config, "AUTH_BACKEND", "supabase")
    monkeypatch.setattr(config, "SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setattr(config, "SUPABASE_ANON_KEY", "anon")
    monkeypatch.setattr(config, "SUPABASE_SERVICE_KEY", "service")
    return monkeypatch


def _resp(status, body):
    return httpx.Response(status, json=body, request=httpx.Request("POST", "https://x"))


# ---------- the REST client ----------

def test_sign_in_success_and_wrong_password(supa):
    calls = []

    def fake_post(url, **kw):
        calls.append((url, kw))
        if kw["json"]["password"] == "right":
            return _resp(200, {"access_token": "jwt", "user": {"id": "uuid-1"}})
        return _resp(400, {"error": "invalid_grant"})

    supa.setattr(httpx, "post", fake_post)
    assert supabase_auth.sign_in("a@b.c", "right") == "uuid-1"
    assert supabase_auth.sign_in("a@b.c", "wrong") is None
    url, kw = calls[0]
    assert url == "https://proj.supabase.co/auth/v1/token"
    assert kw["params"] == {"grant_type": "password"} and kw["headers"]["apikey"] == "anon"


def test_sign_in_service_down_raises(supa):
    def boom(*a, **k):
        raise httpx.ConnectError("down")

    supa.setattr(httpx, "post", boom)
    with pytest.raises(supabase_auth.AuthServiceError):
        supabase_auth.sign_in("a@b.c", "x")
    supa.setattr(httpx, "post", lambda *a, **k: _resp(500, {}))
    with pytest.raises(supabase_auth.AuthServiceError):
        supabase_auth.sign_in("a@b.c", "x")


def test_ensure_user_creates_or_finds_existing(supa):
    supa.setattr(httpx, "post", lambda *a, **k: _resp(201, {"id": "new-id"}))
    assert supabase_auth.ensure_user("n@b.c", "pw") == "new-id"

    supa.setattr(httpx, "post", lambda *a, **k: _resp(422, {"msg": "already been registered"}))
    supa.setattr(httpx, "get", lambda *a, **k: _resp(200, {"users": [{"id": "old-id", "email": "N@b.c"}]}))
    assert supabase_auth.ensure_user("n@b.c", "pw") == "old-id"


def test_missing_config_is_an_auth_service_error(supa):
    supa.setattr(config, "SUPABASE_ANON_KEY", "")
    with pytest.raises(supabase_auth.AuthServiceError):
        supabase_auth.sign_in("a@b.c", "x")


# ---------- login through the app ----------

def _set_auth_id(username, value):
    with SessionLocal() as db:
        u = db.query(User).filter_by(username=username).one()
        u.auth_user_id = value
        db.commit()


def test_app_login_via_supabase(_started, supa):
    _set_auth_id("creator2", None)
    seen = {}

    def fake_sign_in(email, password):
        seen["email"] = email
        return "uuid-creator2" if password == "right-pw" else None

    supa.setattr(supabase_auth, "sign_in", fake_sign_in)
    c = TestClient(app)
    assert c.post("/api/login", json={"username": "creator2", "password": "nope"}).status_code == 401
    r = c.post("/api/login", json={"username": "creator2", "password": "right-pw"})
    assert r.status_code == 200 and seen["email"] == "creator2@example.com"
    assert c.get("/api/me").json()["username"] == "creator2"
    with SessionLocal() as db:  # first login links our user to the Supabase Auth user
        assert db.query(User).filter_by(username="creator2").one().auth_user_id == "uuid-creator2"

    # login by email works too
    assert TestClient(app).post("/api/login", json={"username": "creator2@example.com",
                                                    "password": "right-pw"}).status_code == 200
    # a different Supabase account behind the same email (re-created user) is refused
    supa.setattr(supabase_auth, "sign_in", lambda e, p: "someone-else")
    assert TestClient(app).post("/api/login", json={"username": "creator2", "password": "x"}).status_code == 401
    _set_auth_id("creator2", None)


def test_supabase_account_without_app_user_gets_nothing(_started, supa):
    supa.setattr(supabase_auth, "sign_in", lambda e, p: "uuid-stranger")
    r = TestClient(app).post("/api/login", json={"username": "stranger@example.com", "password": "pw"})
    assert r.status_code == 401  # no row in our users table = no roles = no access


def test_auth_service_down_is_friendly_503(_started, supa):
    def down(e, p):
        raise supabase_auth.AuthServiceError("unreachable")

    supa.setattr(supabase_auth, "sign_in", down)
    r = TestClient(app).post("/api/login", json={"username": "creator1", "password": PASSWORD})
    assert r.status_code == 503 and "not reachable" in r.json()["error"]


def test_seed_creates_supabase_users(_started, supa):
    created = []
    supa.setattr(supabase_auth, "ensure_user", lambda email, pw: created.append(email) or f"id-{email}")
    with SessionLocal() as db:
        ids = {u.username: u.auth_user_id for u in db.query(User)}
        for u in db.query(User):
            u.auth_user_id = None
        db.commit()
        seed_users(db, "pw")
        assert {u.username: u.auth_user_id for u in db.query(User)}["lead1"] == "id-lead1@example.com"
        for u in db.query(User):  # restore
            u.auth_user_id = ids[u.username]
        db.commit()
    assert "approver1@example.com" in created


def test_local_login_by_email(login, _started):
    r = TestClient(app).post("/api/login", json={"username": "approver1@example.com", "password": PASSWORD})
    assert r.status_code == 200


# ---------- key handling (the "Invalid Compact JWS" failure) ----------

def test_headers_for_legacy_and_new_keys():
    legacy = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.sig"
    assert config.supabase_headers(legacy) == {"apikey": legacy, "Authorization": f"Bearer {legacy}"}
    # new sb_secret_ keys are not JWTs: never sent as a Bearer token
    assert config.supabase_headers("sb_secret_abc123") == {"apikey": "sb_secret_abc123"}


def test_describe_key_never_reveals_the_key():
    assert config.describe_key("") == "missing"
    assert config.describe_key("eyJa.b.c").startswith("legacy JWT key")
    assert "MALFORMED" in config.describe_key("eyJabc.def")          # cut-off paste
    assert "WHITESPACE" in config.describe_key("eyJa.b.c \n")
    assert "UNRECOGNISED" in config.describe_key("hello")
    assert "secretvalue" not in config.describe_key("sb_secret_secretvalue")


def test_quoted_env_values_are_unwrapped(monkeypatch):
    monkeypatch.setenv("X_TEST_KEY", '"eyJa.b.c"')
    assert config._env("X_TEST_KEY") == "eyJa.b.c"
    monkeypatch.setenv("X_TEST_KEY", "  'https://x.supabase.co'  ")
    assert config._env("X_TEST_KEY") == "https://x.supabase.co"
