from __future__ import annotations

import math
import sqlite3
from fastapi import HTTPException

from app.db import utc_now_iso
from app.schemas import CategoryCreate, CategoryResponse, CategoryUpdate, PaginatedResponse

CATEGORY_SORT_COLUMNS: dict[str, str] = {
    "name": "LOWER(c.name)",
    "items_count": "items_count",
    "recipes_count": "recipes_count",
}


def _row_to_category(row: sqlite3.Row) -> CategoryResponse:
    return CategoryResponse(
        id=row["id"],
        name=row["name"],
        notes=row["notes"],
        items_count=int(row["items_count"]),
        recipes_count=int(row["recipes_count"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_categories(conn: sqlite3.Connection) -> list[CategoryResponse]:
    rows = conn.execute(
        """
        SELECT c.*,
               (SELECT COUNT(*) FROM items i WHERE i.category_id = c.id) AS items_count,
               (SELECT COUNT(*) FROM recipes r WHERE r.category_id = c.id) AS recipes_count
        FROM categories c
        ORDER BY LOWER(c.name) ASC
        """
    ).fetchall()
    return [_row_to_category(r) for r in rows]


def list_categories_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "name",
    sort_dir: str = "asc",
    search: str | None = None,
) -> PaginatedResponse[CategoryResponse]:
    clauses: list[str] = []
    params: list[object] = []
    if search and search.strip():
        clauses.append("(LOWER(c.name) LIKE ? OR LOWER(c.notes) LIKE ?)")
        like = f"%{search.strip().lower()}%"
        params.extend([like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(
        conn.execute(
            f"SELECT COUNT(*) AS cnt FROM categories c {where_sql}",
            params,
        ).fetchone()["cnt"]
    )
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    page = min(page, total_pages)
    offset = (page - 1) * page_size

    sort_expr = CATEGORY_SORT_COLUMNS.get(sort_by, "LOWER(c.name)")
    direction = "DESC" if sort_dir.lower() == "desc" else "ASC"

    rows = conn.execute(
        f"""
        SELECT c.*,
               (SELECT COUNT(*) FROM items i WHERE i.category_id = c.id) AS items_count,
               (SELECT COUNT(*) FROM recipes r WHERE r.category_id = c.id) AS recipes_count
        FROM categories c
        {where_sql}
        ORDER BY {sort_expr} {direction}, LOWER(c.name) ASC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return PaginatedResponse(
        items=[_row_to_category(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_category(conn: sqlite3.Connection, category_id: int) -> CategoryResponse:
    row = conn.execute(
        """
        SELECT c.*,
               (SELECT COUNT(*) FROM items i WHERE i.category_id = c.id) AS items_count,
               (SELECT COUNT(*) FROM recipes r WHERE r.category_id = c.id) AS recipes_count
        FROM categories c
        WHERE c.id = ?
        """,
        (category_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Category not found")
    return _row_to_category(row)


def ensure_category_exists(conn: sqlite3.Connection, category_id: int | None) -> None:
    if category_id is None:
        return
    row = conn.execute(
        "SELECT id FROM categories WHERE id = ?", (category_id,)
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Category {category_id} not found")


def create_category(
    conn: sqlite3.Connection, payload: CategoryCreate
) -> CategoryResponse:
    now = utc_now_iso()
    try:
        cursor = conn.execute(
            """
            INSERT INTO categories (name, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (payload.name, payload.notes.strip(), now, now),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409,
            detail=f"Category '{payload.name}' already exists",
        )
    return get_category(conn, int(cursor.lastrowid))


def update_category(
    conn: sqlite3.Connection, category_id: int, payload: CategoryUpdate
) -> CategoryResponse:
    existing = conn.execute(
        "SELECT * FROM categories WHERE id = ?", (category_id,)
    ).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Category not found")

    new_name = payload.name if payload.name is not None else existing["name"]
    new_notes = payload.notes.strip() if payload.notes is not None else existing["notes"]
    now = utc_now_iso()

    try:
        conn.execute(
            """
            UPDATE categories
            SET name = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_name, new_notes, now, category_id),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409,
            detail=f"Category '{new_name}' already exists",
        )

    return get_category(conn, category_id)


def delete_category(conn: sqlite3.Connection, category_id: int) -> None:
    existing = conn.execute(
        "SELECT id FROM categories WHERE id = ?", (category_id,)
    ).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Category not found")
    # ON DELETE SET NULL automatically clears items.category_id and recipes.category_id
    conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
