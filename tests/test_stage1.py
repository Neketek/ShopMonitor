from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_shopmonitor.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    app = create_app()
    with TestClient(app) as tc:
        yield tc


def test_health_and_frontend(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    home = client.get("/")
    assert home.status_code == 200
    assert "ShopMonitor" in home.text


def test_settings_currency_configurable(client: TestClient) -> None:
    res = client.get("/api/settings")
    assert res.status_code == 200
    data = res.json()
    assert data["currency_symbol"] == "$"
    assert data["currency_name"] == "USD"
    assert data["currency_position"] == "prefix"

    upd = client.patch(
        "/api/settings",
        json={
            "currency_symbol": "₴",
            "currency_name": "UAH",
            "currency_position": "suffix",
            "shop_name": "My Cafe",
        },
    )
    assert upd.status_code == 200
    updated = upd.json()
    assert updated["currency_symbol"] == "₴"
    assert updated["currency_name"] == "UAH"
    assert updated["currency_position"] == "suffix"
    assert updated["shop_name"] == "My Cafe"


def test_items_recipes_latest_purchase_price_and_reversal(client: TestClient) -> None:
    # Create ingredient, consumable, resale, utility
    beans = client.post(
        "/api/items",
        json={
            "name": "Coffee Beans",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 1000,
            "purchase_price": 0.02,
            "min_stock": 200,
        },
    ).json()
    milk = client.post(
        "/api/items",
        json={
            "name": "Milk",
            "item_type": "ingredient",
            "unit": "ml",
            "current_stock": 2000,
            "purchase_price": 0.001,
        },
    ).json()
    cup_m = client.post(
        "/api/items",
        json={
            "name": "Cup 250ml",
            "item_type": "consumable",
            "unit": "pcs",
            "current_stock": 100,
            "purchase_price": 0.10,
        },
    ).json()
    power = client.post(
        "/api/items",
        json={
            "name": "Electricity",
            "item_type": "utility",
            "unit": "portion",
            "current_stock": 999,  # ignored for utility
            "purchase_price": 0.05,
        },
    ).json()

    assert power["track_stock"] is False
    assert power["current_stock"] == 0.0

    # Duplicate name rejected
    dup = client.post(
        "/api/items",
        json={"name": "coffee beans", "item_type": "ingredient", "unit": "g"},
    )
    assert dup.status_code == 409

    # Create Latte and Latte XL as separate recipes
    cat_coffee = client.post("/api/categories", json={"name": "Coffee"}).json()
    latte = client.post(
        "/api/recipes",
        json={
            "name": "Latte",
            "category_id": cat_coffee["id"],
            "sale_price": 2.00,
            "ingredients": [
                {"item_id": beans["id"], "quantity": 15},  # 0.30
                {"item_id": milk["id"], "quantity": 200},  # 0.20
                {"item_id": cup_m["id"], "quantity": 1},  # 0.10
                {"item_id": power["id"], "quantity": 1},  # 0.05
            ],
        },
    ).json()
    assert latte["category_name"] == "Coffee"
    assert latte["cost_price"] == pytest.approx(0.65, abs=1e-4)
    assert latte["margin"] == pytest.approx(1.35, abs=1e-4)
    assert latte["margin_percent"] == pytest.approx(67.5, abs=0.1)

    latte_xl = client.post(
        "/api/recipes",
        json={
            "name": "Latte XL",
            "category_id": cat_coffee["id"],
            "sale_price": 2.50,
            "ingredients": [
                {"item_id": beans["id"], "quantity": 20},  # 0.40
                {"item_id": milk["id"], "quantity": 300},  # 0.30
                {"item_id": cup_m["id"], "quantity": 1},  # 0.10
                {"item_id": power["id"], "quantity": 1},  # 0.05
            ],
        },
    ).json()
    assert latte_xl["cost_price"] == pytest.approx(0.85, abs=1e-4)

    # Cannot receive physical stock for utility item
    bad_rcv = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": power["id"], "quantity": 10, "total_cost": 1.0}]},
    )
    assert bad_rcv.status_code == 400

    # Receive new coffee beans at higher price: 1000g for $40 => $0.04/g (latest purchase rule)
    rcv = client.post(
        "/api/stock/receipts",
        json={
            "note": "Roastery delivery #1",
            "lines": [
                {"item_id": beans["id"], "quantity": 1000, "total_cost": 40.0},
            ],
        },
    )
    assert rcv.status_code == 201
    movement = rcv.json()[0]
    assert movement["unit_cost"] == pytest.approx(0.04, abs=1e-6)

    # Stock increased from 1000 -> 2000 and purchase_price updated to 0.04
    beans_after = client.get(f"/api/items/{beans['id']}").json()
    assert beans_after["current_stock"] == pytest.approx(2000.0)
    assert beans_after["purchase_price"] == pytest.approx(0.04)

    # Recipe cost updated automatically! Latte beans: 15 * 0.04 = 0.60 (+0.30) => 0.95
    latte_after = client.get(f"/api/recipes/{latte['id']}").json()
    assert latte_after["cost_price"] == pytest.approx(0.95, abs=1e-4)
    assert latte_after["margin"] == pytest.approx(1.05, abs=1e-4)

    # Item used in recipe cannot be hard-deleted
    del_used = client.delete(f"/api/items/{beans['id']}")
    assert del_used.status_code == 409

    # Reverse the receipt: stock goes back to 1000, purchase_price restored to 0.02
    rev = client.post(f"/api/stock/movements/{movement['id']}/reverse")
    assert rev.status_code == 200
    assert rev.json()["quantity_delta"] == pytest.approx(-1000.0)

    beans_restored = client.get(f"/api/items/{beans['id']}").json()
    assert beans_restored["current_stock"] == pytest.approx(1000.0)
    assert beans_restored["purchase_price"] == pytest.approx(0.02)

    # Double reversal blocked
    rev2 = client.post(f"/api/stock/movements/{movement['id']}/reverse")
    assert rev2.status_code == 409


def test_seed_script_and_backup(client: TestClient) -> None:
    from scripts.seed_demo import seed_database

    seeded = seed_database(db_path=settings.db_path)
    assert seeded["items_created"] > 10
    assert seeded["recipes_created"] >= 8

    # Seeding again into non-empty DB rejected without --reset
    with pytest.raises(RuntimeError):
        seed_database(db_path=settings.db_path)

    # Dashboard reflects seeded data
    dash = client.get("/api/dashboard").json()
    assert dash["total_items"] > 10
    assert dash["total_recipes"] >= 8
    assert dash["total_inventory_value"] > 0

    # Backup returns a real SQLite binary file
    bkp = client.get("/api/settings/backup")
    assert bkp.status_code == 200
    assert bkp.content.startswith(b"SQLite format 3\x00")


def test_shared_categories_crud_assign_rename_and_delete(client: TestClient) -> None:
    cat = client.post(
        "/api/categories",
        json={"name": "Desserts", "notes": "Cakes & pastries"},
    )
    assert cat.status_code == 201
    cat_id = cat.json()["id"]

    # Case-insensitive duplicate rejected
    assert client.post("/api/categories", json={"name": "desserts"}).status_code == 409

    # Assign shared category to both an Item (as subcategory) and a Recipe
    item = client.post(
        "/api/items",
        json={
            "name": "Napoleon",
            "item_type": "resale",
            "category_id": cat_id,
            "unit": "pcs",
            "purchase_price": 1.0,
            "sale_price": 2.5,
        },
    ).json()
    recipe = client.post(
        "/api/recipes",
        json={
            "name": "Affogato",
            "category_id": cat_id,
            "sale_price": 3.0,
            "ingredients": [],
        },
    ).json()

    assert item["category_id"] == cat_id
    assert item["category_name"] == "Desserts"
    assert recipe["category_id"] == cat_id
    assert recipe["category_name"] == "Desserts"

    # Usage counts reflect both item and recipe
    cats = client.get("/api/categories").json()
    assert cats[0]["items_count"] == 1
    assert cats[0]["recipes_count"] == 1

    # Filter items and recipes by category_id
    assert len(client.get("/api/items", params={"category_id": cat_id}).json()) == 1
    assert len(client.get("/api/recipes", params={"category_id": cat_id}).json()) == 1

    # Renaming category updates item & recipe category_name dynamically
    upd = client.patch(f"/api/categories/{cat_id}", json={"name": "Sweets"})
    assert upd.status_code == 200
    assert client.get(f"/api/items/{item['id']}").json()["category_name"] == "Sweets"
    assert client.get(f"/api/recipes/{recipe['id']}").json()["category_name"] == "Sweets"

    # Deleting category unassigns it cleanly (ON DELETE SET NULL) without deleting item/recipe
    assert client.delete(f"/api/categories/{cat_id}").status_code == 204
    item_after = client.get(f"/api/items/{item['id']}").json()
    rec_after = client.get(f"/api/recipes/{recipe['id']}").json()
    assert item_after["category_id"] is None
    assert item_after["category_name"] == ""
    assert rec_after["category_id"] is None
    assert rec_after["category_name"] == ""


def test_recipe_rejects_unset_zero_and_negative_ingredient_quantities(client: TestClient) -> None:
    beans = client.post(
        "/api/items",
        json={"name": "Test Beans", "item_type": "ingredient", "unit": "g", "purchase_price": 0.02},
    ).json()

    for bad_ing in (
        {"item_id": beans["id"]},
        {"item_id": beans["id"], "quantity": None},
        {"item_id": beans["id"], "quantity": 0},
        {"item_id": beans["id"], "quantity": -5},
    ):
        res = client.post(
            "/api/recipes",
            json={"name": "Bad Recipe", "sale_price": 2.0, "ingredients": [bad_ing]},
        )
        assert res.status_code == 422


def test_empty_placeholder_recipe_lifecycle_and_sales(client: TestClient) -> None:
    # Create empty recipe (0 components) by omitting ingredients or passing []
    r1 = client.post("/api/recipes", json={"name": "Future Matcha", "sale_price": 4.5})
    assert r1.status_code == 201
    rec = r1.json()
    assert rec["ingredients"] == []
    assert rec["cost_price"] == 0.0
    assert rec["margin"] == 4.5
    assert rec["margin_percent"] == 100.0

    # Edit metadata without touching ingredients -> remains empty
    upd_meta = client.patch(f"/api/recipes/{rec['id']}", json={"notes": "TBD seasonal drink", "sale_price": 5.0})
    assert upd_meta.status_code == 200
    assert upd_meta.json()["ingredients"] == []
    assert upd_meta.json()["sale_price"] == 5.0

    # Recording and reversing a sale against a 0-component recipe works cleanly
    sale = client.post(
        "/api/sales",
        json={
            "source": "manual",
            "lines": [
                {
                    "pos_name": "Future Matcha",
                    "quantity": 2,
                    "unit_price": 5.0,
                    "target_type": "recipe",
                    "target_id": rec["id"],
                }
            ],
        },
    )
    assert sale.status_code == 201
    sale_data = sale.json()
    assert sale_data["total_revenue"] == 10.0
    assert sale_data["total_cogs"] == 0.0
    rev = client.post(f"/api/sales/{sale_data['id']}/reverse")
    assert rev.status_code == 200
    assert rev.json()["is_reversed"] is True

    # Populate components later, then clear back to empty []
    milk = client.post(
        "/api/items",
        json={"name": "Oat Milk", "item_type": "ingredient", "unit": "ml", "purchase_price": 0.01},
    ).json()
    filled = client.patch(
        f"/api/recipes/{rec['id']}",
        json={"ingredients": [{"item_id": milk["id"], "quantity": 200}]},
    )
    assert filled.status_code == 200
    assert filled.json()["cost_price"] == 2.0

    cleared = client.patch(f"/api/recipes/{rec['id']}", json={"ingredients": []})
    assert cleared.status_code == 200
    assert cleared.json()["ingredients"] == []
    assert cleared.json()["cost_price"] == 0.0


def test_shop_logo_upload_serve_validation_and_delete(client: TestClient) -> None:
    # Initially no logo
    s0 = client.get("/api/settings").json()
    assert s0["has_logo"] is False
    assert s0["logo_url"] is None
    assert client.get("/api/settings/logo").status_code == 404

    # Reject empty and unsupported formats (e.g. SVG / plain text)
    assert client.post("/api/settings/logo", files={"file": ("empty.png", b"", "image/png")}).status_code == 400
    assert (
        client.post(
            "/api/settings/logo",
            files={"file": ("xss.svg", b"<svg onload=alert(1)></svg>", "image/svg+xml")},
        ).status_code
        == 400
    )

    # Upload valid minimal 1x1 PNG image
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
        b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    up = client.post(
        "/api/settings/logo",
        files={"file": ("logo.png", png_bytes, "image/png")},
    )
    assert up.status_code == 200
    up_data = up.json()
    assert up_data["has_logo"] is True
    assert up_data["logo_url"] is not None
    assert up_data["logo_url"].startswith("/api/settings/logo?v=")

    # Serve uploaded logo bytes with validated Content-Type
    fetched = client.get("/api/settings/logo")
    assert fetched.status_code == 200
    assert fetched.headers["content-type"].startswith("image/png")
    assert fetched.content == png_bytes

    # Delete / reset logo
    deleted = client.delete("/api/settings/logo")
    assert deleted.status_code == 200
    assert deleted.json()["has_logo"] is False
    assert deleted.json()["logo_url"] is None
    assert client.get("/api/settings/logo").status_code == 404
