"""PDF storage. Production: a *private* Supabase Storage bucket, opened through short-lived signed links.
Local filesystem storage exists only for development and tests (Render's disk is wiped on restart).
"""
import logging
import uuid
from pathlib import Path

import httpx

from . import config

log = logging.getLogger("po.storage")


class StorageError(Exception):
    pass


def new_key(filename: str) -> str:
    return f"pos/{uuid.uuid4().hex}.pdf"


class SupabaseStorage:
    def __init__(self) -> None:
        if not (config.SUPABASE_URL and config.SUPABASE_SERVICE_KEY):
            raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set for STORAGE_BACKEND=supabase")
        self.base = f"{config.SUPABASE_URL}/storage/v1"
        self.headers = {
            "Authorization": f"Bearer {config.SUPABASE_SERVICE_KEY}",
            "apikey": config.SUPABASE_SERVICE_KEY,
        }

    def put(self, key: str, data: bytes) -> None:
        url = f"{self.base}/object/{config.SUPABASE_BUCKET}/{key}"
        try:
            r = httpx.post(url, content=data, headers={**self.headers, "Content-Type": "application/pdf"}, timeout=30)
        except httpx.HTTPError as e:
            raise StorageError(f"storage unreachable: {e.__class__.__name__}") from e
        if r.status_code >= 300:
            # Log status and Supabase's message, never the key/headers.
            raise StorageError(f"upload failed: HTTP {r.status_code} {r.text[:200]}")

    def signed_url(self, key: str) -> str:
        url = f"{self.base}/object/sign/{config.SUPABASE_BUCKET}/{key}"
        try:
            r = httpx.post(url, json={"expiresIn": config.SIGNED_URL_SECONDS}, headers=self.headers, timeout=15)
        except httpx.HTTPError as e:
            raise StorageError(f"storage unreachable: {e.__class__.__name__}") from e
        if r.status_code >= 300:
            raise StorageError(f"sign failed: HTTP {r.status_code} {r.text[:200]}")
        signed = r.json().get("signedURL") or r.json().get("signedUrl")
        return f"{config.SUPABASE_URL}/storage/v1{signed}"

    def get(self, key: str) -> bytes:  # pragma: no cover - not used by the web flow
        raise NotImplementedError


class LocalStorage:
    def __init__(self) -> None:
        self.root = Path(config.LOCAL_STORAGE_DIR)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise StorageError("invalid key")
        return p

    def put(self, key: str, data: bytes) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def signed_url(self, key: str) -> str:
        # Local mode: served by an authenticated route that re-checks permissions.
        return ""

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()


_storage = None


def get_storage():
    global _storage
    if _storage is None:
        _storage = SupabaseStorage() if config.STORAGE_BACKEND == "supabase" else LocalStorage()
    return _storage
