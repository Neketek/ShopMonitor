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

MOVEMENT_SORT_COLUMNS: dict[str, str] = {
    "occurred_at": "m.occurred_at",
    "movement_type": "m.movement_type",
    "item_name": "LOWER(i.name)",
    "quantity_delta": "m.quantity_delta",
    "unit_cost": "m.unit_cost",
    "total_cost": "m.total_cost",
}


def _row_to_movement(row: sqlite3.Row) -> StockMovementResponse:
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
        reason=row["reason"],
        is_reversed=bool(row["is_reversed"]),
        occurred_at=row["occurred_at"],
        created_at=row["created_at"],
    )


def list_movements(
    conn: sqlite3.Connection,
    item_id: int | None = None,
    movement_type: str | None = None,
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

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 500)))

    rows = conn.execute(
        f"""
        SELECT m.*, i.name AS item_name, i.unit AS item_unit
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
        {where_sql}
        ORDER BY m.occurred_at DESC, m.id DESC
        LIMIT ?
        """,
        params,
    ).fetchall()

    return [_row_to_movement(r) for r in rows]


def list_movements_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "occurred_at",
    sort_dir: str = "desc",
    item_id: int | None = None,
    movement_type: str | None = None,
) -> PaginatedResponse[StockMovementResponse]:
    clauses: list[str] = []
    params: list[object] = []

    if item_id is not None:
        clauses.append("m.item_id = ?")
        params.append(item_id)
    if movement_type:
        clauses.append("m.movement_type = ?")
        params.append(movement_type)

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
        SELECT m.*, i.name AS item_name, i.unit AS item_unit
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
        {where_sql}
        ORDER BY {sort_expr} {direction}, m.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return PaginatedResponse(
        items=[_row_to_movement(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def create_receipt_batch(conn: sqlite3.Connection, payload: StockReceiptBatchInput) -> list[StockMovementResponse]:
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

        package_id: int | None = None
        package_name_snapshot: str | None = None
        package_quantity: float | None = None
        package_size_snapshot: float | None = None

        if line.package_id is not None:
            pkg = get_package_for_item(conn, line.package_id, line.item_id)
            pkg_qty = float(line.quantity)
            pkg_size = float(pkg["quantity_in_base"])
            qty = round(pkg_qty * pkg_size, 4)
            package_id = int(pkg["id"])
            package_name_snapshot = str(pkg["name"])
            package_quantity = round(pkg_qty, 4)
            package_size_snapshot = round(pkg_size, 4)

            if line.total_cost is not None:
                total_cost = round(float(line.total_cost), 4)
                unit_cost = round(total_cost / qty, 6)
            elif line.unit_cost is not None:
                # unit_cost is cost per package when package_id is provided
                total_cost = round(float(line.unit_cost) * pkg_qty, 4)
                unit_cost = round(total_cost / qty, 6)
            else:
                unit_cost = round(float(item["purchase_price"]), 6)
                total_cost = round(unit_cost * qty, 4)
        else:
            qty = float(line.quantity)
            if line.total_cost is not None and line.unit_cost is None:
                total_cost = round(float(line.total_cost), 4)
                unit_cost = round(total_cost / qty, 6)
            elif line.unit_cost is not None and line.total_cost is None:
                unit_cost = round(float(line.unit_cost), 6)
                total_cost = round(unit_cost * qty, 4)
            elif line.unit_cost is not None and line.total_cost is not None:
                unit_cost = round(float(line.unit_cost), 6)
                total_cost = round(float(line.total_cost), 4)
            else:
                unit_cost = round(float(item["purchase_price"]), 6)
                total_cost = round(unit_cost * qty, 4)

        new_stock = round(float(item["current_stock"]) + qty, 4)
        new_sale = float(line.sale_price) if line.sale_price is not None else item["sale_price"]

        # Latest purchase price rule: update item's purchase_price to this delivery's unit_cost
        conn.execute(
            """
            UPDATE items
            SET current_stock = ?,
                purchase_price = ?,
                sale_price = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (new_stock, unit_cost, new_sale, now, line.item_id),
        )

        reason = line.reason.strip() or payload.note.strip()
        cursor = conn.execute(
            """
            INSERT INTO stock_movements (
                item_id, movement_type, quantity_delta, unit_cost, total_cost,
                sale_price_snapshot, package_id, package_name_snapshot,
                package_quantity, package_size_snapshot, reference_type, reason,
                is_reversed, occurred_at, created_at
            )
            VALUES (?, 'receipt', ?, ?, ?, ?, ?, ?, ?, ?, 'receipt', ?, 0, ?, ?)
            """,
            (
                line.item_id,
                qty,
                unit_cost,
                total_cost,
                line.sale_price,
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
        SELECT m.*, i.name AS item_name, i.unit AS item_unit
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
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

        package_id: int | None = None
        package_name_snapshot: str | None = None
        package_quantity: float | None = None
        package_size_snapshot: float | None = None

        if line.package_id is not None:
            pkg = get_package_for_item(conn, line.package_id, line.item_id)
            pkg_qty = float(line.quantity)
            pkg_size = float(pkg["quantity_in_base"])
            qty = round(pkg_qty * pkg_size, 4)
            package_id = int(pkg["id"])
            package_name_snapshot = str(pkg["name"])
            package_quantity = round(pkg_qty, 4)
            package_size_snapshot = round(pkg_size, 4)
        else:
            qty = float(line.quantity)

        unit_cost = round(float(item["purchase_price"]), 6)
        total_cost = round(qty * unit_cost, 4)
        new_stock = round(float(item["current_stock"]) - qty, 4)

        conn.execute(
            "UPDATE items SET current_stock = ?, updated_at = ? WHERE id = ?",
            (new_stock, now, line.item_id),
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
        SELECT m.*, i.name AS item_name, i.unit AS item_unit
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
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
    if orig["movement_type"] not in ("receipt", "writeoff"):
        raise HTTPException(
            status_code=400,
            detail="Only receipt or write-off movements can be reversed individually",
        )
    if int(orig["is_reversed"]):
        raise HTTPException(status_code=409, detail="Movement is already reversed")

    item = conn.execute("SELECT * FROM items WHERE id = ?", (orig["item_id"],)).fetchone()
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    now = utc_now_iso()
    conn.execute("UPDATE stock_movements SET is_reversed = 1 WHERE id = ?", (movement_id,))

    delta = -float(orig["quantity_delta"])
    new_stock = round(float(item["current_stock"]) + delta, 4)

    restored_cost = float(item["purchase_price"])
    if orig["movement_type"] == "receipt":
        prev = conn.execute(
            """
            SELECT unit_cost FROM stock_movements
            WHERE item_id = ? AND movement_type = 'receipt' AND is_reversed = 0
            ORDER BY occurred_at DESC, id DESC
            LIMIT 1
            """,
            (orig["item_id"],),
        ).fetchone()
        if prev:
            restored_cost = float(prev["unit_cost"])

    conn.execute(
        """
        UPDATE items
        SET current_stock = ?, purchase_price = ?, updated_at = ?
        WHERE id = ?
        """,
        (new_stock, restored_cost, now, orig["item_id"]),
    )

    ref_type = orig["movement_type"]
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
        SELECT m.*, i.name AS item_name, i.unit AS item_unit
        FROM stock_movements m
        JOIN items i ON i.id = m.item_id
        WHERE m.id = ?
        """,
        (rev_id,),
    ).fetchone()
    return _row_to_movement(row)
