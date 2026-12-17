from __future__ import annotations

import math
import sqlite3

from fastapi import HTTPException

from app.db import escape_like, utc_now_iso
from app.schemas import PaginatedResponse, SupplierCreate, SupplierResponse, SupplierUpdate

SUPPLIER_SORT_COLUMNS: dict[str, str] = {
    "name": "PY_LOWER(s.name)",
    "contact": "PY_LOWER(s.contact)",
    "receipts_count": "receipts_count",
}

_RECEIPTS_COUNT_SQL = (
    "(SELECT COUNT(*) FROM stock_movements m "
    "WHERE m.supplier_id = s.id AND m.movement_type = 'receipt' AND m.is_reversed = 0) AS receipts_count"
)


def _row_to_supplier(row: sqlite3.Row) -> SupplierResponse:
    return SupplierResponse(
        id=row["id"],
        name=row["name"],
        contact=row["contact"],
        notes=row["notes"],
        receipts_count=int(row["receipts_count"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_suppliers(conn: sqlite3.Connection) -> list[SupplierResponse]:
    rows = conn.execute(
        f"""
        SELECT s.*,
               {_RECEIPTS_COUNT_SQL}
        FROM suppliers s
        ORDER BY PY_LOWER(s.name) ASC
        """
    ).fetchall()
    return [_row_to_supplier(r) for r in rows]


def list_suppliers_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "name",
    sort_dir: str = "asc",
    search: str | None = None,
) -> PaginatedResponse[SupplierResponse]:
    clauses: list[str] = []
    params: list[object] = []
    if search and search.strip():
        clauses.append(
            "(PY_LOWER(s.name) LIKE ? ESCAPE '\\' OR PY_LOWER(s.contact) LIKE ? ESCAPE '\\' "
            "OR PY_LOWER(s.notes) LIKE ? ESCAPE '\\')"
        )
        like = f"%{escape_like(search.strip())}%"
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(
        conn.execute(
            f"SELECT COUNT(*) AS cnt FROM suppliers s {where_sql}",
            params,
        ).fetchone()["cnt"]
    )
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    page = min(page, total_pages)
    offset = (page - 1) * page_size

    sort_expr = SUPPLIER_SORT_COLUMNS.get(sort_by, "PY_LOWER(s.name)")
    direction = "DESC" if sort_dir.lower() == "desc" else "ASC"

    rows = conn.execute(
        f"""
        SELECT s.*,
               {_RECEIPTS_COUNT_SQL}
        FROM suppliers s
        {where_sql}
        ORDER BY {sort_expr} {direction}, PY_LOWER(s.name) ASC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return PaginatedResponse(
        items=[_row_to_supplier(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_supplier(conn: sqlite3.Connection, supplier_id: int) -> SupplierResponse:
    row = conn.execute(
        f"""
        SELECT s.*,
               {_RECEIPTS_COUNT_SQL}
        FROM suppliers s
        WHERE s.id = ?
        """,
        (supplier_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Supplier not found")
    return _row_to_supplier(row)


def get_supplier_row(conn: sqlite3.Connection, supplier_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Supplier {supplier_id} not found")
    return row


def create_supplier(conn: sqlite3.Connection, payload: SupplierCreate) -> SupplierResponse:
    dup = conn.execute("SELECT id FROM suppliers WHERE PY_LOWER(name) = ?", (payload.name.lower(),)).fetchone()
    if dup:
        raise HTTPException(
            status_code=409,
            detail=f"Supplier '{payload.name}' already exists",
        )
    now = utc_now_iso()
    try:
        cursor = conn.execute(
            """
            INSERT INTO suppliers (name, contact, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (payload.name, payload.contact.strip(), payload.notes.strip(), now, now),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Supplier '{payload.name}' already exists",
        ) from exc
    return get_supplier(conn, int(cursor.lastrowid))


def update_supplier(conn: sqlite3.Connection, supplier_id: int, payload: SupplierUpdate) -> SupplierResponse:
    existing = conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Supplier not found")

    new_name = payload.name if payload.name is not None else existing["name"]
    if payload.name is not None:
        dup = conn.execute(
            "SELECT id FROM suppliers WHERE PY_LOWER(name) = ? AND id != ?",
            (new_name.lower(), supplier_id),
        ).fetchone()
        if dup:
            raise HTTPException(
                status_code=409,
                detail=f"Supplier '{new_name}' already exists",
            )
    new_contact = payload.contact.strip() if payload.contact is not None else existing["contact"]
    new_notes = payload.notes.strip() if payload.notes is not None else existing["notes"]
    now = utc_now_iso()

    try:
        conn.execute(
            """
            UPDATE suppliers
            SET name = ?, contact = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_name, new_contact, new_notes, now, supplier_id),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Supplier '{new_name}' already exists",
        ) from exc

    if new_name != existing["name"]:
        conn.execute(
            "UPDATE stock_movements SET supplier_name_snapshot = ? WHERE supplier_id = ?",
            (new_name, supplier_id),
        )

    return get_supplier(conn, supplier_id)


def delete_supplier(conn: sqlite3.Connection, supplier_id: int) -> None:
    existing = conn.execute("SELECT id FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Supplier not found")
    # ON DELETE SET NULL clears stock_movements.supplier_id while supplier_name_snapshot preserves history
    conn.execute("DELETE FROM suppliers WHERE id = ?", (supplier_id,))
