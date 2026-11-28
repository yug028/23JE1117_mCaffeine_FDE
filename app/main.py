import logging
import sys
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from . import config
from .db import SessionLocal, engine, init_db

# Timestamped logs to stdout -> visible in Render's log viewer.
logging.basicConfig(
    stream=sys.stdout,
    level=config.LOG_LEVEL,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
log = logging.getLogger("po.app")

if not config.SECRET_KEY:
    if config.DATABASE_URL.startswith("sqlite"):
        config.SECRET_KEY = "dev-only-insecure-key"
        log.warning("SECRET_KEY not set; using an insecure development key (local SQLite only).")
    else:
        raise RuntimeError("SECRET_KEY must be set in production")

@asynccontextmanager
async def lifespan(_app):
    startup()
    yield


app = FastAPI(title="PEP Brands PO Approvals", docs_url="/api/docs", redoc_url=None, lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=config.SECRET_KEY,
    session_cookie="po_session",
    max_age=8 * 3600,
    same_site="lax",  # blocks cross-site POSTs carrying the cookie (basic CSRF protection)
    https_only=config.SESSION_HTTPS_ONLY,
)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.middleware("http")
async def request_log(request: Request, call_next):
    rid = uuid.uuid4().hex[:8]
    request.state.rid = rid
    start = time.perf_counter()
    response = await call_next(request)
    ms = (time.perf_counter() - start) * 1000
    if request.url.path != "/health" or response.status_code != 200:
        log.info("rid=%s %s %s -> %s (%.0f ms)", rid, request.method, request.url.path, response.status_code, ms)
    response.headers["X-Request-ID"] = rid
    return response


def _wants_json(request: Request) -> bool:
    return request.url.path.startswith("/api") or "application/json" in request.headers.get("accept", "")


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    if _wants_json(request):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
    if exc.status_code == 401:
        return RedirectResponse("/login", status_code=303)
    from .routes_web import render, session_user
    message = exc.detail["message"] if isinstance(exc.detail, dict) else exc.detail
    return render(request, "error.html", session_user(request), status_code=exc.status_code,
                  code=exc.status_code, message=message)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"error": "Invalid request.", "fields": [e.get("loc") for e in exc.errors()]}, status_code=422)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    # Full traceback goes to the logs with the request id; the user sees a friendly message only.
    rid = getattr(request.state, "rid", "-")
    log.exception("rid=%s unhandled error on %s %s", rid, request.method, request.url.path)
    msg = f"Something went wrong on our side. Please try again. (Reference: {rid})"
    if _wants_json(request):
        return JSONResponse({"error": msg}, status_code=500)
    from .routes_web import render
    try:
        from .routes_web import session_user
        user = session_user(request)
    except Exception:  # the database itself may be the problem
        user = None
    return render(request, "error.html", user, status_code=500, code=500, message=msg)


@app.get("/health")
def health():
    """OK only if the app is up AND the database answers."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        log.error("health check: database unreachable: %s", e.__class__.__name__)
        return JSONResponse({"status": "error", "database": "unreachable"}, status_code=503)
    return {"status": "ok", "database": "ok"}


def _config_warnings() -> None:
    """Name missing settings in the logs at boot, instead of failing on the first login/upload."""
    needed = []
    if config.AUTH_BACKEND == "supabase":
        needed += ["SUPABASE_URL", "SUPABASE_ANON_KEY"]
    if config.STORAGE_BACKEND == "supabase":
        needed += ["SUPABASE_URL", "SUPABASE_SERVICE_KEY"]
    for name in sorted(set(needed)):
        if not getattr(config, name):
            log.error("config: %s is not set", name)
    # Log the *shape* of each key (type + length), never the key, so a wrong paste is obvious.
    for name in ("SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY"):
        if name in needed:
            shape = config.describe_key(getattr(config, name))
            log.log(logging.ERROR if any(w in shape for w in ("MALFORMED", "UNRECOGNISED", "WHITESPACE"))
                    else logging.INFO, "config: %s = %s", name, shape)
    if config.STORAGE_BACKEND == "supabase" and config.SUPABASE_SERVICE_KEY.startswith(("sb_publishable_",)):
        log.error("config: SUPABASE_SERVICE_KEY is a *publishable* key; it must be the secret/service_role key")


def startup():
    _config_warnings()
    try:
        init_db()
        if config.SEED_USER_PASSWORD:
            from .seed import seed_users
            with SessionLocal() as db:
                seed_users(db, config.SEED_USER_PASSWORD)
        log.info("startup complete (db=%s, auth=%s, storage=%s)",
                 engine.dialect.name, config.AUTH_BACKEND, config.STORAGE_BACKEND)
    except Exception:
        # Keep the process up so /health can report the problem instead of a crash loop.
        log.exception("startup: database initialisation or user seeding failed")


from . import routes_api, routes_web  # noqa: E402

app.include_router(routes_api.router)
app.include_router(routes_web.router)
