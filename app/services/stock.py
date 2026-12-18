from __future__ import annotations

import math
import sqlite3

from fastapi import HTTPException

from app.db import utc_now_iso
from app.schemas import (
    PaginatedResponse,
    StockMovementResponse,
    StockReceiptBatchInput,
    WriteoffBatchInput,
)
from app.services.packages import get_package_for_item
from app.services.suppliers import get_supplier_row

MOVEMENT_SORT_COLUMNS: dict[str, str] = {
    "occurred_at": "m.occurred_at",
    "movement_type": "m.movement_type",
    "item_name": "PY_LOWER(i.name)",
    "supplier_name": "PY_LOWER(COALESCE(s.name, m.supplier_name_snapshot, ''))",
    "quantity_delta": "m.quantity_delta",
    "unit_cost": "m.unit_cost",
    "total_cost": "m.total_cost",
}


def _ensure_finite_cost(value: float, label: str = "Amount") -> float:
    if not math.isfinite(value) or value < 0:
        raise HTTPException(status_code=400, detail=f"{label} is out of valid finite range")
    return value


def _row_to_movement(row: sqlite3.Row, reversed_at: str | None = None) -> StockMovementResponse:
    return StockMovementResponse(
        id=row["id"],
        item_id=row["item_id"],
        item_name=row["item_name"],
        item_unit=row["item_unit"],
        movement_type=row["movement_type"],
        quantity_delta=round(float(row["quantity_delta"]), 4),
        unit_cost=round(float(row["unit_cost"]), 6),
        total_cost=round(float(row["total_cost"]), 4),
        sale_price_snapshot=(
            round(float(row["sale_price_snapshot"]), 4) if row["sale_price_snapshot"] is not None else None
        ),
        package_id=row["package_id"],
        package_name_snapshot=row["package_name_snapshot"],
        package_quantity=(round(float(row["package_quantity"]), 4) if row["package_quantity"] is not None else None),
        package_size_snapshot=(
            round(float(row["package_size_snapshot"]), 4) if row["package_size_snapshot"] is not None else None
        ),
        supplier_id=row["supplier_id"],
        supplier_name=row["supplier_name"],
        reference_type=row["reference_type"],
        reason=row["reason"],
        is_reversed=bool(row["is_reversed"]),
        reversed_at=reversed_at,
        occurred_at=row["occurred_at"],
        created_at=row["created_at"],
    )


def fetch_reversal_timestamps(
    conn: sqlite3.Connection,
    ref_type: str,
    ref_ids: list[int],
) -> dict[int, str]:
    """Batch-lookup reversal timestamps for a given reference_type using idx_stock_movements_ref."""
    unique_ids = list(dict.fromkeys(ref_ids))
    if not unique_ids:
        return {}
    placeholders = ",".join("?" for _ in unique_ids)
    rows = conn.execute(
        f"""
        SELECT reference_id, MAX(occurred_at) AS reversed_at
        FROM stock_movements
        WHERE reference_type = ?
          AND reference_id IN ({placeholders})
          AND movement_type = 'reversal'
        GROUP BY reference_id
        """,
        [ref_type, *unique_ids],
    ).fetchall()
    return {int(r["reference_id"]): str(r["reversed_at"]) for r in rows if r["reversed_at"] is not None}


def _rows_to_movements(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
) -> list[StockMovementResponse]:
    refs_by_type: dict[str, list[int]] = {}
    row_keys: list[tuple[str, int] | None] = []
    for r in rows:
        if not int(r["is_reversed"]):
            row_keys.append(None)
            continue
        mtype = r["movement_type"]
        if mtype in ("receipt", "writeoff"):
            key: tuple[str, int] | None = (mtype, int(r["id"]))
        elif mtype == "inventory_adjust" and (r["reference_type"] or "") == "manual_edit":
            key = ("manual_edit", int(r["id"]))
        elif r["reference_type"] and r["reference_id"] is not None:
            key = (str(r["reference_type"]), int(r["reference_id"]))
        else:
            key = None
        row_keys.append(key)
        if key is not None:
            refs_by_type.setdefault(key[0], []).append(key[1])

    lookup: dict[tuple[str, int], str] = {}
    for ref_type, ref_ids in refs_by_type.items():
        for ref_id, ts in fetch_reversal_timestamps(conn, ref_type, ref_ids).items():
            lookup[(ref_type, ref_id)] = ts

    return [
        _row_to_movement(r, reversed_at=lookup.get(key) if key is not None else None)
        for r, key in zip(rows, row_keys, strict=True)
    ]


def list_movements(
    conn: sqlite3.Connection,
    item_id: int | None = None,
    movement_type: str | None = None,
    supplier_id: int | None = None,
    include_reversals: bool = False,
    limit: int = 100,
) -> list[StockMovementResponse]:
    clauses: list[str] = []
    params: list[object] = []

    if item_id is not None:
        clauses.append("m.item_id = ?")
        params.append(item_id)
    if movement_type:
        clauses.append("m.movement_type = ?")
        params.append(movement_type)
    elif not include_reversals:
        clauses.append("m.movement_type != 'reversal'")
    if supplier_id is not None:
        clauses.append("m.supplier_id = ?")
        params.append(supplier_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 500)))

    rows = conn.execute(
        f"""
        SELECT m.*, i.name AS item_name, i.unit AS item_unit,
               COALESCE(s.name, m.supplier_name_snapshot) AS supplier_name
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
        LEFT JOIN suppliers s ON s.id = m.supplier_id
        {where_sql}
        ORDER BY m.occurred_at DESC, m.id DESC
        LIMIT ?
        """,
        params,
    ).fetchall()

    return _rows_to_movements(conn, rows)


def list_movements_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "occurred_at",
    sort_dir: str = "desc",
    item_id: int | None = None,
    movement_type: str | None = None,
    supplier_id: int | None = None,
    include_reversals: bool = False,
) -> PaginatedResponse[StockMovementResponse]:
    clauses: list[str] = []
    params: list[object] = []

    if item_id is not None:
        clauses.append("m.item_id = ?")
        params.append(item_id)
    if movement_type:
        clauses.append("m.movement_type = ?")
        params.append(movement_type)
    elif not include_reversals:
        clauses.append("m.movement_type != 'reversal'")
    if supplier_id is not None:
        clauses.append("m.supplier_id = ?")
        params.append(supplier_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(
        conn.execute(
            f"SELECT COUNT(*) AS cnt FROM stock_movements m {where_sql}",
            params,
        ).fetchone()["cnt"]
    )
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    page = min(page, total_pages)
    offset = (page - 1) * page_size

    sort_expr = MOVEMENT_SORT_COLUMNS.get(sort_by, "m.occurred_at")
    direction = "ASC" if sort_dir.lower() == "asc" else "DESC"

    rows = conn.execute(
        f"""
        SELECT m.*, i.name AS item_name, i.unit AS item_unit,
               COALESCE(s.name, m.supplier_name_snapshot) AS supplier_name
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
        LEFT JOIN suppliers s ON s.id = m.supplier_id
        {where_sql}
        ORDER BY {sort_expr} {direction}, m.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return PaginatedResponse(
        items=_rows_to_movements(conn, rows),
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def ensure_no_newer_stocktake(
    conn: sqlite3.Connection,
    item_id: int,
    item_name: str,
    occurred_at: str,
    *,
    action: str = "record",
    movement_created_at: str | None = None,
    exclude_movement_id: int | None = None,
) -> None:
    """Block recording or reversing a movement covered by an unreversed newer stocktake or manual adjustment."""
    if action == "reverse" and movement_created_at is not None:
        newer_st = conn.execute(
            """
            SELECT s.id, s.counted_at
            FROM stocktakes s
            JOIN stocktake_lines sl ON sl.stocktake_id = s.id
            WHERE sl.item_id = ? AND s.is_reversed = 0
              AND (s.counted_at > ? OR (s.counted_at = ? AND s.created_at >= ?))
            ORDER BY s.counted_at DESC, s.id DESC
            LIMIT 1
            """,
            (item_id, occurred_at, occurred_at, movement_created_at),
        ).fetchone()
    else:
        newer_st = conn.execute(
            """
            SELECT s.id, s.counted_at
            FROM stocktakes s
            JOIN stocktake_lines sl ON sl.stocktake_id = s.id
            WHERE sl.item_id = ? AND s.is_reversed = 0 AND s.counted_at > ?
            ORDER BY s.counted_at DESC, s.id DESC
            LIMIT 1
            """,
            (item_id, occurred_at),
        ).fetchone()
    if newer_st is not None:
        if action == "reverse":
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot reverse movement for '{item_name}' from before stocktake #{newer_st['id']}. "
                    "Reverse the newer stocktake first."
                ),
            )
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot record movement for '{item_name}' before existing stocktake #{newer_st['id']}. "
                "Reverse the newer stocktake first."
            ),
        )

    excl_sql = "AND id != ?" if exclude_movement_id is not None else ""
    if action == "reverse" and movement_created_at is not None:
        man_params: list[object] = [item_id, occurred_at, occurred_at, movement_created_at]
        if exclude_movement_id is not None:
            man_params.append(exclude_movement_id)
        newer_man = conn.execute(
            f"""
            SELECT id, occurred_at
            FROM stock_movements
            WHERE item_id = ? AND movement_type = 'inventory_adjust'
              AND reference_type = 'manual_edit' AND is_reversed = 0
              AND (occurred_at > ? OR (occurred_at = ? AND created_at >= ?))
              {excl_sql}
            ORDER BY occurred_at DESC, id DESC
            LIMIT 1
            """,
            man_params,
        ).fetchone()
    else:
        man_params = [item_id, occurred_at]
        if exclude_movement_id is not None:
            man_params.append(exclude_movement_id)
        newer_man = conn.execute(
            f"""
            SELECT id, occurred_at
            FROM stock_movements
            WHERE item_id = ? AND movement_type = 'inventory_adjust'
              AND reference_type = 'manual_edit' AND is_reversed = 0
              AND occurred_at > ?
              {excl_sql}
            ORDER BY occurred_at DESC, id DESC
            LIMIT 1
            """,
            man_params,
        ).fetchone()
    if newer_man is not None:
        if action == "reverse":
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot reverse movement for '{item_name}' from before manual stock adjustment "
                    f"#{newer_man['id']}. Reverse the newer manual adjustment first."
                ),
            )
        raise HTTPException(
            status_code=409,
            detail=(
                f"Cannot record movement for '{item_name}' before existing manual stock adjustment "
                f"#{newer_man['id']}. Reverse the newer manual adjustment first."
            ),
        )


def create_receipt_batch(conn: sqlite3.Connection, payload: StockReceiptBatchInput) -> list[StockMovementResponse]:
    now = utc_now_iso()
    occurred_at = (payload.occurred_at or "").strip() or now
    supplier_id: int | None = None
    supplier_name_snapshot: str | None = None
    if payload.supplier_id is not None:
        sup = get_supplier_row(conn, payload.supplier_id)
        supplier_id = int(sup["id"])
        supplier_name_snapshot = str(sup["name"])
    batch_comment = (payload.comment or "").strip() or payload.note.strip()
    created_ids: list[int] = []

    for line in payload.lines:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (line.item_id,)).fetchone()
        if not item:
            raise HTTPException(status_code=404, detail=f"Item {line.item_id} not found")
        if not int(item["is_active"]):
            raise HTTPException(
                status_code=400,
                detail=f"Item '{item['name']}' is archived. Restore it before receiving stock.",
            )
        if not int(item["track_stock"]):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Cannot receive physical stock for utility item '{item['name']}'. "
                    "Edit its cost directly in the catalog."
                ),
            )
        ensure_no_newer_stocktake(conn, line.item_id, str(item["name"]), occurred_at, action="record")

        package_id: int | None = None
        package_name_snapshot: str | None = None
        package_quantity: float | None = None
        package_size_snapshot: float | None = None

        if line.package_id is not None:
            pkg = get_package_for_item(conn, line.package_id, line.item_id)
            pkg_qty = float(line.quantity)
            pkg_size = float(pkg["quantity_in_base"])
            qty = round(pkg_qty * pkg_size, 4)
            if not math.isfinite(qty) or qty <= 0:
                raise HTTPException(status_code=400, detail="Quantity in base units must be greater than zero")
            package_id = int(pkg["id"])
            package_name_snapshot = str(pkg["name"])
            package_quantity = round(pkg_qty, 4)
            package_size_snapshot = round(pkg_size, 4)

            if line.total_cost is not None and line.unit_cost is not None:
                total_cost = _ensure_finite_cost(round(float(line.total_cost), 4), "Total cost")
                expected_total = _ensure_finite_cost(round(float(line.unit_cost) * pkg_qty, 4), "Total cost")
                if abs(total_cost - expected_total) > max(0.05, 0.02 * max(total_cost, expected_total)):
                    raise HTTPException(
                        status_code=400,
                        detail="Contradictory unit_cost and total_cost provided on receipt line",
                    )
                unit_cost = _ensure_finite_cost(round(total_cost / qty, 6), "Unit cost")
            elif line.total_cost is not None:
                total_cost = _ensure_finite_cost(round(float(line.total_cost), 4), "Total cost")
                unit_cost = _ensure_finite_cost(round(total_cost / qty, 6), "Unit cost")
            elif line.unit_cost is not None:
                # unit_cost is cost per package when package_id is provided; divide by pkg_size directly
                # so tiny pkg_qty does not truncate unit_cost to 0.0 via rounded total_cost.
                unit_cost = _ensure_finite_cost(round(float(line.unit_cost) / pkg_size, 6), "Unit cost")
                total_cost = _ensure_finite_cost(round(float(line.unit_cost) * pkg_qty, 4), "Total cost")
            else:
                unit_cost = _ensure_finite_cost(round(float(item["purchase_price"]), 6), "Unit cost")
                total_cost = _ensure_finite_cost(round(unit_cost * qty, 4), "Total cost")
        else:
            qty = round(float(line.quantity), 4)
            if not math.isfinite(qty) or qty <= 0:
                raise HTTPException(status_code=400, detail="Quantity must be greater than zero")
            if line.total_cost is not None and line.unit_cost is None:
                total_cost = _ensure_finite_cost(round(float(line.total_cost), 4), "Total cost")
                unit_cost = _ensure_finite_cost(round(total_cost / qty, 6), "Unit cost")
            elif line.unit_cost is not None and line.total_cost is None:
                unit_cost = _ensure_finite_cost(round(float(line.unit_cost), 6), "Unit cost")
                total_cost = _ensure_finite_cost(round(unit_cost * qty, 4), "Total cost")
            elif line.unit_cost is not None and line.total_cost is not None:
                provided_unit = _ensure_finite_cost(round(float(line.unit_cost), 6), "Unit cost")
                total_cost = _ensure_finite_cost(round(float(line.total_cost), 4), "Total cost")
                expected_total = round(provided_unit * qty, 4)
                if abs(total_cost - expected_total) > max(0.05, 0.02 * max(total_cost, expected_total)):
                    raise HTTPException(
                        status_code=400,
                        detail="Contradictory unit_cost and total_cost provided on receipt line",
                    )
                unit_cost = _ensure_finite_cost(round(total_cost / qty, 6), "Unit cost")
            else:
                unit_cost = _ensure_finite_cost(round(float(item["purchase_price"]), 6), "Unit cost")
                total_cost = _ensure_finite_cost(round(unit_cost * qty, 4), "Total cost")

        prev_price = round(float(item["purchase_price"]), 6)
        prev_sale = round(float(item["sale_price"]), 4) if item["sale_price"] is not None else None
        rounded_sale_input = round(float(line.sale_price), 4) if line.sale_price is not None else None
        latest_receipt = conn.execute(
            """
            SELECT occurred_at FROM stock_movements
            WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
              AND COALESCE(reference_type, '') != 'initial'
            ORDER BY occurred_at DESC, id DESC
            LIMIT 1
            """,
            (line.item_id,),
        ).fetchone()
        is_latest_receipt = latest_receipt is None or occurred_at >= str(latest_receipt["occurred_at"])
        # Only a non-backdated (latest) receipt may update live purchase_price or sale_price
        new_purchase = unit_cost if is_latest_receipt else prev_price
        sale_price_applied = 1 if (rounded_sale_input is not None and is_latest_receipt) else 0
        new_sale = rounded_sale_input if sale_price_applied else prev_sale

        # Latest purchase price rule: update purchase_price only if this receipt is not backdated before a newer one
        conn.execute(
            """
            UPDATE items
            SET current_stock = ROUND(current_stock + ?, 4),
                purchase_price = ?,
                sale_price = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (qty, new_purchase, new_sale, now, line.item_id),
        )

        reason = line.reason.strip() or batch_comment
        cursor = conn.execute(
            """
            INSERT INTO stock_movements (
                item_id, movement_type, quantity_delta, unit_cost, total_cost,
                previous_unit_cost, sale_price_snapshot, previous_sale_price, sale_price_applied,
                package_id, package_name_snapshot, package_quantity, package_size_snapshot,
                supplier_id, supplier_name_snapshot,
                reference_type, reason, is_reversed, occurred_at, created_at
            )
            VALUES (?, 'receipt', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'receipt', ?, 0, ?, ?)
            """,
            (
                line.item_id,
                qty,
                unit_cost,
                total_cost,
                prev_price if is_latest_receipt else None,
                rounded_sale_input,
                prev_sale if sale_price_applied else None,
                sale_price_applied,
                package_id,
                package_name_snapshot,
                package_quantity,
                package_size_snapshot,
                supplier_id,
                supplier_name_snapshot,
                reason,
                occurred_at,
                now,
            ),
        )
        created_ids.append(int(cursor.lastrowid))

    placeholders = ",".join("?" for _ in created_ids)
    rows = conn.execute(
        f"""
        SELECT m.*, i.name AS item_name, i.unit AS item_unit,
               COALESCE(s.name, m.supplier_name_snapshot) AS supplier_name
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
        LEFT JOIN suppliers s ON s.id = m.supplier_id
        WHERE m.id IN ({placeholders})
        ORDER BY m.id ASC
        """,
        created_ids,
    ).fetchall()
    return [_row_to_movement(r) for r in rows]


def create_writeoff_batch(conn: sqlite3.Connection, payload: WriteoffBatchInput) -> list[StockMovementResponse]:
    now = utc_now_iso()
    occurred_at = (payload.occurred_at or "").strip() or now
    created_ids: list[int] = []

    for line in payload.lines:
        item = conn.execute("SELECT * FROM items WHERE id = ?", (line.item_id,)).fetchone()
        if not item:
            raise HTTPException(status_code=404, detail=f"Item {line.item_id} not found")
        if not int(item["is_active"]):
            raise HTTPException(
                status_code=400,
                detail=f"Item '{item['name']}' is archived. Restore it before writing off stock.",
            )
        if not int(item["track_stock"]):
            raise HTTPException(
                status_code=400,
                detail=f"Cannot write off non-stock utility item '{item['name']}'.",
            )
        ensure_no_newer_stocktake(conn, line.item_id, str(item["name"]), occurred_at, action="record")

        package_id: int | None = None
        package_name_snapshot: str | None = None
        package_quantity: float | None = None
        package_size_snapshot: float | None = None

        if line.package_id is not None:
            pkg = get_package_for_item(conn, line.package_id, line.item_id)
            pkg_qty = float(line.quantity)
            pkg_size = float(pkg["quantity_in_base"])
            qty = round(pkg_qty * pkg_size, 4)
            if not math.isfinite(qty) or qty <= 0:
                raise HTTPException(status_code=400, detail="Quantity in base units must be greater than zero")
            package_id = int(pkg["id"])
            package_name_snapshot = str(pkg["name"])
            package_quantity = round(pkg_qty, 4)
            package_size_snapshot = round(pkg_size, 4)
        else:
            qty = round(float(line.quantity), 4)
            if not math.isfinite(qty) or qty <= 0:
                raise HTTPException(status_code=400, detail="Quantity must be greater than zero")

        unit_cost = _ensure_finite_cost(round(float(item["purchase_price"]), 6), "Unit cost")
        total_cost = _ensure_finite_cost(round(qty * unit_cost, 4), "Total cost")

        conn.execute(
            "UPDATE items SET current_stock = ROUND(current_stock - ?, 4), updated_at = ? WHERE id = ?",
            (qty, now, line.item_id),
        )

        reason = line.reason.strip() or payload.reason.strip()
        cursor = conn.execute(
            """
            INSERT INTO stock_movements (
                item_id, movement_type, quantity_delta, unit_cost, total_cost,
                sale_price_snapshot, package_id, package_name_snapshot,
                package_quantity, package_size_snapshot, reference_type, reason,
                is_reversed, occurred_at, created_at
            )
            VALUES (?, 'writeoff', ?, ?, ?, NULL, ?, ?, ?, ?, 'writeoff', ?, 0, ?, ?)
            """,
            (
                line.item_id,
                -qty,
                unit_cost,
                total_cost,
                package_id,
                package_name_snapshot,
                package_quantity,
                package_size_snapshot,
                reason,
                occurred_at,
                now,
            ),
        )
        created_ids.append(int(cursor.lastrowid))

    placeholders = ",".join("?" for _ in created_ids)
    rows = conn.execute(
        f"""
        SELECT m.*, i.name AS item_name, i.unit AS item_unit,
               COALESCE(s.name, m.supplier_name_snapshot) AS supplier_name
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
        LEFT JOIN suppliers s ON s.id = m.supplier_id
        WHERE m.id IN ({placeholders})
        ORDER BY m.id ASC
        """,
        created_ids,
    ).fetchall()
    return [_row_to_movement(r) for r in rows]


def reverse_receipt(conn: sqlite3.Connection, movement_id: int) -> StockMovementResponse:
    orig = conn.execute("SELECT * FROM stock_movements WHERE id = ?", (movement_id,)).fetchone()
    if not orig:
        raise HTTPException(status_code=404, detail="Stock movement not found")
    is_manual_edit = orig["movement_type"] == "inventory_adjust" and (orig["reference_type"] or "") == "manual_edit"
    if orig["movement_type"] not in ("receipt", "writeoff") and not is_manual_edit:
        raise HTTPException(
            status_code=400,
            detail="Only receipt, write-off, or manual adjustment movements can be reversed individually",
        )
    if int(orig["is_reversed"]):
        raise HTTPException(status_code=409, detail="Movement is already reversed")

    item = conn.execute("SELECT * FROM items WHERE id = ?", (orig["item_id"],)).fetchone()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    if (orig["reference_type"] or "") == "initial":
        # Opening stock is the baseline before all stocktakes and manual adjustments (even backdated ones)
        any_st = conn.execute(
            """
            SELECT s.id
            FROM stocktakes s
            JOIN stocktake_lines sl ON sl.stocktake_id = s.id
            WHERE sl.item_id = ? AND s.is_reversed = 0
            ORDER BY s.counted_at DESC, s.id DESC
            LIMIT 1
            """,
            (int(orig["item_id"]),),
        ).fetchone()
        if any_st is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot reverse movement for '{item['name']}' from before stocktake #{any_st['id']}. "
                    "Reverse the newer stocktake first."
                ),
            )
        any_man = conn.execute(
            """
            SELECT id
            FROM stock_movements
            WHERE item_id = ? AND movement_type = 'inventory_adjust'
              AND reference_type = 'manual_edit' AND is_reversed = 0
            ORDER BY occurred_at DESC, id DESC
            LIMIT 1
            """,
            (int(orig["item_id"]),),
        ).fetchone()
        if any_man is not None:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot reverse movement for '{item['name']}' from before manual stock adjustment "
                    f"#{any_man['id']}. Reverse the newer manual adjustment first."
                ),
            )
    else:
        ensure_no_newer_stocktake(
            conn,
            int(orig["item_id"]),
            str(item["name"]),
            str(orig["occurred_at"]),
            action="reverse",
            movement_created_at=str(orig["created_at"]),
            exclude_movement_id=movement_id if is_manual_edit else None,
        )

    now = utc_now_iso()
    # Atomic guard against concurrent double-reversal
    upd_cur = conn.execute(
        "UPDATE stock_movements SET is_reversed = 1 WHERE id = ? AND is_reversed = 0",
        (movement_id,),
    )
    if upd_cur.rowcount != 1:
        raise HTTPException(status_code=409, detail="Movement is already reversed")

    delta = -float(orig["quantity_delta"])

    restored_cost = float(item["purchase_price"])
    restored_sale = item["sale_price"]
    manual_purchase_at = item["manual_purchase_price_at"]
    manual_sale_at = item["manual_sale_price_at"]
    if orig["movement_type"] == "receipt" and (orig["reference_type"] or "") != "initial":
        # 1. Purchase price restoration & link-chain repair for out-of-order / manual-edit / backdated receipts
        newer_receipt = conn.execute(
            """
            SELECT id, unit_cost, previous_unit_cost FROM stock_movements
            WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
              AND COALESCE(reference_type, '') != 'initial'
              AND (occurred_at > ? OR (occurred_at = ? AND id > ?))
            ORDER BY occurred_at ASC, id ASC
            LIMIT 1
            """,
            (orig["item_id"], orig["occurred_at"], orig["occurred_at"], movement_id),
        ).fetchone()
        prev_receipt = conn.execute(
            """
            SELECT id, unit_cost, previous_unit_cost, occurred_at FROM stock_movements
            WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
              AND COALESCE(reference_type, '') != 'initial'
              AND (occurred_at < ? OR (occurred_at = ? AND id < ?))
            ORDER BY occurred_at DESC, id DESC
            LIMIT 1
            """,
            (orig["item_id"], orig["occurred_at"], orig["occurred_at"], movement_id),
        ).fetchone()

        if newer_receipt is not None:
            # Repair the earliest newer receipt that actually recorded a previous_unit_cost
            # (skipping interleaved backdated receipts whose previous_unit_cost is NULL).
            if orig["previous_unit_cost"] is not None:
                newer_applied = conn.execute(
                    """
                    SELECT id, previous_unit_cost FROM stock_movements
                    WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
                      AND COALESCE(reference_type, '') != 'initial'
                      AND previous_unit_cost IS NOT NULL
                      AND (occurred_at > ? OR (occurred_at = ? AND id > ?))
                    ORDER BY occurred_at ASC, id ASC
                    LIMIT 1
                    """,
                    (orig["item_id"], orig["occurred_at"], orig["occurred_at"], movement_id),
                ).fetchone()
                if (
                    newer_applied is not None
                    and abs(float(newer_applied["previous_unit_cost"]) - float(orig["unit_cost"])) <= 1e-9
                ):
                    conn.execute(
                        "UPDATE stock_movements SET previous_unit_cost = ? WHERE id = ?",
                        (float(orig["previous_unit_cost"]), int(newer_applied["id"])),
                    )
        elif orig["previous_unit_cost"] is not None:
            # Only restore if this receipt actually applied its purchase_price (never for unapplied backdated receipts)
            price_matches_receipt = abs(float(item["purchase_price"]) - float(orig["unit_cost"])) <= 1e-9
            if price_matches_receipt:
                if prev_receipt is not None and prev_receipt["previous_unit_cost"] is None:
                    prev_applied = conn.execute(
                        """
                        SELECT unit_cost FROM stock_movements
                        WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
                          AND COALESCE(reference_type, '') != 'initial'
                          AND previous_unit_cost IS NOT NULL
                          AND (occurred_at < ? OR (occurred_at = ? AND id < ?))
                        ORDER BY occurred_at DESC, id DESC
                        LIMIT 1
                        """,
                        (orig["item_id"], orig["occurred_at"], orig["occurred_at"], movement_id),
                    ).fetchone()
                    intervening_manual = (
                        manual_purchase_at is not None and str(manual_purchase_at) > str(prev_receipt["occurred_at"])
                    ) or (
                        prev_applied is not None
                        and abs(float(orig["previous_unit_cost"]) - float(prev_applied["unit_cost"])) > 1e-9
                    )
                    if intervening_manual:
                        restored_cost = float(orig["previous_unit_cost"])
                    else:
                        # Earlier backdated receipt becomes the latest active receipt and inherits the baseline
                        restored_cost = float(prev_receipt["unit_cost"])
                        conn.execute(
                            "UPDATE stock_movements SET previous_unit_cost = ? WHERE id = ?",
                            (float(orig["previous_unit_cost"]), int(prev_receipt["id"])),
                        )
                else:
                    restored_cost = float(orig["previous_unit_cost"])

        # 2. Sale price restoration & link-chain repair (if this receipt carried a sale_price)
        if orig["sale_price_snapshot"] is not None:
            newer_sale = conn.execute(
                """
                SELECT id, sale_price_snapshot, previous_sale_price, sale_price_applied
                FROM stock_movements
                WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
                  AND COALESCE(reference_type, '') != 'initial'
                  AND sale_price_snapshot IS NOT NULL
                  AND (occurred_at > ? OR (occurred_at = ? AND id > ?))
                ORDER BY occurred_at ASC, id ASC
                LIMIT 1
                """,
                (orig["item_id"], orig["occurred_at"], orig["occurred_at"], movement_id),
            ).fetchone()
            prev_sale = conn.execute(
                """
                SELECT id, sale_price_snapshot, previous_sale_price, sale_price_applied, occurred_at
                FROM stock_movements
                WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
                  AND COALESCE(reference_type, '') != 'initial'
                  AND sale_price_snapshot IS NOT NULL
                  AND (occurred_at < ? OR (occurred_at = ? AND id < ?))
                ORDER BY occurred_at DESC, id DESC
                LIMIT 1
                """,
                (orig["item_id"], orig["occurred_at"], orig["occurred_at"], movement_id),
            ).fetchone()

            if newer_sale is not None:
                if int(orig["sale_price_applied"]) == 1:
                    newer_applied_sale = conn.execute(
                        """
                        SELECT id, previous_sale_price FROM stock_movements
                        WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
                          AND COALESCE(reference_type, '') != 'initial'
                          AND sale_price_snapshot IS NOT NULL
                          AND sale_price_applied = 1
                          AND (occurred_at > ? OR (occurred_at = ? AND id > ?))
                        ORDER BY occurred_at ASC, id ASC
                        LIMIT 1
                        """,
                        (orig["item_id"], orig["occurred_at"], orig["occurred_at"], movement_id),
                    ).fetchone()
                    if (
                        newer_applied_sale is not None
                        and newer_applied_sale["previous_sale_price"] is not None
                        and abs(float(newer_applied_sale["previous_sale_price"]) - float(orig["sale_price_snapshot"]))
                        <= 1e-9
                    ):
                        conn.execute(
                            "UPDATE stock_movements SET previous_sale_price = ? WHERE id = ?",
                            (orig["previous_sale_price"], int(newer_applied_sale["id"])),
                        )
            elif int(orig["sale_price_applied"]) == 1:
                sale_matches = (
                    item["sale_price"] is not None
                    and abs(float(item["sale_price"]) - float(orig["sale_price_snapshot"])) <= 1e-9
                )
                if sale_matches:
                    if prev_sale is not None and int(prev_sale["sale_price_applied"]) == 0:
                        prev_applied_sale = conn.execute(
                            """
                            SELECT sale_price_snapshot FROM stock_movements
                            WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
                              AND COALESCE(reference_type, '') != 'initial'
                              AND sale_price_snapshot IS NOT NULL
                              AND sale_price_applied = 1
                              AND (occurred_at < ? OR (occurred_at = ? AND id < ?))
                            ORDER BY occurred_at DESC, id DESC
                            LIMIT 1
                            """,
                            (orig["item_id"], orig["occurred_at"], orig["occurred_at"], movement_id),
                        ).fetchone()
                        intervening_manual_sale = (
                            manual_sale_at is not None and str(manual_sale_at) > str(prev_sale["occurred_at"])
                        ) or (
                            prev_applied_sale is not None
                            and (
                                orig["previous_sale_price"] is None
                                or abs(
                                    float(orig["previous_sale_price"]) - float(prev_applied_sale["sale_price_snapshot"])
                                )
                                > 1e-9
                            )
                        )
                        if intervening_manual_sale:
                            restored_sale = orig["previous_sale_price"]
                        else:
                            restored_sale = float(prev_sale["sale_price_snapshot"])
                            conn.execute(
                                "UPDATE stock_movements SET sale_price_applied = 1, previous_sale_price = ? "
                                "WHERE id = ?",
                                (orig["previous_sale_price"], int(prev_sale["id"])),
                            )
                    else:
                        restored_sale = orig["previous_sale_price"]

    conn.execute(
        """
        UPDATE items
        SET current_stock = ROUND(current_stock + ?, 4),
            purchase_price = ?,
            sale_price = ?,
            updated_at = ?
        WHERE id = ?
        """,
        (delta, restored_cost, restored_sale, now, orig["item_id"]),
    )

    ref_type = "manual_edit" if is_manual_edit else orig["movement_type"]
    cursor = conn.execute(
        """
        INSERT INTO stock_movements (
            item_id, movement_type, quantity_delta, unit_cost, total_cost,
            sale_price_snapshot, reference_type, reference_id, reason, is_reversed,
            occurred_at, created_at
        )
        VALUES (?, 'reversal', ?, ?, ?, NULL, ?, ?, ?, 0, ?, ?)
        """,
        (
            orig["item_id"],
            delta,
            float(orig["unit_cost"]),
            float(orig["total_cost"]),
            ref_type,
            movement_id,
            f"Reversal of {ref_type} #{movement_id}",
            now,
            now,
        ),
    )
    rev_id = int(cursor.lastrowid)
    row = conn.execute(
        """
        SELECT m.*, i.name AS item_name, i.unit AS item_unit,
               COALESCE(s.name, m.supplier_name_snapshot) AS supplier_name
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
        LEFT JOIN suppliers s ON s.id = m.supplier_id
        WHERE m.id = ?
        """,
        (rev_id,),
    ).fetchone()
    return _row_to_movement(row)
