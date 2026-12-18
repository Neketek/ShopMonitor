from __future__ import annotations

import errno
import os
import sqlite3
import time as time_mod
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import URL

from app.config import BASE_DIR, settings

HEAD_REVISION = "0007_integrity_and_history_hardening"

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
    return datetime.now(UTC).isoformat(timespec="microseconds")


def local_date_range_to_utc_bounds(d_from: date, d_to: date) -> tuple[str, str]:
    """Convert inclusive local calendar dates [d_from, d_to] into [start_utc, end_exclusive_utc)."""
    if d_from < MIN_SAFE_DATE or d_from > MAX_SAFE_DATE or d_to < MIN_SAFE_DATE or d_to > MAX_SAFE_DATE:
        raise ValueError(f"Dates must be between {MIN_SAFE_DATE.isoformat()} and {MAX_SAFE_DATE.isoformat()}")
    try:
        start_local = datetime.combine(d_from, time.min).astimezone()
        end_local = datetime.combine(d_to + timedelta(days=1), time.min).astimezone()
        return (
            start_local.astimezone(UTC).replace(microsecond=0).isoformat(timespec="microseconds"),
            end_local.astimezone(UTC).replace(microsecond=0).isoformat(timespec="microseconds"),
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
        return noon_local.astimezone(UTC).replace(microsecond=0).isoformat(timespec="microseconds")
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
    try:
        conn.row_factory = sqlite3.Row
        # Set busy_timeout BEFORE any PRAGMA that may touch the DB header/locks
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        # Full Unicode/Cyrillic case-folding function for LIKE search & ORDER BY
        conn.create_function("PY_LOWER", 1, _py_lower, deterministic=True)
    except Exception:
        conn.close()
        raise
    return conn


@contextmanager
def db_session(db_path: Path | None = None, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    # Explicit BEGIN DEFERRED pins multi-statement read endpoints to a single consistent WAL snapshot
    # without blocking writers; BEGIN IMMEDIATE acquires the write lock up front.
    conn = connect_db(db_path, isolation_level=None)
    try:
        if not write:
            conn.execute("PRAGMA query_only=ON;")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN DEFERRED")
        yield conn
        if conn.in_transaction:
            conn.commit()
    except BaseException:
        if conn.in_transaction:
            with suppress(Exception):
                conn.rollback()
        raise
    finally:
        with suppress(Exception):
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


def backup_database_file(
    db_path: Path | None = None,
    *,
    reason: str = "pre-migration",
    timeout_seconds: float = 15.0,
) -> Path | None:
    """Create a consistent atomic SQLite backup in `<db_dir>/backups/` and return its path."""
    target = (db_path or get_db_path()).resolve()
    if not target.exists() or target.stat().st_size == 0:
        return None

    backups_dir = target.parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    backup_file = backups_dir / f"{target.stem}-{reason}-{stamp}.db"
    tmp_file = backups_dir / f".{target.stem}-{reason}-{stamp}.tmp"

    src: sqlite3.Connection | None = None
    dst: sqlite3.Connection | None = None
    try:
        src = sqlite3.connect(str(target), timeout=min(5.0, timeout_seconds))
        src.execute(f"PRAGMA busy_timeout={int(min(5.0, timeout_seconds) * 1000)};")
        # Probe read availability under busy_timeout so an exclusively locked DB fails cleanly
        # instead of blocking forever inside sqlite3.Connection.backup().
        src.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()

        dst = sqlite3.connect(str(tmp_file), timeout=5.0)
        deadline = time_mod.monotonic() + timeout_seconds

        def _check_progress(_status: int, _remaining: int, _total: int) -> None:
            if time_mod.monotonic() > deadline:
                raise TimeoutError(f"Database backup timed out after {timeout_seconds:.1f}s")

        src.backup(dst, pages=64, progress=_check_progress, sleep=0.05)
        dst.close()
        dst = None
        src.close()
        src = None
        os.replace(tmp_file, backup_file)
    except BaseException:
        if dst is not None:
            with suppress(Exception):
                dst.close()
        if src is not None:
            with suppress(Exception):
                src.close()
        with suppress(OSError):
            tmp_file.unlink(missing_ok=True)
        raise

    return backup_file


def _needs_migration(db_path: Path, cfg: Config) -> tuple[bool, str]:
    """Return (needs_backup_and_migration, current_state_label) for an existing populated DB."""
    if not _has_user_tables(db_path):
        return False, "empty"
    current_revs = _get_current_revisions(db_path)
    if not current_revs:
        raise RuntimeError(
            f"Database '{db_path}' contains tables but is missing Alembic revision metadata "
            "(alembic_version). Untracked/legacy databases are no longer supported."
        )
    script = ScriptDirectory.from_config(cfg)
    known_revs = {rev.revision for rev in script.walk_revisions()}
    unknown_revs = current_revs - known_revs
    if unknown_revs:
        raise RuntimeError(
            f"Database revision ({', '.join(sorted(current_revs))}) is newer or unknown for this app version."
        )
    target_heads = set(script.get_heads())
    if current_revs != target_heads:
        return True, ", ".join(sorted(current_revs))
    return False, ", ".join(sorted(current_revs))


@contextmanager
def _migration_file_lock(db_path: Path) -> Iterator[None]:
    """Serialize Alembic startup migrations across concurrent workers/processes."""
    lock_path = db_path.parent / f"{db_path.name}.migrate.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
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
                except OSError as exc:
                    is_contention = exc.errno in (errno.EACCES, errno.EDEADLK) or getattr(exc, "winerror", None) in (
                        32,
                        33,
                    )
                    if not is_contention or time_mod.monotonic() >= deadline:
                        raise
                    time_mod.sleep(0.05)
        else:
            import fcntl

            deadline = time_mod.monotonic() + 30.0
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                        raise
                    if time_mod.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for migration lock: {lock_path}") from exc
                    time_mod.sleep(0.05)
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


def _run_migrations_locked(target: Path) -> Path | None:
    cfg = make_alembic_config(target)
    needs_mig, current_desc = _needs_migration(target, cfg)
    target_desc = ", ".join(sorted(ScriptDirectory.from_config(cfg).get_heads()))
    backup_path: Path | None = None

    if needs_mig:
        backup_path = backup_database_file(target, reason="pre-migration")
        if backup_path is not None:
            print(f"Created pre-migration database backup: {backup_path}", flush=True)
        print(f"Applying database migrations ({current_desc} -> {target_desc})...", flush=True)

    # Mark backup & lock handled so alembic/env.py doesn't re-lock or create a duplicate backup
    cfg.attributes["backup_done"] = True
    cfg.attributes["migration_locked"] = True

    try:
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


def run_migrations(db_path: Path | None = None) -> Path | None:
    target = (db_path or get_db_path()).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with _migration_file_lock(target):
        return _run_migrations_locked(target)


def init_db(db_path: Path | None = None) -> None:
    target = (db_path or get_db_path()).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with _migration_file_lock(target):
        _run_migrations_locked(target)
        conn = connect_db(target)
        try:
            row = conn.execute("PRAGMA journal_mode=WAL;").fetchone()
            mode = str(row[0]).lower() if row else ""
            if mode != "wal":
                print(f"WARNING: SQLite journal_mode is '{mode or 'unknown'}' instead of 'wal'", flush=True)
        finally:
            conn.close()
        with db_session(target, write=True) as sconn:
            for key, value in DEFAULT_SETTINGS.items():
                sconn.execute(
                    "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
                    (key, value),
                )
