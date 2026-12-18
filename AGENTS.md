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
- **Zero schema drift & release gate:** Keep `app/models.py` and Alembic migrations in sync so `alembic check` passes cleanly on a fresh database. **Migrations must always be generated and verified before any version bump or release commit, and any release introducing a new database migration requires at least a minor version bump (`X.(Y+1).0`), not a patch bump.** Use `.venv\Scripts\python.exe scripts/set_version.py <version>` to bump the version consistently across all versioned files (`pyproject.toml`, `app/main.py`, `frontend/package.json`, `frontend/package-lock.json`, `uv.lock`).
- **Protect user data (with test-data exception):** Never delete, overwrite, or reset `data/shopmonitor.db` unprompted. However, whenever the user asks to add/populate test data, run `.venv\Scripts\python.exe scripts/seed_demo.py --reset` directly (clearing previous data without checking first). Never modify files in `examples/`.

## 3. Tech Stack & Code Conventions
- **Backend:** Python 3.12, FastAPI, SQLite (WAL mode, `foreign_keys=ON`), Pydantic v2, SQLAlchemy 2.0 + Alembic. Keep host, port, and DB path env-configurable (`SHOPMONITOR_*` in `app/config.py`) so the app runs locally by default and stays ready for server hosting.
- **Frontend:** React + TypeScript + Vite + Tailwind CSS v4 + TanStack Query + Zustand + React Router under `frontend/`. Do not introduce vanilla-JS frontend code.
- **Single-command serving:** After any frontend edit, run `npm run build` inside `frontend/` so FastAPI serves the updated `frontend/dist` bundle via `uv run app` (or `.venv\Scripts\python.exe scripts/run_app.py`).
- **Bilingual UI (UA / EN):** Every user-facing string must be added to both `uk` and `en` in `frontend/src/lib/i18n.ts`. Never hardcode single-language labels in components.
- **Currency-agnostic:** Never hardcode `$`, `₴`, or any currency symbol in UI components. Always format amounts via `formatMoney()` using `/api/settings` (default `$` / `USD`).
- **Searchable, alphabetically sorted pickers:** Component/item selectors over growing catalog lists (e.g., recipe ingredients, stocktakes) must use locale-aware alphabetical sorting and search/filtering rather than plain unsorted `<select>` lists.
- **Python style (Ruff):** Configured in `pyproject.toml` with `line-length = 120`, `target-version = "py312"`, and rules `E, F, I, UP, B, SIM`. Keep `alembic/versions/` excluded — never reformat already-released migrations.
- **TypeScript / React style (ESLint):** Configured in `frontend/eslint.config.js` (`typescript-eslint`, `react-hooks`, `react-refresh`). Avoid synchronous `setState` inside `useEffect` (prefer keyed subcomponents, event-handler resets, or derived state), attach `{ cause: err }` when rethrowing caught errors, and keep non-component utilities in `frontend/src/lib/` rather than `.tsx` component files.
- **Localized error messages:** All form validation and API errors shown to the user must be localized in both `uk` and `en` (`frontend/src/lib/errors.ts` & `i18n.ts`). Never expose raw English-only error popups when `uk` is selected.
- **Server-side sorting & pagination:** Growing catalog/history tables must use server-side sorting and pagination (`PaginatedResponse[T]`, `SortableTh`, `PaginationBar`, `toggleSort` from `frontend/src/lib/table.ts`).

## 4. Domain & Accounting Rules
- **Latest purchase price rule:** Recording a stock delivery updates `items.purchase_price` to the latest delivery's unit cost; recipe COGS recalculates live from current ingredient costs.
- **Separate recipes per size:** Different drink sizes (e.g., `Латте` vs `Латте XL`) are separate recipes with separate ingredient quantities.
- **Utility / overhead items (`item_type = 'utility'`):** Have `track_stock = 0`. They must not accept physical stock receipts, write-offs, or stocktakes, and must not accumulate negative stock, while still contributing to recipe COGS and sales COGS snapshots.
- **Immutable ledger & undo:** Every stock-affecting operation (receipts, sales, write-offs, stocktakes) writes immutable `stock_movements` entries and must support clean reversal/undo.
- **POS Excel import:** Primary bulk data input (based on UA Tax Office ПРРО exports in `examples/`). Always skip non-sale fiscal events (`OpenShift`, `CloseShift`, `ServiceDeposit`, `ServiceIssue`, `Offline*`, `Revoked`, `Storned`), track `NumFiscal` to warn on duplicate imports, persist POS name aliases in `pos_name_mappings`, preserve staged import state across route navigation, and support on-the-fly recipe/item creation with a refresh/rematch action.

## 5. Packaging, Setup & Git Remotes
- **SSH dev remote vs. HTTPS public URL:** Keep the local development git remote (`origin`) on SSH (`git@github.com:Neketek/ShopMonitor.git`). Use the public HTTPS URL (`https://github.com/Neketek/ShopMonitor.git`) strictly as the default in `scripts/setup.ps1` and `scripts/updater.py`. Never overwrite the local SSH remote with HTTPS, and keep automatic updates disabled whenever the configured remote uses SSH.
- **Stdlib-only launcher & updater:** `scripts/launcher.py` and `scripts/updater.py` must depend strictly on the Python standard library (no `.venv` / third-party imports) so the desktop launcher can open cleanly in **Install** mode when `.venv` is missing. Keep full OS prerequisite installation (`git`, `node`, repo clone) in `scripts/setup.ps1`, not in `scripts/launcher.py`.
- **Visible download constants & isolated Python:** Keep all direct download URLs and `winget` package IDs as clearly visible constants at the top of `scripts/setup.ps1` and `scripts/updater.py`. Install `uv` and a project-local Python copy under `.tools/` (`UV_PYTHON_INSTALL_DIR`, `UV_PYTHON_PREFERENCE=only-managed`) so `.venv` never relies on a global system Python.

## 6. Verification Checklist
- Lint, format-check, and run backend & migration tests after Python changes:
  ```powershell
  .venv\Scripts\ruff.exe check .
  .venv\Scripts\ruff.exe format --check .
  .venv\Scripts\python.exe -m pytest -v
  ```
- Lint, typecheck, and build frontend after React/TS/CSS changes:
  ```powershell
  Set-Location frontend; npm run lint; npm run build
  ```
