from __future__ import annotations

import os
import sqlite3
import time as time_mod
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from app.config import BASE_DIR, settings
from app.models import Base

INITIAL_REVISION = "0001_initial_schema"
HEAD_REVISION = "0005_suppliers_and_receipt_comments"

MIN_SAFE_DATE = date(1971, 1, 1)
MAX_SAFE_DATE = date(2998, 12, 31)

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
    if d_from < MIN_SAFE_DATE or d_from > MAX_SAFE_DATE or d_to < MIN_SAFE_DATE or d_to > MAX_SAFE_DATE:
        raise ValueError(f"Dates must be between {MIN_SAFE_DATE.isoformat()} and {MAX_SAFE_DATE.isoformat()}")
    try:
        start_local = datetime.combine(d_from, time.min).astimezone()
        end_local = datetime.combine(d_to + timedelta(days=1), time.min).astimezone()
        return (
            start_local.astimezone(UTC).replace(microsecond=0).isoformat(),
            end_local.astimezone(UTC).replace(microsecond=0).isoformat(),
        )
    except (OSError, OverflowError) as exc:
        raise ValueError("Date is out of supported local timezone range") from exc


def date_to_utc_noon_iso(d_str: str) -> str:
    """Convert a YYYY-MM-DD local calendar date to canonical UTC ISO at local noon."""
    parsed = date.fromisoformat(d_str)
    if parsed < MIN_SAFE_DATE or parsed > MAX_SAFE_DATE:
        raise ValueError(f"Date must be between {MIN_SAFE_DATE.isoformat()} and {MAX_SAFE_DATE.isoformat()}")
    try:
        noon_local = datetime.combine(parsed, time(12, 0)).astimezone()
        return noon_local.astimezone(UTC).replace(microsecond=0).isoformat()
    except (OSError, OverflowError) as exc:
        raise ValueError("Date is out of supported local timezone range") from exc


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


def _has_user_tables(db_path: Path) -> bool:
    if not db_path.exists() or db_path.stat().st_size == 0:
        return False
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        conn.execute("PRAGMA busy_timeout=5000;")
        row = conn.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version' LIMIT 1"
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def _is_legacy_untracked_db(db_path: Path) -> bool:
    if not db_path.exists() or db_path.stat().st_size == 0:
        return False
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        conn.execute("PRAGMA busy_timeout=5000;")
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    finally:
        conn.close()
    return "items" in tables and "alembic_version" not in tables


def _get_current_revisions(db_path: Path) -> set[str]:
    if not db_path.exists() or db_path.stat().st_size == 0:
        return set()
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        conn.execute("PRAGMA busy_timeout=5000;")
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'alembic_version'"
        ).fetchone()
        if not has_table:
            return set()
        return {str(row[0]) for row in conn.execute("SELECT version_num FROM alembic_version").fetchall()}
    finally:
        conn.close()


def _needs_prelive_schema_extensions(db_path: Path) -> bool:
    """Return True if an existing DB is missing any 0001-era additive tables or columns."""
    if not db_path.exists() or db_path.stat().st_size == 0:
        return False
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        conn.execute("PRAGMA busy_timeout=5000;")
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        if "items" not in tables:
            return False
        if any(t not in tables for t in ("categories", "item_packages")):
            return True
        item_cols = {row[1] for row in conn.execute("PRAGMA table_info(items)").fetchall()}
        if "category_id" not in item_cols:
            return True
        if "recipes" in tables:
            rec_cols = {row[1] for row in conn.execute("PRAGMA table_info(recipes)").fetchall()}
            if "category_id" not in rec_cols:
                return True
        if "stock_movements" in tables:
            sm_cols = {row[1] for row in conn.execute("PRAGMA table_info(stock_movements)").fetchall()}
            if any(
                c not in sm_cols
                for c in ("package_id", "package_name_snapshot", "package_quantity", "package_size_snapshot")
            ):
                return True
        if "stocktake_lines" in tables:
            st_cols = {row[1] for row in conn.execute("PRAGMA table_info(stocktake_lines)").fetchall()}
            if "count_breakdown" not in st_cols:
                return True
        return False
    finally:
        conn.close()


def backup_database_file(db_path: Path | None = None, *, reason: str = "pre-migration") -> Path | None:
    """Create a consistent atomic SQLite backup in `<db_dir>/backups/` and return its path."""
    target = (db_path or get_db_path()).resolve()
    if not target.exists() or target.stat().st_size == 0:
        return None

    backups_dir = target.parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    backup_file = backups_dir / f"{target.stem}-{reason}-{stamp}.db"
    tmp_file = backups_dir / f".{target.stem}-{reason}-{stamp}.tmp"

    src = sqlite3.connect(str(target), timeout=5.0)
    dst = sqlite3.connect(str(tmp_file))
    try:
        src.execute("PRAGMA busy_timeout=5000;")
        src.backup(dst)
    except Exception:
        dst.close()
        src.close()
        tmp_file.unlink(missing_ok=True)
        raise
    else:
        dst.close()
        src.close()
        os.replace(tmp_file, backup_file)

    return backup_file


def _needs_migration(db_path: Path, cfg: Config) -> tuple[bool, str]:
    """Return (needs_backup_and_migration, current_state_label) for an existing populated DB."""
    if not _has_user_tables(db_path):
        return False, "empty"
    if _is_legacy_untracked_db(db_path):
        return True, "legacy (no alembic_version)"
    current_revs = _get_current_revisions(db_path)
    target_heads = set(ScriptDirectory.from_config(cfg).get_heads())
    if current_revs != target_heads:
        return True, ", ".join(sorted(current_revs)) or "none"
    if _needs_prelive_schema_extensions(db_path):
        return True, ", ".join(sorted(current_revs)) or "prelive"
    return False, ", ".join(sorted(current_revs))


def _ensure_prelive_schema_extensions(db_path: Path) -> None:
    """Safely add 0001-era columns/tables to pre-Alembic or pre-live local DBs without wiping data."""
    if not db_path.exists():
        return
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        conn.execute("PRAGMA busy_timeout=5000;")
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        if "items" not in tables:
            return
        missing_tables = [t for t in ("categories", "item_packages") if t not in tables]
        if missing_tables:
            engine = create_engine(_sqlite_url(db_path))
            try:
                Base.metadata.create_all(engine, tables=[Base.metadata.tables[t] for t in missing_tables])
            finally:
                engine.dispose()

        item_cols = {row[1] for row in conn.execute("PRAGMA table_info(items)").fetchall()}
        if "category_id" not in item_cols:
            conn.execute(
                "ALTER TABLE items ADD COLUMN category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_items_category ON items(category_id)")

        if "recipes" in tables:
            rec_cols = {row[1] for row in conn.execute("PRAGMA table_info(recipes)").fetchall()}
            if "category_id" not in rec_cols:
                conn.execute(
                    "ALTER TABLE recipes ADD COLUMN category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL"
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_recipes_category ON recipes(category_id)")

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


@contextmanager
def _migration_file_lock(db_path: Path) -> Iterator[None]:
    """Serialize Alembic startup migrations across concurrent workers/processes."""
    lock_path = db_path.parent / f"{db_path.name}.migrate.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
    locked = False
    try:
        if os.name == "nt":
            import msvcrt

            deadline = time_mod.monotonic() + 30.0
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time_mod.monotonic() >= deadline:
                        raise
                    time_mod.sleep(0.05)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
            locked = True
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def run_migrations(db_path: Path | None = None) -> Path | None:
    target = (db_path or get_db_path()).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    cfg = make_alembic_config(target)

    with _migration_file_lock(target):
        needs_mig, current_desc = _needs_migration(target, cfg)
        target_desc = ", ".join(sorted(ScriptDirectory.from_config(cfg).get_heads()))
        backup_path: Path | None = None

        if needs_mig:
            backup_path = backup_database_file(target, reason="pre-migration")
            if backup_path is not None:
                print(f"Created pre-migration database backup: {backup_path}", flush=True)
            print(f"Applying database migrations ({current_desc} -> {target_desc})...", flush=True)

        # Mark backup handled so alembic/env.py doesn't create a duplicate backup in the same run
        cfg.attributes["backup_done"] = True

        try:
            if _is_legacy_untracked_db(target):
                # Adopt an existing pre-Alembic database without losing data,
                # align it to 0001 baseline, then run all incremental migrations to head.
                engine = create_engine(_sqlite_url(target))
                try:
                    Base.metadata.create_all(engine)
                finally:
                    engine.dispose()
                _ensure_prelive_schema_extensions(target)
                command.stamp(cfg, INITIAL_REVISION)
                command.upgrade(cfg, "head")
            else:
                _ensure_prelive_schema_extensions(target)
                command.upgrade(cfg, "head")
        except Exception:
            if backup_path is not None:
                print(
                    f"ERROR: Database migration failed. Pre-migration backup saved at: {backup_path}",
                    flush=True,
                )
            raise

        if needs_mig:
            print(f"Database migrations complete ({target_desc}).", flush=True)
        return backup_path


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
