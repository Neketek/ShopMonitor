from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_packages.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def test_packages_crud_multi_pack_receiving_writeoffs_and_stocktake(client: TestClient) -> None:
    # 1. Create base items: Coffee (g), Milk (ml), Sandwich (pcs), Electricity (utility)
    coffee = client.post(
        "/api/items",
        json={"name": "Coffee Beans", "item_type": "ingredient", "unit": "g", "purchase_price": 0.02},
    ).json()
    milk = client.post(
        "/api/items",
        json={"name": "Milk", "item_type": "ingredient", "unit": "ml", "purchase_price": 0.001},
    ).json()
    sandwich = client.post(
        "/api/items",
        json={"name": "Club Sandwich", "item_type": "resale", "unit": "pcs", "purchase_price": 2.0, "sale_price": 4.5},
    ).json()
    utility = client.post(
        "/api/items",
        json={"name": "Electricity", "item_type": "utility", "unit": "portion", "purchase_price": 0.1},
    ).json()

    # Utility items cannot have packages
    r_util = client.post(
        "/api/packages",
        json={"item_id": utility["id"], "name": "Pack", "quantity_in_base": 10},
    )
    assert r_util.status_code == 400

    # 2. Attach multiple packages to Coffee, Milk, Sandwich
    bag_1kg = client.post(
        "/api/packages",
        json={"item_id": coffee["id"], "name": "1kg Bag", "quantity_in_base": 1000, "notes": "Roaster A"},
    )
    assert bag_1kg.status_code == 201
    bag_1kg = bag_1kg.json()

    bag_250g = client.post(
        "/api/packages",
        json={"item_id": coffee["id"], "name": "250g Bag", "quantity_in_base": 250},
    ).json()

    milk_1l = client.post(
        "/api/packages",
        json={"item_id": milk["id"], "name": "1L Carton", "quantity_in_base": 1000},
    ).json()
    box_12 = client.post(
        "/api/packages",
        json={"item_id": sandwich["id"], "name": "Box 12", "quantity_in_base": 12},
    ).json()

    # Duplicate package name on same item rejected (409), same name on another item allowed
    dup = client.post(
        "/api/packages",
        json={"item_id": coffee["id"], "name": "1kg bag", "quantity_in_base": 1000},
    )
    assert dup.status_code == 409

    # Update package works
    upd = client.put(
        f"/api/packages/{bag_1kg['id']}",
        json={"notes": "Updated supplier"},
    )
    assert upd.status_code == 200
    assert upd.json()["notes"] == "Updated supplier"

    # Paged listing + search + filter work
    paged = client.get(
        "/api/packages/paged",
        params={"page": 1, "page_size": 10, "sort_by": "quantity_in_base", "sort_dir": "desc"},
    ).json()
    assert paged["total"] == 4
    assert paged["items"][0]["quantity_in_base"] == 1000

    # Embedded packages appear on /api/items
    coffee_fetched = client.get(f"/api/items/{coffee['id']}").json()
    assert len(coffee_fetched["packages"]) == 2

    # 3. Receive stock using multiple packages + base units in one batch
    # - 2 x 1kg Bag of Coffee @ $20 per pack (= 2000 g, total $40 -> $0.02/g)
    # - 2 x 250g Bag of Coffee for total $15 (= 500 g -> $0.03/g latest price!)
    # - 500 g loose Coffee @ $0.025/g (= 500 g -> total coffee = 3000 g)
    # - 10 x 1L Carton of Milk for total $12 (= 10000 ml -> $0.0012/ml)
    # - 2 x Box 12 of Sandwiches @ $24 per box (= 24 pcs -> $2.00/pc)
    rcv = client.post(
        "/api/stock/receipts",
        json={
            "note": "Mixed pack delivery",
            "lines": [
                {"item_id": coffee["id"], "package_id": bag_1kg["id"], "quantity": 2, "unit_cost": 20.0},
                {"item_id": coffee["id"], "package_id": bag_250g["id"], "quantity": 2, "total_cost": 15.0},
                {"item_id": coffee["id"], "quantity": 500, "unit_cost": 0.025},
                {"item_id": milk["id"], "package_id": milk_1l["id"], "quantity": 10, "total_cost": 12.0},
                {"item_id": sandwich["id"], "package_id": box_12["id"], "quantity": 2, "unit_cost": 24.0},
            ],
        },
    )
    assert rcv.status_code == 201
    movements = rcv.json()
    assert movements[0]["quantity_delta"] == 2000.0
    assert movements[0]["unit_cost"] == pytest.approx(0.02)
    assert movements[0]["total_cost"] == pytest.approx(40.0)
    assert movements[0]["package_name_snapshot"] == "1kg Bag"
    assert movements[0]["package_quantity"] == 2.0

    assert movements[3]["quantity_delta"] == 10000.0
    assert movements[3]["unit_cost"] == pytest.approx(0.0012)
    assert movements[3]["package_name_snapshot"] == "1L Carton"

    assert client.get(f"/api/items/{coffee['id']}").json()["current_stock"] == pytest.approx(3000.0)
    assert client.get(f"/api/items/{milk['id']}").json()["current_stock"] == pytest.approx(10000.0)
    assert client.get(f"/api/items/{sandwich['id']}").json()["current_stock"] == pytest.approx(24.0)

    # Cross-item package mismatch rejected
    bad_pkg = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": milk["id"], "package_id": bag_1kg["id"], "quantity": 1}]},
    )
    assert bad_pkg.status_code == 400

    # 4. Write-off by package (1 Box of 12 Sandwiches = -12 pcs) and reverse it
    wo = client.post(
        "/api/stock/writeoffs",
        json={"lines": [{"item_id": sandwich["id"], "package_id": box_12["id"], "quantity": 1, "reason": "Expired"}]},
    )
    assert wo.status_code == 201
    wo_mov = wo.json()[0]
    assert wo_mov["quantity_delta"] == -12.0
    assert wo_mov["package_name_snapshot"] == "Box 12"
    assert client.get(f"/api/items/{sandwich['id']}").json()["current_stock"] == pytest.approx(12.0)

    rev = client.post(f"/api/stock/movements/{wo_mov['id']}/reverse")
    assert rev.status_code == 200
    assert client.get(f"/api/items/{sandwich['id']}").json()["current_stock"] == pytest.approx(24.0)

    # 5. Stocktake mixing multiple packs + loose base units:
    # - Coffee expected 3000 g -> count 2 x 1kg Bag + 1 x 250g Bag + 150 g = 2400 g (diff -600 g)
    # - Milk expected 10000 ml -> count 8 x 1L Carton + 400 ml = 8400 ml (diff -1600 ml)
    # - Sandwich expected 24 pcs -> raw base count 22 pcs (diff -2 pcs)
    st = client.post(
        "/api/inventory/stocktakes",
        json={
            "note": "End-of-week pack count",
            "lines": [
                {
                    "item_id": coffee["id"],
                    "package_counts": [
                        {"package_id": bag_1kg["id"], "quantity": 2},
                        {"package_id": bag_250g["id"], "quantity": 1},
                    ],
                    "loose_qty": 150,
                },
                {
                    "item_id": milk["id"],
                    "package_counts": [{"package_id": milk_1l["id"], "quantity": 8}],
                    "loose_qty": 400,
                },
                {
                    "item_id": sandwich["id"],
                    "actual_qty": 22,
                },
            ],
        },
    )
    assert st.status_code == 201
    st_data = st.json()
    by_item = {ln["item_id"]: ln for ln in st_data["lines"]}
    assert by_item[coffee["id"]]["actual_qty"] == pytest.approx(2400.0)
    assert by_item[coffee["id"]]["diff_qty"] == pytest.approx(-600.0)
    assert len(by_item[coffee["id"]]["package_counts"]) == 2
    assert by_item[coffee["id"]]["loose_qty"] == pytest.approx(150.0)

    assert by_item[milk["id"]]["actual_qty"] == pytest.approx(8400.0)
    assert by_item[milk["id"]]["diff_qty"] == pytest.approx(-1600.0)
    assert by_item[sandwich["id"]]["actual_qty"] == pytest.approx(22.0)

    # Verify updated item base stocks
    coffee_after = client.get(f"/api/items/{coffee['id']}").json()
    milk_after = client.get(f"/api/items/{milk['id']}").json()
    sandwich_after = client.get(f"/api/items/{sandwich['id']}").json()
    assert coffee_after["current_stock"] == pytest.approx(2400.0)
    assert milk_after["current_stock"] == pytest.approx(8400.0)
    assert sandwich_after["current_stock"] == pytest.approx(22.0)
    assert "current_packs" not in coffee_after["packages"][0]

    # Reversing stocktake restores canonical base stock cleanly
    rev_st = client.post(f"/api/inventory/stocktakes/{st_data['id']}/reverse")
    assert rev_st.status_code == 200
    assert client.get(f"/api/items/{coffee['id']}").json()["current_stock"] == pytest.approx(3000.0)
    assert client.get(f"/api/items/{milk['id']}").json()["current_stock"] == pytest.approx(10000.0)
    assert client.get(f"/api/items/{sandwich['id']}").json()["current_stock"] == pytest.approx(24.0)

    # POS recipe sale deducts canonical base stock directly (no guesswork on packages)
    latte = client.post(
        "/api/recipes",
        json={
            "name": "Latte",
            "sale_price": 2.0,
            "ingredients": [{"item_id": milk["id"], "quantity": 200}],
        },
    ).json()
    sale = client.post(
        "/api/sales",
        json={
            "source": "manual",
            "lines": [
                {
                    "pos_name": "Latte",
                    "quantity": 3,
                    "unit_price": 2.0,
                    "target_type": "recipe",
                    "target_id": latte["id"],
                }
            ],
        },
    )
    assert sale.status_code == 201
    assert client.get(f"/api/items/{milk['id']}").json()["current_stock"] == pytest.approx(9400.0)

    # 6. Deleting a package preserves movement history snapshot (ON DELETE SET NULL)
    del_res = client.delete(f"/api/packages/{milk_1l['id']}")
    assert del_res.status_code == 204
    milk_movs = client.get("/api/stock/movements", params={"item_id": milk["id"]}).json()
    receipt_mov = next(m for m in milk_movs if m["movement_type"] == "receipt")
    assert receipt_mov["package_id"] is None
    assert receipt_mov["package_name_snapshot"] == "1L Carton"
    assert receipt_mov["package_quantity"] == 10.0
