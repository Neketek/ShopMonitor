from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command

from app.db import HEAD_REVISION, init_db, make_alembic_config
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
        assert ver == HEAD_REVISION

        row = conn.execute("SELECT name, current_stock FROM items").fetchone()
        assert row == ("Legacy Beans", 500.0)
    finally:
        conn.close()

    assert set(Base.metadata.tables.keys()).issubset(_get_tables(db_file))


def test_automatic_pre_migration_backup_behavior(tmp_path: Path) -> None:
    backups_dir = tmp_path / "backups"

    # 1. Brand-new DB + repeated no-op init_db + alembic check create NO backups
    fresh_db = tmp_path / "fresh_app.db"
    init_db(fresh_db)
    init_db(fresh_db)
    command.check(make_alembic_config(fresh_db))
    assert not backups_dir.exists() or not list(backups_dir.glob("*.db"))

    # 2. Outdated WAL-mode DB upgraded via init_db() gets an automatic pre-migration backup
    outdated_db = tmp_path / "shop.db"
    cfg_old = make_alembic_config(outdated_db)
    cfg_old.attributes["backup_done"] = True
    command.upgrade(cfg_old, "0002_integrity_hardening")
    conn = sqlite3.connect(str(outdated_db))
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(
            "INSERT INTO items (name, item_type, unit, current_stock, purchase_price, created_at, updated_at) "
            "VALUES ('PreMig Milk', 'ingredient', 'ml', 1000, 0.05, '2026-01-01', '2026-01-01')"
        )
        conn.commit()
    finally:
        conn.close()

    init_db(outdated_db)
    pre_mig_backups = sorted(backups_dir.glob("shop-pre-migration-*.db"))
    assert len(pre_mig_backups) == 1

    # Verify backup contains exact pre-migration revision & WAL-committed row
    bkp_conn = sqlite3.connect(str(pre_mig_backups[0]))
    try:
        assert bkp_conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0002_integrity_hardening"
        assert bkp_conn.execute("SELECT name FROM items").fetchone()[0] == "PreMig Milk"
    finally:
        bkp_conn.close()

    # Live DB reached HEAD, and re-running init_db() creates NO extra backup
    live_conn = sqlite3.connect(str(outdated_db))
    try:
        assert live_conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == HEAD_REVISION
    finally:
        live_conn.close()
    init_db(outdated_db)
    assert len(list(backups_dir.glob("shop-pre-migration-*.db"))) == 1

    # 3. Direct Alembic CLI/command upgrade (bypassing run_migrations) also backs up automatically
    cli_db = tmp_path / "cli_shop.db"
    cfg_seed = make_alembic_config(cli_db)
    cfg_seed.attributes["backup_done"] = True
    command.upgrade(cfg_seed, "0003_round2_hardening")

    # Fresh config without backup_done triggers alembic/env.py auto-backup
    command.upgrade(make_alembic_config(cli_db), "head")
    cli_backups = list(backups_dir.glob("cli_shop-pre-migration-*.db"))
    assert len(cli_backups) == 1
    cli_bkp_conn = sqlite3.connect(str(cli_backups[0]))
    try:
        assert cli_bkp_conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0003_round2_hardening"
    finally:
        cli_bkp_conn.close()

    # Re-running direct upgrade when already at head creates NO extra backup
    command.upgrade(make_alembic_config(cli_db), "head")
    assert len(list(backups_dir.glob("cli_shop-pre-migration-*.db"))) == 1

    # 4. Legacy pre-Alembic DB gets backed up BEFORE adoption
    legacy_db = tmp_path / "legacy_auto.db"
    lconn = sqlite3.connect(str(legacy_db))
    try:
        lconn.executescript(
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
            VALUES ('Legacy Tea', 'ingredient', 'g', 250, 0.1, '2026-01-01', '2026-01-01');
            """
        )
        lconn.commit()
    finally:
        lconn.close()

    init_db(legacy_db)
    legacy_backups = list(backups_dir.glob("legacy_auto-pre-migration-*.db"))
    assert len(legacy_backups) == 1
    lbkp_conn = sqlite3.connect(str(legacy_backups[0]))
    try:
        tbls = {r[0] for r in lbkp_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert "alembic_version" not in tbls
        assert lbkp_conn.execute("SELECT name FROM items").fetchone()[0] == "Legacy Tea"
    finally:
        lbkp_conn.close()
