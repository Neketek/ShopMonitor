from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

from app.db import DEFAULT_SETTINGS
from app.schemas import AppSettingsResponse, AppSettingsUpdate, DashboardSummaryResponse
from app.services.recipes import list_recipes


def get_app_settings(conn: sqlite3.Connection) -> AppSettingsResponse:
    rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    data = dict(DEFAULT_SETTINGS)
    for r in rows:
        data[r["key"]] = r["value"]
    return AppSettingsResponse(
        currency_symbol=data["currency_symbol"],
        currency_name=data["currency_name"],
        currency_position=data["currency_position"],
        default_language=data["default_language"],
        shop_name=data["shop_name"],
    )


def update_app_settings(conn: sqlite3.Connection, payload: AppSettingsUpdate) -> AppSettingsResponse:
    updates = payload.model_dump(exclude_none=True)
    for key, value in updates.items():
        cleaned = value.strip() if isinstance(value, str) else str(value)
        conn.execute(
            """
            INSERT INTO app_settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, cleaned),
        )
    return get_app_settings(conn)


def get_dashboard_summary(conn: sqlite3.Connection) -> DashboardSummaryResponse:
    item_stats = conn.execute(
        """
        SELECT
            COUNT(*) AS total_items,
            SUM(CASE WHEN track_stock = 1 THEN 1 ELSE 0 END) AS tracked_items,
            SUM(
                CASE WHEN track_stock = 1 AND min_stock > 0 AND current_stock <= min_stock THEN 1 ELSE 0 END
            ) AS low_stock_items,
            COALESCE(
                SUM(CASE WHEN track_stock = 1 THEN current_stock * purchase_price ELSE 0 END),
                0
            ) AS inventory_value
        FROM items
        WHERE is_active = 1
        """
    ).fetchone()

    recipes = list_recipes(conn, include_inactive=False)
    margins = [r.margin_percent for r in recipes if r.margin_percent is not None]
    avg_margin = round(sum(margins) / len(margins), 1) if margins else None

    since = (datetime.now(UTC) - timedelta(days=30)).replace(microsecond=0).isoformat()
    receipt_stats = conn.execute(
        """
        SELECT COUNT(*) AS cnt, COALESCE(SUM(total_cost), 0) AS total
        FROM stock_movements
        WHERE movement_type = 'receipt' AND is_reversed = 0 AND occurred_at >= ?
        """,
        (since,),
    ).fetchone()

    sales_stats = conn.execute(
        """
        SELECT COALESCE(SUM(total_revenue), 0) AS revenue,
               COALESCE(SUM(total_cogs), 0) AS cogs
        FROM sales_batches
        WHERE is_reversed = 0 AND occurred_at >= ?
        """,
        (since,),
    ).fetchone()

    writeoff_stats = conn.execute(
        """
        SELECT COALESCE(SUM(total_cost), 0) AS total
        FROM stock_movements
        WHERE movement_type = 'writeoff' AND is_reversed = 0 AND occurred_at >= ?
        """,
        (since,),
    ).fetchone()

    return DashboardSummaryResponse(
        total_items=int(item_stats["total_items"] or 0),
        tracked_items=int(item_stats["tracked_items"] or 0),
        low_stock_items=int(item_stats["low_stock_items"] or 0),
        total_recipes=len(recipes),
        total_inventory_value=round(float(item_stats["inventory_value"] or 0.0), 2),
        avg_recipe_margin_percent=avg_margin,
        recent_receipts_count=int(receipt_stats["cnt"] or 0),
        recent_receipts_total=round(float(receipt_stats["total"] or 0.0), 2),
        recent_sales_revenue=round(float(sales_stats["revenue"] or 0.0), 2),
        recent_sales_cogs=round(float(sales_stats["cogs"] or 0.0), 2),
        recent_writeoffs_total=round(float(writeoff_stats["total"] or 0.0), 2),
    )
