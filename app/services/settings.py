from __future__ import annotations

import base64
import binascii
import sqlite3
import struct
import zlib
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from fastapi import HTTPException

from app.db import DEFAULT_SETTINGS
from app.schemas import AppSettingsResponse, AppSettingsUpdate, DashboardSummaryResponse
from app.services.recipes import list_recipes

MAX_LOGO_BYTES = 2 * 1024 * 1024  # 2 MB
_MAX_PNG_DECOMPRESS_BYTES = 4 * 1024 * 1024  # 4 MB decompression cap (zip-bomb guard)
LOGO_DATA_KEY = "shop_logo_data"
LOGO_MIME_KEY = "shop_logo_mime"
LOGO_UPDATED_KEY = "shop_logo_updated_at"

_POLYGLOT_MARKERS = (b"<html", b"<script", b"<svg", b"<!doctype")
_JPEG_SOF_MARKERS = frozenset({0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF})


def _validate_png(data: bytes) -> bool:
    if len(data) < 33 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    pos = 8
    seen_ihdr = False
    seen_iend = False
    idat_parts: list[bytes] = []
    while pos + 12 <= len(data):
        chunk_len = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_end = pos + 8 + chunk_len
        if chunk_end + 4 > len(data):
            return False
        chunk_data = data[pos + 8 : chunk_end]
        stored_crc = struct.unpack(">I", data[chunk_end : chunk_end + 4])[0]
        calc_crc = zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF
        if stored_crc != calc_crc:
            return False
        if not seen_ihdr:
            if chunk_type != b"IHDR" or chunk_len != 13:
                return False
            width, height, bit_depth, color_type = struct.unpack(">IIBB", chunk_data[:10])
            if width <= 0 or height <= 0 or bit_depth not in (1, 2, 4, 8, 16) or color_type not in (0, 2, 3, 4, 6):
                return False
            seen_ihdr = True
        elif chunk_type == b"IDAT":
            idat_parts.append(chunk_data)
        elif chunk_type == b"IEND":
            if chunk_len != 0 or chunk_end + 4 != len(data):
                return False
            seen_iend = True
            break
        pos = chunk_end + 4

    if not seen_ihdr or not seen_iend or not idat_parts:
        return False
    try:
        decomp = zlib.decompressobj()
        raw_pixels = decomp.decompress(b"".join(idat_parts), _MAX_PNG_DECOMPRESS_BYTES)
        if not raw_pixels:
            return False
    except zlib.error:
        return False
    return True


def _validate_jpeg(data: bytes) -> bool:
    trimmed = data.rstrip(b"\x00\r\n\t ")
    if len(trimmed) < 16 or not trimmed.startswith(b"\xff\xd8") or not trimmed.endswith(b"\xff\xd9"):
        return False
    pos = 2
    has_sof = False
    has_sos = False
    n = len(trimmed)
    while pos < n - 1:
        if trimmed[pos] != 0xFF:
            return False
        while pos < n and trimmed[pos] == 0xFF:
            pos += 1
        if pos >= n:
            return False
        marker = trimmed[pos]
        pos += 1
        if marker == 0xD9:  # EOI
            break
        if marker in (0x01, 0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8):
            continue
        if pos + 2 > n:
            return False
        seg_len = struct.unpack(">H", trimmed[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            return False
        seg_payload = trimmed[pos + 2 : pos + seg_len]
        if marker in _JPEG_SOF_MARKERS:
            if len(seg_payload) < 5:
                return False
            height, width = struct.unpack(">HH", seg_payload[1:5])
            if width <= 0 or height <= 0:
                return False
            has_sof = True
        elif marker in (0xFE,) or 0xE0 <= marker <= 0xEF:
            lowered = seg_payload.lower()
            if any(m in lowered for m in _POLYGLOT_MARKERS):
                return False
        elif marker == 0xDA:  # SOS — entropy-coded scan follows until EOI
            has_sos = True
            break
        pos += seg_len
    return has_sof and has_sos


def _validate_webp(data: bytes) -> bool:
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return False
    riff_size = struct.unpack("<I", data[4:8])[0]
    if riff_size < 12 or abs((riff_size + 8) - len(data)) > 1:
        return False
    chunk_tag = data[12:16]
    if chunk_tag not in (b"VP8 ", b"VP8L", b"VP8X"):
        return False
    chunk_size = struct.unpack("<I", data[16:20])[0]
    if chunk_size <= 0 or 20 + chunk_size > len(data) + 1:
        return False
    lowered = data.lower()
    return not any(m in lowered for m in _POLYGLOT_MARKERS)


def _validate_gif(data: bytes) -> bool:
    trimmed = data.rstrip(b"\r\n\t ")
    if len(trimmed) < 14 or not trimmed.startswith((b"GIF87a", b"GIF89a")) or not trimmed.endswith(b"\x3b"):
        return False
    width, height = struct.unpack("<HH", trimmed[6:10])
    if width <= 0 or height <= 0:
        return False
    packed = trimmed[10]
    pos = 13
    if packed & 0x80:
        gct_size = 3 * (1 << ((packed & 0x07) + 1))
        pos += gct_size
        if pos >= len(trimmed):
            return False
    lowered = trimmed.lower()
    return not any(m in lowered for m in _POLYGLOT_MARKERS)


def _detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png" if _validate_png(data) else None
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg" if _validate_jpeg(data) else None
    if len(data) >= 16 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp" if _validate_webp(data) else None
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif" if _validate_gif(data) else None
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
