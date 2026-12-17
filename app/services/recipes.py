from __future__ import annotations

import sqlite3

from fastapi import HTTPException

from app.db import escape_like, utc_now_iso
from app.schemas import (
    RecipeCreate,
    RecipeIngredientInput,
    RecipeIngredientResponse,
    RecipeResponse,
    RecipeUpdate,
)
from app.services.categories import ensure_category_exists


def _load_recipe_ingredients(conn: sqlite3.Connection, recipe_id: int) -> list[RecipeIngredientResponse]:
    rows = conn.execute(
        """
        SELECT ri.item_id, ri.quantity,
               i.name AS item_name, i.item_type, i.unit, i.purchase_price
        FROM recipe_ingredients ri
        JOIN items i ON i.id = ri.item_id
        WHERE ri.recipe_id = ?
        ORDER BY
            CASE i.item_type
                WHEN 'ingredient' THEN 1
                WHEN 'consumable' THEN 2
                WHEN 'utility' THEN 3
                WHEN 'resale' THEN 4
            END,
            PY_LOWER(i.name) ASC
        """,
        (recipe_id,),
    ).fetchall()

    result: list[RecipeIngredientResponse] = []
    for r in rows:
        qty = float(r["quantity"])
        unit_cost = float(r["purchase_price"])
        line_cost = round(qty * unit_cost, 4)
        result.append(
            RecipeIngredientResponse(
                item_id=r["item_id"],
                item_name=r["item_name"],
                item_type=r["item_type"],
                unit=r["unit"],
                quantity=round(qty, 4),
                unit_cost=round(unit_cost, 6),
                line_cost=line_cost,
            )
        )
    return result


def _row_to_recipe(conn: sqlite3.Connection, row: sqlite3.Row) -> RecipeResponse:
    ingredients = _load_recipe_ingredients(conn, int(row["id"]))
    cost_price = round(sum(ing.line_cost for ing in ingredients), 4)
    sale_price = round(float(row["sale_price"]), 4)
    margin = round(sale_price - cost_price, 4)
    margin_percent = round((margin / sale_price) * 100.0, 1) if sale_price > 0 else None

    return RecipeResponse(
        id=row["id"],
        name=row["name"],
        category_id=row["category_id"],
        category_name=row["category_name"] or "",
        sale_price=sale_price,
        cost_price=cost_price,
        margin=margin,
        margin_percent=margin_percent,
        notes=row["notes"],
        is_active=bool(row["is_active"]),
        ingredients=ingredients,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _validate_ingredients(
    conn: sqlite3.Connection,
    ingredients: list[RecipeIngredientInput],
    *,
    allowed_existing_item_ids: set[int] | None = None,
) -> None:
    seen: set[int] = set()
    for ing in ingredients:
        if ing.item_id in seen:
            raise HTTPException(
                status_code=400,
                detail="Duplicate ingredient in recipe. Combine quantities on one line.",
            )
        if round(float(ing.quantity), 4) <= 0:
            raise HTTPException(
                status_code=400,
                detail="Ingredient quantity must be at least 0.0001.",
            )
        seen.add(ing.item_id)

    if seen:
        placeholders = ",".join("?" for _ in seen)
        rows = conn.execute(
            f"SELECT id, name, is_active FROM items WHERE id IN ({placeholders})",
            list(seen),
        ).fetchall()
        by_id = {int(r["id"]): r for r in rows}
        missing = seen - set(by_id.keys())
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Ingredient item(s) not found: {sorted(missing)}",
            )
        allowed = allowed_existing_item_ids or set()
        for iid, row in by_id.items():
            if not int(row["is_active"]) and iid not in allowed:
                raise HTTPException(
                    status_code=400,
                    detail=f"Ingredient '{row['name']}' is archived. Restore it before adding to a recipe.",
                )


def list_recipes(
    conn: sqlite3.Connection,
    search: str | None = None,
    category_id: int | None = None,
    include_inactive: bool = False,
) -> list[RecipeResponse]:
    clauses: list[str] = []
    params: list[object] = []

    if not include_inactive:
        clauses.append("r.is_active = 1")
    if category_id is not None:
        clauses.append("r.category_id = ?")
        params.append(category_id)
    if search and search.strip():
        clauses.append(
            "(PY_LOWER(r.name) LIKE ? ESCAPE '\\' OR PY_LOWER(COALESCE(c.name, '')) LIKE ? ESCAPE '\\' "
            "OR PY_LOWER(r.notes) LIKE ? ESCAPE '\\')"
        )
        like = f"%{escape_like(search.strip())}%"
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT r.*, c.name AS category_name
        FROM recipes r
        LEFT JOIN categories c ON c.id = r.category_id
        {where_sql}
        ORDER BY PY_LOWER(COALESCE(c.name, '')) ASC, PY_LOWER(r.name) ASC
        """,
        params,
    ).fetchall()

    return [_row_to_recipe(conn, r) for r in rows]


def get_recipe(conn: sqlite3.Connection, recipe_id: int) -> RecipeResponse:
    row = conn.execute(
        """
        SELECT r.*, c.name AS category_name
        FROM recipes r
        LEFT JOIN categories c ON c.id = r.category_id
        WHERE r.id = ?
        """,
        (recipe_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Recipe not found")
    return _row_to_recipe(conn, row)


def create_recipe(conn: sqlite3.Connection, payload: RecipeCreate) -> RecipeResponse:
    ensure_category_exists(conn, payload.category_id)
    dup = conn.execute("SELECT id FROM recipes WHERE PY_LOWER(name) = ?", (payload.name.lower(),)).fetchone()
    if dup:
        raise HTTPException(
            status_code=409,
            detail=f"A recipe named '{payload.name}' already exists",
        )
    _validate_ingredients(conn, payload.ingredients)
    now = utc_now_iso()

    try:
        cursor = conn.execute(
            """
            INSERT INTO recipes (name, category_id, sale_price, notes, is_active, created_at, updated_at)
            VALUES (?, ?, ?, ?, 1, ?, ?)
            """,
            (
                payload.name,
                payload.category_id,
                float(payload.sale_price),
                payload.notes.strip(),
                now,
                now,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"A recipe named '{payload.name}' already exists",
        ) from exc

    recipe_id = int(cursor.lastrowid)
    for ing in payload.ingredients:
        conn.execute(
            """
            INSERT INTO recipe_ingredients (recipe_id, item_id, quantity)
            VALUES (?, ?, ?)
            """,
            (recipe_id, ing.item_id, round(float(ing.quantity), 4)),
        )

    return get_recipe(conn, recipe_id)


def update_recipe(conn: sqlite3.Connection, recipe_id: int, payload: RecipeUpdate) -> RecipeResponse:
    existing = conn.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Recipe not found")

    if payload.ingredients is not None:
        existing_ing_ids = {
            int(r["item_id"])
            for r in conn.execute("SELECT item_id FROM recipe_ingredients WHERE recipe_id = ?", (recipe_id,)).fetchall()
        }
        _validate_ingredients(conn, payload.ingredients, allowed_existing_item_ids=existing_ing_ids)

    new_name = payload.name if payload.name is not None else existing["name"]
    if payload.name is not None:
        dup = conn.execute(
            "SELECT id FROM recipes WHERE PY_LOWER(name) = ? AND id != ?",
            (new_name.lower(), recipe_id),
        ).fetchone()
        if dup:
            raise HTTPException(
                status_code=409,
                detail=f"A recipe named '{new_name}' already exists",
            )
    if payload.clear_category:
        new_category_id = None
    elif payload.category_id is not None:
        ensure_category_exists(conn, payload.category_id)
        new_category_id = payload.category_id
    else:
        new_category_id = existing["category_id"]

    new_sale = float(payload.sale_price) if payload.sale_price is not None else float(existing["sale_price"])
    new_notes = payload.notes.strip() if payload.notes is not None else existing["notes"]
    new_active = int(payload.is_active) if payload.is_active is not None else int(existing["is_active"])
    now = utc_now_iso()

    try:
        conn.execute(
            """
            UPDATE recipes
            SET name = ?, category_id = ?, sale_price = ?, notes = ?, is_active = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_name, new_category_id, new_sale, new_notes, new_active, now, recipe_id),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"A recipe named '{new_name}' already exists",
        ) from exc

    if payload.ingredients is not None:
        conn.execute("DELETE FROM recipe_ingredients WHERE recipe_id = ?", (recipe_id,))
        for ing in payload.ingredients:
            conn.execute(
                """
                INSERT INTO recipe_ingredients (recipe_id, item_id, quantity)
                VALUES (?, ?, ?)
                """,
                (recipe_id, ing.item_id, round(float(ing.quantity), 4)),
            )

    return get_recipe(conn, recipe_id)


def delete_recipe(conn: sqlite3.Connection, recipe_id: int) -> None:
    existing = conn.execute("SELECT id FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Recipe not found")
    in_sales = conn.execute(
        "SELECT COUNT(*) AS cnt FROM sales_lines WHERE target_type = 'recipe' AND target_id = ?",
        (recipe_id,),
    ).fetchone()["cnt"]
    if in_sales > 0:
        raise HTTPException(
            status_code=409,
            detail="Recipe has sales history. Archive it instead of deleting.",
        )
    conn.execute(
        "DELETE FROM pos_name_mappings WHERE target_type = 'recipe' AND target_id = ?",
        (recipe_id,),
    )
    conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
