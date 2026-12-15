from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

from app.config import BASE_DIR, settings
from app.models import Base


INITIAL_REVISION = "0001_initial_schema"

DEFAULT_SETTINGS: dict[str, str] = {
    "currency_symbol": "$",
    "currency_name": "USD",
    "currency_position": "prefix",
    "default_language": "uk",
    "shop_name": "Coffee Shop",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_db_path() -> Path:
    return Path(settings.db_path)


def make_alembic_config(db_path: Path | None = None) -> Config:
    target = (db_path or get_db_path()).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{target.as_posix()}")
    cfg.attributes["skip_logging_config"] = True
    return cfg


def connect_db(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect_db(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _is_legacy_untracked_db(db_path: Path) -> bool:
    if not db_path.exists():
        return False
    conn = sqlite3.connect(str(db_path))
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    finally:
        conn.close()
    return "items" in tables and "alembic_version" not in tables


def run_migrations(db_path: Path | None = None) -> None:
    target = (db_path or get_db_path()).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    cfg = make_alembic_config(target)

    if _is_legacy_untracked_db(target):
        # Adopt an existing pre-Alembic database without losing data
        engine = create_engine(f"sqlite:///{target.as_posix()}")
        try:
            Base.metadata.create_all(engine)
        finally:
            engine.dispose()
        command.stamp(cfg, INITIAL_REVISION)

    command.upgrade(cfg, "head")


def init_db(db_path: Path | None = None) -> None:
    target = db_path or get_db_path()
    run_migrations(target)
    with db_session(target) as conn:
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
                (key, value),
            )
