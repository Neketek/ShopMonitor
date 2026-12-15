---
description: Project rules, architecture conventions, and workflow guidelines for ShopMonitor.
---

# ShopMonitor — Agent Instructions

## 1. Workflow & Communication Rules
- **Verify "not live" before editing the initial migration:** While the app is pre-release, updating `alembic/versions/0001_initial_schema.py` in place is allowed. However, **before** every change that touches the database schema, explicitly verify with the user that the app is still not "live". Once live/released, never modify existing migrations — create a new incremental Alembic revision instead.
- **Discuss non-standard UI features before adding them:** Keep the UI strictly focused on production/spec features. Always ask the user before adding extra conveniences, buttons, or controls that are not part of the spec.
- **Keep test/demo utilities out of the app UI:** Demo data loaders or seed helpers belong strictly in standalone CLI scripts under `scripts/` (e.g., `scripts/seed_demo.py`), never as UI buttons or production API endpoints.
- **Iterate incrementally:** Prefer clean, scoped stages and reviewable changes rather than doing large unrelated changes all at once.

## 2. Database & Migration Rules
- **Schema source of truth:** Define all tables, constraints, and indexes in `app/models.py` (SQLAlchemy 2.0 declarative models) with explicit naming conventions.
- **Migrations via Alembic:** All schema changes are managed with Alembic (`alembic/`, configured with `render_as_batch=True` for SQLite compatibility and future Postgres portability). `init_db()` runs `alembic upgrade head` on startup.
- **Zero schema drift & release gate:** Keep `app/models.py` and Alembic migrations in sync so `alembic check` passes cleanly on a fresh database. **Migrations must always be generated and verified before any version bump or release commit.** Use `.venv\Scripts\python.exe scripts/set_version.py <version>` to bump the version consistently across all versioned files (`pyproject.toml`, `app/main.py`, `frontend/package.json`, `frontend/package-lock.json`, `uv.lock`).
- **Protect user data:** Never delete, overwrite, or reset `data/shopmonitor.db` without explicit user permission. Never modify files in `examples/`.

## 3. Tech Stack & Code Conventions
- **Backend:** Python 3.12, FastAPI, SQLite (WAL mode, `foreign_keys=ON`), Pydantic v2, SQLAlchemy 2.0 + Alembic. Keep host, port, and DB path env-configurable (`SHOPMONITOR_*` in `app/config.py`) so the app runs locally by default and stays ready for server hosting.
- **Frontend:** React + TypeScript + Vite + Tailwind CSS v4 + TanStack Query + Zustand + React Router under `frontend/`. Do not introduce vanilla-JS frontend code.
- **Single-command serving:** After any frontend edit, run `npm run build` inside `frontend/` so FastAPI serves the updated `frontend/dist` bundle via `uv run app` (or `.venv\Scripts\python.exe scripts/run_app.py`).
- **Bilingual UI (UA / EN):** Every user-facing string must be added to both `uk` and `en` in `frontend/src/lib/i18n.ts`. Never hardcode single-language labels in components.
- **Currency-agnostic:** Never hardcode `$`, `₴`, or any currency symbol in UI components. Always format amounts via `formatMoney()` using `/api/settings` (default `$` / `USD`).
- **Searchable, alphabetically sorted pickers:** Component/item selectors over growing catalog lists (e.g., recipe ingredients, stocktakes) must use locale-aware alphabetical sorting and search/filtering rather than plain unsorted `<select>` lists.

## 4. Domain & Accounting Rules
- **Latest purchase price rule:** Recording a stock delivery updates `items.purchase_price` to the latest delivery's unit cost; recipe COGS recalculates live from current ingredient costs.
- **Separate recipes per size:** Different drink sizes (e.g., `Латте` vs `Латте XL`) are separate recipes with separate ingredient quantities.
- **Utility / overhead items (`item_type = 'utility'`):** Have `track_stock = 0`. They must not accept physical stock receipts, write-offs, or stocktakes, and must not accumulate negative stock, while still contributing to recipe COGS and sales COGS snapshots.
- **Immutable ledger & undo:** Every stock-affecting operation (receipts, sales, write-offs, stocktakes) writes immutable `stock_movements` entries and must support clean reversal/undo.
- **POS Excel import:** Primary bulk data input (based on UA Tax Office ПРРО exports in `examples/`). Always skip non-sale fiscal events (`OpenShift`, `CloseShift`, `ServiceDeposit`, `ServiceIssue`, `Offline*`, `Revoked`, `Storned`), track `NumFiscal` to warn on duplicate imports, persist POS name aliases in `pos_name_mappings`, preserve staged import state across route navigation, and support on-the-fly recipe/item creation with a refresh/rematch action.

## 5. Verification Checklist
- Run backend & migration tests after Python changes:
  ```powershell
  .venv\Scripts\python.exe -m pytest -v
  ```
- Typecheck and build frontend after React/TS/CSS changes:
  ```powershell
  Set-Location frontend; npm run build
  ```
