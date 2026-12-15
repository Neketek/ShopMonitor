from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app
from scripts.seed_demo import seed_database


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_pagination.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    app = create_app()
    with TestClient(app) as tc:
        yield tc


def test_items_and_categories_server_pagination_and_sorting(client: TestClient) -> None:
    seed_database(db_path=settings.db_path)

    # Items paged & sorted by purchase_price descending
    p1 = client.get(
        "/api/items/paged",
        params={"page": 1, "page_size": 5, "sort_by": "purchase_price", "sort_dir": "desc"},
    )
    assert p1.status_code == 200
    d1 = p1.json()
    assert d1["total"] == 18
    assert d1["total_pages"] == 4
    assert len(d1["items"]) == 5
    prices = [i["purchase_price"] for i in d1["items"]]
    assert prices == sorted(prices, reverse=True)

    # Page 2 continues smoothly with non-overlapping items
    p2 = client.get(
        "/api/items/paged",
        params={"page": 2, "page_size": 5, "sort_by": "purchase_price", "sort_dir": "desc"},
    ).json()
    assert len(p2["items"]) == 5
    assert p2["items"][0]["purchase_price"] <= d1["items"][-1]["purchase_price"]
    assert {i["id"] for i in d1["items"]}.isdisjoint({i["id"] for i in p2["items"]})

    # Unknown sort_by falls back safely (no SQL injection)
    safe = client.get(
        "/api/items/paged",
        params={"page": 1, "page_size": 5, "sort_by": "name; DROP TABLE items;--"},
    )
    assert safe.status_code == 200
    assert safe.json()["total"] == 18

    # Categories paged & sorted by items_count desc
    cats = client.get(
        "/api/categories/paged",
        params={"page": 1, "page_size": 3, "sort_by": "items_count", "sort_dir": "desc"},
    ).json()
    assert cats["total"] == 6
    assert cats["total_pages"] == 2
    counts = [c["items_count"] for c in cats["items"]]
    assert counts == sorted(counts, reverse=True)


def test_movements_sales_stocktakes_and_finances_paged(client: TestClient) -> None:
    seed_database(db_path=settings.db_path)

    # Stock movements paged (initial receipts created by seed_database)
    mv_p1 = client.get(
        "/api/stock/movements/paged",
        params={"page": 1, "page_size": 5, "sort_by": "total_cost", "sort_dir": "desc"},
    ).json()
    assert mv_p1["total"] >= 15
    assert len(mv_p1["items"]) == 5
    costs = [m["total_cost"] for m in mv_p1["items"]]
    assert costs == sorted(costs, reverse=True)

    # Sales + mappings paged
    recipes = client.get("/api/recipes").json()
    for idx in range(3):
        client.post(
            "/api/sales",
            json={
                "source": "manual",
                "lines": [
                    {
                        "pos_name": f"POS Drink {idx}",
                        "quantity": idx + 1,
                        "unit_price": 2.0,
                        "target_type": "recipe",
                        "target_id": recipes[0]["id"],
                    }
                ],
            },
        )
    sp = client.get(
        "/api/sales/paged",
        params={"page": 1, "page_size": 2, "sort_by": "total_revenue", "sort_dir": "desc"},
    ).json()
    assert sp["total"] == 3
    assert sp["total_pages"] == 2
    assert sp["items"][0]["total_revenue"] >= sp["items"][1]["total_revenue"]

    mp = client.get(
        "/api/sales/mappings/paged",
        params={"page": 1, "page_size": 2, "sort_by": "pos_name", "sort_dir": "asc"},
    ).json()
    assert mp["total"] == 3
    assert mp["items"][0]["pos_name"] == "POS Drink 0"

    # Stocktakes paged
    items = [i for i in client.get("/api/items").json() if i["track_stock"]]
    for qty in (10, 20, 30):
        client.post(
            "/api/inventory/stocktakes",
            json={"lines": [{"item_id": items[0]["id"], "actual_qty": qty}]},
        )
    stp = client.get(
        "/api/inventory/stocktakes/paged",
        params={"page": 1, "page_size": 2, "sort_by": "net_diff_value", "sort_dir": "desc"},
    ).json()
    assert stp["total"] == 3
    assert stp["total_pages"] == 2

    # Daily revenues & operating expenses paged
    for day in (1, 2, 3):
        client.post(
            "/api/finances/revenues",
            json={
                "revenue_date": f"2026-05-0{day}",
                "cash_amount": day * 50.0,
                "card_amount": 100.0,
                "receipts_count": day * 10,
            },
        )
        client.post(
            "/api/finances/expenses",
            json={
                "expense_date": f"2026-05-0{day}",
                "category": "recurring",
                "title": f"Bill {day}",
                "amount": day * 25.0,
            },
        )

    rp = client.get(
        "/api/finances/revenues/paged",
        params={"page": 1, "page_size": 2, "sort_by": "total_amount", "sort_dir": "desc"},
    ).json()
    assert rp["total"] == 3
    assert rp["items"][0]["total_amount"] == pytest.approx(250.0)

    ep = client.get(
        "/api/finances/expenses/paged",
        params={"page": 1, "page_size": 2, "sort_by": "amount", "sort_dir": "asc"},
    ).json()
    assert ep["total"] == 3
    assert ep["items"][0]["amount"] == pytest.approx(25.0)
