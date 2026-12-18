from __future__ import annotations

import math
import sqlite3
from datetime import date

from fastapi import HTTPException

from app.db import date_to_utc_noon_iso, escape_like, local_date_range_to_utc_bounds, utc_now_iso
from app.schemas import (
    ExcelImportPreviewResponse,
    PaginatedResponse,
    ParsedSalesRow,
    PosNameMappingResponse,
    PosNameMappingUpsert,
    PosRematchEntry,
    SaleBatchCreateInput,
    SaleBatchResponse,
    SaleLineResponse,
)
from app.services.pos_parser import parse_sales_excel
from app.services.stock import ensure_no_newer_stocktake

SALES_SORT_COLUMNS: dict[str, str] = {
    "occurred_at": "occurred_at",
    "source": "source",
    "receipt_count": "receipt_count",
    "total_revenue": "total_revenue",
    "total_cogs": "total_cogs",
    "gross_profit": "(total_revenue - total_cogs)",
}

_MAPPING_TARGET_NAME_SQL = "CASE WHEN m.target_type = 'recipe' THEN r.name ELSE i.name END"
_MAPPING_JOIN_SQL = """
    FROM pos_name_mappings m
    LEFT JOIN recipes r ON m.target_type = 'recipe' AND r.id = m.target_id
    LEFT JOIN items i ON m.target_type = 'item' AND i.id = m.target_id
"""
_MAPPING_VALID_WHERE_SQL = (
    "((m.target_type = 'recipe' AND r.id IS NOT NULL) OR (m.target_type = 'item' AND i.id IS NOT NULL))"
)

MAPPINGS_SORT_COLUMNS: dict[str, str] = {
    "pos_name": "PY_LOWER(m.pos_name)",
    "target_name": f"PY_LOWER({_MAPPING_TARGET_NAME_SQL})",
    "target_type": "m.target_type",
    "created_at": "m.created_at",
}


def _upsert_pos_mapping_row(
    conn: sqlite3.Connection,
    pos_name: str,
    target_type: str,
    target_id: int,
    now: str,
) -> int:
    """Case-insensitive Unicode upsert into pos_name_mappings (deduplicates legacy Cyrillic variants)."""
    matches = conn.execute(
        "SELECT id FROM pos_name_mappings WHERE PY_LOWER(pos_name) = ? ORDER BY id ASC",
        (pos_name.lower(),),
    ).fetchall()
    if matches:
        keep_id = int(matches[0]["id"])
        # Remove any pre-existing legacy Cyrillic case-variant duplicates before updating pos_name
        for dup in matches[1:]:
            conn.execute("DELETE FROM pos_name_mappings WHERE id = ?", (int(dup["id"]),))
        conn.execute(
            "UPDATE pos_name_mappings SET pos_name = ?, target_type = ?, target_id = ? WHERE id = ?",
            (pos_name, target_type, target_id, keep_id),
        )
        return keep_id
    cur = conn.execute(
        """
        INSERT INTO pos_name_mappings (pos_name, target_type, target_id, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (pos_name, target_type, target_id, now),
    )
    return int(cur.lastrowid)


def _load_target_lookups(
    conn: sqlite3.Connection,
) -> tuple[
    dict[int, sqlite3.Row],
    dict[int, sqlite3.Row],
    dict[str, tuple[str, int, str]],
    dict[str, tuple[str, int, str]],
]:
    recipes = conn.execute("SELECT id, name, is_active FROM recipes").fetchall()
    items = conn.execute("SELECT id, name, item_type, track_stock, purchase_price, is_active FROM items").fetchall()

    recipes_by_id = {int(r["id"]): r for r in recipes}
    items_by_id = {int(i["id"]): i for i in items}

    exact_by_name: dict[str, tuple[str, int, str]] = {}
    for r in recipes:
        if int(r["is_active"]):
            exact_by_name[r["name"].strip().lower()] = ("recipe", int(r["id"]), r["name"])
    for i in items:
        if int(i["is_active"]):
            key = i["name"].strip().lower()
            # Prefer recipe on tie, otherwise match active item
            if key not in exact_by_name:
                exact_by_name[key] = ("item", int(i["id"]), i["name"])

    mappings_rows = conn.execute("SELECT * FROM pos_name_mappings ORDER BY id ASC").fetchall()
    saved_mappings: dict[str, tuple[str, int, str]] = {}
    for m in mappings_rows:
        t_type = m["target_type"]
        t_id = int(m["target_id"])
        if t_type == "recipe" and t_id in recipes_by_id and int(recipes_by_id[t_id]["is_active"]):
            saved_mappings[m["pos_name"].strip().lower()] = (
                "recipe",
                t_id,
                recipes_by_id[t_id]["name"],
            )
        elif t_type == "item" and t_id in items_by_id and int(items_by_id[t_id]["is_active"]):
            saved_mappings[m["pos_name"].strip().lower()] = (
                "item",
                t_id,
                items_by_id[t_id]["name"],
            )

    return recipes_by_id, items_by_id, saved_mappings, exact_by_name


def preview_excel_import(
    conn: sqlite3.Connection,
    file_bytes: bytes,
    filename: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> ExcelImportPreviewResponse:
    if date_from:
        try:
            date_from = date.fromisoformat(date_from).isoformat()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid date_from (expected YYYY-MM-DD)") from exc
    if date_to:
        try:
            date_to = date.fromisoformat(date_to).isoformat()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid date_to (expected YYYY-MM-DD)") from exc
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="date_from must not be after date_to")

    parsed = parse_sales_excel(file_bytes, date_from=date_from, date_to=date_to)
    _, _, saved_mappings, exact_by_name = _load_target_lookups(conn)

    duplicate_count = 0
    if parsed.fiscal_receipt_ids:
        # Check in chunks of 500 to stay well under SQLite parameter limits
        for start in range(0, len(parsed.fiscal_receipt_ids), 500):
            chunk = parsed.fiscal_receipt_ids[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            cnt = conn.execute(
                f"""
                SELECT COUNT(DISTINCT num_fiscal) AS cnt
                FROM imported_fiscal_receipts
                WHERE num_fiscal IN ({placeholders})
                """,
                chunk,
            ).fetchone()["cnt"]
            duplicate_count += int(cnt)

    preview_rows: list[ParsedSalesRow] = []
    total_revenue = 0.0
    for raw in parsed.rows:
        key = raw.pos_name.strip().lower()
        target_type = None
        target_id = None
        target_name = ""
        match_source = "unmapped"

        if key in saved_mappings:
            target_type, target_id, target_name = saved_mappings[key]
            match_source = "mapping"
        elif key in exact_by_name:
            target_type, target_id, target_name = exact_by_name[key]
            match_source = "exact"

        total_revenue += raw.line_total
        if not math.isfinite(total_revenue):
            raise HTTPException(status_code=400, detail="Excel file contains out-of-range numeric totals")
        preview_rows.append(
            ParsedSalesRow(
                pos_name=raw.pos_name,
                quantity=raw.quantity,
                unit_price=raw.unit_price,
                line_total=raw.line_total,
                target_type=target_type,
                target_id=target_id,
                target_name=target_name,
                match_source=match_source,
            )
        )

    return ExcelImportPreviewResponse(
        filename=filename,
        format_detected=parsed.format_detected,  # type: ignore[arg-type]
        total_rows_read=parsed.total_rows_read,
        skipped_rows=parsed.skipped_rows,
        refund_rows_skipped=parsed.refund_rows_skipped,
        date_min=parsed.date_min,
        date_max=parsed.date_max,
        available_dates=parsed.available_dates,
        receipt_count=parsed.receipt_count,
        fiscal_receipt_ids=parsed.fiscal_receipt_ids,
        duplicate_receipt_count=duplicate_count,
        total_revenue=round(total_revenue, 2),
        rows=preview_rows,
    )


def rematch_pos_names(conn: sqlite3.Connection, pos_names: list[str]) -> list[PosRematchEntry]:
    _, _, saved_mappings, exact_by_name = _load_target_lookups(conn)
    results: list[PosRematchEntry] = []
    for raw_name in pos_names:
        key = raw_name.strip().lower()
        if key in saved_mappings:
            t_type, t_id, t_name = saved_mappings[key]
            match_source = "mapping"
        elif key in exact_by_name:
            t_type, t_id, t_name = exact_by_name[key]
            match_source = "exact"
        else:
            t_type, t_id, t_name = None, None, ""
            match_source = "unmapped"
        results.append(
            PosRematchEntry(
                pos_name=raw_name,
                target_type=t_type,  # type: ignore[arg-type]
                target_id=t_id,
                target_name=t_name,
                match_source=match_source,  # type: ignore[arg-type]
            )
        )
    return results


def list_mappings(conn: sqlite3.Connection) -> list[PosNameMappingResponse]:
    rows = conn.execute(
        f"""
        SELECT m.id, m.pos_name, m.target_type, m.target_id, m.created_at,
               {_MAPPING_TARGET_NAME_SQL} AS target_name
        {_MAPPING_JOIN_SQL}
        WHERE {_MAPPING_VALID_WHERE_SQL}
        ORDER BY PY_LOWER(m.pos_name) ASC, m.id ASC
        """
    ).fetchall()
    return [
        PosNameMappingResponse(
            id=int(r["id"]),
            pos_name=r["pos_name"],
            target_type=r["target_type"],
            target_id=int(r["target_id"]),
            target_name=r["target_name"],
            created_at=r["created_at"],
        )
        for r in rows
    ]


def list_mappings_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "pos_name",
    sort_dir: str = "asc",
    search: str | None = None,
) -> PaginatedResponse[PosNameMappingResponse]:
    clauses = [_MAPPING_VALID_WHERE_SQL]
    params: list[object] = []

    if search and search.strip():
        like = f"%{escape_like(search.strip())}%"
        clauses.append(
            f"(PY_LOWER(m.pos_name) LIKE ? ESCAPE '\\' OR PY_LOWER({_MAPPING_TARGET_NAME_SQL}) LIKE ? ESCAPE '\\')"
        )
        params.extend([like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}"
    total = int(
        conn.execute(
            f"SELECT COUNT(*) AS cnt {_MAPPING_JOIN_SQL} {where_sql}",
            params,
        ).fetchone()["cnt"]
    )

    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    page = min(page, total_pages)
    offset = (page - 1) * page_size

    sort_expr = MAPPINGS_SORT_COLUMNS.get(sort_by, "PY_LOWER(m.pos_name)")
    direction = "DESC" if sort_dir.lower() == "desc" else "ASC"
    rows = conn.execute(
        f"""
        SELECT m.id, m.pos_name, m.target_type, m.target_id, m.created_at,
               {_MAPPING_TARGET_NAME_SQL} AS target_name
        {_MAPPING_JOIN_SQL}
        {where_sql}
        ORDER BY {sort_expr} {direction}, PY_LOWER(m.pos_name) ASC, m.id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return PaginatedResponse(
        items=[
            PosNameMappingResponse(
                id=int(r["id"]),
                pos_name=r["pos_name"],
                target_type=r["target_type"],
                target_id=int(r["target_id"]),
                target_name=r["target_name"],
                created_at=r["created_at"],
            )
            for r in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def upsert_mapping(conn: sqlite3.Connection, payload: PosNameMappingUpsert) -> PosNameMappingResponse:
    now = utc_now_iso()
    pos_name = payload.pos_name.strip()
    if not pos_name:
        raise HTTPException(status_code=400, detail="POS name must not be blank")

    if payload.target_type == "recipe":
        target = conn.execute("SELECT id, name, is_active FROM recipes WHERE id = ?", (payload.target_id,)).fetchone()
    else:
        target = conn.execute("SELECT id, name, is_active FROM items WHERE id = ?", (payload.target_id,)).fetchone()
    if not target:
        raise HTTPException(status_code=404, detail="Target recipe or item not found")
    if not int(target["is_active"]):
        raise HTTPException(status_code=400, detail=f"Target '{target['name']}' is archived. Restore it first.")

    mapping_id = _upsert_pos_mapping_row(conn, pos_name, payload.target_type, payload.target_id, now)
    row = conn.execute("SELECT * FROM pos_name_mappings WHERE id = ?", (mapping_id,)).fetchone()
    return PosNameMappingResponse(
        id=row["id"],
        pos_name=row["pos_name"],
        target_type=row["target_type"],
        target_id=int(row["target_id"]),
        target_name=target["name"],
        created_at=row["created_at"],
    )


def delete_mapping(conn: sqlite3.Connection, mapping_id: int) -> None:
    existing = conn.execute("SELECT id FROM pos_name_mappings WHERE id = ?", (mapping_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Mapping not found")
    conn.execute("DELETE FROM pos_name_mappings WHERE id = ?", (mapping_id,))


def _build_batch_response(
    conn: sqlite3.Connection,
    batch_row: sqlite3.Row,
    include_lines: bool = True,
) -> SaleBatchResponse:
    line_rows = conn.execute(
        "SELECT * FROM sales_lines WHERE batch_id = ? ORDER BY id ASC",
        (batch_row["id"],),
    ).fetchall()

    lines: list[SaleLineResponse] = []
    unmapped = 0
    for lr in line_rows:
        if lr["target_type"] is None:
            unmapped += 1
        if include_lines:
            lines.append(
                SaleLineResponse(
                    id=lr["id"],
                    pos_name=lr["pos_name"],
                    target_type=lr["target_type"],
                    target_id=lr["target_id"],
                    target_name=lr["target_name"],
                    quantity=round(float(lr["quantity"]), 4),
                    unit_price=round(float(lr["unit_price"]), 4),
                    line_total=round(float(lr["line_total"]), 2),
                    unit_cogs=round(float(lr["unit_cogs"]), 4),
                    total_cogs=round(float(lr["total_cogs"]), 4),
                )
            )

    rev = round(float(batch_row["total_revenue"]), 2)
    cogs = round(float(batch_row["total_cogs"]), 4)
    return SaleBatchResponse(
        id=batch_row["id"],
        source=batch_row["source"],
        source_filename=batch_row["source_filename"],
        occurred_at=batch_row["occurred_at"],
        date_from=batch_row["date_from"],
        date_to=batch_row["date_to"],
        receipt_count=int(batch_row["receipt_count"]),
        total_revenue=rev,
        total_cogs=cogs,
        gross_profit=round(rev - cogs, 4),
        note=batch_row["note"],
        is_reversed=bool(batch_row["is_reversed"]),
        reversed_at=batch_row["reversed_at"],
        lines_count=len(line_rows),
        unmapped_count=unmapped,
        lines=lines,
        created_at=batch_row["created_at"],
    )


def create_sales_batch(conn: sqlite3.Connection, payload: SaleBatchCreateInput) -> SaleBatchResponse:
    now = utc_now_iso()
    if payload.occurred_at and payload.occurred_at.strip():
        occurred_at = payload.occurred_at.strip()
    elif payload.date_to and payload.date_to < date.today().isoformat():
        try:
            occurred_at = date_to_utc_noon_iso(payload.date_to)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        occurred_at = now

    # For multi-day batches, guard against any stocktake/manual adjustment between date_from and occurred_at
    barrier_ts = occurred_at
    if payload.date_from:
        try:
            d_from_parsed = date.fromisoformat(payload.date_from)
            date_from_start_utc, _ = local_date_range_to_utc_bounds(d_from_parsed, d_from_parsed)
            if date_from_start_utc < barrier_ts:
                barrier_ts = date_from_start_utc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Server-side fiscal receipt dedupe under BEGIN IMMEDIATE unless caller explicitly confirmed duplicates
    cleaned_fiscals = list(dict.fromkeys(nf.strip() for nf in payload.fiscal_receipt_ids if nf.strip()))
    if cleaned_fiscals and not payload.allow_duplicate_receipts:
        dup_count = 0
        for start in range(0, len(cleaned_fiscals), 500):
            chunk = cleaned_fiscals[start : start + 500]
            placeholders = ",".join("?" for _ in chunk)
            cnt = conn.execute(
                f"SELECT COUNT(DISTINCT num_fiscal) AS cnt "
                f"FROM imported_fiscal_receipts WHERE num_fiscal IN ({placeholders})",
                chunk,
            ).fetchone()["cnt"]
            dup_count += int(cnt)
        if dup_count > 0:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"{dup_count} fiscal receipt(s) in this import have already been posted. "
                    "Confirm duplicate import or reverse the earlier sales batch first."
                ),
            )

    cursor = conn.execute(
        """
        INSERT INTO sales_batches (
            source, source_filename, occurred_at, date_from, date_to,
            receipt_count, total_revenue, total_cogs, note, is_reversed, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?, 0, ?)
        """,
        (
            payload.source,
            payload.source_filename.strip(),
            occurred_at,
            payload.date_from,
            payload.date_to,
            payload.receipt_count,
            payload.note.strip(),
            now,
        ),
    )
    batch_id = int(cursor.lastrowid)

    total_revenue = 0.0
    total_cogs = 0.0

    for line in payload.lines:
        qty = round(float(line.quantity), 4)
        if not math.isfinite(qty) or qty <= 0:
            raise HTTPException(status_code=400, detail=f"Quantity on row '{line.pos_name}' must be greater than zero")
        unit_price = float(line.unit_price)
        expected_total = round(qty * unit_price, 2)
        if line.line_total is not None:
            line_total = round(float(line.line_total), 2)
            if not math.isfinite(line_total) or line_total < 0:
                raise HTTPException(status_code=400, detail=f"Invalid line total on row '{line.pos_name}'")
            # Allow discounts (0 <= line_total <= expected_total), but reject inflated totals exceeding qty * unit_price
            tolerance = max(0.05, 0.02 * max(expected_total, 1.0))
            if not math.isfinite(expected_total) or line_total > expected_total + tolerance:
                raise HTTPException(
                    status_code=400,
                    detail=f"Line total exceeds quantity × unit price on row '{line.pos_name}'",
                )
        else:
            line_total = expected_total
            if not math.isfinite(line_total) or line_total < 0:
                raise HTTPException(status_code=400, detail=f"Invalid line total on row '{line.pos_name}'")
        effective_sale_price = round(line_total / qty, 4)
        total_revenue += line_total

        target_type = line.target_type
        target_id = line.target_id
        target_name = ""
        line_total_cogs = 0.0
        line_unit_cogs = 0.0

        if (target_type is None) != (target_id is None):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Invalid mapping on row '{line.pos_name}': "
                    "target_type and target_id must both be set or both empty."
                ),
            )

        if target_type == "item" and target_id is not None:
            item = conn.execute("SELECT * FROM items WHERE id = ?", (target_id,)).fetchone()
            if not item:
                raise HTTPException(status_code=404, detail=f"Item {target_id} not found")
            if not int(item["is_active"]):
                raise HTTPException(
                    status_code=400,
                    detail=f"Item '{item['name']}' is archived. Restore it before recording sales.",
                )
            target_name = item["name"]
            unit_cost = float(item["purchase_price"])
            line_unit_cogs = round(unit_cost, 4)
            line_total_cogs = round(qty * unit_cost, 4)
            if not math.isfinite(line_total_cogs):
                raise HTTPException(status_code=400, detail=f"COGS overflow on row '{line.pos_name}'")

            if int(item["track_stock"]):
                ensure_no_newer_stocktake(conn, target_id, target_name, barrier_ts, action="record")
                conn.execute(
                    "UPDATE items SET current_stock = ROUND(current_stock - ?, 4), updated_at = ? WHERE id = ?",
                    (qty, now, target_id),
                )
                conn.execute(
                    """
                    INSERT INTO stock_movements (
                        item_id, movement_type, quantity_delta, unit_cost, total_cost,
                        sale_price_snapshot, reference_type, reference_id, reason,
                        is_reversed, occurred_at, created_at
                    )
                    VALUES (?, 'sale', ?, ?, ?, ?, 'sale_batch', ?, ?, 0, ?, ?)
                    """,
                    (
                        target_id,
                        -qty,
                        unit_cost,
                        line_total_cogs,
                        effective_sale_price,
                        batch_id,
                        f"Sale: {target_name}",
                        occurred_at,
                        now,
                    ),
                )

        elif target_type == "recipe" and target_id is not None:
            recipe = conn.execute("SELECT * FROM recipes WHERE id = ?", (target_id,)).fetchone()
            if not recipe:
                raise HTTPException(status_code=404, detail=f"Recipe {target_id} not found")
            if not int(recipe["is_active"]):
                raise HTTPException(
                    status_code=400,
                    detail=f"Recipe '{recipe['name']}' is archived. Restore it before recording sales.",
                )
            target_name = recipe["name"]

            ing_rows = conn.execute(
                """
                SELECT ri.item_id, ri.quantity, i.name, i.track_stock,
                       i.current_stock, i.purchase_price, i.is_active
                FROM recipe_ingredients ri
                JOIN items i ON i.id = ri.item_id
                WHERE ri.recipe_id = ?
                """,
                (target_id,),
            ).fetchall()

            for ing in ing_rows:
                if not int(ing["is_active"]):
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Ingredient '{ing['name']}' in recipe '{target_name}' is archived. "
                            "Restore it or remove it from the recipe before recording sales."
                        ),
                    )
                exact_used_qty = qty * float(ing["quantity"])
                used_qty = round(exact_used_qty, 4)
                unit_cost = float(ing["purchase_price"])
                comp_cost = round(exact_used_qty * unit_cost, 4)
                if not math.isfinite(used_qty) or not math.isfinite(comp_cost):
                    raise HTTPException(status_code=400, detail=f"Quantity/COGS overflow on row '{line.pos_name}'")
                line_total_cogs += comp_cost

                if int(ing["track_stock"]) and exact_used_qty > 0:
                    ensure_no_newer_stocktake(conn, int(ing["item_id"]), str(ing["name"]), barrier_ts, action="record")
                    if used_qty > 0:
                        conn.execute(
                            "UPDATE items SET current_stock = ROUND(current_stock - ?, 4), updated_at = ? WHERE id = ?",
                            (used_qty, now, ing["item_id"]),
                        )
                        conn.execute(
                            """
                            INSERT INTO stock_movements (
                                item_id, movement_type, quantity_delta, unit_cost, total_cost,
                                sale_price_snapshot, reference_type, reference_id, reason,
                                is_reversed, occurred_at, created_at
                            )
                            VALUES (?, 'sale', ?, ?, ?, NULL, 'sale_batch', ?, ?, 0, ?, ?)
                            """,
                            (
                                ing["item_id"],
                                -used_qty,
                                unit_cost,
                                comp_cost,
                                batch_id,
                                f"Sale: {target_name} ×{qty:g}",
                                occurred_at,
                                now,
                            ),
                        )

            line_total_cogs = round(line_total_cogs, 4)
            line_unit_cogs = round(line_total_cogs / qty, 4) if qty > 0 else 0.0

        # Persist POS name mapping if requested and mapped
        if line.save_mapping and target_type is not None and target_id is not None:
            _upsert_pos_mapping_row(conn, line.pos_name, target_type, target_id, now)

        line_cogs_stored = round(line_total_cogs, 4)
        total_cogs += line_cogs_stored

        conn.execute(
            """
            INSERT INTO sales_lines (
                batch_id, pos_name, target_type, target_id, target_name,
                quantity, unit_price, line_total, unit_cogs, total_cogs
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                batch_id,
                line.pos_name,
                target_type,
                target_id,
                target_name,
                qty,
                unit_price,
                line_total,
                line_unit_cogs,
                line_cogs_stored,
            ),
        )

    if not math.isfinite(total_revenue) or not math.isfinite(total_cogs):
        raise HTTPException(status_code=400, detail="Batch totals overflow valid finite range")

    conn.execute(
        "UPDATE sales_batches SET total_revenue = ?, total_cogs = ? WHERE id = ?",
        (round(total_revenue, 2), round(total_cogs, 4), batch_id),
    )

    if cleaned_fiscals:
        for cleaned in cleaned_fiscals:
            conn.execute(
                """
                INSERT OR IGNORE INTO imported_fiscal_receipts (num_fiscal, batch_id, created_at)
                VALUES (?, ?, ?)
                """,
                (cleaned, batch_id, now),
            )

    batch_row = conn.execute("SELECT * FROM sales_batches WHERE id = ?", (batch_id,)).fetchone()
    return _build_batch_response(conn, batch_row, include_lines=True)


def list_sales_batches(conn: sqlite3.Connection, limit: int = 50) -> list[SaleBatchResponse]:
    rows = conn.execute(
        "SELECT * FROM sales_batches ORDER BY occurred_at DESC, id DESC LIMIT ?",
        (max(1, min(limit, 200)),),
    ).fetchall()
    return [_build_batch_response(conn, r, include_lines=True) for r in rows]


def list_sales_batches_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "occurred_at",
    sort_dir: str = "desc",
) -> PaginatedResponse[SaleBatchResponse]:
    total = int(conn.execute("SELECT COUNT(*) AS cnt FROM sales_batches").fetchone()["cnt"])
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    page = min(page, total_pages)
    offset = (page - 1) * page_size

    sort_expr = SALES_SORT_COLUMNS.get(sort_by, "occurred_at")
    direction = "ASC" if sort_dir.lower() == "asc" else "DESC"

    rows = conn.execute(
        f"""
        SELECT * FROM sales_batches
        ORDER BY {sort_expr} {direction}, id DESC
        LIMIT ? OFFSET ?
        """,
        (page_size, offset),
    ).fetchall()

    return PaginatedResponse(
        items=[_build_batch_response(conn, r, include_lines=True) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_sales_batch(conn: sqlite3.Connection, batch_id: int) -> SaleBatchResponse:
    row = conn.execute("SELECT * FROM sales_batches WHERE id = ?", (batch_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Sales batch not found")
    return _build_batch_response(conn, row, include_lines=True)


def reverse_sales_batch(conn: sqlite3.Connection, batch_id: int) -> SaleBatchResponse:
    batch = conn.execute("SELECT * FROM sales_batches WHERE id = ?", (batch_id,)).fetchone()
    if not batch:
        raise HTTPException(status_code=404, detail="Sales batch not found")
    if int(batch["is_reversed"]):
        raise HTTPException(status_code=409, detail="Sales batch is already reversed")

    movements = conn.execute(
        """
        SELECT m.*, i.name AS item_name
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
        WHERE m.movement_type = 'sale'
          AND m.reference_type = 'sale_batch'
          AND m.reference_id = ?
          AND m.is_reversed = 0
        """,
        (batch_id,),
    ).fetchall()
    for m in movements:
        ensure_no_newer_stocktake(
            conn,
            int(m["item_id"]),
            str(m["item_name"]),
            str(m["occurred_at"]),
            action="reverse",
            movement_created_at=str(m["created_at"]),
        )

    now = utc_now_iso()
    # Atomic guard against concurrent double-reversal
    upd_batch = conn.execute(
        "UPDATE sales_batches SET is_reversed = 1, reversed_at = ? WHERE id = ? AND is_reversed = 0",
        (now, batch_id),
    )
    if upd_batch.rowcount != 1:
        raise HTTPException(status_code=409, detail="Sales batch is already reversed")

    for m in movements:
        mv_upd = conn.execute(
            "UPDATE stock_movements SET is_reversed = 1 WHERE id = ? AND is_reversed = 0",
            (m["id"],),
        )
        if mv_upd.rowcount != 1:
            continue
        restore_delta = -float(m["quantity_delta"])  # positive restore
        conn.execute(
            "UPDATE items SET current_stock = ROUND(current_stock + ?, 4), updated_at = ? WHERE id = ?",
            (restore_delta, now, m["item_id"]),
        )
        conn.execute(
            """
            INSERT INTO stock_movements (
                item_id, movement_type, quantity_delta, unit_cost, total_cost,
                sale_price_snapshot, reference_type, reference_id, reason,
                is_reversed, occurred_at, created_at
            )
            VALUES (?, 'reversal', ?, ?, ?, NULL, 'sale_batch', ?, ?, 0, ?, ?)
            """,
            (
                m["item_id"],
                restore_delta,
                float(m["unit_cost"]),
                float(m["total_cost"]),
                batch_id,
                f"Reversal of sale batch #{batch_id}",
                now,
                now,
            ),
        )

    conn.execute("DELETE FROM imported_fiscal_receipts WHERE batch_id = ?", (batch_id,))

    updated = conn.execute("SELECT * FROM sales_batches WHERE id = ?", (batch_id,)).fetchone()
    return _build_batch_response(conn, updated, include_lines=True)
