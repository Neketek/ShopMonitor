from __future__ import annotations

import io
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.config import BASE_DIR, settings
from app.main import create_app
from scripts.seed_demo import seed_database


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_stage2.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    app = create_app()
    with TestClient(app) as tc:
        yield tc


def _make_generic_xlsx(rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_real_ua_prro_pos_export_import_post_and_reverse(client: TestClient) -> None:
    sample_xlsx = BASE_DIR / "examples" / "ua-tax-office-pos-export-05-26.xlsx"
    assert sample_xlsx.exists(), "Expected example POS file in examples/"

    # Seed coffee shop items + recipes (includes Латте, Капучино, Американо, Меренговий рулет, etc.)
    seed_database(db_path=settings.db_path)

    raw_bytes = sample_xlsx.read_bytes()

    # 1. Preview full month
    res_full = client.post(
        "/api/sales/import/preview",
        files={
            "file": (
                sample_xlsx.name,
                raw_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert res_full.status_code == 200
    full_data = res_full.json()
    assert full_data["format_detected"] == "ua_prro"
    assert full_data["skipped_rows"] >= 100  # OpenShift, CloseShift, ServiceDeposit, etc.
    assert full_data["receipt_count"] > 500
    assert len(full_data["available_dates"]) >= 25
    assert full_data["duplicate_receipt_count"] == 0

    # Verify exact auto-matching worked for seeded recipes & resale items
    rows_by_name = {r["pos_name"]: r for r in full_data["rows"]}
    assert rows_by_name["Латте"]["target_type"] == "recipe"
    assert rows_by_name["Латте"]["match_source"] == "exact"
    assert rows_by_name["Меренговий рулет"]["target_type"] == "item"

    # 2. Filter to a single day and post it
    first_day = full_data["available_dates"][0]
    res_day = client.post(
        "/api/sales/import/preview",
        files={"file": (sample_xlsx.name, raw_bytes)},
        data={"date_from": first_day, "date_to": first_day},
    )
    assert res_day.status_code == 200
    day_data = res_day.json()
    assert day_data["receipt_count"] > 0
    assert day_data["receipt_count"] < full_data["receipt_count"]

    items_before = {i["name"]: i["current_stock"] for i in client.get("/api/items").json()}

    # Post the single day's sales
    post_res = client.post(
        "/api/sales",
        json={
            "source": "excel",
            "source_filename": sample_xlsx.name,
            "date_from": first_day,
            "date_to": first_day,
            "receipt_count": day_data["receipt_count"],
            "fiscal_receipt_ids": day_data["fiscal_receipt_ids"],
            "lines": [
                {
                    "pos_name": r["pos_name"],
                    "quantity": r["quantity"],
                    "unit_price": r["unit_price"],
                    "line_total": r["line_total"],
                    "target_type": r["target_type"],
                    "target_id": r["target_id"],
                    "save_mapping": True,
                }
                for r in day_data["rows"]
            ],
        },
    )
    assert post_res.status_code == 201
    batch = post_res.json()
    assert batch["total_revenue"] == pytest.approx(day_data["total_revenue"], abs=0.05)
    assert batch["total_cogs"] > 0

    # Verify coffee beans & milk stock decreased
    items_after = {i["name"]: i["current_stock"] for i in client.get("/api/items").json()}
    assert items_after["Кава зернова (100% Арабіка)"] < items_before["Кава зернова (100% Арабіка)"]
    assert items_after["Молоко 2.5%"] < items_before["Молоко 2.5%"]
    # Utility item remains at 0 stock
    assert items_after["Електроенергія (порція)"] == 0.0

    # 3. Re-uploading the same day warns about duplicate fiscal receipts
    res_dup = client.post(
        "/api/sales/import/preview",
        files={"file": (sample_xlsx.name, raw_bytes)},
        data={"date_from": first_day, "date_to": first_day},
    )
    assert res_dup.status_code == 200
    assert res_dup.json()["duplicate_receipt_count"] == day_data["receipt_count"]

    # 4. Reverse the batch: all stock restored & duplicate fiscal receipts cleared
    rev_res = client.post(f"/api/sales/{batch['id']}/reverse")
    assert rev_res.status_code == 200
    assert rev_res.json()["is_reversed"] is True

    items_restored = {i["name"]: i["current_stock"] for i in client.get("/api/items").json()}
    for name, before_qty in items_before.items():
        assert items_restored[name] == pytest.approx(before_qty, abs=1e-3)

    res_after_rev = client.post(
        "/api/sales/import/preview",
        files={"file": (sample_xlsx.name, raw_bytes)},
        data={"date_from": first_day, "date_to": first_day},
    )
    assert res_after_rev.json()["duplicate_receipt_count"] == 0


def test_generic_excel_and_saved_pos_name_mapping(client: TestClient) -> None:
    seed_database(db_path=settings.db_path)
    recipes = {r["name"]: r for r in client.get("/api/recipes").json()}
    latte_xl = recipes["Латте XL"]

    xlsx_bytes = _make_generic_xlsx(
        [
            ["Найменування товару", "Кількість", "Ціна", "Сума"],
            ["Лате 350", 3, 2.20, 6.60],
            ["Разом", 3, None, 6.60],
        ]
    )

    # First import: "Лате 350" is unmapped
    prev1 = client.post(
        "/api/sales/import/preview",
        files={"file": ("shift.xlsx", xlsx_bytes)},
    ).json()
    assert prev1["format_detected"] == "generic"
    assert len(prev1["rows"]) == 1  # "Разом" skipped
    assert prev1["rows"][0]["match_source"] == "unmapped"

    # User maps "Лате 350" -> "Латте XL" and posts
    post = client.post(
        "/api/sales",
        json={
            "source": "excel",
            "source_filename": "shift.xlsx",
            "lines": [
                {
                    "pos_name": "Лате 350",
                    "quantity": 3,
                    "unit_price": 2.20,
                    "line_total": 6.60,
                    "target_type": "recipe",
                    "target_id": latte_xl["id"],
                    "save_mapping": True,
                }
            ],
        },
    )
    assert post.status_code == 201
    # COGS includes non-stock utility electricity (3 * latte_xl.cost_price)
    assert post.json()["total_cogs"] == pytest.approx(3 * latte_xl["cost_price"], abs=0.02)

    # Next import automatically remembers "Лате 350" -> "Латте XL"
    prev2 = client.post(
        "/api/sales/import/preview",
        files={"file": ("shift2.xlsx", xlsx_bytes)},
    ).json()
    assert prev2["rows"][0]["match_source"] == "mapping"
    assert prev2["rows"][0]["target_id"] == latte_xl["id"]
    assert prev2["rows"][0]["target_name"] == "Латте XL"

    # Mapping appears in list and can be deleted
    mappings = client.get("/api/sales/mappings").json()
    assert any(m["pos_name"] == "Лате 350" for m in mappings)
    m_id = next(m["id"] for m in mappings if m["pos_name"] == "Лате 350")
    assert client.delete(f"/api/sales/mappings/{m_id}").status_code == 204


def test_rematch_endpoint_after_creating_recipe_on_the_fly(client: TestClient) -> None:
    # Initially both items are unknown
    r1 = client.post(
        "/api/sales/import/rematch",
        json={"pos_names": ["Мохіто", "Сік"]},
    )
    assert r1.status_code == 200
    assert all(row["match_source"] == "unmapped" for row in r1.json())

    # User creates a recipe for "Мохіто" and a resale item for "Сік"
    mojito = client.post(
        "/api/recipes",
        json={"name": "Мохіто", "sale_price": 3.0, "ingredients": []},
    ).json()
    juice = client.post(
        "/api/items",
        json={"name": "Сік", "item_type": "resale", "unit": "pcs", "purchase_price": 0.4, "sale_price": 0.8},
    ).json()

    # Clicking Refresh / Re-match resolves both automatically
    r2 = client.post(
        "/api/sales/import/rematch",
        json={"pos_names": ["Мохіто", "Сік", "Unknown Drink"]},
    )
    assert r2.status_code == 200
    by_name = {row["pos_name"]: row for row in r2.json()}
    assert by_name["Мохіто"]["target_type"] == "recipe"
    assert by_name["Мохіто"]["target_id"] == mojito["id"]
    assert by_name["Сік"]["target_type"] == "item"
    assert by_name["Сік"]["target_id"] == juice["id"]
    assert by_name["Unknown Drink"]["match_source"] == "unmapped"


def test_manual_writeoffs_and_reversal(client: TestClient) -> None:
    milk = client.post(
        "/api/items",
        json={
            "name": "Milk 2.5%",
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

    # Utility cannot be written off
    bad = client.post(
        "/api/stock/writeoffs",
        json={"lines": [{"item_id": power["id"], "quantity": 1}]},
    )
    assert bad.status_code == 400

    # Write off 500 ml spoiled milk => loss = 500 * 0.002 = 1.00
    wo = client.post(
        "/api/stock/writeoffs",
        json={
            "reason": "Expired milk",
            "lines": [{"item_id": milk["id"], "quantity": 500}],
        },
    )
    assert wo.status_code == 201
    mv = wo.json()[0]
    assert mv["movement_type"] == "writeoff"
    assert mv["quantity_delta"] == pytest.approx(-500.0)
    assert mv["total_cost"] == pytest.approx(1.0)

    milk_after = client.get(f"/api/items/{milk['id']}").json()
    assert milk_after["current_stock"] == pytest.approx(1500.0)

    # Dashboard reflects recent write-offs total
    dash = client.get("/api/dashboard").json()
    assert dash["recent_writeoffs_total"] == pytest.approx(1.0)

    # Reverse write-off restores stock back to 2000
    rev = client.post(f"/api/stock/movements/{mv['id']}/reverse")
    assert rev.status_code == 200
    assert rev.json()["quantity_delta"] == pytest.approx(500.0)

    milk_restored = client.get(f"/api/items/{milk['id']}").json()
    assert milk_restored["current_stock"] == pytest.approx(2000.0)
