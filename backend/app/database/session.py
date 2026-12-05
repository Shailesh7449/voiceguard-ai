"""Database engine, session factory, and schema initialization."""

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Declarative base for all VoiceGuard ORM models."""


def _ensure_sqlite_parent_dir(database_url: str) -> None:
    if database_url.startswith("sqlite:///") and not database_url.endswith(":memory:"):
        raw_path = database_url.removeprefix("sqlite:///")
        db_file = Path(raw_path)
        db_file.parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine configured for SQLite or PostgreSQL."""
    _ensure_sqlite_parent_dir(database_url)
    is_sqlite = database_url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(
        database_url,
        connect_args=connect_args,
        pool_pre_ping=True,
        future=True,
    )

    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a transactional sessionmaker bound to the engine."""
    return sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)


def _ensure_missing_columns(engine: Engine) -> None:
    """Safely add additive columns to pre-existing SQLite/PostgreSQL tables idempotently."""
    inspector = inspect(engine)
    migrations: dict[str, list[tuple[str, str]]] = {
        "calls": [("language_probability", "FLOAT")],
        "audit_runs": [
            ("fraud_risk_score", "FLOAT"),
            ("fraud_risk_level", "VARCHAR(16)"),
            ("policy_violation_score", "FLOAT"),
        ],
    }
    with engine.begin() as conn:
        for table_name, cols in migrations.items():
            if not inspector.has_table(table_name):
                continue
            existing = {c["name"] for c in inspector.get_columns(table_name)}
            for col_name, col_type in cols:
                if col_name not in existing:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"))


def init_db(engine: Engine) -> None:
    """Create all tables, apply additive column migrations, and seed default versioned policies."""
    from app.database import models  # noqa: F401
    from app.database.seed import seed_default_policies

    Base.metadata.create_all(bind=engine)
    _ensure_missing_columns(engine)
    session_factory = create_session_factory(engine)
    with session_factory() as db:
        seed_default_policies(db)
        db.commit()


def get_db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield a database session and ensure closure."""
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
