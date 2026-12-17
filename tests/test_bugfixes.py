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

    b2 = client.post("/api/sales", json=payload)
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
        if cmd[:2] == ["git", "status"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "diff" in cmd and "--name-only" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="app/main.py\n", stderr="")
        if cmd[:3] == ["git", "pull", "--ff-only"]:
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
    assert "read_versions" in str(read_versions)
