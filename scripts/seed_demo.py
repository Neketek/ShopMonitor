"""Standalone script to populate the SQLite database with sample coffee shop data.

Usage:
    .venv\\Scripts\\python.exe scripts/seed_demo.py
    .venv\\Scripts\\python.exe scripts/seed_demo.py --packages-only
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
from app.schemas import CategoryCreate, ItemCreate, ItemPackageCreate, RecipeCreate, RecipeIngredientInput
from app.services.categories import create_category
from app.services.items import create_item
from app.services.packages import create_package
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

SAMPLE_PACKAGES: list[dict] = [
    {
        "item": "Кава зернова (100% Арабіка)",
        "name": "Пачка 1 кг",
        "quantity_in_base": 1000,
        "notes": "Основний мішок",
    },
    {
        "item": "Кава зернова (100% Арабіка)",
        "name": "Пачка 250 г",
        "quantity_in_base": 250,
        "notes": "Мала пачка",
    },
    {
        "item": "Молоко 2.5%",
        "name": "Картон 1 л",
        "quantity_in_base": 1000,
        "notes": "Тетрапак 1 л",
    },
    {
        "item": "Молоко 2.5%",
        "name": "Картон 0.9 л",
        "quantity_in_base": 900,
        "notes": "Пляшка/картон 900 мл",
    },
    {
        "item": "Молоко 2.5%",
        "name": "Ящик 12×1 л",
        "quantity_in_base": 12000,
        "notes": "Оптовий ящик",
    },
    {
        "item": "Молоко рослинне / безлактозне",
        "name": "Картон 1 л",
        "quantity_in_base": 1000,
        "notes": "Barista 1 л",
    },
    {
        "item": "Вершки 10%",
        "name": "Картон 500 мл",
        "quantity_in_base": 500,
        "notes": "",
    },
    {
        "item": "Вершки 10%",
        "name": "Картон 1 л",
        "quantity_in_base": 1000,
        "notes": "",
    },
    {
        "item": "Сироп (базовий)",
        "name": "Пляшка 700 мл",
        "quantity_in_base": 700,
        "notes": "",
    },
    {
        "item": "Сироп (базовий)",
        "name": "Пляшка 1 л",
        "quantity_in_base": 1000,
        "notes": "",
    },
    {
        "item": "Вода фільтрована",
        "name": "Бутель 19 л",
        "quantity_in_base": 19000,
        "notes": "",
    },
    {
        "item": "Стакан 180 мл",
        "name": "Рукав 50 шт",
        "quantity_in_base": 50,
        "notes": "",
    },
    {
        "item": "Стакан 250 мл",
        "name": "Рукав 50 шт",
        "quantity_in_base": 50,
        "notes": "",
    },
    {
        "item": "Стакан 350 мл",
        "name": "Рукав 50 шт",
        "quantity_in_base": 50,
        "notes": "",
    },
    {
        "item": "Кришка до стакана",
        "name": "Рукав 100 шт",
        "quantity_in_base": 100,
        "notes": "",
    },
    {
        "item": "Трубочка Mini",
        "name": "Коробка 12 шт",
        "quantity_in_base": 12,
        "notes": "Поставка коробками",
    },
    {
        "item": "Меренговий рулет",
        "name": "Коробка 6 шт",
        "quantity_in_base": 6,
        "notes": "",
    },
    {
        "item": "Вода Бонаква газована",
        "name": "Упаковка 6 шт",
        "quantity_in_base": 6,
        "notes": "",
    },
    {
        "item": "Вода Бонаква газована",
        "name": "Упаковка 12 шт",
        "quantity_in_base": 12,
        "notes": "",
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


def seed_packages(db_path: Path | None = None) -> int:
    """Non-destructively add missing sample packages for matching items in an existing DB."""
    target = db_path or get_db_path()
    init_db(target)
    created_count = 0
    with db_session(target, write=True) as conn:
        items_by_name = {
            r["name"]: int(r["id"]) for r in conn.execute("SELECT id, name FROM items WHERE track_stock = 1").fetchall()
        }
        existing_pairs = {
            (int(r["item_id"]), r["name"].lower())
            for r in conn.execute("SELECT item_id, name FROM item_packages").fetchall()
        }
        for pkg in SAMPLE_PACKAGES:
            item_id = items_by_name.get(pkg["item"])
            if item_id is None:
                continue
            if (item_id, pkg["name"].lower()) in existing_pairs:
                continue
            create_package(
                conn,
                ItemPackageCreate(
                    item_id=item_id,
                    name=pkg["name"],
                    quantity_in_base=pkg["quantity_in_base"],
                    notes=pkg.get("notes", ""),
                ),
            )
            existing_pairs.add((item_id, pkg["name"].lower()))
            created_count += 1
    return created_count


def seed_database(db_path: Path | None = None, reset: bool = False) -> dict[str, int]:
    target = db_path or get_db_path()
    if reset:
        # Unlink the main .db file FIRST so a lock error never wipes -wal before failing,
        # then remove WAL/SHM/rollback-journal sidecars.
        for suffix in ("", "-wal", "-shm", "-journal"):
            p = Path(f"{target}{suffix}")
            if p.exists():
                try:
                    p.unlink()
                except PermissionError as exc:
                    raise RuntimeError(
                        f"Cannot reset database because '{p.name}' is in use. Stop ShopMonitor first and retry."
                    ) from exc

    init_db(target)
    with db_session(target, write=True) as conn:
        existing_items = conn.execute("SELECT COUNT(*) AS cnt FROM items").fetchone()["cnt"]
        existing_recipes = conn.execute("SELECT COUNT(*) AS cnt FROM recipes").fetchone()["cnt"]
        existing_cats = conn.execute("SELECT COUNT(*) AS cnt FROM categories").fetchone()["cnt"]
        existing_sups = conn.execute("SELECT COUNT(*) AS cnt FROM suppliers").fetchone()["cnt"]
        if existing_items > 0 or existing_recipes > 0 or existing_cats > 0 or existing_sups > 0:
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

        packages_created = 0
        for pkg in SAMPLE_PACKAGES:
            item_id = name_to_id.get(pkg["item"])
            if item_id is not None:
                create_package(
                    conn,
                    ItemPackageCreate(
                        item_id=item_id,
                        name=pkg["name"],
                        quantity_in_base=pkg["quantity_in_base"],
                        notes=pkg.get("notes", ""),
                    ),
                )
                packages_created += 1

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
        "packages_created": packages_created,
        "recipes_created": recipes_created,
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Populate ShopMonitor DB with sample coffee shop data.")
    parser.add_argument("--reset", action="store_true", help="Delete existing database file before seeding.")
    parser.add_argument(
        "--packages-only",
        action="store_true",
        help="Non-destructively add sample packages for matching items in an existing database.",
    )
    args = parser.parse_args()

    try:
        if args.packages_only:
            count = seed_packages()
            print(f"Seeded {count} package(s) into {get_db_path()}")
            return
        result = seed_database(reset=args.reset)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    print(
        f"Seeded {result['items_created']} items, {result['packages_created']} packages, "
        f"and {result['recipes_created']} recipes into {get_db_path()}"
    )


if __name__ == "__main__":
    main()
