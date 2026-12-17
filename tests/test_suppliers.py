from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    db_file = tmp_path / "test_suppliers.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


def test_suppliers_crud_search_pagination_and_receipt_integration(client: TestClient) -> None:
    # 1. Create suppliers + Cyrillic duplicate guard
    s1 = client.post(
        "/api/suppliers",
        json={"name": "Кава Світ", "contact": "+380501112233", "notes": "Arabica 1000g bags"},
    )
    assert s1.status_code == 201
    sup1 = s1.json()
    assert sup1["name"] == "Кава Світ"
    assert sup1["contact"] == "+380501112233"
    assert sup1["receipts_count"] == 0

    # Cyrillic case-insensitive duplicate rejected (409)
    dup = client.post("/api/suppliers", json={"name": "кава світ"})
    assert dup.status_code == 409

    s2 = client.post(
        "/api/suppliers",
        json={"name": "Молочна Ферма 100%", "contact": "Олег", "notes": "Fresh milk"},
    ).json()

    # Search with LIKE wildcard escape & Cyrillic folding + pagination
    paged = client.get(
        "/api/suppliers/paged",
        params={"search": "100%", "sort_by": "name", "sort_dir": "asc", "page_size": 10},
    ).json()
    assert paged["total"] == 1
    assert paged["items"][0]["id"] == s2["id"]

    cyr_search = client.get("/api/suppliers/paged", params={"search": "КАВА"}).json()
    assert cyr_search["total"] == 1
    assert cyr_search["items"][0]["id"] == sup1["id"]

    # 2. Record delivery with supplier + 255-char comment (and reject > 255 chars)
    beans = client.post(
        "/api/items",
        json={"name": "Espresso Beans", "item_type": "ingredient", "unit": "g", "purchase_price": 0.02},
    ).json()

    # > 255 chars rejected with 422 (both comment and note)
    assert (
        client.post(
            "/api/stock/receipts",
            json={
                "supplier_id": sup1["id"],
                "comment": "x" * 256,
                "lines": [{"item_id": beans["id"], "quantity": 1000, "total_cost": 25.0}],
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/stock/receipts",
            json={
                "note": "y" * 256,
                "lines": [{"item_id": beans["id"], "quantity": 1000, "total_cost": 25.0}],
            },
        ).status_code
        == 422
    )

    # Nonexistent supplier_id returns 404
    assert (
        client.post(
            "/api/stock/receipts",
            json={
                "supplier_id": 99999,
                "lines": [{"item_id": beans["id"], "quantity": 100, "total_cost": 2.5}],
            },
        ).status_code
        == 404
    )

    # Exactly 255-char comment + valid supplier succeeds
    exact_comment = "A" * 255
    rcv_res = client.post(
        "/api/stock/receipts",
        json={
            "supplier_id": sup1["id"],
            "comment": exact_comment,
            "lines": [{"item_id": beans["id"], "quantity": 1000, "total_cost": 30.0}],
        },
    )
    assert rcv_res.status_code == 201
    mv = rcv_res.json()[0]
    assert mv["supplier_id"] == sup1["id"]
    assert mv["supplier_name"] == "Кава Світ"
    assert mv["reason"] == exact_comment

    # Second receipt from s2 to verify sorting/filtering by supplier
    rcv2 = client.post(
        "/api/stock/receipts",
        json={
            "supplier_id": s2["id"],
            "comment": "Invoice #22",
            "lines": [{"item_id": beans["id"], "quantity": 500, "total_cost": 15.0}],
        },
    ).json()[0]

    # Supplier receipts_count reflects active receipts
    all_sups = {s["id"]: s for s in client.get("/api/suppliers").json()}
    assert all_sups[sup1["id"]]["receipts_count"] == 1
    assert all_sups[s2["id"]]["receipts_count"] == 1

    # Filter & sort movements by supplier
    filtered_mvs = client.get("/api/stock/movements/paged", params={"supplier_id": sup1["id"]}).json()
    assert filtered_mvs["total"] == 1
    assert filtered_mvs["items"][0]["id"] == mv["id"]

    sorted_mvs = client.get(
        "/api/stock/movements/paged",
        params={"sort_by": "supplier_name", "sort_dir": "asc"},
    ).json()
    assert sorted_mvs["items"][0]["supplier_name"] == "Кава Світ"

    # Reversing rcv2 decrements s2's active receipts_count back to 0
    assert client.post(f"/api/stock/movements/{rcv2['id']}/reverse").status_code == 200
    all_sups_after_rev = {s["id"]: s for s in client.get("/api/suppliers").json()}
    assert all_sups_after_rev[s2["id"]]["receipts_count"] == 0

    # Renaming sup1 updates supplier_name dynamically on existing receipt
    renamed = client.patch(
        f"/api/suppliers/{sup1['id']}",
        json={"name": "Кава Світ Преміум", "contact": "+380679998877"},
    )
    assert renamed.status_code == 200
    mvs_after_rename = client.get("/api/stock/movements", params={"supplier_id": sup1["id"]}).json()
    assert mvs_after_rename[0]["supplier_name"] == "Кава Світ Преміум"

    # Deleting sup1 clears supplier_id (ON DELETE SET NULL) while preserving latest historical snapshot name
    deleted_id = sup1["id"]
    assert client.delete(f"/api/suppliers/{deleted_id}").status_code == 204
    mvs_after_del = client.get("/api/stock/movements", params={"movement_type": "receipt"}).json()
    mv_after_del = next(m for m in mvs_after_del if m["id"] == mv["id"])
    assert mv_after_del["supplier_id"] is None
    assert mv_after_del["supplier_name"] == "Кава Світ Преміум"

    # SQLite AUTOINCREMENT prevents reusing deleted supplier ID
    s3 = client.post("/api/suppliers", json={"name": "New Roaster"}).json()
    assert s3["id"] > deleted_id
