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
_SCAN_POLYGLOT_MARKERS = (b"<html", b"<script", b"<!doctype", b"<svg>", b"<svg ")
_MAX_TEXT_DECOMPRESS_BYTES = 64 * 1024
_JPEG_SOF_MARKERS = frozenset({0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF})


def _contains_polyglot(payload: bytes, markers: tuple[bytes, ...] = _POLYGLOT_MARKERS) -> bool:
    lowered = payload.lower()
    return any(m in lowered for m in markers)


def _validate_png_text_chunk(chunk_type: bytes, chunk_data: bytes) -> bool:
    if _contains_polyglot(chunk_data):
        return False
    if chunk_type == b"zTXt":
        sep = chunk_data.find(b"\x00")
        if sep == -1 or sep + 2 > len(chunk_data):
            return False
        if chunk_data[sep + 1] != 0:
            return False
        try:
            zdecomp = zlib.decompressobj()
            text_raw = zdecomp.decompress(chunk_data[sep + 2 :], _MAX_TEXT_DECOMPRESS_BYTES)
            if not zdecomp.unconsumed_tail:
                text_raw += zdecomp.flush()
        except zlib.error:
            return False
        return not _contains_polyglot(text_raw)
    if chunk_type == b"iTXt":
        sep1 = chunk_data.find(b"\x00")
        if sep1 == -1 or sep1 + 3 > len(chunk_data):
            return False
        comp_flag = chunk_data[sep1 + 1]
        comp_method = chunk_data[sep1 + 2]
        sep2 = chunk_data.find(b"\x00", sep1 + 3)
        if sep2 == -1:
            return False
        sep3 = chunk_data.find(b"\x00", sep2 + 1)
        if sep3 == -1:
            return False
        text_bytes = chunk_data[sep3 + 1 :]
        if comp_flag == 1:
            if comp_method != 0:
                return False
            try:
                zdecomp = zlib.decompressobj()
                text_raw = zdecomp.decompress(text_bytes, _MAX_TEXT_DECOMPRESS_BYTES)
                if not zdecomp.unconsumed_tail:
                    text_raw += zdecomp.flush()
            except zlib.error:
                return False
            return not _contains_polyglot(text_raw)
    return True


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
        elif chunk_type in (b"tEXt", b"iTXt", b"zTXt"):
            if not _validate_png_text_chunk(chunk_type, chunk_data):
                return False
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
        if not decomp.unconsumed_tail:
            raw_pixels += decomp.flush()
            if not decomp.eof:
                return False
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
    seen_eoi = False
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
            seen_eoi = True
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
            if _contains_polyglot(seg_payload):
                return False
        elif marker == 0xDA:  # SOS — entropy-coded scan follows until next non-stuffed marker
            if seg_len < 6:
                return False
            has_sos = True
            pos += seg_len
            scan_start = pos
            found_marker = False
            while pos < n:
                ff_idx = trimmed.find(b"\xff", pos)
                if ff_idx == -1 or ff_idx + 1 >= n:
                    return False
                nxt = trimmed[ff_idx + 1]
                if nxt == 0x00 or (0xD0 <= nxt <= 0xD7):
                    pos = ff_idx + 2
                    continue
                if nxt == 0xFF:
                    pos = ff_idx + 1
                    continue
                pos = ff_idx
                found_marker = True
                break
            if not found_marker or pos == scan_start:
                return False
            if _contains_polyglot(trimmed[scan_start:pos], _SCAN_POLYGLOT_MARKERS):
                return False
            continue
        pos += seg_len
    return has_sof and has_sos and seen_eoi and pos == n


def _validate_webp(data: bytes) -> bool:
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return False
    riff_size = struct.unpack("<I", data[4:8])[0]
    riff_end = 8 + riff_size
    if riff_size < 12 or riff_end > len(data) or (len(data) - riff_end) > 1:
        return False
    pos = 12
    has_image_chunk = False
    while pos + 8 <= riff_end:
        chunk_tag = data[pos : pos + 4]
        chunk_size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        payload_start = pos + 8
        payload_end = payload_start + chunk_size
        if payload_end > riff_end:
            return False
        payload = data[payload_start:payload_end]
        if chunk_tag == b"VP8 ":
            if chunk_size < 10 or (payload[0] & 0x01) != 0 or payload[3:6] != b"\x9d\x01\x2a":
                return False
            w_raw, h_raw = struct.unpack("<HH", payload[6:10])
            if (w_raw & 0x3FFF) <= 0 or (h_raw & 0x3FFF) <= 0:
                return False
            has_image_chunk = True
        elif chunk_tag == b"VP8L":
            if chunk_size < 5 or payload[0] != 0x2F:
                return False
            has_image_chunk = True
        elif chunk_tag == b"VP8X":
            if chunk_size != 10:
                return False
            width = 1 + int.from_bytes(payload[4:7], "little")
            height = 1 + int.from_bytes(payload[7:10], "little")
            if width <= 0 or height <= 0:
                return False
        elif chunk_tag == b"ANMF":
            if chunk_size < 16:
                return False
            has_image_chunk = True
        elif chunk_tag in (b"EXIF", b"XMP ", b"ICCP") and _contains_polyglot(payload):
            return False
        pos = payload_end + (chunk_size & 1)
    return has_image_chunk and pos >= riff_end


def _validate_gif(data: bytes) -> bool:
    trimmed = data.rstrip(b"\r\n\t ")
    n = len(trimmed)
    if n < 14 or not trimmed.startswith((b"GIF87a", b"GIF89a")) or not trimmed.endswith(b"\x3b"):
        return False
    width, height = struct.unpack("<HH", trimmed[6:10])
    if width <= 0 or height <= 0:
        return False
    packed = trimmed[10]
    pos = 13
    if packed & 0x80:
        gct_size = 3 * (1 << ((packed & 0x07) + 1))
        pos += gct_size
        if pos >= n:
            return False
    has_image = False
    seen_trailer = False
    while pos < n:
        block = trimmed[pos]
        if block == 0x3B:  # Trailer
            pos += 1
            seen_trailer = True
            break
        if block == 0x2C:  # Image Descriptor
            if pos + 10 > n:
                return False
            img_w, img_h = struct.unpack("<HH", trimmed[pos + 5 : pos + 9])
            if img_w <= 0 or img_h <= 0:
                return False
            img_packed = trimmed[pos + 9]
            pos += 10
            if img_packed & 0x80:
                lct_size = 3 * (1 << ((img_packed & 0x07) + 1))
                pos += lct_size
            if pos >= n:
                return False
            lzw_min = trimmed[pos]
            if lzw_min < 2 or lzw_min > 11:
                return False
            pos += 1
            while True:
                if pos >= n:
                    return False
                sub_len = trimmed[pos]
                pos += 1
                if sub_len == 0:
                    break
                pos += sub_len
                if pos > n:
                    return False
            has_image = True
        elif block == 0x21:  # Extension Introducer
            if pos + 2 > n:
                return False
            label = trimmed[pos + 1]
            pos += 2
            ext_chunks: list[bytes] = []
            while True:
                if pos >= n:
                    return False
                sub_len = trimmed[pos]
                pos += 1
                if sub_len == 0:
                    break
                if pos + sub_len > n:
                    return False
                if label in (0x01, 0xFE, 0xFF):
                    ext_chunks.append(trimmed[pos : pos + sub_len])
                pos += sub_len
            if ext_chunks and _contains_polyglot(b"".join(ext_chunks)):
                return False
        else:
            return False
    return has_image and seen_trailer and pos == n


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
    margins = [r.margin_percent for r in recipes if r.ingredients and r.margin_percent is not None]
    avg_margin = round(sum(margins) / len(margins), 1) if margins else None

    now_dt = datetime.now(UTC)
    now_iso = now_dt.isoformat(timespec="microseconds")
    since = (now_dt - timedelta(days=30)).isoformat(timespec="microseconds")
    receipt_stats = conn.execute(
        """
        SELECT COUNT(*) AS cnt, COALESCE(SUM(total_cost), 0) AS total
        FROM stock_movements
        WHERE movement_type = 'receipt' AND is_reversed = 0
          AND COALESCE(reference_type, '') != 'initial'
          AND occurred_at >= ? AND occurred_at <= ?
        """,
        (since, now_iso),
    ).fetchone()

    sales_stats = conn.execute(
        """
        SELECT COALESCE(SUM(total_revenue), 0) AS revenue,
               COALESCE(SUM(total_cogs), 0) AS cogs
        FROM sales_batches
        WHERE is_reversed = 0 AND occurred_at >= ? AND occurred_at <= ?
        """,
        (since, now_iso),
    ).fetchone()

    writeoff_stats = conn.execute(
        """
        SELECT COALESCE(SUM(total_cost), 0) AS total
        FROM stock_movements
        WHERE movement_type = 'writeoff' AND is_reversed = 0
          AND occurred_at >= ? AND occurred_at <= ?
        """,
        (since, now_iso),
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
