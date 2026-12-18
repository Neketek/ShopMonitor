from __future__ import annotations

from contextlib import nullcontext
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, event, pool
from sqlalchemy.engine import URL, make_url

from app.config import settings
from app.models import Base

config = context.config

if config.config_file_name is not None and not config.attributes.get("skip_logging_config"):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def get_database_url() -> URL | str:
    url_obj = config.attributes.get("sqlalchemy_url_obj")
    if url_obj is not None:
        return url_obj
    override = config.get_main_option("sqlalchemy.url")
    if override:
        return override
    db_path = settings.db_path.resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return URL.create("sqlite", database=str(db_path))


def _resolve_sqlite_db_path(url: URL | str) -> Path | None:
    url_obj = url if isinstance(url, URL) else make_url(url)
    if url_obj.get_backend_name() != "sqlite":
        return None
    db = url_obj.database
    if not db or db == ":memory:":
        return None
    return Path(db).resolve()


def run_migrations_offline() -> None:
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = get_database_url()
    db_path = _resolve_sqlite_db_path(url)
    need_lock = db_path is not None and not config.attributes.get("migration_locked")
    lock_cm = nullcontext()
    if need_lock and db_path is not None:
        from app.db import _migration_file_lock

        db_path.parent.mkdir(parents=True, exist_ok=True)
        lock_cm = _migration_file_lock(db_path)

    with lock_cm:
        url_obj = url if isinstance(url, URL) else make_url(url)
        is_sqlite = url_obj.get_backend_name() == "sqlite"

        connectable = create_engine(
            url,
            poolclass=pool.NullPool,
        )

        if is_sqlite:

            @event.listens_for(connectable, "connect")
            def _on_sqlite_connect(dbapi_conn, _connection_record) -> None:  # type: ignore[no-untyped-def]
                # Disable pysqlite's implicit-DML-only transactions so BEGIN IMMEDIATE wraps DDL + DML atomically.
                dbapi_conn.isolation_level = None
                cursor = dbapi_conn.cursor()
                try:
                    cursor.execute("PRAGMA busy_timeout=5000;")
                    # SQLite 12-step schema change protocol: disable FK checks before batch table recreates.
                    cursor.execute("PRAGMA foreign_keys=OFF;")
                finally:
                    cursor.close()

            @event.listens_for(connectable, "begin")
            def _on_sqlite_begin(conn) -> None:  # type: ignore[no-untyped-def]
                conn.exec_driver_sql("BEGIN IMMEDIATE")

        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
                compare_type=True,
            )

            mig_ctx = context.get_context()
            fn = mig_ctx.opts.get("fn")
            fn_name = getattr(fn, "__name__", "")

            # Guard direct CLI `alembic upgrade` against untracked legacy DBs and unknown/newer revisions.
            if fn_name == "upgrade" and db_path is not None and not config.attributes.get("backup_done"):
                from app.db import _get_current_revisions, _has_user_tables

                if _has_user_tables(db_path):
                    current_revs = _get_current_revisions(db_path)
                    if not current_revs:
                        raise RuntimeError(
                            f"Database '{db_path}' contains tables but is missing Alembic revision metadata "
                            "(alembic_version). Untracked/legacy databases are no longer supported."
                        )
                    known_revs = {rev.revision for rev in mig_ctx.script.walk_revisions()}
                    unknown_revs = current_revs - known_revs
                    if unknown_revs:
                        revs_str = ", ".join(sorted(current_revs))
                        raise RuntimeError(f"Database revision ({revs_str}) is newer or unknown for this app version.")

            # If invoked directly via `alembic upgrade/downgrade` (outside run_migrations),
            # automatically create a pre-migration backup when pending steps will mutate an existing DB.
            if not config.attributes.get("backup_done") and fn_name in ("upgrade", "downgrade"):
                pending = fn(mig_ctx.get_current_heads(), mig_ctx)
                # Release any transaction opened while reading alembic_version before opening backup connection
                connection.rollback()
                if pending and db_path is not None:
                    from app.db import _has_user_tables, backup_database_file

                    if _has_user_tables(db_path):
                        bkp = backup_database_file(db_path, reason="pre-migration")
                        if bkp is not None:
                            print(f"Created pre-migration database backup: {bkp}", flush=True)

            with context.begin_transaction():
                context.run_migrations()
                if is_sqlite and fn_name in ("upgrade", "downgrade"):
                    fk_errors = connection.exec_driver_sql("PRAGMA foreign_key_check;").fetchall()
                    if fk_errors:
                        raise RuntimeError(
                            f"Migration aborted: SQLite foreign_key_check detected {len(fk_errors)} violation(s): "
                            f"{fk_errors[:5]}"
                        )

            if is_sqlite:
                connection.exec_driver_sql("PRAGMA foreign_keys=ON;")

        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
