import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_tmp = tempfile.mkdtemp(prefix="po_test_")
# Tests are fully offline: pin every setting so a developer's .env (real Supabase keys)
# can never leak in. load_dotenv() does not override variables that are already set.
os.environ.update({
    "DATABASE_URL": f"sqlite:///{_tmp}/test.db",
    "AUTH_BACKEND": "local",
    "SUPABASE_URL": "",
    "SUPABASE_ANON_KEY": "",
    "SUPABASE_SERVICE_KEY": "",
    "SEED_EMAIL_DOMAIN": "example.com",
    "SESSION_HTTPS_ONLY": "false",
    "STORAGE_BACKEND": "local",
    "LOCAL_STORAGE_DIR": f"{_tmp}/files",
    "SEED_USER_PASSWORD": "test-pass-123",
    "SECRET_KEY": "test-secret",
})
os.chdir(ROOT)  # templates/static are resolved relative to the project root
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

SAMPLES = ROOT / "samples"
PASSWORD = "test-pass-123"


@pytest.fixture(scope="session")
def _started():
    with TestClient(app) as c:  # runs startup: create tables + seed users
        yield c


@pytest.fixture
def login(_started):
    def _login(username: str) -> TestClient:
        c = TestClient(app, raise_server_exceptions=False)
        r = c.post("/api/login", json={"username": username, "password": PASSWORD})
        assert r.status_code == 200, r.text
        return c
    return _login


def upload(client: TestClient, name: str):
    with open(SAMPLES / name, "rb") as f:
        return client.post("/api/pos/upload", files={"file": (name, f, "application/pdf")})
