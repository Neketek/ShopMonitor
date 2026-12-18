from __future__ import annotations

import math
import sqlite3

from fastapi import HTTPException

from app.db import escape_like, utc_now_iso
from app.schemas import ItemCreate, ItemPackageSummary, ItemResponse, ItemUpdate, PaginatedResponse
from app.services.categories import ensure_category_exists
from app.services.packages import get_packages_map_for_items
from app.services.stock import ensure_no_newer_stocktake

ITEM_SORT_COLUMNS: dict[str, str] = {
    "name": "PY_LOWER(i.name)",
    "item_type": "i.item_type",
    "category_name": "PY_LOWER(COALESCE(c.name, ''))",
    "current_stock": "CASE WHEN i.track_stock = 1 THEN i.current_stock ELSE -1e18 END",
    "purchase_price": "i.purchase_price",
    "sale_price": "COALESCE(i.sale_price, -1)",
    "stock_value": "CASE WHEN i.track_stock = 1 THEN i.current_stock * i.purchase_price ELSE 0 END",
}


def _row_to_item(
    row: sqlite3.Row,
    recipe_count: int = 0,
    packages: list[ItemPackageSummary] | None = None,
) -> ItemResponse:
    track_stock = bool(row["track_stock"])
    current_stock = float(row["current_stock"]) if track_stock else 0.0
    purchase_price = float(row["purchase_price"])
    sale_price = float(row["sale_price"]) if row["sale_price"] is not None else None
    min_stock = float(row["min_stock"]) if track_stock else 0.0

    stock_value = round(current_stock * purchase_price, 2) if track_stock else 0.0
    margin: float | None = None
    margin_percent: float | None = None
    if sale_price is not None:
        margin = round(sale_price - purchase_price, 4)
        margin_percent = round((margin / sale_price) * 100.0, 1) if sale_price > 0 else None

    is_low_stock = bool(track_stock and min_stock > 0 and current_stock <= min_stock)

    return ItemResponse(
        id=row["id"],
        name=row["name"],
        item_type=row["item_type"],
        category_id=row["category_id"],
        category_name=row["category_name"] or "",
        unit=row["unit"],
        track_stock=track_stock,
        current_stock=round(current_stock, 4),
        purchase_price=round(purchase_price, 6),
        sale_price=round(sale_price, 4) if sale_price is not None else None,
        stock_value=stock_value,
        margin=margin,
        margin_percent=margin_percent,
        min_stock=round(min_stock, 4),
        is_low_stock=is_low_stock,
        notes=row["notes"],
        is_active=bool(row["is_active"]),
        used_in_recipes=recipe_count,
        packages=packages or [],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def list_items(
    conn: sqlite3.Connection,
    item_type: str | None = None,
    category_id: int | None = None,
    search: str | None = None,
    include_inactive: bool = False,
) -> list[ItemResponse]:
    clauses: list[str] = []
    params: list[object] = []

    if not include_inactive:
        clauses.append("i.is_active = 1")
    if item_type:
        clauses.append("i.item_type = ?")
        params.append(item_type)
    if category_id is not None:
        clauses.append("i.category_id = ?")
        params.append(category_id)
    if search and search.strip():
        clauses.append(
            "(PY_LOWER(i.name) LIKE ? ESCAPE '\\' OR PY_LOWER(i.notes) LIKE ? ESCAPE '\\' "
            "OR PY_LOWER(COALESCE(c.name, '')) LIKE ? ESCAPE '\\')"
        )
        like = f"%{escape_like(search.strip())}%"
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT i.*,
               c.name AS category_name,
               (SELECT COUNT(*) FROM recipe_ingredients ri WHERE ri.item_id = i.id) AS recipe_count
        FROM items i
        LEFT JOIN categories c ON c.id = i.category_id
        {where_sql}
        ORDER BY
            CASE i.item_type
                WHEN 'ingredient' THEN 1
                WHEN 'consumable' THEN 2
                WHEN 'resale' THEN 3
                WHEN 'utility' THEN 4
            END,
            PY_LOWER(i.name) ASC
        """,
        params,
    ).fetchall()

    pkg_map = get_packages_map_for_items(conn, [int(r["id"]) for r in rows])
    return [_row_to_item(r, int(r["recipe_count"]), pkg_map.get(int(r["id"]), [])) for r in rows]


def list_items_paged(
    conn: sqlite3.Connection,
    page: int = 1,
    page_size: int = 20,
    sort_by: str = "name",
    sort_dir: str = "asc",
    item_type: str | None = None,
    category_id: int | None = None,
    search: str | None = None,
    include_inactive: bool = False,
) -> PaginatedResponse[ItemResponse]:
    clauses: list[str] = []
    params: list[object] = []

    if not include_inactive:
        clauses.append("i.is_active = 1")
    if item_type:
        clauses.append("i.item_type = ?")
        params.append(item_type)
    if category_id is not None:
        clauses.append("i.category_id = ?")
        params.append(category_id)
    if search and search.strip():
        clauses.append(
            "(PY_LOWER(i.name) LIKE ? ESCAPE '\\' OR PY_LOWER(i.notes) LIKE ? ESCAPE '\\' "
            "OR PY_LOWER(COALESCE(c.name, '')) LIKE ? ESCAPE '\\')"
        )
        like = f"%{escape_like(search.strip())}%"
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    total = int(
        conn.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM items i
            LEFT JOIN categories c ON c.id = i.category_id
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

    sort_expr = ITEM_SORT_COLUMNS.get(sort_by, "PY_LOWER(i.name)")
    direction = "DESC" if sort_dir.lower() == "desc" else "ASC"

    rows = conn.execute(
        f"""
        SELECT i.*,
               c.name AS category_name,
               (SELECT COUNT(*) FROM recipe_ingredients ri WHERE ri.item_id = i.id) AS recipe_count
        FROM items i
        LEFT JOIN categories c ON c.id = i.category_id
        {where_sql}
        ORDER BY {sort_expr} {direction}, PY_LOWER(i.name) ASC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    pkg_map = get_packages_map_for_items(conn, [int(r["id"]) for r in rows])
    return PaginatedResponse(
        items=[_row_to_item(r, int(r["recipe_count"]), pkg_map.get(int(r["id"]), [])) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_item(conn: sqlite3.Connection, item_id: int) -> ItemResponse:
    row = conn.execute(
        """
        SELECT i.*,
               c.name AS category_name,
               (SELECT COUNT(*) FROM recipe_ingredients ri WHERE ri.item_id = i.id) AS recipe_count
        FROM items i
        LEFT JOIN categories c ON c.id = i.category_id
        WHERE i.id = ?
        """,
        (item_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Item not found")
    pkg_map = get_packages_map_for_items(conn, [int(row["id"])])
    return _row_to_item(row, int(row["recipe_count"]), pkg_map.get(int(row["id"]), []))


def create_item(conn: sqlite3.Connection, payload: ItemCreate) -> ItemResponse:
    ensure_category_exists(conn, payload.category_id)
    dup = conn.execute("SELECT id FROM items WHERE PY_LOWER(name) = ?", (payload.name.lower(),)).fetchone()
    if dup:
        raise HTTPException(
            status_code=409,
            detail=f"An item named '{payload.name}' already exists",
        )
    now = utc_now_iso()
    track_stock = 0 if payload.item_type == "utility" else 1
    initial_stock = round(float(payload.current_stock), 4) if track_stock else 0.0
    min_stock = round(float(payload.min_stock), 4) if track_stock else 0.0

    purchase_price = round(float(payload.purchase_price), 6)
    sale_price = round(float(payload.sale_price), 4) if payload.sale_price is not None else None
    try:
        cursor = conn.execute(
            """
            INSERT INTO items (
                name, item_type, category_id, unit, track_stock, current_stock,
                purchase_price, sale_price, min_stock, notes, is_active,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                payload.name,
                payload.item_type,
                payload.category_id,
                payload.unit,
                track_stock,
                initial_stock,
                purchase_price,
                sale_price,
                min_stock,
                payload.notes.strip(),
                now,
                now,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"An item named '{payload.name}' already exists",
        ) from exc

    item_id = int(cursor.lastrowid)

    if track_stock and initial_stock > 0:
        unit_cost = purchase_price
        conn.execute(
            """
            INSERT INTO stock_movements (
                item_id, movement_type, quantity_delta, unit_cost, total_cost,
                sale_price_snapshot, reference_type, reason, is_reversed,
                occurred_at, created_at
            )
            VALUES (?, 'receipt', ?, ?, ?, ?, 'initial', 'Initial stock', 0, ?, ?)
            """,
            (
                item_id,
                initial_stock,
                unit_cost,
                round(initial_stock * unit_cost, 4),
                sale_price,
                now,
                now,
            ),
        )

    if not track_stock:
        conn.execute("DELETE FROM item_packages WHERE item_id = ?", (item_id,))

    return get_item(conn, item_id)


def update_item(conn: sqlite3.Connection, item_id: int, payload: ItemUpdate) -> ItemResponse:
    existing = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Item not found")

    new_type = payload.item_type if payload.item_type is not None else existing["item_type"]
    track_stock = 0 if new_type == "utility" else 1

    # Prevent flipping between stock-tracked and utility once history, packages, or stock exist
    if track_stock != int(existing["track_stock"]):
        has_movements = conn.execute(
            "SELECT COUNT(*) AS cnt FROM stock_movements WHERE item_id = ?", (item_id,)
        ).fetchone()["cnt"]
        has_stocktakes = conn.execute(
            "SELECT COUNT(*) AS cnt FROM stocktake_lines WHERE item_id = ?", (item_id,)
        ).fetchone()["cnt"]
        has_sales = conn.execute(
            "SELECT COUNT(*) AS cnt FROM sales_lines WHERE target_type = 'item' AND target_id = ?",
            (item_id,),
        ).fetchone()["cnt"]
        has_recipe_sales = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM recipe_ingredients ri
            JOIN sales_lines sl ON sl.target_type = 'recipe' AND sl.target_id = ri.recipe_id
            WHERE ri.item_id = ?
            """,
            (item_id,),
        ).fetchone()["cnt"]
        has_packages = conn.execute(
            "SELECT COUNT(*) AS cnt FROM item_packages WHERE item_id = ?", (item_id,)
        ).fetchone()["cnt"]
        if (
            has_movements > 0
            or has_stocktakes > 0
            or has_sales > 0
            or has_recipe_sales > 0
            or has_packages > 0
            or abs(float(existing["current_stock"])) > 1e-9
        ):
            raise HTTPException(
                status_code=409,
                detail="Cannot switch between utility and stock-tracked types after stock movements exist.",
            )

    if payload.clear_category:
        new_category_id = None
    elif payload.category_id is not None:
        ensure_category_exists(conn, payload.category_id)
        new_category_id = payload.category_id
    else:
        new_category_id = existing["category_id"]

    new_name = payload.name if payload.name is not None else existing["name"]
    if payload.name is not None:
        dup = conn.execute(
            "SELECT id FROM items WHERE PY_LOWER(name) = ? AND id != ?",
            (new_name.lower(), item_id),
        ).fetchone()
        if dup:
            raise HTTPException(
                status_code=409,
                detail=f"An item named '{new_name}' already exists",
            )

    new_unit = payload.unit if payload.unit is not None else existing["unit"]
    if new_unit != existing["unit"]:
        has_unit_deps = (
            abs(float(existing["current_stock"])) > 1e-9
            or conn.execute("SELECT 1 FROM stock_movements WHERE item_id = ? LIMIT 1", (item_id,)).fetchone()
            is not None
            or conn.execute("SELECT 1 FROM stocktake_lines WHERE item_id = ? LIMIT 1", (item_id,)).fetchone()
            is not None
            or conn.execute(
                "SELECT 1 FROM sales_lines WHERE target_type = 'item' AND target_id = ? LIMIT 1",
                (item_id,),
            ).fetchone()
            is not None
            or conn.execute("SELECT 1 FROM recipe_ingredients WHERE item_id = ? LIMIT 1", (item_id,)).fetchone()
            is not None
            or conn.execute("SELECT 1 FROM item_packages WHERE item_id = ? LIMIT 1", (item_id,)).fetchone() is not None
        )
        if has_unit_deps:
            raise HTTPException(
                status_code=409,
                detail="Cannot change base unit after item has history, packages, recipes, or non-zero stock.",
            )

    old_stock = float(existing["current_stock"])
    stock_changed = False
    stock_delta = 0.0
    if not track_stock:
        new_stock = 0.0
    elif payload.current_stock is not None:
        new_stock = round(float(payload.current_stock), 4)
        stock_delta = round(new_stock - old_stock, 4)
        stock_changed = stock_delta != 0.0
    else:
        new_stock = old_stock

    old_purchase = round(float(existing["purchase_price"]), 6)
    new_purchase = round(float(payload.purchase_price), 6) if payload.purchase_price is not None else old_purchase
    purchase_changed = payload.purchase_price is not None and abs(new_purchase - old_purchase) > 1e-9

    old_sale = round(float(existing["sale_price"]), 4) if existing["sale_price"] is not None else None
    if payload.clear_sale_price:
        new_sale: float | None = None
    elif payload.sale_price is not None:
        new_sale = round(float(payload.sale_price), 4)
    else:
        new_sale = old_sale
    sale_changed = (payload.clear_sale_price or payload.sale_price is not None) and (
        (new_sale is None) != (old_sale is None)
        or (new_sale is not None and old_sale is not None and abs(new_sale - old_sale) > 1e-9)
    )

    new_min_stock = (
        0.0
        if not track_stock
        else (float(payload.min_stock) if payload.min_stock is not None else float(existing["min_stock"]))
    )
    new_notes = payload.notes.strip() if payload.notes is not None else existing["notes"]
    new_active = int(payload.is_active) if payload.is_active is not None else int(existing["is_active"])
    now = utc_now_iso()

    if stock_changed:
        if not int(existing["is_active"]) or not new_active:
            raise HTTPException(
                status_code=400,
                detail=f"Item '{new_name}' is archived. Restore it before adjusting stock.",
            )
        ensure_no_newer_stocktake(conn, item_id, new_name, now, action="record")

    # Build targeted SET clause so partial edits never overwrite untouched stock/price fields
    set_parts = [
        "name = ?",
        "item_type = ?",
        "category_id = ?",
        "unit = ?",
        "track_stock = ?",
        "min_stock = ?",
        "notes = ?",
        "is_active = ?",
        "updated_at = ?",
    ]
    params: list[object] = [
        new_name,
        new_type,
        new_category_id,
        new_unit,
        track_stock,
        new_min_stock,
        new_notes,
        new_active,
        now,
    ]
    if not track_stock or stock_changed:
        set_parts.append("current_stock = ?")
        params.append(new_stock)
    if payload.purchase_price is not None:
        set_parts.append("purchase_price = ?")
        params.append(new_purchase)
    if purchase_changed:
        set_parts.append("manual_purchase_price_at = ?")
        params.append(now)
    if payload.clear_sale_price or payload.sale_price is not None:
        set_parts.append("sale_price = ?")
        params.append(new_sale)
    if sale_changed:
        set_parts.append("manual_sale_price_at = ?")
        params.append(now)
    params.append(item_id)

    try:
        conn.execute(
            f"UPDATE items SET {', '.join(set_parts)} WHERE id = ?",
            params,
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"An item named '{new_name}' already exists",
        ) from exc

    if stock_changed:
        conn.execute(
            """
            INSERT INTO stock_movements (
                item_id, movement_type, quantity_delta, unit_cost, total_cost,
                sale_price_snapshot, reference_type, reason, is_reversed,
                occurred_at, created_at
            )
            VALUES (?, 'inventory_adjust', ?, ?, ?, NULL, 'manual_edit', 'Manual stock adjustment', 0, ?, ?)
            """,
            (
                item_id,
                stock_delta,
                round(new_purchase, 6),
                round(abs(stock_delta) * new_purchase, 4),
                now,
                now,
            ),
        )

    if not track_stock:
        conn.execute("DELETE FROM item_packages WHERE item_id = ?", (item_id,))

    return get_item(conn, item_id)


def delete_item(conn: sqlite3.Connection, item_id: int) -> None:
    existing = conn.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Item not found")

    in_recipes = conn.execute(
        "SELECT COUNT(*) AS cnt FROM recipe_ingredients WHERE item_id = ?", (item_id,)
    ).fetchone()["cnt"]
    if in_recipes > 0:
        raise HTTPException(
            status_code=409,
            detail="Item is used in one or more recipes. Remove it from recipes or archive it instead.",
        )

    in_movements = conn.execute("SELECT COUNT(*) AS cnt FROM stock_movements WHERE item_id = ?", (item_id,)).fetchone()[
        "cnt"
    ]
    in_stocktakes = conn.execute(
        "SELECT COUNT(*) AS cnt FROM stocktake_lines WHERE item_id = ?", (item_id,)
    ).fetchone()["cnt"]
    in_sales = conn.execute(
        "SELECT COUNT(*) AS cnt FROM sales_lines WHERE target_type = 'item' AND target_id = ?",
        (item_id,),
    ).fetchone()["cnt"]
    if in_movements > 0 or in_stocktakes > 0 or in_sales > 0:
        raise HTTPException(
            status_code=409,
            detail="Item has stock movement history. Archive it instead of deleting.",
        )

    conn.execute(
        "DELETE FROM pos_name_mappings WHERE target_type = 'item' AND target_id = ?",
        (item_id,),
    )
    conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
