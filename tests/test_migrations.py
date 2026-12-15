from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command

from app.db import INITIAL_REVISION, init_db, make_alembic_config
from app.models import Base


def _get_tables(db_path: Path) -> set[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
    finally:
        conn.close()


def test_alembic_upgrade_check_and_downgrade_roundtrip(tmp_path: Path) -> None:
    db_file = tmp_path / "fresh.db"
    init_db(db_file)

    tables = _get_tables(db_file)
    expected_tables = set(Base.metadata.tables.keys()) | {"alembic_version"}
    assert expected_tables.issubset(tables)

    cfg = make_alembic_config(db_file)

    # Verify SQLAlchemy models match the migrated SQLite schema with zero drift
    command.check(cfg)

    # Downgrade to base drops all application tables cleanly
    command.downgrade(cfg, "base")
    tables_after_down = _get_tables(db_file)
    assert Base.metadata.tables.keys().isdisjoint(tables_after_down)

    # Upgrade back to head recreates everything cleanly
    command.upgrade(cfg, "head")
    assert expected_tables.issubset(_get_tables(db_file))


def test_legacy_pre_alembic_database_adoption_preserves_data(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_file))
    try:
        # Simulate an older Stage 1 DB created without alembic_version
        conn.executescript(
            """
            CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                item_type TEXT NOT NULL,
                unit TEXT NOT NULL,
                track_stock INTEGER NOT NULL DEFAULT 1,
                current_stock REAL NOT NULL DEFAULT 0,
                purchase_price REAL NOT NULL DEFAULT 0,
                sale_price REAL,
                min_stock REAL NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            INSERT INTO items (name, item_type, unit, current_stock, purchase_price, created_at, updated_at)
            VALUES ('Legacy Beans', 'ingredient', 'g', 500, 0.03, '2026-01-01', '2026-01-01');
            """
        )
        conn.commit()
    finally:
        conn.close()

    # Running init_db adopts the DB, creates any newer tables, and stamps alembic_version
    init_db(db_file)

    conn = sqlite3.connect(str(db_file))
    try:
        ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        assert ver == INITIAL_REVISION

        row = conn.execute("SELECT name, current_stock FROM items").fetchone()
        assert row == ("Legacy Beans", 500.0)
    finally:
        conn.close()

    assert set(Base.metadata.tables.keys()).issubset(_get_tables(db_file))
