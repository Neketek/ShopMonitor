from __future__ import annotations

import json
import math
import sqlite3

from fastapi import HTTPException

from app.db import escape_like, utc_now_iso
from app.schemas import (
    ItemPackageCreate,
    ItemPackageResponse,
    ItemPackageSummary,
    ItemPackageUpdate,
    PaginatedResponse,
)

PACKAGE_SORT_COLUMNS: dict[str, str] = {
    "name": "PY_LOWER(p.name)",
    "item_name": "PY_LOWER(i.name)",
    "quantity_in_base": "p.quantity_in_base",
    "created_at": "p.created_at",
}


def _row_to_package(row: sqlite3.Row) -> ItemPackageResponse:
    return ItemPackageResponse(
        id=row["id"],
        item_id=row["item_id"],
        item_name=row["item_name"],
        item_unit=row["item_unit"],
        item_type=row["item_type"],
        name=row["name"],
        quantity_in_base=round(float(row["quantity_in_base"]), 4),
        notes=row["notes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def get_packages_map_for_items(conn: sqlite3.Connection, item_ids: list[int]) -> dict[int, list[ItemPackageSummary]]:
    if not item_ids:
        return {}
    placeholders = ",".join("?" for _ in item_ids)
    rows = conn.execute(
        f"""
        SELECT id, item_id, name, quantity_in_base, notes
        FROM item_packages
        WHERE item_id IN ({placeholders})
        ORDER BY PY_LOWER(name) ASC, quantity_in_base ASC
        """,
        item_ids,
    ).fetchall()
    result: dict[int, list[ItemPackageSummary]] = {iid: [] for iid in item_ids}
    for r in rows:
        result.setdefault(int(r["item_id"]), []).append(
            ItemPackageSummary(
                id=int(r["id"]),
                item_id=int(r["item_id"]),
                name=r["name"],
                quantity_in_base=round(float(r["quantity_in_base"]), 4),
                notes=r["notes"],
            )
        )
    return result


def get_package_for_item(conn: sqlite3.Connection, package_id: int, item_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM item_packages WHERE id = ?", (package_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Package {package_id} not found")
    if int(row["item_id"]) != int(item_id):
        raise HTTPException(
            status_code=400,
            detail=f"Package '{row['name']}' does not belong to the selected item",
        )
    return row


def list_packages(
    conn: sqlite3.Connection,
    item_id: int | None = None,
    search: str | None = None,
) -> list[ItemPackageResponse]:
    clauses: list[str] = []
    params: list[object] = []

    if item_id is not None:
        clauses.append("p.item_id = ?")
        params.append(item_id)
    if search and search.strip():
        like = f"%{escape_like(search.strip())}%"
        clauses.append(
            "(PY_LOWER(p.name) LIKE ? ESCAPE '\\' OR PY_LOWER(i.name) LIKE ? ESCAPE '\\' "
            "OR PY_LOWER(p.notes) LIKE ? ESCAPE '\\')"
        )
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT p.*, i.name AS item_name, i.unit AS item_unit, i.item_type AS item_type
        FROM item_packages p
        JOIN items i ON i.id = p.item_id
        {where_sql}
        ORDER BY PY_LOWER(i.name) ASC, PY_LOWER(p.name) ASC
        """,
        params,
    ).fetchall()
    return [_row_to_package(r) for r in rows]


def list_packages_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "item_name",
    sort_dir: str = "asc",
    item_id: int | None = None,
    search: str | None = None,
) -> PaginatedResponse[ItemPackageResponse]:
    clauses: list[str] = []
    params: list[object] = []

    if item_id is not None:
        clauses.append("p.item_id = ?")
        params.append(item_id)
    if search and search.strip():
        like = f"%{escape_like(search.strip())}%"
        clauses.append(
            "(PY_LOWER(p.name) LIKE ? ESCAPE '\\' OR PY_LOWER(i.name) LIKE ? ESCAPE '\\' "
            "OR PY_LOWER(p.notes) LIKE ? ESCAPE '\\')"
        )
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(
        conn.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM item_packages p
            JOIN items i ON i.id = p.item_id
            {where_sql}
            """,
            params,
        ).fetchone()["cnt"]
    )

    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    page = min(page, total_pages)
    offset = (page - 1) * page_size

    sort_expr = PACKAGE_SORT_COLUMNS.get(sort_by, "PY_LOWER(i.name)")
    direction = "DESC" if sort_dir.lower() == "desc" else "ASC"

    rows = conn.execute(
        f"""
        SELECT p.*, i.name AS item_name, i.unit AS item_unit, i.item_type AS item_type
        FROM item_packages p
        JOIN items i ON i.id = p.item_id
        {where_sql}
        ORDER BY {sort_expr} {direction}, PY_LOWER(p.name) ASC, p.id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return PaginatedResponse(
        items=[_row_to_package(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_package(conn: sqlite3.Connection, package_id: int) -> ItemPackageResponse:
    row = conn.execute(
        """
        SELECT p.*, i.name AS item_name, i.unit AS item_unit, i.item_type AS item_type
        FROM item_packages p
        JOIN items i ON i.id = p.item_id
        WHERE p.id = ?
        """,
        (package_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Package not found")
    return _row_to_package(row)


def _validate_target_item(conn: sqlite3.Connection, item_id: int, *, require_active: bool = True) -> sqlite3.Row:
    item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not item:
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    if require_active and not int(item["is_active"]):
        raise HTTPException(
            status_code=400,
            detail=f"Item '{item['name']}' is archived. Restore it before managing packages.",
        )
    if not int(item["track_stock"]):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot create package for non-stock utility item '{item['name']}'",
        )
    return item


def create_package(conn: sqlite3.Connection, payload: ItemPackageCreate) -> ItemPackageResponse:
    _validate_target_item(conn, payload.item_id, require_active=True)
    qty_in_base = round(float(payload.quantity_in_base), 4)
    if qty_in_base <= 0:
        raise HTTPException(status_code=400, detail="Package quantity in base units must be greater than zero")

    dup = conn.execute(
        "SELECT id FROM item_packages WHERE item_id = ? AND PY_LOWER(name) = ?",
        (payload.item_id, payload.name.lower()),
    ).fetchone()
    if dup:
        raise HTTPException(
            status_code=409,
            detail=f"Package '{payload.name}' already exists for this item",
        )

    now = utc_now_iso()
    try:
        cursor = conn.execute(
            """
            INSERT INTO item_packages (item_id, name, quantity_in_base, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                payload.item_id,
                payload.name,
                qty_in_base,
                payload.notes.strip(),
                now,
                now,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Package '{payload.name}' already exists for this item",
        ) from exc
    return get_package(conn, int(cursor.lastrowid))


def update_package(conn: sqlite3.Connection, package_id: int, payload: ItemPackageUpdate) -> ItemPackageResponse:
    existing = conn.execute("SELECT * FROM item_packages WHERE id = ?", (package_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Package not found")

    old_item_id = int(existing["item_id"])
    new_item_id = payload.item_id if payload.item_id is not None else old_item_id
    if new_item_id != old_item_id:
        in_movements = conn.execute(
            "SELECT COUNT(*) AS cnt FROM stock_movements WHERE package_id = ?",
            (package_id,),
        ).fetchone()["cnt"]
        if in_movements > 0:
            raise HTTPException(
                status_code=409,
                detail="Cannot reassign package to another item after it has been used in stock movements",
            )
        st_rows = conn.execute(
            "SELECT count_breakdown FROM stocktake_lines WHERE item_id = ? AND count_breakdown != ''",
            (old_item_id,),
        ).fetchall()
        for sr in st_rows:
            try:
                data = json.loads(sr["count_breakdown"] or "")
            except json.JSONDecodeError:
                continue
            packs = data.get("packs") if isinstance(data, dict) else None
            if isinstance(packs, list) and any(
                isinstance(p, dict) and p.get("package_id") == package_id for p in packs
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Cannot reassign package to another item after it has been used in stocktakes",
                )
    _validate_target_item(conn, new_item_id, require_active=(new_item_id != old_item_id))

    new_name = payload.name if payload.name is not None else existing["name"]
    new_qty = (
        round(float(payload.quantity_in_base), 4)
        if payload.quantity_in_base is not None
        else float(existing["quantity_in_base"])
    )
    if new_qty <= 0:
        raise HTTPException(status_code=400, detail="Package quantity in base units must be greater than zero")

    dup = conn.execute(
        "SELECT id FROM item_packages WHERE item_id = ? AND PY_LOWER(name) = ? AND id != ?",
        (new_item_id, new_name.lower(), package_id),
    ).fetchone()
    if dup:
        raise HTTPException(
            status_code=409,
            detail=f"Package '{new_name}' already exists for this item",
        )

    new_notes = payload.notes.strip() if payload.notes is not None else existing["notes"]
    now = utc_now_iso()

    try:
        conn.execute(
            """
            UPDATE item_packages
            SET item_id = ?, name = ?, quantity_in_base = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_item_id, new_name, new_qty, new_notes, now, package_id),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Package '{new_name}' already exists for this item",
        ) from exc

    return get_package(conn, package_id)


def delete_package(conn: sqlite3.Connection, package_id: int) -> None:
    existing = conn.execute("SELECT id FROM item_packages WHERE id = ?", (package_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Package not found")
    # ON DELETE SET NULL preserves historical stock_movements snapshot metadata
    conn.execute("DELETE FROM item_packages WHERE id = ?", (package_id,))
