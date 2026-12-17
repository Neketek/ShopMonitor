from __future__ import annotations

from contextlib import nullcontext
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool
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
        connectable = create_engine(
            url,
            poolclass=pool.NullPool,
        )

        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
                compare_type=True,
            )

            # If invoked directly via `alembic upgrade/downgrade` (outside run_migrations),
            # automatically create a pre-migration backup when pending steps will mutate an existing DB.
            if not config.attributes.get("backup_done"):
                mig_ctx = context.get_context()
                fn = mig_ctx.opts.get("fn")
                if getattr(fn, "__name__", "") in ("upgrade", "downgrade"):
                    pending = fn(mig_ctx.get_current_heads(), mig_ctx)
                    # Release any implicit read transaction before opening a backup connection
                    connection.rollback()
                    if pending and db_path is not None:
                        from app.db import _has_user_tables, backup_database_file

                        if _has_user_tables(db_path):
                            bkp = backup_database_file(db_path, reason="pre-migration")
                            if bkp is not None:
                                print(f"Created pre-migration database backup: {bkp}", flush=True)

            with context.begin_transaction():
                context.run_migrations()

        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
