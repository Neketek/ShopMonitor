from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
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


def test_untracked_legacy_database_is_rejected(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_file))
    try:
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

    with pytest.raises(RuntimeError, match="missing Alembic revision metadata"):
        init_db(db_file)


def test_populated_migration_0001_to_head_preserves_schema_integrity(tmp_path: Path) -> None:
    db_file = tmp_path / "populated_upgrade.db"
    cfg = make_alembic_config(db_file)
    cfg.attributes["backup_done"] = True
    command.upgrade(cfg, "0001_initial_schema")

    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute(
            "INSERT INTO categories (name, created_at, updated_at) VALUES ('Coffee', '2026-01-01', '2026-01-01')"
        )
        cat_id = conn.execute("SELECT id FROM categories WHERE name='Coffee'").fetchone()[0]
        conn.execute(
            "INSERT INTO items (name, item_type, category_id, unit, track_stock, current_stock, "
            "purchase_price, min_stock, notes, is_active, created_at, updated_at) "
            "VALUES ('Espresso Beans', 'ingredient', ?, 'g', 1, 1000, 0.05, 100, '', 1, '2026-01-01', '2026-01-01')",
            (cat_id,),
        )
        conn.execute(
            "INSERT INTO items (name, item_type, category_id, unit, track_stock, current_stock, "
            "purchase_price, min_stock, notes, is_active, created_at, updated_at) "
            "VALUES ('Temp Item', 'ingredient', ?, 'g', 1, 0, 0.01, 0, '', 1, '2026-01-01', '2026-01-01')",
            (cat_id,),
        )
        item_id = conn.execute("SELECT id FROM items WHERE name='Espresso Beans'").fetchone()[0]
        # Delete the second item and simulate a higher prior AUTOINCREMENT sequence value
        conn.execute("DELETE FROM items WHERE name='Temp Item'")
        conn.execute(
            "INSERT INTO recipes (name, category_id, sale_price, notes, is_active, created_at, updated_at) "
            "VALUES ('Espresso', ?, 55.0, '', 1, '2026-01-01', '2026-01-01')",
            (cat_id,),
        )
        rec_id = conn.execute("SELECT id FROM recipes WHERE name='Espresso'").fetchone()[0]
        conn.execute(
            "INSERT INTO recipe_ingredients (recipe_id, item_id, quantity) VALUES (?, ?, 18)",
            (rec_id, item_id),
        )
        conn.execute(
            "INSERT INTO item_packages (item_id, name, quantity_in_base, created_at, updated_at) "
            "VALUES (?, '1kg Bag', 1000, '2026-01-01', '2026-01-01')",
            (item_id,),
        )
        pkg_id = conn.execute("SELECT id FROM item_packages WHERE name='1kg Bag'").fetchone()[0]
        conn.execute(
            "INSERT INTO stock_movements (item_id, movement_type, quantity_delta, unit_cost, total_cost, "
            "package_id, package_name_snapshot, package_quantity, package_size_snapshot, "
            "reason, is_reversed, occurred_at, created_at) "
            "VALUES (?, 'receipt', 1000, 0.05, 50.0, ?, '1kg Bag', 1, 1000, 'Init', 0, '2026-01-01', '2026-01-01')",
            (item_id, pkg_id),
        )
        conn.execute(
            "INSERT INTO pos_name_mappings (pos_name, target_type, target_id, created_at) "
            "VALUES ('Капучино', 'recipe', ?, '2026-01-01'), ('капучино', 'recipe', ?, '2026-01-02')",
            (rec_id, rec_id),
        )
        conn.commit()
    finally:
        conn.close()

    # Upgrade to 0004 first and raise sqlite_sequence to verify 0006 preserves high sequence values
    command.upgrade(cfg, "0004_sqlite_autoincrement")
    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute("UPDATE sqlite_sequence SET seq = 42 WHERE name = 'items'")
        conn.execute("UPDATE sqlite_sequence SET seq = 19 WHERE name = 'recipes'")
        conn.commit()
    finally:
        conn.close()

    # Run full init_db to reach HEAD (0006_schema_integrity_repair)
    init_db(db_file)
    command.check(make_alembic_config(db_file))

    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute("PRAGMA foreign_keys=ON;")
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == HEAD_REVISION
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]

        # 1. COLLATE NOCASE enforced at DB level on items.name and recipes.name (H6)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO items (name, item_type, unit, track_stock, current_stock, "
                "purchase_price, min_stock, notes, is_active, created_at, updated_at) "
                "VALUES ('espresso beans', 'ingredient', 'g', 1, 0, 0, 0, '', 1, '2026-01-02', '2026-01-02')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO recipes (name, sale_price, notes, is_active, created_at, updated_at) "
                "VALUES ('espresso', 50, '', 1, '2026-01-02', '2026-01-02')"
            )

        # 2. AUTOINCREMENT & sqlite_sequence preserved without rewinding (M6)
        seq_map = dict(conn.execute("SELECT name, seq FROM sqlite_sequence").fetchall())
        assert seq_map["items"] >= 42
        assert seq_map["recipes"] >= 19

        # 3. Single-prefixed CHECK constraints on stock_movements (no double prefix from 0003) (H7)
        sm_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='stock_movements'").fetchone()[
            0
        ]
        assert "ck_stock_movements_ck_stock_movements_" not in sm_sql
        assert "ck_stock_movements_previous_sale_price" in sm_sql
        assert "ck_stock_movements_sale_price_applied" in sm_sql

        # 4. ON DELETE SET NULL preserved on category_id & package_id (H8)
        conn.execute("DELETE FROM categories WHERE name = 'Coffee'")
        assert conn.execute("SELECT category_id FROM items WHERE name = 'Espresso Beans'").fetchone()[0] is None
        assert conn.execute("SELECT category_id FROM recipes WHERE name = 'Espresso'").fetchone()[0] is None
        conn.execute("DELETE FROM item_packages WHERE name = '1kg Bag'")
        assert conn.execute("SELECT package_id FROM stock_movements").fetchone()[0] is None
        conn.commit()
    finally:
        conn.close()

    # 5. Repair path for C3: orphaned _alembic_tmp_imported_fiscal_receipts + imported_at -> created_at
    c3_db = tmp_path / "c3_repair.db"
    c3_cfg = make_alembic_config(c3_db)
    c3_cfg.attributes["backup_done"] = True
    command.upgrade(c3_cfg, "0005_suppliers_and_receipt_comments")
    conn = sqlite3.connect(str(c3_db))
    try:
        conn.execute("PRAGMA foreign_keys=OFF;")
        conn.execute("DROP TABLE imported_fiscal_receipts")
        conn.execute(
            """
            CREATE TABLE imported_fiscal_receipts (
                num_fiscal TEXT PRIMARY KEY,
                batch_id INTEGER NOT NULL REFERENCES sales_batches(id) ON DELETE CASCADE,
                imported_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE TABLE _alembic_tmp_imported_fiscal_receipts (num_fiscal TEXT)")
        conn.execute(
            "INSERT INTO sales_batches (source, source_filename, occurred_at, receipt_count, "
            "total_revenue, total_cogs, note, is_reversed, created_at) "
            "VALUES ('excel', 'test.xlsx', '2026-01-01', 1, 50, 10, '', 0, '2026-01-01')"
        )
        batch_id = conn.execute("SELECT id FROM sales_batches").fetchone()[0]
        conn.execute(
            "INSERT INTO imported_fiscal_receipts (num_fiscal, batch_id, imported_at) "
            "VALUES ('FISC-1', ?, '2026-01-01T10:00:00Z')",
            (batch_id,),
        )
        conn.commit()
    finally:
        conn.close()

    init_db(c3_db)
    conn = sqlite3.connect(str(c3_db))
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(imported_fiscal_receipts)").fetchall()]
        assert cols == ["num_fiscal", "batch_id", "created_at"]
        assert "_alembic_tmp_imported_fiscal_receipts" not in _get_tables(c3_db)
        row = conn.execute("SELECT num_fiscal, created_at FROM imported_fiscal_receipts").fetchone()
        assert row == ("FISC-1", "2026-01-01T10:00:00Z")
    finally:
        conn.close()

    # 6. Downgrade all the way to base and re-upgrade to head cleanly
    down_cfg = make_alembic_config(db_file)
    command.downgrade(down_cfg, "base")
    command.upgrade(down_cfg, "head")
    command.check(down_cfg)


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

    # 4. Untracked DB without alembic_version fails fast without modifying the DB or creating backups
    untracked_db = tmp_path / "untracked_auto.db"
    uconn = sqlite3.connect(str(untracked_db))
    try:
        uconn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        uconn.commit()
    finally:
        uconn.close()

    with pytest.raises(RuntimeError, match="missing Alembic revision metadata"):
        init_db(untracked_db)
    assert list(backups_dir.glob("untracked_auto-pre-migration-*.db")) == []
