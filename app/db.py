from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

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
    return datetime.now(UTC).replace(microsecond=0).isoformat()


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
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    finally:
        conn.close()
    return "items" in tables and "alembic_version" not in tables


def _ensure_prelive_schema_extensions(db_path: Path) -> None:
    """Safely add pre-live columns/tables to an already-initialized local DB without wiping data."""
    if not db_path.exists():
        return
    conn = sqlite3.connect(str(db_path))
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        if "items" not in tables:
            return
        if "item_packages" not in tables:
            engine = create_engine(f"sqlite:///{db_path.as_posix()}")
            try:
                Base.metadata.create_all(engine, tables=[Base.metadata.tables["item_packages"]])
            finally:
                engine.dispose()

        if "stock_movements" in tables:
            sm_cols = {row[1] for row in conn.execute("PRAGMA table_info(stock_movements)").fetchall()}
            for col_name, ddl in (
                (
                    "package_id",
                    "ALTER TABLE stock_movements ADD COLUMN package_id INTEGER "
                    "REFERENCES item_packages(id) ON DELETE SET NULL",
                ),
                ("package_name_snapshot", "ALTER TABLE stock_movements ADD COLUMN package_name_snapshot TEXT"),
                ("package_quantity", "ALTER TABLE stock_movements ADD COLUMN package_quantity REAL"),
                ("package_size_snapshot", "ALTER TABLE stock_movements ADD COLUMN package_size_snapshot REAL"),
            ):
                if col_name not in sm_cols:
                    conn.execute(ddl)

        if "stocktake_lines" in tables:
            st_cols = {row[1] for row in conn.execute("PRAGMA table_info(stocktake_lines)").fetchall()}
            if "count_breakdown" not in st_cols:
                conn.execute("ALTER TABLE stocktake_lines ADD COLUMN count_breakdown TEXT NOT NULL DEFAULT ''")

        conn.commit()
    finally:
        conn.close()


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
    _ensure_prelive_schema_extensions(target)


def init_db(db_path: Path | None = None) -> None:
    target = db_path or get_db_path()
    run_migrations(target)
    with db_session(target) as conn:
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
                (key, value),
            )
