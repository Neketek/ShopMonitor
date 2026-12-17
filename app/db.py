from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from app.config import BASE_DIR, settings
from app.models import Base

INITIAL_REVISION = "0001_initial_schema"
HEAD_REVISION = "0002_integrity_hardening"

DEFAULT_SETTINGS: dict[str, str] = {
    "currency_symbol": "$",
    "currency_name": "USD",
    "currency_position": "prefix",
    "default_language": "uk",
    "shop_name": "Coffee Shop",
}


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def local_date_range_to_utc_bounds(d_from: date, d_to: date) -> tuple[str, str]:
    """Convert inclusive local calendar dates [d_from, d_to] into [start_utc, end_exclusive_utc)."""
    start_local = datetime.combine(d_from, time.min).astimezone()
    end_local = datetime.combine(d_to + timedelta(days=1), time.min).astimezone()
    return (
        start_local.astimezone(UTC).replace(microsecond=0).isoformat(),
        end_local.astimezone(UTC).replace(microsecond=0).isoformat(),
    )


def date_to_utc_noon_iso(d_str: str) -> str:
    """Convert a YYYY-MM-DD local calendar date to canonical UTC ISO at local noon."""
    parsed = date.fromisoformat(d_str)
    noon_local = datetime.combine(parsed, time(12, 0)).astimezone()
    return noon_local.astimezone(UTC).replace(microsecond=0).isoformat()


def escape_like(value: str) -> str:
    """Escape SQL LIKE wildcards (%, _, \\) and lower-case using full Unicode folding."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_").lower()


def _py_lower(value: str | None) -> str | None:
    if value is None:
        return None
    return str(value).lower()


def get_db_path() -> Path:
    return Path(settings.db_path)


def _sqlite_url(target: Path) -> URL:
    return URL.create("sqlite", database=str(target.resolve()))


def make_alembic_config(db_path: Path | None = None) -> Config:
    target = (db_path or get_db_path()).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    url_obj = _sqlite_url(target)
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    # Escape '%' for Python ConfigParser interpolation (valid NTFS path character on Windows)
    cfg.set_main_option("script_location", str(BASE_DIR / "alembic").replace("%", "%%"))
    cfg.set_main_option("sqlalchemy.url", url_obj.render_as_string(hide_password=False).replace("%", "%%"))
    cfg.attributes["sqlalchemy_url_obj"] = url_obj
    cfg.attributes["skip_logging_config"] = True
    return cfg


def connect_db(db_path: Path | None = None, *, isolation_level: str | None = "") -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0, check_same_thread=False, isolation_level=isolation_level)
    conn.row_factory = sqlite3.Row
    # Set busy_timeout BEFORE any PRAGMA that may touch the DB header/locks
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    # Full Unicode/Cyrillic case-folding function for LIKE search & ORDER BY
    conn.create_function("PY_LOWER", 1, _py_lower, deterministic=True)
    return conn


@contextmanager
def db_session(db_path: Path | None = None, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    conn = connect_db(db_path, isolation_level=None if write else "")
    try:
        if write:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        if conn.in_transaction:
            conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def _is_legacy_untracked_db(db_path: Path) -> bool:
    if not db_path.exists():
        return False
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    finally:
        conn.close()
    return "items" in tables and "alembic_version" not in tables


def _ensure_prelive_schema_extensions(db_path: Path) -> None:
    """Safely add pre-live columns/tables to an already-initialized local DB without wiping data."""
    if not db_path.exists():
        return
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        conn.execute("PRAGMA busy_timeout=5000;")
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        if "items" not in tables:
            return
        if "item_packages" not in tables:
            engine = create_engine(_sqlite_url(db_path))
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
        engine = create_engine(_sqlite_url(target))
        try:
            Base.metadata.create_all(engine)
        finally:
            engine.dispose()
        command.stamp(cfg, HEAD_REVISION)
    else:
        _ensure_prelive_schema_extensions(target)
        command.upgrade(cfg, "head")


def init_db(db_path: Path | None = None) -> None:
    target = db_path or get_db_path()
    run_migrations(target)
    conn = connect_db(target)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
    finally:
        conn.close()
    with db_session(target, write=True) as conn:
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
                (key, value),
            )
