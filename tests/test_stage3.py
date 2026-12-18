from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_stage3.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    app = create_app()
    with TestClient(app) as tc:
        yield tc


def test_stocktake_discrepancies_reversal_and_period_report(client: TestClient) -> None:
    beans = client.post(
        "/api/items",
        json={
            "name": "Beans",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 1000,
            "purchase_price": 0.03,
        },
    ).json()
    milk = client.post(
        "/api/items",
        json={
            "name": "Milk",
            "item_type": "ingredient",
            "unit": "ml",
            "current_stock": 2000,
            "purchase_price": 0.002,
        },
    ).json()
    power = client.post(
        "/api/items",
        json={
            "name": "Power",
            "item_type": "utility",
            "unit": "portion",
            "purchase_price": 0.05,
        },
    ).json()

    # Utility rejected in stocktake
    bad = client.post(
        "/api/inventory/stocktakes",
        json={"lines": [{"item_id": power["id"], "actual_qty": 0}]},
    )
    assert bad.status_code == 400

    # Record a manual write-off (100g beans => $3.00 loss; beans now 900g)
    client.post(
        "/api/stock/writeoffs",
        json={
            "occurred_at": "2026-05-15T10:00:00+00:00",
            "reason": "Spill",
            "lines": [{"item_id": beans["id"], "quantity": 100}],
        },
    )

    # Record a manual sale (200ml milk sold directly => $0.40 COGS, $2.00 rev; milk now 1800ml)
    client.post(
        "/api/sales",
        json={
            "source": "manual",
            "occurred_at": "2026-05-16T10:00:00+00:00",
            "lines": [
                {
                    "pos_name": "Milk cup",
                    "quantity": 200,
                    "unit_price": 0.01,
                    "line_total": 2.0,
                    "target_type": "item",
                    "target_id": milk["id"],
                }
            ],
        },
    )

    # Run stocktake on 2026-05-31:
    # Beans expected 900g, actual 800g => -100g => shortage $3.00
    # Milk expected 1800ml, actual 2300ml => +500ml => surplus $1.00
    st_res = client.post(
        "/api/inventory/stocktakes",
        json={
            "counted_at": "2026-05-31T20:00:00+00:00",
            "note": "May end stocktake",
            "lines": [
                {"item_id": beans["id"], "actual_qty": 800},
                {"item_id": milk["id"], "actual_qty": 2300},
            ],
        },
    )
    assert st_res.status_code == 201
    st = st_res.json()
    assert st["shortage_value"] == pytest.approx(3.0)
    assert st["surplus_value"] == pytest.approx(1.0)
    assert st["net_diff_value"] == pytest.approx(-2.0)
    assert st["discrepancies_count"] == 2

    # Balances updated to counted values
    assert client.get(f"/api/items/{beans['id']}").json()["current_stock"] == pytest.approx(800.0)
    assert client.get(f"/api/items/{milk['id']}").json()["current_stock"] == pytest.approx(2300.0)

    # Add daily revenue in May
    client.post(
        "/api/finances/revenues",
        json={
            "revenue_date": "2026-05-16",
            "cash_amount": 100.0,
            "card_amount": 150.0,
            "receipts_count": 50,
        },
    )

    # Period report for May 2026
    rep = client.get(
        "/api/inventory/report",
        params={"date_from": "2026-05-01", "date_to": "2026-05-31"},
    ).json()
    assert rep["sales_revenue"] == pytest.approx(2.0)
    assert rep["daily_revenue_total"] == pytest.approx(250.0)
    assert rep["sales_cogs"] == pytest.approx(0.4)
    assert rep["writeoffs_value"] == pytest.approx(3.0)
    assert rep["stocktake_shortage_value"] == pytest.approx(3.0)
    assert rep["stocktake_surplus_value"] == pytest.approx(1.0)
    # total_stock_out = 0.4 + 3.0 + 3.0 - 1.0 = 5.4
    assert rep["total_stock_out_value"] == pytest.approx(5.4)

    # Reverse stocktake restores pre-stocktake balances (beans 900g, milk 1800ml)
    rev = client.post(f"/api/inventory/stocktakes/{st['id']}/reverse")
    assert rev.status_code == 200
    assert rev.json()["is_reversed"] is True
    assert client.get(f"/api/items/{beans['id']}").json()["current_stock"] == pytest.approx(900.0)
    assert client.get(f"/api/items/{milk['id']}").json()["current_stock"] == pytest.approx(1800.0)

    # Double reversal blocked
    assert client.post(f"/api/inventory/stocktakes/{st['id']}/reverse").status_code == 409


def test_daily_revenues_operating_expenses_and_summary(client: TestClient) -> None:
    # Upsert daily revenue for 2026-05-01
    r1 = client.post(
        "/api/finances/revenues",
        json={
            "revenue_date": "2026-05-01",
            "cash_amount": 120.5,
            "card_amount": 279.5,
            "receipts_count": 40,
            "note": "Opening day",
        },
    )
    assert r1.status_code == 201
    assert r1.json()["total_amount"] == pytest.approx(400.0)
    assert r1.json()["avg_receipt"] == pytest.approx(10.0)

    # Duplicate date without explicit overwrite flag is rejected (409)
    r1_dup = client.post(
        "/api/finances/revenues",
        json={
            "revenue_date": "2026-05-01",
            "cash_amount": 150.0,
            "card_amount": 350.0,
            "receipts_count": 50,
            "note": "Accidental overwrite",
        },
    )
    assert r1_dup.status_code == 409

    # Upsert same date with overwrite=True updates in place
    r1_upd = client.post(
        "/api/finances/revenues",
        json={
            "revenue_date": "2026-05-01",
            "cash_amount": 150.0,
            "card_amount": 350.0,
            "receipts_count": 50,
            "note": "Corrected",
            "overwrite": True,
        },
    )
    assert r1_upd.status_code == 201
    assert r1_upd.json()["total_amount"] == pytest.approx(500.0)

    r2 = client.post(
        "/api/finances/revenues",
        json={
            "revenue_date": "2026-05-02",
            "cash_amount": 100.0,
            "card_amount": 200.0,
            "receipts_count": 30,
        },
    ).json()
    assert (
        len(client.get("/api/finances/revenues", params={"date_from": "2026-05-01", "date_to": "2026-05-31"}).json())
        == 2
    )

    # Create operating expenses in all 3 categories
    e_rent = client.post(
        "/api/finances/expenses",
        json={
            "expense_date": "2026-05-01",
            "category": "recurring",
            "title": "Rent",
            "amount": 300.0,
        },
    ).json()
    client.post(
        "/api/finances/expenses",
        json={
            "expense_date": "2026-05-05",
            "category": "purchases",
            "title": "Coffee & Milk order",
            "amount": 180.0,
        },
    )
    e_repair = client.post(
        "/api/finances/expenses",
        json={
            "expense_date": "2026-05-10",
            "category": "one_off",
            "title": "Grinder blade repair",
            "amount": 45.0,
        },
    ).json()

    # Update expense amount
    upd = client.patch(f"/api/finances/expenses/{e_repair['id']}", json={"amount": 50.0})
    assert upd.status_code == 200
    assert upd.json()["amount"] == pytest.approx(50.0)

    # Category filtering
    rec_only = client.get("/api/finances/expenses", params={"category": "recurring"}).json()
    assert len(rec_only) == 1
    assert rec_only[0]["id"] == e_rent["id"]

    # Monthly summary
    summary = client.get(
        "/api/finances/summary",
        params={"date_from": "2026-05-01", "date_to": "2026-05-31"},
    ).json()
    assert summary["cash_revenue"] == pytest.approx(250.0)
    assert summary["card_revenue"] == pytest.approx(550.0)
    assert summary["total_daily_revenue"] == pytest.approx(800.0)
    assert summary["total_receipts"] == 80
    assert summary["avg_receipt"] == pytest.approx(10.0)
    assert summary["expenses_recurring"] == pytest.approx(300.0)
    assert summary["expenses_purchases"] == pytest.approx(180.0)
    assert summary["expenses_one_off"] == pytest.approx(50.0)
    assert summary["total_expenses"] == pytest.approx(530.0)
    assert summary["net_cashflow"] == pytest.approx(270.0)

    # Delete revenue & expense cleanly
    assert client.delete(f"/api/finances/revenues/{r2['id']}").status_code == 204
    assert client.delete(f"/api/finances/expenses/{e_repair['id']}").status_code == 204
