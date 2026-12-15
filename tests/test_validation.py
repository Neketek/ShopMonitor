from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_validation.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    app = create_app()
    with TestClient(app) as tc:
        yield tc


def test_rejects_nan_infinity_and_blank_strings(client: TestClient) -> None:
    # Blank strings rejected across settings, categories, items, recipes
    assert client.patch("/api/settings", json={"currency_symbol": "   "}).status_code == 422
    assert client.patch("/api/settings", json={"shop_name": "   "}).status_code == 422
    assert client.post("/api/categories", json={"name": "   "}).status_code == 422
    assert (
        client.post(
            "/api/items",
            json={"name": "   ", "item_type": "ingredient", "unit": "g"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/items",
            json={"name": "Beans", "item_type": "ingredient", "unit": "  "},
        ).status_code
        == 422
    )

    # NaN / Infinity rejected (raw JSON payload)
    for bad_num in ("NaN", "Infinity", "-Infinity"):
        res = client.post(
            "/api/items",
            content=f'{{"name":"X","item_type":"ingredient","unit":"g","purchase_price":{bad_num}}}',
            headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 422

    # Negative initial stock rejected
    assert (
        client.post(
            "/api/items",
            json={
                "name": "Negative Item",
                "item_type": "ingredient",
                "unit": "g",
                "current_stock": -10,
            },
        ).status_code
        == 422
    )


def test_rejects_invalid_dates_and_inverted_ranges(client: TestClient) -> None:
    # Impossible calendar dates rejected
    assert (
        client.post(
            "/api/finances/revenues",
            json={"revenue_date": "2026-02-31", "cash_amount": 10},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/finances/expenses",
            json={
                "expense_date": "2026-13-01",
                "category": "recurring",
                "title": "Rent",
                "amount": 100,
            },
        ).status_code
        == 422
    )

    # Zero / negative operating expense amount rejected
    assert (
        client.post(
            "/api/finances/expenses",
            json={
                "expense_date": "2026-05-01",
                "category": "recurring",
                "title": "Rent",
                "amount": 0,
            },
        ).status_code
        == 422
    )

    # Invalid ISO datetime on receipts/sales/stocktakes rejected
    item = client.post(
        "/api/items",
        json={"name": "Milk", "item_type": "ingredient", "unit": "ml"},
    ).json()
    assert (
        client.post(
            "/api/stock/receipts",
            json={
                "occurred_at": "not-a-date",
                "lines": [{"item_id": item["id"], "quantity": 100}],
            },
        ).status_code
        == 422
    )

    # Inverted date ranges rejected on sales, inventory report, finance summary
    assert (
        client.post(
            "/api/sales",
            json={
                "source": "manual",
                "date_from": "2026-05-20",
                "date_to": "2026-05-01",
                "lines": [{"pos_name": "Latte", "quantity": 1, "unit_price": 2.0}],
            },
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/inventory/report",
            params={"date_from": "2026-05-20", "date_to": "2026-05-01"},
        ).status_code
        == 400
    )
    assert (
        client.get(
            "/api/finances/summary",
            params={"date_from": "2026-05-20", "date_to": "2026-05-01"},
        ).status_code
        == 400
    )

    # Mismatched target_type / target_id on sales line rejected
    assert (
        client.post(
            "/api/sales",
            json={
                "source": "manual",
                "lines": [
                    {
                        "pos_name": "Latte",
                        "quantity": 1,
                        "unit_price": 2.0,
                        "target_type": "recipe",
                    }
                ],
            },
        ).status_code
        == 422
    )


def test_service_level_integrity_guards(client: TestClient) -> None:
    beans = client.post(
        "/api/items",
        json={
            "name": "Beans",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 500,
            "purchase_price": 0.03,
        },
    ).json()

    # Cannot flip stock-tracked item with movement history to utility
    flip = client.patch(f"/api/items/{beans['id']}", json={"item_type": "utility"})
    assert flip.status_code == 409

    # Archive item -> cannot receive, write off, or stocktake archived item
    assert client.patch(f"/api/items/{beans['id']}", json={"is_active": False}).status_code == 200
    assert (
        client.post(
            "/api/stock/receipts",
            json={"lines": [{"item_id": beans["id"], "quantity": 100}]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/stock/writeoffs",
            json={"lines": [{"item_id": beans["id"], "quantity": 10}]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/inventory/stocktakes",
            json={"lines": [{"item_id": beans["id"], "actual_qty": 400}]},
        ).status_code
        == 400
    )

    # Deleting a recipe cleans up orphaned pos_name_mappings
    rec = client.post(
        "/api/recipes",
        json={"name": "Espresso", "sale_price": 1.5, "ingredients": []},
    ).json()
    client.post(
        "/api/sales/mappings",
        json={"pos_name": "Esp 30", "target_type": "recipe", "target_id": rec["id"]},
    )
    assert len(client.get("/api/sales/mappings").json()) == 1
    assert client.delete(f"/api/recipes/{rec['id']}").status_code == 204
    assert len(client.get("/api/sales/mappings").json()) == 0

    # Empty Excel upload rejected cleanly
    assert (
        client.post(
            "/api/sales/import/preview",
            files={"file": ("empty.xlsx", b"")},
        ).status_code
        == 400
    )
