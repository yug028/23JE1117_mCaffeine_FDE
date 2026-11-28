"""All configuration comes from environment variables (see .env.example).

Nothing secret is hard-coded. For local development a .env file is loaded if present.
"""
import os

from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str = "") -> str:
    """A variable that is missing OR left blank (e.g. `LOG_LEVEL=` copied from .env.example)
    falls back to the default, instead of becoming an empty string."""
    value = (os.getenv(name) or "").strip()
    # Pasted values sometimes arrive wrapped in quotes ("eyJ..."), which breaks keys and URLs.
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value if value else default


def supabase_headers(key: str) -> dict:
    """Headers for calling Supabase with a key.

    Legacy keys (anon / service_role) are JWTs (eyJ...) and go in both `apikey` and
    `Authorization: Bearer`. The newer sb_publishable_ / sb_secret_ keys are not JWTs: they
    must only be sent as `apikey` (Supabase's gateway turns them into a JWT itself); sending
    one as a Bearer token gives "Invalid Compact JWS".
    """
    headers = {"apikey": key}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def describe_key(key: str) -> str:
    """Safe description of a key for logs: its type and length, never its value."""
    if not key:
        return "missing"
    if key.startswith("eyJ"):
        kind = "legacy JWT key" if key.count(".") == 2 else "MALFORMED JWT (should have exactly 2 dots)"
    elif key.startswith("sb_secret_"):
        kind = "new secret key"
    elif key.startswith("sb_publishable_"):
        kind = "new publishable key"
    else:
        kind = "UNRECOGNISED format"
    bad = " CONTAINS WHITESPACE" if any(c.isspace() for c in key) else ""
    return f"{kind}, {len(key)} chars{bad}"


def _bool(name: str, default: bool = False) -> bool:
    return _env(name, str(default)).lower() in {"1", "true", "yes", "on"}


def _database_url() -> str:
    url = _env("DATABASE_URL", "sqlite:///./local.db")
    # Supabase / Neon hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the driver name.
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _database_url()
SECRET_KEY = _env("SECRET_KEY", "")
# Cookies are only sent over HTTPS in production (Render terminates TLS for us).
SESSION_HTTPS_ONLY = _bool("SESSION_HTTPS_ONLY", False)

# Object storage: "supabase" in production, "local" only for development/tests.
STORAGE_BACKEND = _env("STORAGE_BACKEND", "local").lower()
SUPABASE_URL = _env("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_KEY = _env("SUPABASE_SERVICE_KEY", "")
SUPABASE_BUCKET = _env("SUPABASE_BUCKET", "po-pdfs")
LOCAL_STORAGE_DIR = _env("LOCAL_STORAGE_DIR", "./local_storage")
SIGNED_URL_SECONDS = int(_env("SIGNED_URL_SECONDS", "300"))

# Who checks passwords: "supabase" (Supabase Auth, production) or "local" (bcrypt in our DB; dev/tests).
AUTH_BACKEND = _env("AUTH_BACKEND", "local").lower()
# Public "anon" key: used server-side only, for the password sign-in call.
SUPABASE_ANON_KEY = _env("SUPABASE_ANON_KEY", "")

# Demo users are created on startup only when this is set.
SEED_USER_PASSWORD = _env("SEED_USER_PASSWORD", "")
# Test users get emails like creator1@<domain> (Supabase Auth logs in by email).
SEED_EMAIL_DOMAIN = _env("SEED_EMAIL_DOMAIN", "example.com")

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
LOG_LEVEL = _env("LOG_LEVEL", "INFO").upper()
