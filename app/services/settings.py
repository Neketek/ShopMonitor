from __future__ import annotations

import base64
import binascii
import sqlite3
import struct
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from fastapi import HTTPException

from app.db import DEFAULT_SETTINGS
from app.schemas import AppSettingsResponse, AppSettingsUpdate, DashboardSummaryResponse
from app.services.recipes import list_recipes

MAX_LOGO_BYTES = 2 * 1024 * 1024  # 2 MB
LOGO_DATA_KEY = "shop_logo_data"
LOGO_MIME_KEY = "shop_logo_mime"
LOGO_UPDATED_KEY = "shop_logo_updated_at"

_POLYGLOT_MARKERS = (b"<html", b"<script", b"<svg", b"<!doctype")


def _detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        if len(data) < 33 or data[12:16] != b"IHDR" or b"IEND" not in data:
            return None
        width, height = struct.unpack(">II", data[16:24])
        if width <= 0 or height <= 0:
            return None
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        trimmed = data.rstrip(b"\x00\r\n\t ")
        if len(trimmed) < 16 or not trimmed.endswith(b"\xff\xd9"):
            return None
        return "image/jpeg"
    if len(data) >= 16 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        if data[12:16] not in (b"VP8 ", b"VP8L", b"VP8X"):
            return None
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        trimmed = data.rstrip(b"\r\n\t ")
        if len(trimmed) < 14 or not trimmed.endswith(b"\x3b"):
            return None
        width, height = struct.unpack("<HH", trimmed[6:10])
        if width <= 0 or height <= 0:
            return None
        lowered = trimmed.lower()
        if any(marker in lowered for marker in _POLYGLOT_MARKERS):
            return None
        return "image/gif"
    return None


def get_app_settings(conn: sqlite3.Connection) -> AppSettingsResponse:
    rows = conn.execute(
        "SELECT key, value FROM app_settings WHERE key != ?",
        (LOGO_DATA_KEY,),
    ).fetchall()
    data = dict(DEFAULT_SETTINGS)
    for r in rows:
        data[r["key"]] = r["value"]

    has_logo = bool(data.get(LOGO_MIME_KEY))
    logo_version = data.get(LOGO_UPDATED_KEY, "")
    logo_url = f"/api/settings/logo?v={quote(logo_version, safe='')}" if has_logo else None

    return AppSettingsResponse(
        currency_symbol=data["currency_symbol"],
        currency_name=data["currency_name"],
        currency_position=data["currency_position"],
        default_language=data["default_language"],
        shop_name=data["shop_name"],
        has_logo=has_logo,
        logo_url=logo_url,
    )


def save_shop_logo(conn: sqlite3.Connection, file_bytes: bytes) -> AppSettingsResponse:
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded logo file is empty")
    if len(file_bytes) > MAX_LOGO_BYTES:
        raise HTTPException(status_code=400, detail="Logo image exceeds 2 MB limit")

    mime = _detect_image_mime(file_bytes)
    if mime is None:
        raise HTTPException(
            status_code=400,
            detail="Unsupported logo format (PNG, JPEG, WebP, or GIF expected)",
        )

    encoded = base64.b64encode(file_bytes).decode("ascii")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    for key, val in (
        (LOGO_DATA_KEY, encoded),
        (LOGO_MIME_KEY, mime),
        (LOGO_UPDATED_KEY, stamp),
    ):
        conn.execute(
            """
            INSERT INTO app_settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, val),
        )
    return get_app_settings(conn)


def get_shop_logo(conn: sqlite3.Connection) -> tuple[bytes, str]:
    rows = conn.execute(
        "SELECT key, value FROM app_settings WHERE key IN (?, ?)",
        (LOGO_DATA_KEY, LOGO_MIME_KEY),
    ).fetchall()
    kv = {r["key"]: r["value"] for r in rows}
    encoded = kv.get(LOGO_DATA_KEY)
    mime = kv.get(LOGO_MIME_KEY)
    if not encoded or not mime:
        raise HTTPException(status_code=404, detail="Shop logo not found")
    try:
        raw = base64.b64decode(encoded)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=500, detail="Stored logo data is corrupted") from exc
    return raw, mime


def delete_shop_logo(conn: sqlite3.Connection) -> AppSettingsResponse:
    conn.execute(
        "DELETE FROM app_settings WHERE key IN (?, ?, ?)",
        (LOGO_DATA_KEY, LOGO_MIME_KEY, LOGO_UPDATED_KEY),
    )
    return get_app_settings(conn)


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
        WHERE movement_type = 'receipt' AND is_reversed = 0
          AND COALESCE(reference_type, '') != 'initial'
          AND occurred_at >= ?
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
