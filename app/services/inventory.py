from __future__ import annotations

import json
import math
import sqlite3
from datetime import date

from fastapi import HTTPException

from app.db import local_date_range_to_utc_bounds, utc_now_iso
from app.schemas import (
    PaginatedResponse,
    PeriodInventoryReportResponse,
    StocktakeCreateInput,
    StocktakeLineResponse,
    StocktakePackageCountResponse,
    StocktakeResponse,
)
from app.services.packages import get_package_for_item

STOCKTAKE_SORT_COLUMNS: dict[str, str] = {
    "counted_at": "counted_at",
    "shortage_value": "shortage_value",
    "surplus_value": "surplus_value",
    "net_diff_value": "net_diff_value",
}


def _parse_breakdown(raw: str) -> tuple[list[StocktakePackageCountResponse], float | None]:
    if not raw or not raw.strip():
        return [], None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return [], None
    packs: list[StocktakePackageCountResponse] = []
    for entry in data.get("packs", []):
        packs.append(
            StocktakePackageCountResponse(
                package_id=entry.get("package_id"),
                package_name=str(entry.get("package_name", "")),
                quantity=round(float(entry.get("quantity", 0)), 4),
                quantity_in_base=round(float(entry.get("quantity_in_base", 0)), 4),
            )
        )
    loose = data.get("loose_qty")
    return packs, (round(float(loose), 4) if loose is not None else None)


def _build_stocktake_response(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
) -> StocktakeResponse:
    line_rows = conn.execute(
        "SELECT * FROM stocktake_lines WHERE stocktake_id = ? ORDER BY PY_LOWER(item_name) ASC",
        (row["id"],),
    ).fetchall()

    lines: list[StocktakeLineResponse] = []
    discrepancies = 0
    for lr in line_rows:
        diff_qty = round(float(lr["diff_qty"]), 4)
        if abs(diff_qty) > 1e-6:
            discrepancies += 1
        pack_counts, loose_qty = _parse_breakdown(lr["count_breakdown"] or "")
        lines.append(
            StocktakeLineResponse(
                id=lr["id"],
                item_id=lr["item_id"],
                item_name=lr["item_name"],
                item_unit=lr["item_unit"],
                expected_qty=round(float(lr["expected_qty"]), 4),
                actual_qty=round(float(lr["actual_qty"]), 4),
                diff_qty=diff_qty,
                unit_cost=round(float(lr["unit_cost"]), 6),
                diff_value=round(float(lr["diff_value"]), 4),
                package_counts=pack_counts,
                loose_qty=loose_qty,
            )
        )

    return StocktakeResponse(
        id=row["id"],
        counted_at=row["counted_at"],
        note=row["note"],
        shortage_value=round(float(row["shortage_value"]), 4),
        surplus_value=round(float(row["surplus_value"]), 4),
        net_diff_value=round(float(row["net_diff_value"]), 4),
        items_counted=len(lines),
        discrepancies_count=discrepancies,
        is_reversed=bool(row["is_reversed"]),
        reversed_at=row["reversed_at"],
        lines=lines,
        created_at=row["created_at"],
    )


def list_stocktakes(conn: sqlite3.Connection, limit: int = 50) -> list[StocktakeResponse]:
    rows = conn.execute(
        "SELECT * FROM stocktakes ORDER BY counted_at DESC, id DESC LIMIT ?",
        (max(1, min(limit, 200)),),
    ).fetchall()
    return [_build_stocktake_response(conn, r) for r in rows]


def list_stocktakes_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "counted_at",
    sort_dir: str = "desc",
) -> PaginatedResponse[StocktakeResponse]:
    total = int(conn.execute("SELECT COUNT(*) AS cnt FROM stocktakes").fetchone()["cnt"])
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    page = min(page, total_pages)
    offset = (page - 1) * page_size

    sort_expr = STOCKTAKE_SORT_COLUMNS.get(sort_by, "counted_at")
    direction = "ASC" if sort_dir.lower() == "asc" else "DESC"

    rows = conn.execute(
        f"""
        SELECT * FROM stocktakes
        ORDER BY {sort_expr} {direction}, id DESC
        LIMIT ? OFFSET ?
        """,
        (page_size, offset),
    ).fetchall()

    return PaginatedResponse(
        items=[_build_stocktake_response(conn, r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def create_stocktake(conn: sqlite3.Connection, payload: StocktakeCreateInput) -> StocktakeResponse:
    now = utc_now_iso()
    counted_at = (payload.counted_at or "").strip() or now

    seen_ids: set[int] = set()
    for line in payload.lines:
        if line.item_id in seen_ids:
            raise HTTPException(status_code=400, detail="Duplicate item in stocktake submission")
        seen_ids.add(line.item_id)

    cursor = conn.execute(
        """
        INSERT INTO stocktakes (
            counted_at, note, shortage_value, surplus_value, net_diff_value,
            is_reversed, created_at
        )
        VALUES (?, ?, 0, 0, 0, 0, ?)
        """,
        (counted_at, payload.note.strip(), now),
    )
    stocktake_id = int(cursor.lastrowid)

    shortage_value = 0.0
    surplus_value = 0.0

    for line in payload.lines:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (line.item_id,)).fetchone()
        if not item:
            raise HTTPException(status_code=404, detail=f"Item {line.item_id} not found")
        if not int(item["is_active"]):
            raise HTTPException(
                status_code=400,
                detail=f"Item '{item['name']}' is archived. Restore it before running a stocktake.",
            )
        if not int(item["track_stock"]):
            raise HTTPException(
                status_code=400,
                detail=f"Cannot run physical stocktake on non-stock utility item '{item['name']}'",
            )

        # Prevent backdated stocktake before newer operational movements or newer stocktakes
        newer_mv = conn.execute(
            """
            SELECT occurred_at FROM stock_movements
            WHERE item_id = ? AND is_reversed = 0
              AND movement_type != 'reversal'
              AND COALESCE(reference_type, '') != 'initial'
              AND occurred_at > ?
            ORDER BY occurred_at DESC
            LIMIT 1
            """,
            (line.item_id, counted_at),
        ).fetchone()
        if newer_mv is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot record backdated stocktake for '{item['name']}': "
                    "newer stock movements already exist after this date."
                ),
            )
        newer_st = conn.execute(
            """
            SELECT s.id FROM stocktakes s
            JOIN stocktake_lines sl ON sl.stocktake_id = s.id
            WHERE sl.item_id = ? AND s.is_reversed = 0 AND s.id != ? AND s.counted_at > ?
            LIMIT 1
            """,
            (line.item_id, stocktake_id, counted_at),
        ).fetchone()
        if newer_st is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot record backdated stocktake for '{item['name']}': "
                    "a newer stocktake already exists after this date."
                ),
            )

        expected_qty = round(float(item["current_stock"]), 4)
        breakdown_json = ""
        if (
            not line.package_counts
            and line.actual_qty is not None
            and line.loose_qty is not None
            and float(line.loose_qty) > 0
            and abs(round(float(line.actual_qty), 4) - round(float(line.loose_qty), 4)) > 1e-3
        ):
            raise HTTPException(
                status_code=400,
                detail=f"Contradictory actual_qty and loose_qty for '{item['name']}'",
            )
        use_breakdown = bool(line.package_counts) or (line.actual_qty is None and line.loose_qty is not None)
        if use_breakdown:
            seen_pkg_ids: set[int] = set()
            packs_payload: list[dict[str, object]] = []
            total_from_packs = 0.0
            for pc in line.package_counts:
                if pc.package_id in seen_pkg_ids:
                    raise HTTPException(status_code=400, detail="Duplicate package in stocktake line")
                seen_pkg_ids.add(pc.package_id)
                pkg = get_package_for_item(conn, pc.package_id, line.item_id)
                pkg_qty = round(float(pc.quantity), 4)
                pkg_size = round(float(pkg["quantity_in_base"]), 4)
                total_from_packs += pkg_qty * pkg_size
                if pkg_qty > 0:
                    packs_payload.append(
                        {
                            "package_id": int(pkg["id"]),
                            "package_name": str(pkg["name"]),
                            "quantity": pkg_qty,
                            "quantity_in_base": pkg_size,
                        }
                    )
            loose_val = round(float(line.loose_qty), 4) if line.loose_qty is not None else 0.0
            actual_qty = round(total_from_packs + loose_val, 4)
            if line.package_counts and line.actual_qty is not None:
                provided_qty = round(float(line.actual_qty), 4)
                if abs(actual_qty - provided_qty) > 1e-3:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Contradictory actual_qty and package_counts for '{item['name']}'",
                    )
            if packs_payload or loose_val > 0:
                breakdown_json = json.dumps(
                    {
                        "packs": packs_payload,
                        "loose_qty": loose_val if loose_val > 0 else None,
                    },
                    ensure_ascii=False,
                )
        else:
            actual_qty = round(float(line.actual_qty or 0.0), 4)

        if not math.isfinite(actual_qty) or actual_qty < 0:
            raise HTTPException(status_code=400, detail=f"Invalid counted quantity for '{item['name']}'")

        diff_qty = round(actual_qty - expected_qty, 4)
        unit_cost = round(float(item["purchase_price"]), 6)
        diff_value = round(diff_qty * unit_cost, 4)
        if not math.isfinite(diff_value):
            raise HTTPException(status_code=400, detail=f"Discrepancy value overflow for '{item['name']}'")
        if diff_value == 0.0:
            diff_value = 0.0

        if diff_value < 0:
            shortage_value += abs(diff_value)
        elif diff_value > 0:
            surplus_value += diff_value

        conn.execute(
            """
            INSERT INTO stocktake_lines (
                stocktake_id, item_id, item_name, item_unit,
                expected_qty, actual_qty, diff_qty, unit_cost, diff_value,
                count_breakdown
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                stocktake_id,
                line.item_id,
                item["name"],
                item["unit"],
                expected_qty,
                actual_qty,
                diff_qty,
                unit_cost,
                diff_value,
                breakdown_json,
            ),
        )

        if abs(diff_qty) > 1e-6:
            conn.execute(
                "UPDATE items SET current_stock = ?, updated_at = ? WHERE id = ?",
                (actual_qty, now, line.item_id),
            )
            conn.execute(
                """
                INSERT INTO stock_movements (
                    item_id, movement_type, quantity_delta, unit_cost, total_cost,
                    sale_price_snapshot, reference_type, reference_id, reason,
                    is_reversed, occurred_at, created_at
                )
                VALUES (?, 'inventory_adjust', ?, ?, ?, NULL, 'stocktake', ?, ?, 0, ?, ?)
                """,
                (
                    line.item_id,
                    diff_qty,
                    unit_cost,
                    round(abs(diff_value), 4),
                    stocktake_id,
                    payload.note.strip() or f"Stocktake #{stocktake_id}",
                    counted_at,
                    now,
                ),
            )

    shortage_stored = round(shortage_value, 4)
    surplus_stored = round(surplus_value, 4)
    net_stored = round(surplus_stored - shortage_stored, 4)
    if net_stored == 0.0:
        net_stored = 0.0

    conn.execute(
        """
        UPDATE stocktakes
        SET shortage_value = ?, surplus_value = ?, net_diff_value = ?
        WHERE id = ?
        """,
        (shortage_stored, surplus_stored, net_stored, stocktake_id),
    )

    st_row = conn.execute("SELECT * FROM stocktakes WHERE id = ?", (stocktake_id,)).fetchone()
    return _build_stocktake_response(conn, st_row)


def reverse_stocktake(conn: sqlite3.Connection, stocktake_id: int) -> StocktakeResponse:
    st = conn.execute("SELECT * FROM stocktakes WHERE id = ?", (stocktake_id,)).fetchone()
    if not st:
        raise HTTPException(status_code=404, detail="Stocktake not found")
    if int(st["is_reversed"]):
        raise HTTPException(status_code=409, detail="Stocktake is already reversed")

    # Block out-of-order reversal if a newer unreversed stocktake already recounted any of these items
    later_st = conn.execute(
        """
        SELECT s.id FROM stocktakes s
        JOIN stocktake_lines sl ON sl.stocktake_id = s.id
        WHERE s.is_reversed = 0
          AND (s.counted_at > ? OR (s.counted_at = ? AND s.id > ?))
          AND sl.item_id IN (SELECT item_id FROM stocktake_lines WHERE stocktake_id = ?)
        LIMIT 1
        """,
        (st["counted_at"], st["counted_at"], stocktake_id, stocktake_id),
    ).fetchone()
    if later_st is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot reverse stocktake #{stocktake_id} because a newer stocktake "
                f"(#{later_st['id']}) already exists for one or more of its items. Reverse the newer stocktake first."
            ),
        )

    # Also block reversal if a newer manual absolute stock edit superseded any adjusted item
    max_st_mv_id = int(
        conn.execute(
            "SELECT COALESCE(MAX(id), 0) AS max_id FROM stock_movements "
            "WHERE reference_type = 'stocktake' AND reference_id = ?",
            (stocktake_id,),
        ).fetchone()["max_id"]
    )
    if max_st_mv_id > 0:
        later_manual = conn.execute(
            """
            SELECT i.name, m.occurred_at
            FROM stock_movements m
            JOIN items i ON i.id = m.item_id
            WHERE m.movement_type = 'inventory_adjust'
              AND m.reference_type = 'manual_edit'
              AND m.is_reversed = 0
              AND m.item_id IN (
                  SELECT item_id FROM stock_movements
                  WHERE reference_type = 'stocktake' AND reference_id = ? AND is_reversed = 0
              )
              AND (m.occurred_at > ? OR (m.occurred_at = ? AND m.id > ?))
            LIMIT 1
            """,
            (stocktake_id, st["counted_at"], st["counted_at"], max_st_mv_id),
        ).fetchone()
        if later_manual is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot reverse stocktake #{stocktake_id}: item '{later_manual['name']}' "
                    "was manually adjusted after this stocktake."
                ),
            )

    now = utc_now_iso()
    # Atomic guard against concurrent double-reversal
    upd_st = conn.execute(
        "UPDATE stocktakes SET is_reversed = 1, reversed_at = ? WHERE id = ? AND is_reversed = 0",
        (now, stocktake_id),
    )
    if upd_st.rowcount != 1:
        raise HTTPException(status_code=409, detail="Stocktake is already reversed")

    movements = conn.execute(
        """
        SELECT * FROM stock_movements
        WHERE movement_type = 'inventory_adjust'
          AND reference_type = 'stocktake'
          AND reference_id = ?
          AND is_reversed = 0
        """,
        (stocktake_id,),
    ).fetchall()

    for m in movements:
        mv_upd = conn.execute(
            "UPDATE stock_movements SET is_reversed = 1 WHERE id = ? AND is_reversed = 0",
            (m["id"],),
        )
        if mv_upd.rowcount != 1:
            continue
        restore_delta = -float(m["quantity_delta"])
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
            VALUES (?, 'reversal', ?, ?, ?, NULL, 'stocktake', ?, ?, 0, ?, ?)
            """,
            (
                m["item_id"],
                restore_delta,
                float(m["unit_cost"]),
                float(m["total_cost"]),
                stocktake_id,
                f"Reversal of stocktake #{stocktake_id}",
                now,
                now,
            ),
        )

    updated = conn.execute("SELECT * FROM stocktakes WHERE id = ?", (stocktake_id,)).fetchone()
    return _build_stocktake_response(conn, updated)


def get_period_inventory_report(
    conn: sqlite3.Connection,
    date_from: str | None = None,
    date_to: str | None = None,
) -> PeriodInventoryReportResponse:
    today = date.today()
    d_from = (date_from or "").strip() or today.replace(day=1).isoformat()
    d_to = (date_to or "").strip() or today.isoformat()
    try:
        parsed_from = date.fromisoformat(d_from)
        parsed_to = date.fromisoformat(d_to)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date format (expected YYYY-MM-DD)") from exc
    if parsed_from > parsed_to:
        raise HTTPException(status_code=400, detail="date_from must not be after date_to")
    d_from = parsed_from.isoformat()
    d_to = parsed_to.isoformat()
    try:
        utc_start, utc_end_excl = local_date_range_to_utc_bounds(parsed_from, parsed_to)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    sales_row = conn.execute(
        """
        SELECT COALESCE(SUM(total_revenue), 0) AS rev,
               COALESCE(SUM(total_cogs), 0) AS cogs
        FROM sales_batches
        WHERE is_reversed = 0
          AND occurred_at >= ?
          AND occurred_at < ?
        """,
        (utc_start, utc_end_excl),
    ).fetchone()

    daily_rev_row = conn.execute(
        """
        SELECT COALESCE(SUM(total_amount), 0) AS total
        FROM daily_revenues
        WHERE revenue_date >= ? AND revenue_date <= ?
        """,
        (d_from, d_to),
    ).fetchone()

    wo_row = conn.execute(
        """
        SELECT COALESCE(SUM(total_cost), 0) AS total
        FROM stock_movements
        WHERE movement_type = 'writeoff'
          AND is_reversed = 0
          AND occurred_at >= ?
          AND occurred_at < ?
        """,
        (utc_start, utc_end_excl),
    ).fetchone()

    st_row = conn.execute(
        """
        SELECT COALESCE(SUM(shortage_value), 0) AS shortage,
               COALESCE(SUM(surplus_value), 0) AS surplus
        FROM stocktakes
        WHERE is_reversed = 0
          AND counted_at >= ?
          AND counted_at < ?
        """,
        (utc_start, utc_end_excl),
    ).fetchone()

    manual_row = conn.execute(
        """
        SELECT COALESCE(SUM(CASE WHEN quantity_delta < 0 THEN total_cost ELSE -total_cost END), 0) AS net_out
        FROM stock_movements
        WHERE movement_type = 'inventory_adjust'
          AND reference_type = 'manual_edit'
          AND is_reversed = 0
          AND occurred_at >= ?
          AND occurred_at < ?
        """,
        (utc_start, utc_end_excl),
    ).fetchone()

    sales_rev = round(float(sales_row["rev"] or 0.0), 2)
    sales_cogs = round(float(sales_row["cogs"] or 0.0), 2)
    daily_rev = round(float(daily_rev_row["total"] or 0.0), 2)
    writeoffs_val = round(float(wo_row["total"] or 0.0), 2)
    shortage_val = round(float(st_row["shortage"] or 0.0), 2)
    surplus_val = round(float(st_row["surplus"] or 0.0), 2)
    manual_val = round(float(manual_row["net_out"] or 0.0), 2)
    if manual_val == 0.0:
        manual_val = 0.0
    total_out = round(sales_cogs + writeoffs_val + shortage_val - surplus_val + manual_val, 2)

    return PeriodInventoryReportResponse(
        date_from=d_from,
        date_to=d_to,
        sales_revenue=sales_rev,
        daily_revenue_total=daily_rev,
        sales_cogs=sales_cogs,
        writeoffs_value=writeoffs_val,
        stocktake_shortage_value=shortage_val,
        stocktake_surplus_value=surplus_val,
        manual_adjustments_value=manual_val,
        total_stock_out_value=total_out,
    )
