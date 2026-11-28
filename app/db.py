from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config


class Base(DeclarativeBase):
    pass


_connect_args = {"check_same_thread": False} if config.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(
    config.DATABASE_URL,
    connect_args=_connect_args,
    pool_pre_ping=True,  # free-tier Postgres drops idle connections; re-check before use
    pool_recycle=300,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# In Postgres the action history is append-only at the database level too:
# even someone with direct SQL access through the app's role cannot UPDATE or DELETE it.
_APPEND_ONLY_SQL = [
    """
    CREATE OR REPLACE FUNCTION action_history_append_only() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'action_history is append-only';
    END;
    $$ LANGUAGE plpgsql;
    """,
    "DROP TRIGGER IF EXISTS action_history_no_change ON action_history;",
    """
    CREATE TRIGGER action_history_no_change
    BEFORE UPDATE OR DELETE ON action_history
    FOR EACH ROW EXECUTE FUNCTION action_history_append_only();
    """,
    # Supabase exposes tables in the public schema through its Data API (PostgREST) to anyone
    # holding the anon key. RLS with no policies = that API can read/write nothing.
    # The app connects as the table owner (postgres), which RLS does not restrict.
    "ALTER TABLE users ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE purchase_orders ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE line_items ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE action_history ENABLE ROW LEVEL SECURITY;",
]


def init_db() -> None:
    from . import models  # noqa: F401  (registers tables)

    Base.metadata.create_all(engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            for stmt in _APPEND_ONLY_SQL:
                conn.execute(text(stmt))
