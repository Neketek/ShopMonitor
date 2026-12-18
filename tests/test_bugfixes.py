from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.config import settings
from app.db import date_to_utc_noon_iso, init_db
from app.main import create_app
from app.services.pos_parser import _parse_excel_serial, _to_float, parse_sales_excel
from scripts.set_version import check_versions, read_versions, set_version
from scripts.updater import ROOT_DIR, _resolve_db_path, check_or_update


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_bugfixes.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    app = create_app()
    with TestClient(app) as tc:
        yield tc


def test_cyrillic_search_wildcard_escape_and_unicode_duplicates(client: TestClient) -> None:
    milk = client.post(
        "/api/items",
        json={"name": "Молоко 2.5%", "item_type": "ingredient", "unit": "ml", "purchase_price": 0.04},
    )
    assert milk.status_code == 201
    milk_id = milk.json()["id"]

    syrup = client.post(
        "/api/items",
        json={"name": "Сироп_Ваніль", "item_type": "ingredient", "unit": "ml", "purchase_price": 0.1},
    )
    assert syrup.status_code == 201

    # Lowercase Cyrillic search matches capitalized Cyrillic name via PY_LOWER
    res_milk = client.get("/api/items", params={"search": "молоко"}).json()
    assert [i["name"] for i in res_milk] == ["Молоко 2.5%"]

    # LIKE wildcards '%' and '_' are escaped literally
    res_pct = client.get("/api/items", params={"search": "%"}).json()
    assert [i["name"] for i in res_pct] == ["Молоко 2.5%"]
    res_under = client.get("/api/items", params={"search": "_"}).json()
    assert [i["name"] for i in res_under] == ["Сироп_Ваніль"]

    # Unicode case-insensitive duplicate rejected on items, categories, recipes
    dup_item = client.post(
        "/api/items",
        json={"name": "молоко 2.5%", "item_type": "ingredient", "unit": "ml"},
    )
    assert dup_item.status_code == 409

    cat = client.post("/api/categories", json={"name": "Кава"})
    assert cat.status_code == 201
    assert client.post("/api/categories", json={"name": "кава"}).status_code == 409

    rec = client.post(
        "/api/recipes",
        json={
            "name": "Латте",
            "sale_price": 65.0,
            "ingredients": [{"item_id": milk_id, "quantity": 200}],
        },
    )
    assert rec.status_code == 201
    rec_id = rec.json()["id"]
    assert (
        client.post(
            "/api/recipes",
            json={
                "name": "латте",
                "sale_price": 65.0,
                "ingredients": [{"item_id": milk_id, "quantity": 200}],
            },
        ).status_code
        == 409
    )

    # Cyrillic POS mapping upsert updates in place without duplicate rows
    m1 = client.post(
        "/api/sales/mappings",
        json={"pos_name": "Капучино XL", "target_type": "recipe", "target_id": rec_id},
    )
    assert m1.status_code == 200
    m2 = client.post(
        "/api/sales/mappings",
        json={"pos_name": "капучино xl", "target_type": "item", "target_id": milk_id},
    )
    assert m2.status_code == 200
    mappings = client.get("/api/sales/mappings").json()
    assert len(mappings) == 1
    assert mappings[0]["target_type"] == "item"
    assert mappings[0]["target_id"] == milk_id


def test_item_patch_ledger_fk_delete_guards_and_archived_ingredients(client: TestClient) -> None:
    beans = client.post(
        "/api/items",
        json={
            "name": "Beans",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 100.0,
            "purchase_price": 0.05,
        },
    ).json()
    beans_id = beans["id"]

    # Notes-only PATCH does not clobber stock or emit adjustment movement
    movs_before = client.get("/api/stock/movements", params={"item_id": beans_id}).json()
    upd = client.patch(f"/api/items/{beans_id}", json={"notes": "Single origin"})
    assert upd.status_code == 200
    assert upd.json()["current_stock"] == pytest.approx(100.0)
    assert len(client.get("/api/stock/movements", params={"item_id": beans_id}).json()) == len(movs_before)

    # Negative stock on PATCH is rejected
    assert client.patch(f"/api/items/{beans_id}", json={"current_stock": -5}).status_code == 422

    # Direct stock edit writes an inventory_adjust movement row
    adj = client.patch(f"/api/items/{beans_id}", json={"current_stock": 85.0})
    assert adj.status_code == 200
    assert adj.json()["current_stock"] == pytest.approx(85.0)
    movs_after = client.get("/api/stock/movements", params={"item_id": beans_id}).json()
    assert movs_after[0]["movement_type"] == "inventory_adjust"
    assert movs_after[0]["quantity_delta"] == pytest.approx(-15.0)

    # Zero-diff stocktake still links item via stocktake_lines -> delete and utility conversion return 409 (not 500)
    st = client.post(
        "/api/inventory/stocktakes",
        json={"lines": [{"item_id": beans_id, "actual_qty": 85.0}]},
    )
    assert st.status_code == 201
    assert client.delete(f"/api/items/{beans_id}").status_code == 409
    assert client.patch(f"/api/items/{beans_id}", json={"item_type": "utility"}).status_code == 409

    # Recipe sold cannot be hard-deleted (409)
    espresso = client.post(
        "/api/recipes",
        json={
            "name": "Espresso",
            "sale_price": 3.0,
            "ingredients": [{"item_id": beans_id, "quantity": 18}],
        },
    ).json()
    sale = client.post(
        "/api/sales",
        json={
            "source": "manual",
            "lines": [
                {
                    "pos_name": "Espresso",
                    "quantity": 1,
                    "unit_price": 3.0,
                    "target_type": "recipe",
                    "target_id": espresso["id"],
                }
            ],
        },
    )
    assert sale.status_code == 201
    assert client.delete(f"/api/recipes/{espresso['id']}").status_code == 409

    # Archiving an ingredient still lets existing recipes update, but blocks adding it to a new recipe
    assert client.patch(f"/api/items/{beans_id}", json={"is_active": False}).status_code == 200
    assert (
        client.patch(
            f"/api/recipes/{espresso['id']}",
            json={"sale_price": 3.5, "ingredients": [{"item_id": beans_id, "quantity": 18}]},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/recipes",
            json={
                "name": "Double Espresso",
                "sale_price": 4.5,
                "ingredients": [{"item_id": beans_id, "quantity": 36}],
            },
        ).status_code
        == 400
    )


def test_receipt_price_history_backdate_contradiction_and_package_reassign(client: TestClient) -> None:
    item = client.post(
        "/api/items",
        json={"name": "Oat Milk", "item_type": "ingredient", "unit": "ml", "purchase_price": 1.0},
    ).json()
    other = client.post(
        "/api/items",
        json={"name": "Soy Milk", "item_type": "ingredient", "unit": "ml", "purchase_price": 1.0},
    ).json()
    pkg = client.post(
        "/api/packages",
        json={"item_id": item["id"], "name": "1L Carton", "quantity_in_base": 1000},
    ).json()

    # Contradictory unit_cost and total_cost rejected
    bad_cost = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": item["id"], "quantity": 10, "unit_cost": 2.0, "total_cost": 50.0}]},
    )
    assert bad_cost.status_code == 400

    # Tiny quantity rounding to 0 rejected cleanly (not 500 ZeroDivisionError)
    tiny_qty = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": item["id"], "quantity": 0.00001, "total_cost": 1.0}]},
    )
    assert tiny_qty.status_code == 400

    # Receive newer delivery @ 2.0/ml on 2026-05-20
    r_new = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-20T10:00:00+00:00",
            "lines": [{"item_id": item["id"], "package_id": pkg["id"], "quantity": 1, "unit_cost": 2000.0}],
        },
    )
    assert r_new.status_code == 201
    new_mov_id = r_new.json()[0]["id"]
    assert client.get(f"/api/items/{item['id']}").json()["purchase_price"] == pytest.approx(2.0)

    # Package used in a movement cannot be reassigned to another item (409)
    reassign = client.put(f"/api/packages/{pkg['id']}", json={"item_id": other["id"]})
    assert reassign.status_code == 409

    # Backdated delivery on 2026-05-10 @ 1.5/ml must NOT overwrite newer 2.0 price
    r_old = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-10T10:00:00+00:00",
            "lines": [{"item_id": item["id"], "quantity": 100, "unit_cost": 1.5}],
        },
    )
    assert r_old.status_code == 201
    old_mov_id = r_old.json()[0]["id"]
    assert client.get(f"/api/items/{item['id']}").json()["purchase_price"] == pytest.approx(2.0)

    # Reversing newer receipt restores price to previous latest receipt (1.5)
    assert client.post(f"/api/stock/movements/{new_mov_id}/reverse").status_code == 200
    assert client.get(f"/api/items/{item['id']}").json()["purchase_price"] == pytest.approx(1.5)
    # Double reversal blocked
    assert client.post(f"/api/stock/movements/{new_mov_id}/reverse").status_code == 409

    # Reversing the sole remaining receipt restores original pre-receipt purchase_price (1.0)
    assert client.post(f"/api/stock/movements/{old_mov_id}/reverse").status_code == 200
    assert client.get(f"/api/items/{item['id']}").json()["purchase_price"] == pytest.approx(1.0)


def test_overlapping_fiscal_batches_and_past_period_date(client: TestClient) -> None:
    cup = client.post(
        "/api/items",
        json={"name": "Cup", "item_type": "resale", "unit": "pcs", "current_stock": 50, "purchase_price": 1.0},
    ).json()

    payload = {
        "source": "excel",
        "source_filename": "april.xlsx",
        "date_from": "2026-04-01",
        "date_to": "2026-04-30",
        "fiscal_receipt_ids": ["10001", "10002"],
        "lines": [
            {
                "pos_name": "Cup",
                "quantity": 2,
                "unit_price": 3.0,
                "target_type": "item",
                "target_id": cup["id"],
            }
        ],
    }
    b1 = client.post("/api/sales", json=payload)
    assert b1.status_code == 201
    # Past-period Excel import defaults occurred_at to local noon of date_to in UTC
    assert b1.json()["occurred_at"] == date_to_utc_noon_iso("2026-04-30")

    # Duplicate fiscal receipt IDs rejected (409) unless explicitly confirmed
    b2_blocked = client.post("/api/sales", json=payload)
    assert b2_blocked.status_code == 409

    b2 = client.post("/api/sales", json={**payload, "allow_duplicate_receipts": True})
    assert b2.status_code == 201

    # Reversing Batch #1 must preserve Batch #2's fiscal receipt records
    assert client.post(f"/api/sales/{b1.json()['id']}/reverse").status_code == 200
    assert client.post(f"/api/sales/{b1.json()['id']}/reverse").status_code == 409

    # Re-previewing an Excel file with fiscal ID 10001 still flags duplicate
    wb = Workbook()
    ws = wb.active
    ws.append(["NumFiscal", "OrderDateTime", "DocumentType", "DocumentSubType", "WareName", "Amount", "Price", "Cost"])
    ws.append(["10001", "2026-04-15 10:00:00", "SaleGoods", "CheckGoods", "Cup", 1, 3.0, 3.0])
    buf = io.BytesIO()
    wb.save(buf)
    preview = client.post(
        "/api/sales/import/preview",
        files={
            "file": (
                "april.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert preview.status_code == 200
    assert preview.json()["duplicate_receipt_count"] == 1


def test_stocktake_backdate_out_of_order_reversal_and_loose_qty_zero(client: TestClient) -> None:
    sugar = client.post(
        "/api/items",
        json={
            "name": "Sugar",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 1000,
            "purchase_price": 0.01,
        },
    ).json()

    # Stocktake #1 on 2026-05-10 with actual_qty=900 and explicit loose_qty=0 (no packages)
    st1 = client.post(
        "/api/inventory/stocktakes",
        json={
            "counted_at": "2026-05-10T20:00:00+00:00",
            "lines": [{"item_id": sugar["id"], "actual_qty": 900, "loose_qty": 0}],
        },
    )
    assert st1.status_code == 201
    assert st1.json()["lines"][0]["actual_qty"] == pytest.approx(900.0)
    assert client.get(f"/api/items/{sugar['id']}").json()["current_stock"] == pytest.approx(900.0)

    # Stocktake #2 on 2026-05-20
    st2 = client.post(
        "/api/inventory/stocktakes",
        json={
            "counted_at": "2026-05-20T20:00:00+00:00",
            "lines": [{"item_id": sugar["id"], "actual_qty": 850}],
        },
    )
    assert st2.status_code == 201

    # Backdated stocktake on 2026-05-15 rejected (409)
    backdated = client.post(
        "/api/inventory/stocktakes",
        json={
            "counted_at": "2026-05-15T20:00:00+00:00",
            "lines": [{"item_id": sugar["id"], "actual_qty": 870}],
        },
    )
    assert backdated.status_code == 409

    # Reversing Stocktake #1 while #2 is still active rejected (409)
    assert client.post(f"/api/inventory/stocktakes/{st1.json()['id']}/reverse").status_code == 409

    # Reversing newest first succeeds, then older succeeds, then double-reverse fails
    assert client.post(f"/api/inventory/stocktakes/{st2.json()['id']}/reverse").status_code == 200
    assert client.post(f"/api/inventory/stocktakes/{st1.json()['id']}/reverse").status_code == 200
    assert client.post(f"/api/inventory/stocktakes/{st1.json()['id']}/reverse").status_code == 409
    assert client.get(f"/api/items/{sugar['id']}").json()["current_stock"] == pytest.approx(1000.0)


def test_validation_bounds_malformed_inputs_and_percent_db_path(client: TestClient, tmp_path: Path) -> None:
    # Float overflow > MAX_SAFE_FLOAT rejected (422)
    assert (
        client.post(
            "/api/items",
            json={"name": "Huge", "item_type": "ingredient", "unit": "g", "purchase_price": 1e20},
        ).status_code
        == 422
    )

    # >64-bit integer path ID rejected (422, not 500 OverflowError)
    assert client.get("/api/items/99999999999999999999999").status_code == 422

    # Invalid non-UTF-8 bytes JSON body returns 4xx (not 500 UnicodeDecodeError)
    bad_utf8 = client.post(
        "/api/items",
        content=b"\xff\xfe\xfd",
        headers={"Content-Type": "application/json"},
    )
    assert bad_utf8.status_code in (400, 422)

    # Null byte in SPA path never 500s
    null_res = client.get("/%00bad")
    assert null_res.status_code < 500

    # Percent sign in DB path succeeds cleanly without ConfigParser interpolation error
    pct_db = tmp_path / "shop%20monitor.db"
    init_db(pct_db)
    assert pct_db.exists()


def test_pos_parser_edge_cases() -> None:
    assert _parse_excel_serial(20260501) == "2026-05-01"
    assert _parse_excel_serial(999999999) is None
    assert _to_float(float("nan")) is None
    assert _to_float("inf") is None

    with pytest.raises(HTTPException) as exc_info:
        parse_sales_excel(b"not-a-real-xlsx-file")
    assert exc_info.value.status_code == 400

    # Generic Excel with "Item Price" header and negative refund row
    wb = Workbook()
    ws = wb.active
    ws.append(["Item Price", "Item Name", "Qty", "Total"])
    ws.append([5.0, "Latte", 2, 10.0])
    ws.append([-5.0, "Latte", 1, -5.0])  # negative refund skipped
    buf = io.BytesIO()
    wb.save(buf)

    parsed = parse_sales_excel(buf.getvalue())
    assert parsed.format_detected == "generic"
    assert len(parsed.rows) == 1
    assert parsed.rows[0].pos_name == "Latte"
    assert parsed.rows[0].quantity == pytest.approx(2.0)
    assert parsed.rows[0].unit_price == pytest.approx(5.0)
    assert parsed.rows[0].line_total == pytest.approx(10.0)

    # UA PRRO Excel with ISO 'T' dates and unparsed date skipped when date filter is active
    wb2 = Workbook()
    ws2 = wb2.active
    ws2.append(["NumFiscal", "OrderDateTime", "DocumentType", "DocumentSubType", "WareName", "Amount", "Price", "Cost"])
    ws2.append(["20001", "2026-05-10T09:15:00", "SaleGoods", "CheckGoods", "Latte", 2, 5.0, 10.0])
    ws2.append(["20002", "not-a-date", "SaleGoods", "CheckGoods", "Tea", 1, 4.0, 4.0])
    buf2 = io.BytesIO()
    wb2.save(buf2)

    parsed_prro = parse_sales_excel(buf2.getvalue(), date_from="2026-05-01", date_to="2026-05-31")
    assert parsed_prro.format_detected == "ua_prro"
    assert len(parsed_prro.rows) == 1
    assert parsed_prro.rows[0].pos_name == "Latte"
    assert parsed_prro.fiscal_receipt_ids == ["20001"]


def test_updater_dotenv_and_rollback_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # _resolve_db_path honors UTF-8 BOM .env with inline comment
    (tmp_path / ".env").write_bytes("\ufeffSHOPMONITOR_DB_PATH=custom/shop.db # local override\n".encode())
    monkeypatch.delenv("SHOPMONITOR_DB_PATH", raising=False)
    assert _resolve_db_path(tmp_path) == (tmp_path / "custom" / "shop.db").resolve()

    # check_or_update rolls back via git reset --hard if post-pull step fails
    db_file = tmp_path / "rollback_test.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    init_db(db_file)
    local_sha = "aaaa111111111111111111111111111111111111"
    remote_sha = "bbbb222222222222222222222222222222222222"
    reset_calls: list[list[str]] = []

    def fake_run(
        cmd: list[str],
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        *,
        log: object = None,
    ) -> subprocess.CompletedProcess[str]:
        if cmd[:3] == ["git", "remote", "get-url"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/Neketek/ShopMonitor.git\n", stderr="")
        if cmd[:2] == ["git", "fetch"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd == ["git", "rev-parse", "--short", "HEAD"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{local_sha[:7]}\n", stderr="")
        if cmd == ["git", "rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{local_sha}\n", stderr="")
        if cmd == ["git", "rev-parse", "origin/main"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{remote_sha}\n", stderr="")
        if cmd[:3] == ["git", "rev-list", "--count"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="1\n", stderr="")
        if cmd[:3] == ["git", "symbolic-ref", "--short"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="main\n", stderr="")
        if cmd[:2] == ["git", "status"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "diff" in cmd and "--name-only" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="app/main.py\n", stderr="")
        if cmd[:3] == ["git", "merge", "--ff-only"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="Updating...\n", stderr="")
        if len(cmd) >= 3 and "init_db()" in cmd[2]:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="migration boom")
        if cmd[:3] == ["git", "reset", "--hard"]:
            reset_calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr("scripts.updater._run", fake_run)
    with pytest.raises(RuntimeError, match="migration boom"):
        check_or_update(apply_update=True, log=lambda _: None)
    assert reset_calls == [["git", "reset", "--hard", local_sha]]


def test_set_version_line_endings_uv_lock_and_lockfile_guard(tmp_path: Path) -> None:
    # Build minimal synthetic repo with CRLF in pyproject.toml and LF in package.json
    (tmp_path / "app").mkdir()
    (tmp_path / "frontend").mkdir()
    (tmp_path / "pyproject.toml").write_bytes(
        b'[project]\r\nname = "shopmonitor"\r\nversion = "1.0.0"\r\n\r\n[tool.ruff]\r\nversion = "9.9.9"\r\n'
    )
    (tmp_path / "app" / "main.py").write_bytes(
        b'app = FastAPI(\n    version="1.0.0",\n)\nSTATUS = {"version": "1.0.0"}\n'
    )
    (tmp_path / "frontend" / "package.json").write_bytes(
        json.dumps({"name": "shopmonitor-frontend", "version": "1.0.0"}, indent=2).encode() + b"\n"
    )
    (tmp_path / "frontend" / "package-lock.json").write_bytes(
        json.dumps(
            {
                "name": "shopmonitor-frontend",
                "version": "1.0.0",
                "packages": {
                    "": {"name": "shopmonitor-frontend", "version": "1.0.0"},
                    "node_modules/foo": {"version": "2.0.0"},
                },
            },
            indent=2,
        ).encode()
        + b"\n"
    )
    (tmp_path / "uv.lock").write_bytes(b'[[package]]\nname = "shopmonitor"\nversion = "1.0.0"\n')

    ok, versions = check_versions(tmp_path)
    assert ok is True
    assert versions["uv.lock"] == "1.0.0"

    set_version("1.2.3", root_dir=tmp_path, update_uv_lock=False)
    # Preserves CRLF in pyproject.toml and does not touch [tool.ruff] version
    pyproject_raw = (tmp_path / "pyproject.toml").read_bytes()
    assert b'version = "1.2.3"\r\n' in pyproject_raw
    assert b'version = "9.9.9"\r\n' in pyproject_raw
    # Preserves LF in package.json and leaves dependency versions intact
    assert b"\r\n" not in (tmp_path / "frontend" / "package.json").read_bytes()
    lock_data = json.loads((tmp_path / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert lock_data["version"] == "1.2.3"
    assert lock_data["packages"][""]["version"] == "1.2.3"
    assert lock_data["packages"]["node_modules/foo"]["version"] == "2.0.0"

    # Real repo versions are in sync and setup.ps1 has UTF-8 BOM + npm.cmd helper
    repo_ok, repo_versions = check_versions(ROOT_DIR)
    assert repo_ok is True, f"Version mismatch: {repo_versions}"
    setup_bytes = (ROOT_DIR / "scripts" / "setup.ps1").read_bytes()
    assert setup_bytes.startswith(b"\xef\xbb\xbf")
    setup_text = setup_bytes.decode("utf-8-sig")
    assert "Get-NpmCommand" in setup_text
    assert "npm.cmd" in setup_text
    assert "Invoke-Native" in setup_text
    assert "| Out-Host" in setup_text
    assert "read_versions" in str(read_versions)
    shortcut_text = (ROOT_DIR / "scripts" / "create_shortcut.py").read_text(encoding="utf-8")
    assert "[PreserveSig] int SetValue" in shortcut_text


def test_round2_receipt_out_of_order_manual_edit_and_sale_price_reversal(client: TestClient) -> None:
    # 1. Multi-line same-item batch reversed out of order (R1 first, then R2) restores original 10.0
    item = client.post(
        "/api/items",
        json={"name": "C1 Beans", "item_type": "ingredient", "unit": "g", "purchase_price": 10.0},
    ).json()
    batch = client.post(
        "/api/stock/receipts",
        json={
            "lines": [
                {"item_id": item["id"], "quantity": 10, "unit_cost": 12.0},
                {"item_id": item["id"], "quantity": 5, "unit_cost": 15.0},
            ]
        },
    )
    assert batch.status_code == 201
    m1, m2 = batch.json()
    assert client.get(f"/api/items/{item['id']}").json()["purchase_price"] == pytest.approx(15.0)
    assert client.post(f"/api/stock/movements/{m1['id']}/reverse").status_code == 200
    assert client.post(f"/api/stock/movements/{m2['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{item['id']}").json()["purchase_price"] == pytest.approx(10.0)

    # 2. Manual PATCH purchase_price between R1 and R2 is preserved when R2 is reversed
    r1 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-01T10:00:00+00:00",
            "lines": [{"item_id": item["id"], "quantity": 5, "unit_cost": 12.0}],
        },
    ).json()[0]
    assert client.patch(f"/api/items/{item['id']}", json={"purchase_price": 18.0}).status_code == 200
    r2 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-05T10:00:00+00:00",
            "lines": [{"item_id": item["id"], "quantity": 5, "unit_cost": 20.0}],
        },
    ).json()[0]
    assert client.post(f"/api/stock/movements/{r2['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{item['id']}").json()["purchase_price"] == pytest.approx(18.0)
    assert client.post(f"/api/stock/movements/{r1['id']}/reverse").status_code == 200

    # 3. sale_price updated by a receipt reverts (including back to None) on reversal
    resale = client.post(
        "/api/items",
        json={"name": "Cookie", "item_type": "resale", "unit": "pcs", "purchase_price": 1.0},
    ).json()
    assert resale["sale_price"] is None
    rs1 = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": resale["id"], "quantity": 5, "unit_cost": 1.2, "sale_price": 500.0}]},
    ).json()[0]
    assert client.get(f"/api/items/{resale['id']}").json()["sale_price"] == pytest.approx(500.0)
    assert client.post(f"/api/stock/movements/{rs1['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{resale['id']}").json()["sale_price"] is None

    # 4. Package-mode contradictory unit_cost + total_cost rejected (400)
    pkg = client.post(
        "/api/packages",
        json={"item_id": item["id"], "name": "1kg Bag", "quantity_in_base": 1000},
    ).json()
    bad_pkg_cost = client.post(
        "/api/stock/receipts",
        json={
            "lines": [
                {"item_id": item["id"], "package_id": pkg["id"], "quantity": 2, "unit_cost": 500.0, "total_cost": 0.0}
            ]
        },
    )
    assert bad_pkg_cost.status_code == 400

    # 5. Opening stock ('initial') does not inflate dashboard receipts or block yesterday's invoice
    syrup = client.post(
        "/api/items",
        json={
            "name": "Opening Syrup",
            "item_type": "ingredient",
            "unit": "ml",
            "current_stock": 1000,
            "purchase_price": 0.0,
        },
    ).json()
    dash = client.get("/api/dashboard").json()
    assert dash["recent_receipts_count"] == 0
    inv = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-01-05T10:00:00+00:00",
            "lines": [{"item_id": syrup["id"], "quantity": 500, "unit_cost": 0.5}],
        },
    )
    assert inv.status_code == 201
    assert client.get(f"/api/items/{syrup['id']}").json()["purchase_price"] == pytest.approx(0.5)

    # 6. 6-decimal manual price edit (0.00001 -> 0.00002) is not overwritten when reversing receipt
    water = client.post(
        "/api/items",
        json={"name": "Filtered Water", "item_type": "ingredient", "unit": "ml", "purchase_price": 0.0},
    ).json()
    rw = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": water["id"], "quantity": 10000, "unit_cost": 0.00001}]},
    ).json()[0]
    assert client.patch(f"/api/items/{water['id']}", json={"purchase_price": 0.00002}).status_code == 200
    assert client.post(f"/api/stock/movements/{rw['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{water['id']}").json()["purchase_price"] == pytest.approx(0.00002)


def test_round2_bidirectional_stocktake_chronology_and_reconciliation(client: TestClient) -> None:
    beans = client.post(
        "/api/items",
        json={
            "name": "Chrono Beans",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 1000,
            "purchase_price": 1.004,
        },
    ).json()
    pkg = client.post(
        "/api/packages",
        json={"item_id": beans["id"], "name": "Pack 100g", "quantity_in_base": 100},
    ).json()

    # Contradictory actual_qty + package_counts rejected (400)
    bad_st = client.post(
        "/api/inventory/stocktakes",
        json={
            "counted_at": "2026-05-10T20:00:00+00:00",
            "lines": [
                {
                    "item_id": beans["id"],
                    "actual_qty": 500,
                    "package_counts": [{"package_id": pkg["id"], "quantity": 0}],
                }
            ],
        },
    )
    assert bad_st.status_code == 400

    # Record May 5 receipt, then May 10 stocktake
    r_may5 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-05T10:00:00+00:00",
            "lines": [{"item_id": beans["id"], "quantity": 100, "unit_cost": 1.004}],
        },
    ).json()[0]
    st_may10 = client.post(
        "/api/inventory/stocktakes",
        json={"counted_at": "2026-05-10T20:00:00+00:00", "lines": [{"item_id": beans["id"], "actual_qty": 1000}]},
    )
    assert st_may10.status_code == 201
    st_id = st_may10.json()["id"]

    # Backdated May 6 sale / receipt / writeoff before May 10 stocktake all blocked (409)
    assert (
        client.post(
            "/api/sales",
            json={
                "source": "excel",
                "date_to": "2026-05-06",
                "lines": [
                    {
                        "pos_name": "Beans",
                        "quantity": 10,
                        "unit_price": 2.0,
                        "target_type": "item",
                        "target_id": beans["id"],
                    }
                ],
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/stock/receipts",
            json={
                "occurred_at": "2026-05-06T10:00:00+00:00",
                "lines": [{"item_id": beans["id"], "quantity": 50, "unit_cost": 1.0}],
            },
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/stock/writeoffs",
            json={"occurred_at": "2026-05-06T10:00:00+00:00", "lines": [{"item_id": beans["id"], "quantity": 10}]},
        ).status_code
        == 409
    )
    # Reversing May 5 receipt before May 10 stocktake is blocked (409)
    assert client.post(f"/api/stock/movements/{r_may5['id']}/reverse").status_code == 409

    # Manual stock edit after May 10 stocktake blocks reversing May 10 stocktake (409)
    assert client.patch(f"/api/items/{beans['id']}", json={"current_stock": 950}).status_code == 200
    assert client.post(f"/api/inventory/stocktakes/{st_id}/reverse").status_code == 409

    # Header-vs-line rounding reconciliation on sales_batches & stocktakes
    sale = client.post(
        "/api/sales",
        json={
            "source": "manual",
            "lines": [
                {"pos_name": f"B{i}", "quantity": 1, "unit_price": 2.0, "target_type": "item", "target_id": beans["id"]}
                for i in range(10)
            ],
        },
    ).json()
    assert sale["total_cogs"] == pytest.approx(sum(ln["total_cogs"] for ln in sale["lines"]))


def test_round2_migration_upgrade_cyrillic_mappings_and_boundary_dates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite3

    from alembic import command

    from app.db import make_alembic_config

    mig_db = tmp_path / "upgrade_stage2.db"
    cfg = make_alembic_config(mig_db)
    cfg.attributes["backup_done"] = True
    command.upgrade(cfg, "0001_initial_schema")

    conn = sqlite3.connect(str(mig_db))
    try:
        conn.execute(
            "INSERT INTO items (name, item_type, unit, track_stock, current_stock, purchase_price, "
            "min_stock, notes, is_active, created_at, updated_at) "
            "VALUES ('Initial Milk', 'ingredient', 'ml', 1, 1000, 0.04, 0, '', 1, '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO pos_name_mappings (pos_name, target_type, target_id, created_at) "
            "VALUES ('Капучино', 'item', 1, '2026-01-01'), ('капучино', 'item', 1, '2026-01-02')"
        )
        conn.commit()
    finally:
        conn.close()

    monkeypatch.setattr(settings, "db_path", mig_db)
    app = create_app()
    with TestClient(app) as tc:
        # 0001 DB upgraded cleanly to HEAD: GET /api/items, receipts, and Cyrillic mapping dedup all succeed
        items_res = tc.get("/api/items")
        assert items_res.status_code == 200
        item_id = items_res.json()[0]["id"]
        assert (
            tc.post(
                "/api/stock/receipts", json={"lines": [{"item_id": item_id, "quantity": 100, "unit_cost": 0.05}]}
            ).status_code
            == 201
        )
        assert len(tc.get("/api/sales/mappings").json()) == 1
        assert (
            tc.post(
                "/api/sales/mappings", json={"pos_name": "капучино", "target_type": "item", "target_id": item_id}
            ).status_code
            == 200
        )

        # Boundary dates return 400/422 instead of Windows OSError/OverflowError 500
        assert (
            tc.get("/api/inventory/report", params={"date_from": "0026-05-01", "date_to": "0026-05-31"}).status_code
            == 400
        )
        assert (
            tc.get("/api/inventory/report", params={"date_from": "2026-01-01", "date_to": "9999-12-31"}).status_code
            == 400
        )
        assert (
            tc.get("/api/finances/summary", params={"date_from": "1969-01-01", "date_to": "2026-01-01"}).status_code
            == 400
        )
        assert (
            tc.post(
                "/api/stock/receipts",
                json={"occurred_at": "1969-12-31T12:00:00", "lines": [{"item_id": item_id, "quantity": 1}]},
            ).status_code
            == 422
        )


def test_round2_pos_parser_refunds_currency_headers_discounts_and_overflow() -> None:
    # 1. Currency-formatted & thousands-separated strings parse cleanly
    assert _to_float("$5.00") == pytest.approx(5.0)
    assert _to_float("120,00 ₴") == pytest.approx(120.0)
    assert _to_float("1,234.50") == pytest.approx(1234.5)
    assert _to_float("1.234,50") == pytest.approx(1234.5)
    assert _to_float(1e200) is None

    # 2. Generic Excel: Discount / Unit Cost ignored, currency parsed, unparseable garbage skipped
    wb = Workbook()
    ws = wb.active
    ws.append(["Item", "Discount", "Qty", "Unit Cost", "Price", "Total"])
    ws.append(["Latte", 5, 10, 2.5, "$6.00", "$60.00"])
    ws.append(["Cake", 0, 2, 1.0, "120,00 ₴", "240,00 ₴"])
    ws.append(["BadRow", 0, 3, 1.0, "N/A", "N/A"])
    buf = io.BytesIO()
    wb.save(buf)
    parsed = parse_sales_excel(buf.getvalue())
    assert len(parsed.rows) == 2
    assert (
        parsed.rows[0].pos_name == "Latte"
        and parsed.rows[0].quantity == pytest.approx(10.0)
        and parsed.rows[0].line_total == pytest.approx(60.0)
    )
    assert (
        parsed.rows[1].pos_name == "Cake"
        and parsed.rows[1].unit_price == pytest.approx(120.0)
        and parsed.rows[1].line_total == pytest.approx(240.0)
    )

    # 3. UA PRRO: negative Cost refund skipped; full-price and discounted rows kept as separate effective-price tiers
    wb2 = Workbook()
    ws2 = wb2.active
    ws2.append(["NumFiscal", "OrderDateTime", "DocumentType", "DocumentSubType", "WareName", "Amount", "Price", "Cost"])
    ws2.append(["301", "2026-05-10 10:00:00", "SaleGoods", "CheckGoods", "Latte", 1, 70.0, 70.0])
    ws2.append(["302", "2026-05-10 10:05:00", "SaleGoods", "CheckGoods", "Latte", 1, 70.0, 56.0])
    ws2.append(["303", "2026-05-10 10:10:00", "SaleGoods", "CheckGoods", "Latte", 1, 70.0, -70.0])
    buf2 = io.BytesIO()
    wb2.save(buf2)
    p2 = parse_sales_excel(buf2.getvalue())
    assert len(p2.rows) == 2
    prices = sorted(r.unit_price for r in p2.rows)
    assert prices == pytest.approx([56.0, 70.0])
    for r in p2.rows:
        assert r.line_total == pytest.approx(r.quantity * r.unit_price)


def test_round2_ledger_drift_sales_contradiction_tiny_recipe_logo_and_params(client: TestClient) -> None:
    # 1. Opening stock rounds to 4 decimals -> ledger invariant holds cleanly
    spice = client.post(
        "/api/items",
        json={
            "name": "Spice",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 10.12346,
            "purchase_price": 0.5,
        },
    ).json()
    assert spice["current_stock"] == pytest.approx(10.1235)
    assert client.patch(f"/api/items/{spice['id']}", json={"current_stock": 10.1235}).status_code == 200
    movs = client.get("/api/stock/movements", params={"item_id": spice["id"]}).json()
    assert sum(m["quantity_delta"] for m in movs) == pytest.approx(10.1235)
    assert len(movs) == 1  # no bogus 0-delta adjustment row

    # 2. Sales batch rejects inflated line_total > qty * unit_price (400), allows discount <= qty * unit_price
    assert (
        client.post(
            "/api/sales",
            json={
                "source": "manual",
                "lines": [{"pos_name": "Spice", "quantity": 1, "unit_price": 5.0, "line_total": 9999.0}],
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/sales",
            json={
                "source": "manual",
                "lines": [{"pos_name": "Spice", "quantity": 1, "unit_price": 5.0, "line_total": 4.0}],
            },
        ).status_code
        == 201
    )

    # 3. Tiny recipe ingredient < 0.00005 rejected (400)
    assert (
        client.post(
            "/api/recipes",
            json={"name": "Tiny", "sale_price": 5.0, "ingredients": [{"item_id": spice["id"], "quantity": 0.00001}]},
        ).status_code
        == 400
    )

    # 4. Logo rejects truncated JPEG and GIF/HTML polyglot, serves valid PNG with nosniff
    assert (
        client.post("/api/settings/logo", files={"file": ("bad.jpg", b"\xff\xd8\xff", "image/jpeg")}).status_code == 400
    )
    assert (
        client.post(
            "/api/settings/logo", files={"file": ("bad.gif", b"GIF89a<html><script>alert(1)</script>;", "image/gif")}
        ).status_code
        == 400
    )
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
        b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    assert client.post("/api/settings/logo", files={"file": ("ok.png", png_bytes, "image/png")}).status_code == 200
    logo_resp = client.get("/api/settings/logo")
    assert logo_resp.headers.get("x-content-type-options") == "nosniff"

    # 5. Invalid item_type / movement_type filters return 422
    assert client.get("/api/items", params={"item_type": "bogus"}).status_code == 422
    assert client.get("/api/stock/movements", params={"movement_type": "bogus"}).status_code == 422


def test_known_bugs_fixes_backend_and_scripts(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.updater import _apply_post_pull_steps

    # 1. SQL-level list_mappings_paged: Cyrillic search, LIKE wildcard escape, target_name sort
    m_item = client.post(
        "/api/items",
        json={"name": "Сироп 100%", "item_type": "ingredient", "unit": "ml", "purchase_price": 0.1},
    ).json()
    m_rec = client.post(
        "/api/recipes",
        json={"name": "Айс Латте", "sale_price": 75.0, "ingredients": [{"item_id": m_item["id"], "quantity": 20}]},
    ).json()
    client.post(
        "/api/sales/mappings",
        json={"pos_name": "POS_Syrup", "target_type": "item", "target_id": m_item["id"]},
    )
    client.post(
        "/api/sales/mappings",
        json={"pos_name": "POS_Ice", "target_type": "recipe", "target_id": m_rec["id"]},
    )
    pct_page = client.get("/api/sales/mappings/paged", params={"search": "100%"}).json()
    assert pct_page["total"] == 1
    assert pct_page["items"][0]["target_name"] == "Сироп 100%"
    sorted_page = client.get(
        "/api/sales/mappings/paged",
        params={"sort_by": "target_name", "sort_dir": "asc", "page_size": 1},
    ).json()
    assert sorted_page["total"] == 2
    assert sorted_page["total_pages"] == 2
    assert sorted_page["items"][0]["target_name"] == "Айс Латте"

    # 2. PATCH /api/finances/revenues/{id} moves date cleanly and rejects collisions (409)
    rev1 = client.post(
        "/api/finances/revenues",
        json={"revenue_date": "2026-06-10", "cash_amount": 100.0, "card_amount": 50.0, "receipts_count": 10},
    ).json()
    rev2 = client.post(
        "/api/finances/revenues",
        json={"revenue_date": "2026-06-11", "cash_amount": 200.0, "card_amount": 0.0, "receipts_count": 12},
    ).json()
    # Moving rev1 onto rev2's date returns 409
    assert (
        client.patch(
            f"/api/finances/revenues/{rev1['id']}",
            json={"revenue_date": "2026-06-11", "cash_amount": 100.0, "card_amount": 50.0, "receipts_count": 10},
        ).status_code
        == 409
    )
    # Moving rev1 to a free date updates in place without duplicating rows
    moved = client.patch(
        f"/api/finances/revenues/{rev1['id']}",
        json={"revenue_date": "2026-06-12", "cash_amount": 120.0, "card_amount": 50.0, "receipts_count": 11},
    )
    assert moved.status_code == 200
    assert moved.json()["revenue_date"] == "2026-06-12"
    all_revs = client.get("/api/finances/revenues", params={"date_from": "2026-06-01", "date_to": "2026-06-30"}).json()
    assert sorted(r["revenue_date"] for r in all_revs) == ["2026-06-11", "2026-06-12"]
    assert rev2["id"] != rev1["id"]

    # 12. FinanceSummary.expenses_count returns full unfiltered monthly count
    client.post(
        "/api/finances/expenses",
        json={"expense_date": "2026-06-10", "category": "recurring", "title": "Rent", "amount": 500.0},
    )
    client.post(
        "/api/finances/expenses",
        json={"expense_date": "2026-06-11", "category": "one_off", "title": "Repair", "amount": 50.0},
    )
    fin_sum = client.get("/api/finances/summary", params={"date_from": "2026-06-01", "date_to": "2026-06-30"}).json()
    assert fin_sum["expenses_count"] == 2

    # 3. SQLite AUTOINCREMENT prevents reusing deleted item/recipe IDs
    temp_item = client.post(
        "/api/items",
        json={"name": "Disposable Item", "item_type": "ingredient", "unit": "g"},
    ).json()
    deleted_id = temp_item["id"]
    assert client.delete(f"/api/items/{deleted_id}").status_code == 204
    next_item = client.post(
        "/api/items",
        json={"name": "Next Item", "item_type": "ingredient", "unit": "g"},
    ).json()
    assert next_item["id"] > deleted_id

    # 4. Deep PNG CRC32 / corrupt zlib IDAT rejected (400)
    bad_crc_png = (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x00\x00\x00\x00"
        b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    assert (
        client.post("/api/settings/logo", files={"file": ("badcrc.png", bad_crc_png, "image/png")}).status_code == 400
    )
    bad_jpeg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
    assert client.post("/api/settings/logo", files={"file": ("nosof.jpg", bad_jpeg, "image/jpeg")}).status_code == 400

    # 6. updater.py blocks detached HEAD / wrong branch AND restores frontend/dist on failed build
    def fake_detached(
        cmd: list[str],
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        *,
        log: object = None,
    ) -> subprocess.CompletedProcess[str]:
        if cmd[:3] == ["git", "remote", "get-url"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/Neketek/ShopMonitor.git\n", stderr="")
        if cmd[:2] == ["git", "fetch"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd == ["git", "rev-parse", "--short", "HEAD"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="aaaa111\n", stderr="")
        if cmd == ["git", "rev-parse", "HEAD"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="aaaa111111111111111111111111111111111111\n", stderr="")
        if cmd == ["git", "rev-parse", "origin/main"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="bbbb222222222222222222222222222222222222\n", stderr="")
        if cmd[:3] == ["git", "rev-list", "--count"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="1\n", stderr="")
        if cmd[:3] == ["git", "symbolic-ref", "--short"]:
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        raise AssertionError(f"Unexpected cmd: {cmd}")

    monkeypatch.setattr("scripts.updater._run", fake_detached)
    with pytest.raises(RuntimeError, match="detached HEAD"):
        check_or_update(apply_update=True, log=lambda _: None)

    # frontend/dist backup is restored if _build_frontend_bundle fails mid-update
    fake_root = tmp_path / "dist_rollback"
    (fake_root / ".venv" / "Scripts").mkdir(parents=True)
    (fake_root / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    (fake_root / "frontend" / "dist").mkdir(parents=True)
    (fake_root / "frontend" / "package.json").write_text("{}", encoding="utf-8")
    (fake_root / "frontend" / "dist" / "index.html").write_text("OLD_DIST", encoding="utf-8")
    monkeypatch.setattr("scripts.updater._run_migrations", lambda **_: None)
    monkeypatch.setattr(
        "scripts.updater._build_frontend_bundle",
        lambda **_: (_ for _ in ()).throw(RuntimeError("vite failed")),
    )
    with pytest.raises(RuntimeError, match="vite failed"):
        _apply_post_pull_steps({"frontend/src/App.tsx"}, log=lambda _: None, root_dir=fake_root)
    assert (fake_root / "frontend" / "dist" / "index.html").read_text(encoding="utf-8") == "OLD_DIST"


def test_round3_accounting_ledger_parser_and_logo_integrity(client: TestClient) -> None:
    import io
    import struct
    import zipfile
    import zlib

    from openpyxl import Workbook

    # 1. H1A: Interleaved backdated receipt reversal restores original purchase_price cleanly
    it_a = client.post(
        "/api/items",
        json={"name": "H1A Beans", "item_type": "ingredient", "unit": "g", "purchase_price": 10.0},
    ).json()
    r1 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-10T10:00:00+00:00",
            "lines": [{"item_id": it_a["id"], "quantity": 10, "unit_cost": 20.0}],
        },
    ).json()[0]
    r2 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-05T10:00:00+00:00",
            "lines": [{"item_id": it_a["id"], "quantity": 10, "unit_cost": 15.0}],
        },
    ).json()[0]
    assert client.get(f"/api/items/{it_a['id']}").json()["purchase_price"] == pytest.approx(20.0)
    assert client.post(f"/api/stock/movements/{r1['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{it_a['id']}").json()["purchase_price"] == pytest.approx(15.0)
    assert client.post(f"/api/stock/movements/{r2['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{it_a['id']}").json()["purchase_price"] == pytest.approx(10.0)

    # 2. H1B: Reversing promoted backdated receipt falls back to earlier active backdated receipt (15.0, not 10.0)
    it_b = client.post(
        "/api/items",
        json={"name": "H1B Milk", "item_type": "ingredient", "unit": "ml", "purchase_price": 10.0},
    ).json()
    rb1 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-10T10:00:00+00:00",
            "lines": [{"item_id": it_b["id"], "quantity": 10, "unit_cost": 20.0}],
        },
    ).json()[0]
    rb2 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-05T10:00:00+00:00",
            "lines": [{"item_id": it_b["id"], "quantity": 10, "unit_cost": 15.0}],
        },
    ).json()[0]
    rb3 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-08T10:00:00+00:00",
            "lines": [{"item_id": it_b["id"], "quantity": 10, "unit_cost": 17.0}],
        },
    ).json()[0]
    assert client.post(f"/api/stock/movements/{rb1['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{it_b['id']}").json()["purchase_price"] == pytest.approx(17.0)
    assert client.post(f"/api/stock/movements/{rb3['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{it_b['id']}").json()["purchase_price"] == pytest.approx(15.0)
    assert client.post(f"/api/stock/movements/{rb2['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{it_b['id']}").json()["purchase_price"] == pytest.approx(10.0)

    # 3. H1C: Reversing a receipt that changed sale_price reverts it even when a newer receipt had sale_price=None
    it_c = client.post(
        "/api/items",
        json={"name": "H1C Bar", "item_type": "resale", "unit": "pcs", "purchase_price": 10.0, "sale_price": 50.0},
    ).json()
    rc1 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-01T10:00:00+00:00",
            "lines": [{"item_id": it_c["id"], "quantity": 5, "unit_cost": 11.0, "sale_price": 60.0}],
        },
    ).json()[0]
    client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-02T10:00:00+00:00",
            "lines": [{"item_id": it_c["id"], "quantity": 5, "unit_cost": 12.0}],
        },
    )
    assert client.get(f"/api/items/{it_c['id']}").json()["sale_price"] == pytest.approx(60.0)
    assert client.post(f"/api/stock/movements/{rc1['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{it_c['id']}").json()["sale_price"] == pytest.approx(50.0)

    # 4. H2: Reversing initial opening-stock receipt is blocked (409) after a stocktake
    it_init = client.post(
        "/api/items",
        json={"name": "H2 Flour", "item_type": "ingredient", "unit": "g", "current_stock": 500, "purchase_price": 0.05},
    ).json()
    init_movs = client.get("/api/stock/movements", params={"item_id": it_init["id"]}).json()
    init_mov_id = init_movs[0]["id"]
    st_res = client.post(
        "/api/inventory/stocktakes",
        json={"counted_at": "2026-08-01T12:00:00+00:00", "lines": [{"item_id": it_init["id"], "actual_qty": 450}]},
    )
    assert st_res.status_code == 201
    assert client.post(f"/api/stock/movements/{init_mov_id}/reverse").status_code == 409

    # 5. H3: Equal-timestamp receipt recorded before a stocktake cannot be reversed after that stocktake (409)
    it_eq = client.post(
        "/api/items",
        json={"name": "H3 Sugar", "item_type": "ingredient", "unit": "g", "purchase_price": 0.02},
    ).json()
    eq_ts = "2026-07-01T12:00:00+00:00"
    eq_rcpt = client.post(
        "/api/stock/receipts",
        json={"occurred_at": eq_ts, "lines": [{"item_id": it_eq["id"], "quantity": 100, "unit_cost": 0.03}]},
    ).json()[0]
    assert (
        client.post(
            "/api/inventory/stocktakes",
            json={"counted_at": eq_ts, "lines": [{"item_id": it_eq["id"], "actual_qty": 90}]},
        ).status_code
        == 201
    )
    assert client.post(f"/api/stock/movements/{eq_rcpt['id']}/reverse").status_code == 409

    # 6. H4: Manual stock PATCH blocked (409) when a newer/future stocktake exists for the item
    it_man = client.post(
        "/api/items",
        json={"name": "H4 Syrup", "item_type": "ingredient", "unit": "ml", "current_stock": 100, "purchase_price": 0.1},
    ).json()
    assert (
        client.post(
            "/api/inventory/stocktakes",
            json={"counted_at": "2029-01-01T00:00:00+00:00", "lines": [{"item_id": it_man["id"], "actual_qty": 80}]},
        ).status_code
        == 201
    )
    assert client.patch(f"/api/items/{it_man['id']}", json={"current_stock": 120}).status_code == 409

    # 7. H5: Partial PATCH /api/finances/revenues/{id} preserves omitted fields
    rev = client.post(
        "/api/finances/revenues",
        json={
            "revenue_date": "2026-09-01",
            "cash_amount": 150.0,
            "card_amount": 250.0,
            "receipts_count": 18,
            "note": "Initial",
        },
    ).json()
    patched_rev = client.patch(
        f"/api/finances/revenues/{rev['id']}",
        json={"revenue_date": "2026-09-02"},
    )
    assert patched_rev.status_code == 200
    pr = patched_rev.json()
    assert pr["revenue_date"] == "2026-09-02"
    assert pr["cash_amount"] == pytest.approx(150.0)
    assert pr["card_amount"] == pytest.approx(250.0)
    assert pr["receipts_count"] == 18
    assert pr["note"] == "Initial"

    # 8. M1 + M5: Dashboard avg margin skips empty placeholder recipes; archived tracked ingredient blocks sales
    it_coffee = client.post(
        "/api/items",
        json={
            "name": "M1 Coffee",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 1000,
            "purchase_price": 1.0,
        },
    ).json()
    rec_real = client.post(
        "/api/recipes",
        json={
            "name": "Real Espresso",
            "sale_price": 40.0,
            "ingredients": [{"item_id": it_coffee["id"], "quantity": 20}],
        },
    ).json()
    # Real Espresso: cost=20, sale=40 -> margin=50%
    client.post(
        "/api/recipes",
        json={"name": "Future Placeholder", "sale_price": 100.0, "ingredients": []},
    )
    dash = client.get("/api/dashboard").json()
    assert dash["avg_recipe_margin_percent"] == pytest.approx(50.0)

    # Archiving tracked ingredient blocks selling active recipe (M5)
    assert client.patch(f"/api/items/{it_coffee['id']}", json={"is_active": False}).status_code == 200
    archived_sale = client.post(
        "/api/sales",
        json={
            "source": "manual",
            "lines": [
                {
                    "pos_name": "Real Espresso",
                    "quantity": 1,
                    "unit_price": 40.0,
                    "target_type": "recipe",
                    "target_id": rec_real["id"],
                }
            ],
        },
    )
    assert archived_sale.status_code == 400
    assert "archived" in archived_sale.json()["detail"].lower()

    # 9. M2 + M3: Generic sheet Price=0/Total=150 passes preview & posts cleanly; >200 ingredients rejected (422)
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["Name", "Qty", "Price", "Total"])
    ws.append(["Bulk Promo", 2, 0, 150])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    prev = client.post(
        "/api/sales/import/preview",
        files={
            "file": (
                "promo.xlsx",
                xlsx_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert prev.status_code == 200
    prow = prev.json()["rows"][0]
    assert prow["unit_price"] == pytest.approx(75.0)
    assert (
        client.post(
            "/api/sales",
            json={
                "source": "excel",
                "lines": [
                    {
                        "pos_name": prow["pos_name"],
                        "quantity": prow["quantity"],
                        "unit_price": prow["unit_price"],
                        "line_total": prow["line_total"],
                    }
                ],
            },
        ).status_code
        == 201
    )

    too_many_ing = client.post(
        "/api/recipes",
        json={
            "name": "Huge Recipe",
            "sale_price": 10,
            "ingredients": [{"item_id": it_a["id"], "quantity": 1} for _ in range(201)],
        },
    )
    assert too_many_ing.status_code == 422

    # Uncompressed ZIP bomb guard (>50 MB)
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"0" * (52 * 1024 * 1024))
    bomb_res = client.post(
        "/api/sales/import/preview",
        files={
            "file": (
                "bomb.xlsx",
                bomb_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert bomb_res.status_code == 400
    assert "uncompressed" in bomb_res.json()["detail"].lower()

    # 10. M4: Hardened PNG/JPEG/WebP/GIF validators
    def _png_chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
    valid_idat = _png_chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
    iend = _png_chunk(b"IEND", b"")

    # PNG with <script> in tEXt chunk rejected
    poly_png = (
        b"\x89PNG\r\n\x1a\n" + ihdr + _png_chunk(b"tEXt", b"Comment\x00<script>alert(1)</script>") + valid_idat + iend
    )
    assert client.post("/api/settings/logo", files={"file": ("poly.png", poly_png, "image/png")}).status_code == 400

    # PNG with truncated IDAT (missing Adler-32 / EOF) rejected
    trunc_zlib = zlib.compress(b"\x00\xff\x00\x00\xff")[:-4]
    trunc_png = b"\x89PNG\r\n\x1a\n" + ihdr + _png_chunk(b"IDAT", trunc_zlib) + iend
    assert client.post("/api/settings/logo", files={"file": ("trunc.png", trunc_png, "image/png")}).status_code == 400

    # JPEG with <script> inside post-SOS scan rejected
    bad_jpg = (
        b"\xff\xd8"
        b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00"
        b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"
        b"<script>alert(1)</script>"
        b"\xff\xd9"
    )
    assert client.post("/api/settings/logo", files={"file": ("poly.jpg", bad_jpg, "image/jpeg")}).status_code == 400

    # Fake WebP rejected, valid WebP VP8L containing raw '<svg' pixel bytes accepted
    fake_webp = b"RIFF" + struct.pack("<I", 20) + b"WEBP" + b"VP8 " + struct.pack("<I", 8) + b"garbage!"
    assert client.post("/api/settings/logo", files={"file": ("fake.webp", fake_webp, "image/webp")}).status_code == 400

    vp8l_payload = b"\x2f\x00\x00\x00\x10<svg"  # signature 0x2f + arbitrary pixel bytes containing '<svg'
    vp8l_chunk = (
        b"VP8L" + struct.pack("<I", len(vp8l_payload)) + vp8l_payload + (b"\x00" if len(vp8l_payload) & 1 else b"")
    )
    valid_webp = b"RIFF" + struct.pack("<I", 4 + len(vp8l_chunk)) + b"WEBP" + vp8l_chunk
    assert client.post("/api/settings/logo", files={"file": ("ok.webp", valid_webp, "image/webp")}).status_code == 200

    # GIF without Image Descriptor rejected; valid 1x1 GIF accepted; GIF with <script> comment rejected
    no_img_gif = b"GIF89a\x01\x00\x01\x00\x00\x00\x00\x3b"
    assert client.post("/api/settings/logo", files={"file": ("empty.gif", no_img_gif, "image/gif")}).status_code == 400
    valid_gif = (
        b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff"
        b"\x2c\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b"
    )
    assert client.post("/api/settings/logo", files={"file": ("ok.gif", valid_gif, "image/gif")}).status_code == 200
    comment_payload = b"<script>alert(1)</script>"
    comment_gif = valid_gif[:-1] + b"\x21\xfe" + bytes([len(comment_payload)]) + comment_payload + b"\x00\x3b"
    assert client.post("/api/settings/logo", files={"file": ("bad.gif", comment_gif, "image/gif")}).status_code == 400

    # 11. L1: POST /api/stock/receipts with empty comment="" preserves non-empty note
    r_note = client.post(
        "/api/stock/receipts",
        json={
            "comment": "",
            "note": "Legacy Note Preserved",
            "lines": [{"item_id": it_a["id"], "quantity": 1, "unit_cost": 10.0}],
        },
    )
    assert r_note.status_code == 201
    assert r_note.json()[0]["reason"] == "Legacy Note Preserved"


def test_reversals_hidden_by_default_and_reversed_at_attached(client: TestClient) -> None:
    """Standalone reversal rows are hidden by default while reversed_at is attached to canceled entries."""
    beans = client.post(
        "/api/items",
        json={
            "name": "Reversal Test Beans",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 500.0,
            "purchase_price": 0.05,
        },
    ).json()
    recipe = client.post(
        "/api/recipes",
        json={
            "name": "Reversal Test Espresso",
            "sale_price": 3.0,
            "ingredients": [{"item_id": beans["id"], "quantity": 20.0}],
        },
    ).json()

    # 1. Create and reverse a receipt, write-off, sales batch, and stocktake (plus an active receipt)
    rcpt_rev = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": beans["id"], "quantity": 200.0, "unit_cost": 0.06}]},
    ).json()[0]
    rcpt_active = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": beans["id"], "quantity": 100.0, "unit_cost": 0.06}]},
    ).json()[0]
    wo_rev = client.post(
        "/api/stock/writeoffs",
        json={"lines": [{"item_id": beans["id"], "quantity": 50.0, "reason": "Spill"}]},
    ).json()[0]
    sale_rev = client.post(
        "/api/sales",
        json={
            "source": "manual",
            "lines": [
                {
                    "pos_name": "Reversal Test Espresso",
                    "quantity": 2,
                    "unit_price": 3.0,
                    "target_type": "recipe",
                    "target_id": recipe["id"],
                }
            ],
        },
    ).json()
    sale_unmapped = client.post(
        "/api/sales",
        json={
            "source": "manual",
            "lines": [{"pos_name": "Unmapped Promo", "quantity": 1, "unit_price": 1.0}],
        },
    ).json()
    st_rev = client.post(
        "/api/inventory/stocktakes",
        json={"lines": [{"item_id": beans["id"], "actual_qty": 700.0}]},
    ).json()
    st_zero = client.post(
        "/api/inventory/stocktakes",
        json={"lines": [{"item_id": beans["id"], "actual_qty": 700.0}]},
    ).json()

    # Reverse stocktakes newest-first, then sales, write-off, and receipt
    st_zero_rev_resp = client.post(f"/api/inventory/stocktakes/{st_zero['id']}/reverse")
    assert st_zero_rev_resp.status_code == 200
    assert st_zero_rev_resp.json()["is_reversed"] is True
    st_zero_reversed_at = st_zero_rev_resp.json()["reversed_at"]
    assert st_zero_reversed_at is not None  # persisted directly on stocktakes even when zero-diff

    st_rev_resp = client.post(f"/api/inventory/stocktakes/{st_rev['id']}/reverse")
    assert st_rev_resp.status_code == 200
    st_reversed_at = st_rev_resp.json()["reversed_at"]
    assert st_reversed_at is not None

    sale_unmapped_rev = client.post(f"/api/sales/{sale_unmapped['id']}/reverse")
    assert sale_unmapped_rev.status_code == 200
    assert sale_unmapped_rev.json()["is_reversed"] is True
    sale_unmapped_reversed_at = sale_unmapped_rev.json()["reversed_at"]
    assert sale_unmapped_reversed_at is not None

    sale_rev_resp = client.post(f"/api/sales/{sale_rev['id']}/reverse")
    assert sale_rev_resp.status_code == 200
    sale_reversed_at = sale_rev_resp.json()["reversed_at"]
    assert sale_reversed_at is not None

    wo_rev_resp = client.post(f"/api/stock/movements/{wo_rev['id']}/reverse")
    assert wo_rev_resp.status_code == 200
    wo_reversed_at = wo_rev_resp.json()["occurred_at"]

    rcpt_rev_resp = client.post(f"/api/stock/movements/{rcpt_rev['id']}/reverse")
    assert rcpt_rev_resp.status_code == 200
    rcpt_reversed_at = rcpt_rev_resp.json()["occurred_at"]

    # 2. Default movement lists hide standalone reversal rows and attach reversed_at
    mvs_default = client.get("/api/stock/movements", params={"item_id": beans["id"]}).json()
    assert all(m["movement_type"] != "reversal" for m in mvs_default)

    mvs_paged = client.get(
        "/api/stock/movements/paged",
        params={"item_id": beans["id"], "page": 1, "page_size": 50},
    ).json()
    assert mvs_paged["total"] == len(mvs_default)
    assert all(m["movement_type"] != "reversal" for m in mvs_paged["items"])

    by_id = {m["id"]: m for m in mvs_paged["items"]}
    assert by_id[rcpt_rev["id"]]["is_reversed"] is True
    assert by_id[rcpt_rev["id"]]["reversed_at"] == rcpt_reversed_at
    assert by_id[rcpt_active["id"]]["is_reversed"] is False
    assert by_id[rcpt_active["id"]]["reversed_at"] is None
    assert by_id[wo_rev["id"]]["is_reversed"] is True
    assert by_id[wo_rev["id"]]["reversed_at"] == wo_reversed_at

    sale_mov = next(m for m in mvs_paged["items"] if m["movement_type"] == "sale")
    assert sale_mov["is_reversed"] is True
    assert sale_mov["reversed_at"] == sale_reversed_at

    st_mov = next(m for m in mvs_paged["items"] if m["movement_type"] == "inventory_adjust")
    assert st_mov["is_reversed"] is True
    assert st_mov["reversed_at"] == st_reversed_at

    # 3. Explicit include_reversals=true and movement_type=reversal still expose immutable ledger entries
    mvs_with_rev = client.get(
        "/api/stock/movements",
        params={"item_id": beans["id"], "include_reversals": True},
    ).json()
    rev_only = client.get(
        "/api/stock/movements",
        params={"item_id": beans["id"], "movement_type": "reversal"},
    ).json()
    assert len(rev_only) == 4
    assert len(mvs_with_rev) == len(mvs_default) + 4

    # 4. Sales and stocktakes list/paged/detail endpoints also attach reversed_at
    sales_paged = client.get("/api/sales/paged", params={"page": 1, "page_size": 20}).json()["items"]
    sales_by_id = {b["id"]: b for b in sales_paged}
    assert sales_by_id[sale_rev["id"]]["reversed_at"] == sale_reversed_at
    assert sales_by_id[sale_unmapped["id"]]["reversed_at"] == sale_unmapped_reversed_at
    assert client.get(f"/api/sales/{sale_rev['id']}").json()["reversed_at"] == sale_reversed_at

    st_paged = client.get("/api/inventory/stocktakes/paged", params={"page": 1, "page_size": 20}).json()["items"]
    st_by_id = {s["id"]: s for s in st_paged}
    assert st_by_id[st_rev["id"]]["reversed_at"] == st_reversed_at
    assert st_by_id[st_zero["id"]]["reversed_at"] == st_zero_reversed_at


def test_integrity_unit_lock_utility_flip_and_archived_guards(client: TestClient) -> None:
    # 1. C3: Fresh item with 0 stock and no history allows unit edit, then locks once used
    fresh = client.post(
        "/api/items",
        json={
            "name": "Fresh Syrup",
            "item_type": "ingredient",
            "unit": "ml",
            "current_stock": 0,
            "purchase_price": 0.1,
        },
    ).json()
    assert client.patch(f"/api/items/{fresh['id']}", json={"unit": "g"}).status_code == 200

    # Adding a package locks unit changes
    pkg = client.post(
        "/api/packages",
        json={"item_id": fresh["id"], "name": "Bottle 700g", "quantity_in_base": 700},
    ).json()
    assert client.patch(f"/api/items/{fresh['id']}", json={"unit": "ml"}).status_code == 409
    # Also cannot flip to utility while package exists (M1)
    assert client.patch(f"/api/items/{fresh['id']}", json={"item_type": "utility"}).status_code == 409
    assert client.delete(f"/api/packages/{pkg['id']}").status_code == 204

    # Recording a receipt locks unit permanently (even if stock later returns to 0)
    r = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": fresh["id"], "quantity": 100, "unit_cost": 0.1}]},
    )
    assert r.status_code == 201
    assert client.patch(f"/api/items/{fresh['id']}", json={"unit": "ml"}).status_code == 409

    # 2. M1 + L1: Utility item used in a sold recipe cannot flip to tracked; archived utility blocks recipe sale
    elec = client.post(
        "/api/items",
        json={"name": "Grinder Power", "item_type": "utility", "unit": "portion", "purchase_price": 0.25},
    ).json()
    latte = client.post(
        "/api/recipes",
        json={
            "name": "Power Latte",
            "sale_price": 5.0,
            "ingredients": [{"item_id": elec["id"], "quantity": 1}],
        },
    ).json()
    s = client.post(
        "/api/sales",
        json={
            "source": "manual",
            "lines": [
                {
                    "pos_name": "Power Latte",
                    "quantity": 1,
                    "unit_price": 5.0,
                    "target_type": "recipe",
                    "target_id": latte["id"],
                }
            ],
        },
    )
    assert s.status_code == 201
    assert client.patch(f"/api/items/{elec['id']}", json={"item_type": "ingredient"}).status_code == 409

    # Archive utility item -> selling recipe containing archived utility item is blocked (400)
    assert client.patch(f"/api/items/{elec['id']}", json={"is_active": False}).status_code == 200
    assert (
        client.post(
            "/api/sales",
            json={
                "source": "manual",
                "lines": [
                    {
                        "pos_name": "Power Latte",
                        "quantity": 1,
                        "unit_price": 5.0,
                        "target_type": "recipe",
                        "target_id": latte["id"],
                    }
                ],
            },
        ).status_code
        == 400
    )

    # 3. L1: Archived tracked item blocks manual stock edit (400)
    assert client.patch(f"/api/items/{fresh['id']}", json={"is_active": False}).status_code == 200
    assert client.patch(f"/api/items/{fresh['id']}", json={"current_stock": 50}).status_code == 400


def test_integrity_manual_edit_reversible_barrier_and_period_report(client: TestClient) -> None:
    milk = client.post(
        "/api/items",
        json={
            "name": "Barrier Milk",
            "item_type": "ingredient",
            "unit": "ml",
            "current_stock": 1000,
            "purchase_price": 0.05,
        },
    ).json()

    # Receipt at T1
    r1 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-06-01T10:00:00+00:00",
            "lines": [{"item_id": milk["id"], "quantity": 500, "unit_cost": 0.05}],
        },
    ).json()[0]
    assert client.get(f"/api/items/{milk['id']}").json()["current_stock"] == pytest.approx(1500.0)

    # Manual stock edit at now (drops stock 1500 -> 1300 => loss of 200 * 0.05 = 10.0)
    assert client.patch(f"/api/items/{milk['id']}", json={"current_stock": 1300}).status_code == 200
    mvs = client.get("/api/stock/movements", params={"item_id": milk["id"]}).json()
    manual_mv = next(
        m for m in mvs if m["movement_type"] == "inventory_adjust" and m["reference_type"] == "manual_edit"
    )
    assert manual_mv["quantity_delta"] == pytest.approx(-200.0)

    # H1B: Manual edit acts as chronology barrier against backdated writes AND reversing older receipt
    assert (
        client.post(
            "/api/stock/receipts",
            json={
                "occurred_at": "2026-06-02T10:00:00+00:00",
                "lines": [{"item_id": milk["id"], "quantity": 100, "unit_cost": 0.05}],
            },
        ).status_code
        == 409
    )
    assert client.post(f"/api/stock/movements/{r1['id']}/reverse").status_code == 409

    # M15: Period inventory report includes manual_adjustments_value in total_stock_out_value
    today_str = manual_mv["occurred_at"][:10]
    report = client.get(
        "/api/inventory/report",
        params={"date_from": "2026-01-01", "date_to": "2099-12-31"},
    ).json()
    assert report["manual_adjustments_value"] == pytest.approx(10.0)
    assert report["total_stock_out_value"] == pytest.approx(10.0)
    assert today_str

    # H1A: Reversing the manual_edit movement restores stock (1300 -> 1500), clears barrier & report value
    rev_manual = client.post(f"/api/stock/movements/{manual_mv['id']}/reverse")
    assert rev_manual.status_code == 200
    assert client.get(f"/api/items/{milk['id']}").json()["current_stock"] == pytest.approx(1500.0)
    report_after = client.get(
        "/api/inventory/report",
        params={"date_from": "2026-01-01", "date_to": "2099-12-31"},
    ).json()
    assert report_after["manual_adjustments_value"] == pytest.approx(0.0)
    assert report_after["total_stock_out_value"] == pytest.approx(0.0)

    # Now r1 can be reversed cleanly
    assert client.post(f"/api/stock/movements/{r1['id']}/reverse").status_code == 200
    assert client.get(f"/api/items/{milk['id']}").json()["current_stock"] == pytest.approx(1000.0)


def test_integrity_receipt_price_chain_and_cost_precision(client: TestClient) -> None:
    beans = client.post(
        "/api/items",
        json={
            "name": "Chain Beans",
            "item_type": "resale",
            "unit": "g",
            "current_stock": 0,
            "purchase_price": 0.10,
            "sale_price": 0.50,
        },
    ).json()
    pkg = client.post(
        "/api/packages",
        json={"item_id": beans["id"], "name": "Bag 300g", "quantity_in_base": 300},
    ).json()

    # Receipt R2 at May 10 (becomes latest: cost=0.20, sale=0.80)
    r2 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-10T10:00:00+00:00",
            "lines": [{"item_id": beans["id"], "quantity": 100, "unit_cost": 0.20, "sale_price": 0.80}],
        },
    ).json()[0]
    assert client.get(f"/api/items/{beans['id']}").json()["sale_price"] == pytest.approx(0.80)

    # H4A: Backdated Receipt R1 at May 5 with sale_price=0.60 must NOT overwrite current sale_price (0.80)
    r1 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-05T10:00:00+00:00",
            "lines": [{"item_id": beans["id"], "quantity": 100, "unit_cost": 0.15, "sale_price": 0.60}],
        },
    ).json()[0]
    cur = client.get(f"/api/items/{beans['id']}").json()
    assert cur["purchase_price"] == pytest.approx(0.20)
    assert cur["sale_price"] == pytest.approx(0.80)

    # H4C: Reversing unapplied backdated R1 must NOT corrupt R2's previous_unit_cost / previous_sale_price
    assert client.post(f"/api/stock/movements/{r1['id']}/reverse").status_code == 200
    assert client.post(f"/api/stock/movements/{r2['id']}/reverse").status_code == 200
    cur_after = client.get(f"/api/items/{beans['id']}").json()
    assert cur_after["purchase_price"] == pytest.approx(0.10)
    assert cur_after["sale_price"] == pytest.approx(0.50)

    # H4B: Manual purchase/sale price edit between backdated R3 and newer R4 is preserved when R4 is reversed
    r3 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2026-05-01T10:00:00+00:00",
            "lines": [{"item_id": beans["id"], "quantity": 100, "unit_cost": 0.12, "sale_price": 0.55}],
        },
    ).json()[0]
    assert r3["id"] > 0
    # Manual price update to 0.25 / 0.90 (now > 2026-05-01)
    assert (
        client.patch(f"/api/items/{beans['id']}", json={"purchase_price": 0.25, "sale_price": 0.90}).status_code == 200
    )
    # Newer receipt R4 (after manual edit) sets 0.30 / 1.00
    r4 = client.post(
        "/api/stock/receipts",
        json={
            "occurred_at": "2099-01-01T10:00:00+00:00",
            "lines": [{"item_id": beans["id"], "quantity": 100, "unit_cost": 0.30, "sale_price": 1.00}],
        },
    ).json()[0]
    assert client.post(f"/api/stock/movements/{r4['id']}/reverse").status_code == 200
    restored = client.get(f"/api/items/{beans['id']}").json()
    assert restored["purchase_price"] == pytest.approx(0.25)
    assert restored["sale_price"] == pytest.approx(0.90)

    # M14: Packaged unit_cost rounds cleanly to 6 decimals & unpackaged dual-cost uses total_cost/qty
    r_pkg = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": beans["id"], "quantity": 1, "package_id": pkg["id"], "unit_cost": 10.0}]},
    ).json()[0]
    assert r_pkg["unit_cost"] == pytest.approx(round(10.0 / 300.0, 6))
    r_dual = client.post(
        "/api/stock/receipts",
        json={"lines": [{"item_id": beans["id"], "quantity": 3, "unit_cost": 0.3333, "total_cost": 1.0}]},
    ).json()[0]
    assert r_dual["unit_cost"] == pytest.approx(round(1.0 / 3.0, 6))


def test_integrity_multiday_sales_barrier_stocktake_and_package_locks(client: TestClient) -> None:
    item = client.post(
        "/api/items",
        json={
            "name": "MultiDay Sugar",
            "item_type": "ingredient",
            "unit": "g",
            "current_stock": 1000,
            "purchase_price": 0.5,
        },
    ).json()
    other = client.post(
        "/api/items",
        json={"name": "Other Sugar", "item_type": "ingredient", "unit": "g", "current_stock": 0, "purchase_price": 0.5},
    ).json()
    pkg = client.post(
        "/api/packages",
        json={"item_id": item["id"], "name": "Pack 500g", "quantity_in_base": 500},
    ).json()

    # L4: Contradictory actual_qty + non-zero loose_qty rejected (400)
    assert (
        client.post(
            "/api/inventory/stocktakes",
            json={"lines": [{"item_id": item["id"], "actual_qty": 900, "loose_qty": 300}]},
        ).status_code
        == 400
    )

    # Stocktake on May 10 using package count
    st = client.post(
        "/api/inventory/stocktakes",
        json={
            "counted_at": "2026-05-10T12:00:00+00:00",
            "lines": [
                {
                    "item_id": item["id"],
                    "package_counts": [{"package_id": pkg["id"], "quantity": 2}],
                    "loose_qty": 0,
                }
            ],
        },
    )
    assert st.status_code == 201

    # M7: Package used in stocktake count_breakdown cannot be reassigned to another item (409)
    assert client.put(f"/api/packages/{pkg['id']}", json={"item_id": other["id"]}).status_code == 409

    # H7: Multi-day Excel batch straddling May 10 stocktake (May 1 .. May 15) is blocked (409)
    straddle = client.post(
        "/api/sales",
        json={
            "source": "excel",
            "date_from": "2026-05-01",
            "date_to": "2026-05-15",
            "occurred_at": "2026-05-15T12:00:00+00:00",
            "lines": [
                {
                    "pos_name": "MultiDay Sugar",
                    "quantity": 10,
                    "unit_price": 1.0,
                    "target_type": "item",
                    "target_id": item["id"],
                }
            ],
        },
    )
    assert straddle.status_code == 409

    # L4: Expense PATCH rejects blank expense_date (422)
    exp = client.post(
        "/api/finances/expenses",
        json={"expense_date": "2026-05-12", "category": "one_off", "title": "Repair", "amount": 50.0},
    ).json()
    assert client.patch(f"/api/finances/expenses/{exp['id']}", json={"expense_date": ""}).status_code == 422


def test_integrity_pos_parser_summary_refunds_flags_and_bounds() -> None:
    from fastapi import HTTPException

    from app.services.pos_parser import parse_sales_excel

    # 1. Generic format with "Amount" mapped to total, summary rows with punctuation skipped, refunds counted
    wb = Workbook()
    ws = wb.active
    ws.append(["Name", "Qty", "Price", "Amount"])
    ws.append(["Espresso", 2, 50.0, 100.0])
    ws.append(["Ітоговий кава", 1, 60.0, 60.0])  # valid product name, must NOT be skipped
    ws.append(["Latte Refund", -1, 70.0, -70.0])  # negative refund row -> skipped & counted
    ws.append(["Разом:", 2, 0, 160.0])  # summary row with colon -> skipped
    ws.append(["Всього за зміну", 2, 0, 160.0])  # summary prefix -> skipped
    buf = io.BytesIO()
    wb.save(buf)

    parsed = parse_sales_excel(buf.getvalue())
    names = {r.pos_name for r in parsed.rows}
    assert names == {"Espresso", "Ітоговий кава"}
    assert parsed.refund_rows_skipped == 1
    assert sum(r.line_total for r in parsed.rows) == pytest.approx(160.0)

    # 2. UA PRRO: falsy Revoked ("0.0", "-", "нет") kept, truthy Revoked skipped, float NumFiscal normalized,
    #    ReturnGoods skipped & counted
    wb2 = Workbook()
    ws2 = wb2.active
    ws2.append(
        [
            "NumFiscal",
            "OrderDateTime",
            "DocumentType",
            "DocumentSubType",
            "WareName",
            "Amount",
            "Price",
            "Cost",
            "Revoked",
        ]
    )
    ws2.append([123456.0, "2026-05-01 10:00:00", "SaleGoods", "CheckGoods", "Americano", 1, 45.0, 45.0, "0.0"])
    ws2.append(["123457", "2026-05-01 10:05:00", "SaleGoods", "CheckGoods", "Americano", 1, 45.0, 45.0, "-"])
    ws2.append(["123458", "2026-05-01 10:10:00", "SaleGoods", "CheckGoods", "Americano", 1, 45.0, 45.0, "нет"])
    ws2.append(["123459", "2026-05-01 10:15:00", "SaleGoods", "CheckGoods", "Cancelled", 1, 45.0, 45.0, "true"])
    ws2.append(["123460", "2026-05-01 10:20:00", "ReturnGoods", "CheckGoods", "Americano", 1, 45.0, 45.0, "0"])
    buf2 = io.BytesIO()
    wb2.save(buf2)

    parsed2 = parse_sales_excel(buf2.getvalue())
    assert parsed2.format_detected == "ua_prro"
    assert len(parsed2.rows) == 1
    assert parsed2.rows[0].pos_name == "Americano"
    assert parsed2.rows[0].quantity == pytest.approx(3.0)
    assert "123456" in parsed2.fiscal_receipt_ids
    assert "123456.0" not in parsed2.fiscal_receipt_ids
    assert parsed2.refund_rows_skipped == 1

    # 3. Quantity > MAX_SAFE_QTY and computed total > MAX_SAFE_FLOAT rejected cleanly with 400
    wb3 = Workbook()
    ws3 = wb3.active
    ws3.append(["Name", "Qty", "Price", "Total"])
    ws3.append(["OverflowQty", 1e10, 1.0, 1e10])
    buf3 = io.BytesIO()
    wb3.save(buf3)
    with pytest.raises(HTTPException) as exc_info:
        parse_sales_excel(buf3.getvalue())
    assert exc_info.value.status_code == 400

    wb4 = Workbook()
    ws4 = wb4.active
    ws4.append(["Name", "Qty", "Price"])
    ws4.append(["OverflowTotal", 1e8, 1e6])
    buf4 = io.BytesIO()
    wb4.save(buf4)
    with pytest.raises(HTTPException) as exc_info2:
        parse_sales_excel(buf4.getvalue())
    assert exc_info2.value.status_code == 400
