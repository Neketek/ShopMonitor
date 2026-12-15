"""Standalone script to populate the SQLite database with sample coffee shop data.

Usage:
    .venv\\Scripts\\python.exe scripts/seed_demo.py
    .venv\\Scripts\\python.exe scripts/seed_demo.py --reset
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db import db_session, get_db_path, init_db
from app.schemas import CategoryCreate, ItemCreate, RecipeCreate, RecipeIngredientInput
from app.services.categories import create_category
from app.services.items import create_item
from app.services.recipes import create_recipe

SAMPLE_CATEGORIES: list[dict] = [
    {"name": "Кава", "notes": "Кавові напої та зерно"},
    {"name": "Напої", "notes": "Какао, чай, вода"},
    {"name": "Молочні продукти", "notes": "Молоко, вершки, альтернативне молоко"},
    {"name": "Сиропи та добавки", "notes": "Сиропи, цукор"},
    {"name": "Упаковка", "notes": "Стакани, кришки, мішалки"},
    {"name": "Десерти", "notes": "Торти, випічка"},
]


SAMPLE_ITEMS: list[dict] = [
    # Ingredients
    {
        "name": "Кава зернова (100% Арабіка)",
        "item_type": "ingredient",
        "category": "Кава",
        "unit": "g",
        "current_stock": 3000,
        "purchase_price": 0.028,
        "min_stock": 500,
        "notes": "1 kg bag",
    },
    {
        "name": "Молоко 2.5%",
        "item_type": "ingredient",
        "category": "Молочні продукти",
        "unit": "ml",
        "current_stock": 12000,
        "purchase_price": 0.0014,
        "min_stock": 2000,
        "notes": "1L carton",
    },
    {
        "name": "Молоко рослинне / безлактозне",
        "item_type": "ingredient",
        "category": "Молочні продукти",
        "unit": "ml",
        "current_stock": 3000,
        "purchase_price": 0.0032,
        "min_stock": 1000,
        "notes": "Oat / lactose-free",
    },
    {
        "name": "Вершки 10%",
        "item_type": "ingredient",
        "category": "Молочні продукти",
        "unit": "ml",
        "current_stock": 2000,
        "purchase_price": 0.0045,
        "min_stock": 500,
        "notes": "For Raf",
    },
    {
        "name": "Сироп (базовий)",
        "item_type": "ingredient",
        "category": "Сиропи та добавки",
        "unit": "ml",
        "current_stock": 1400,
        "purchase_price": 0.012,
        "min_stock": 300,
        "notes": "700ml bottle",
    },
    {
        "name": "Вода фільтрована",
        "item_type": "ingredient",
        "category": "Напої",
        "unit": "ml",
        "current_stock": 38000,
        "purchase_price": 0.00015,
        "min_stock": 5000,
        "notes": "19L jug",
    },
    {
        "name": "Какао-порошок",
        "item_type": "ingredient",
        "category": "Напої",
        "unit": "g",
        "current_stock": 1000,
        "purchase_price": 0.02,
        "min_stock": 200,
        "notes": "",
    },
    {
        "name": "Цукор (стік)",
        "item_type": "ingredient",
        "category": "Сиропи та добавки",
        "unit": "pcs",
        "current_stock": 400,
        "purchase_price": 0.02,
        "min_stock": 100,
        "notes": "",
    },
    # Consumables
    {
        "name": "Стакан 180 мл",
        "item_type": "consumable",
        "category": "Упаковка",
        "unit": "pcs",
        "current_stock": 250,
        "purchase_price": 0.06,
        "min_stock": 50,
        "notes": "Espresso / Americano",
    },
    {
        "name": "Стакан 250 мл",
        "item_type": "consumable",
        "category": "Упаковка",
        "unit": "pcs",
        "current_stock": 300,
        "purchase_price": 0.08,
        "min_stock": 60,
        "notes": "Cappuccino / Latte",
    },
    {
        "name": "Стакан 350 мл",
        "item_type": "consumable",
        "category": "Упаковка",
        "unit": "pcs",
        "current_stock": 200,
        "purchase_price": 0.10,
        "min_stock": 50,
        "notes": "Latte XL / Raf",
    },
    {
        "name": "Кришка до стакана",
        "item_type": "consumable",
        "category": "Упаковка",
        "unit": "pcs",
        "current_stock": 500,
        "purchase_price": 0.03,
        "min_stock": 100,
        "notes": "",
    },
    {
        "name": "Мішалка дерев'яна",
        "item_type": "consumable",
        "category": "Упаковка",
        "unit": "pcs",
        "current_stock": 600,
        "purchase_price": 0.01,
        "min_stock": 100,
        "notes": "",
    },
    # Utilities (non-stock cost)
    {
        "name": "Електроенергія (порція)",
        "item_type": "utility",
        "unit": "portion",
        "current_stock": 0,
        "purchase_price": 0.05,
        "min_stock": 0,
        "notes": "Machine + grinder per cup",
    },
    # Resale items
    {
        "name": "Меренговий рулет",
        "item_type": "resale",
        "category": "Десерти",
        "unit": "pcs",
        "current_stock": 12,
        "purchase_price": 1.60,
        "sale_price": 3.00,
        "min_stock": 3,
        "notes": "Dessert",
    },
    {
        "name": "Наполеон",
        "item_type": "resale",
        "category": "Десерти",
        "unit": "pcs",
        "current_stock": 10,
        "purchase_price": 1.30,
        "sale_price": 2.40,
        "min_stock": 3,
        "notes": "Dessert",
    },
    {
        "name": "Трубочка Mini",
        "item_type": "resale",
        "category": "Десерти",
        "unit": "pcs",
        "current_stock": 18,
        "purchase_price": 0.55,
        "sale_price": 1.10,
        "min_stock": 5,
        "notes": "Pastry",
    },
    {
        "name": "Вода Бонаква газована",
        "item_type": "resale",
        "category": "Напої",
        "unit": "pcs",
        "current_stock": 24,
        "purchase_price": 0.40,
        "sale_price": 0.85,
        "min_stock": 6,
        "notes": "0.5L bottle",
    },
]

SAMPLE_RECIPES: list[dict] = [
    {
        "name": "Еспресо",
        "category": "Кава",
        "sale_price": 1.20,
        "ingredients": [
            ("Кава зернова (100% Арабіка)", 9),
            ("Вода фільтрована", 40),
            ("Стакан 180 мл", 1),
            ("Мішалка дерев'яна", 1),
            ("Електроенергія (порція)", 1),
        ],
    },
    {
        "name": "Американо",
        "category": "Кава",
        "sale_price": 1.35,
        "ingredients": [
            ("Кава зернова (100% Арабіка)", 10),
            ("Вода фільтрована", 150),
            ("Стакан 180 мл", 1),
            ("Кришка до стакана", 1),
            ("Мішалка дерев'яна", 1),
            ("Електроенергія (порція)", 1),
        ],
    },
    {
        "name": "Американо з молоком",
        "category": "Кава",
        "sale_price": 1.50,
        "ingredients": [
            ("Кава зернова (100% Арабіка)", 10),
            ("Вода фільтрована", 120),
            ("Молоко 2.5%", 60),
            ("Стакан 250 мл", 1),
            ("Кришка до стакана", 1),
            ("Мішалка дерев'яна", 1),
            ("Електроенергія (порція)", 1),
        ],
    },
    {
        "name": "Капучино",
        "category": "Кава",
        "sale_price": 1.80,
        "ingredients": [
            ("Кава зернова (100% Арабіка)", 14),
            ("Вода фільтрована", 40),
            ("Молоко 2.5%", 170),
            ("Стакан 250 мл", 1),
            ("Кришка до стакана", 1),
            ("Мішалка дерев'яна", 1),
            ("Електроенергія (порція)", 1),
        ],
    },
    {
        "name": "Латте",
        "category": "Кава",
        "sale_price": 1.80,
        "ingredients": [
            ("Кава зернова (100% Арабіка)", 14),
            ("Вода фільтрована", 40),
            ("Молоко 2.5%", 200),
            ("Стакан 250 мл", 1),
            ("Кришка до стакана", 1),
            ("Мішалка дерев'яна", 1),
            ("Електроенергія (порція)", 1),
        ],
    },
    {
        "name": "Латте XL",
        "category": "Кава",
        "sale_price": 2.20,
        "ingredients": [
            ("Кава зернова (100% Арабіка)", 18),
            ("Вода фільтрована", 50),
            ("Молоко 2.5%", 280),
            ("Стакан 350 мл", 1),
            ("Кришка до стакана", 1),
            ("Мішалка дерев'яна", 1),
            ("Електроенергія (порція)", 1),
        ],
    },
    {
        "name": "Раф",
        "category": "Кава",
        "sale_price": 2.10,
        "ingredients": [
            ("Кава зернова (100% Арабіка)", 14),
            ("Вода фільтрована", 40),
            ("Вершки 10%", 150),
            ("Сироп (базовий)", 20),
            ("Стакан 350 мл", 1),
            ("Кришка до стакана", 1),
            ("Мішалка дерев'яна", 1),
            ("Електроенергія (порція)", 1),
        ],
    },
    {
        "name": "Какао",
        "category": "Напої",
        "sale_price": 1.50,
        "ingredients": [
            ("Какао-порошок", 20),
            ("Молоко 2.5%", 220),
            ("Стакан 250 мл", 1),
            ("Кришка до стакана", 1),
            ("Мішалка дерев'яна", 1),
            ("Електроенергія (порція)", 1),
        ],
    },
]


def seed_database(db_path: Path | None = None, reset: bool = False) -> dict[str, int]:
    target = db_path or get_db_path()
    if reset:
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{target}{suffix}")
            if p.exists():
                p.unlink()

    init_db(target)
    with db_session(target) as conn:
        existing_items = conn.execute("SELECT COUNT(*) AS cnt FROM items").fetchone()["cnt"]
        existing_recipes = conn.execute("SELECT COUNT(*) AS cnt FROM recipes").fetchone()["cnt"]
        if existing_items > 0 or existing_recipes > 0:
            raise RuntimeError("Database already contains data. Run with --reset to wipe and re-seed.")

        cat_name_to_id: dict[str, int] = {}
        for cat_data in SAMPLE_CATEGORIES:
            created_cat = create_category(conn, CategoryCreate(**cat_data))
            cat_name_to_id[created_cat.name] = created_cat.id

        name_to_id: dict[str, int] = {}
        for item_data in SAMPLE_ITEMS:
            payload = dict(item_data)
            cat_name = payload.pop("category", None)
            if cat_name and cat_name in cat_name_to_id:
                payload["category_id"] = cat_name_to_id[cat_name]
            created = create_item(conn, ItemCreate(**payload))
            name_to_id[created.name] = created.id

        recipes_created = 0
        for rec in SAMPLE_RECIPES:
            ingredients = [
                RecipeIngredientInput(item_id=name_to_id[ing_name], quantity=qty)
                for ing_name, qty in rec["ingredients"]
            ]
            create_recipe(
                conn,
                RecipeCreate(
                    name=rec["name"],
                    category_id=cat_name_to_id.get(rec["category"]),
                    sale_price=rec["sale_price"],
                    ingredients=ingredients,
                ),
            )
            recipes_created += 1

    return {
        "categories_created": len(cat_name_to_id),
        "items_created": len(name_to_id),
        "recipes_created": recipes_created,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Populate ShopMonitor DB with sample coffee shop data.")
    parser.add_argument("--reset", action="store_true", help="Delete existing database file before seeding.")
    args = parser.parse_args()

    try:
        result = seed_database(reset=args.reset)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Seeded {result['items_created']} items and {result['recipes_created']} recipes into {get_db_path()}")


if __name__ == "__main__":
    main()
