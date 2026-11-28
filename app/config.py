"""All configuration comes from environment variables (see .env.example).

Nothing secret is hard-coded. For local development a .env file is loaded if present.
"""
import os

from dotenv import load_dotenv

load_dotenv()


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite:///./local.db")
    # Supabase / Neon hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the driver name.
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _database_url()
SECRET_KEY = os.getenv("SECRET_KEY", "")
# Cookies are only sent over HTTPS in production (Render terminates TLS for us).
SESSION_HTTPS_ONLY = _bool("SESSION_HTTPS_ONLY", False)

# Object storage: "supabase" in production, "local" only for development/tests.
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "")
SUPABASE_BUCKET = os.getenv("SUPABASE_BUCKET", "po-pdfs")
LOCAL_STORAGE_DIR = os.getenv("LOCAL_STORAGE_DIR", "./local_storage")
SIGNED_URL_SECONDS = int(os.getenv("SIGNED_URL_SECONDS", "300"))

# Who checks passwords: "supabase" (Supabase Auth, production) or "local" (bcrypt in our DB; dev/tests).
AUTH_BACKEND = os.getenv("AUTH_BACKEND", "local").strip().lower()
# Public "anon" key: used server-side only, for the password sign-in call.
SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY", "")

# Demo users are created on startup only when this is set.
SEED_USER_PASSWORD = os.getenv("SEED_USER_PASSWORD", "")
# Test users get emails like creator1@<domain> (Supabase Auth logs in by email).
SEED_EMAIL_DOMAIN = os.getenv("SEED_EMAIL_DOMAIN", "example.com")

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
