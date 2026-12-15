# ShopMonitor

Coffee shop warehouse, recipes (tech cards), stock receiving, sales & finance web app built with **FastAPI + SQLite + React (TypeScript, Tailwind CSS v4, TanStack Query, Zustand)**.

## Features (All 3 Stages Complete)
- **Warehouse & Nomenclature:** Ingredients, consumables, resale goods, and non-stock utility cost items (e.g. electricity per cup), with low-stock alerts, archiving, and a pack-to-unit cost helper.
- **Recipes (Tech Cards):** Separate recipes per drink size with searchable alphabetical component picker and automatic live cost (COGS) & margin calculations pulled from current ingredient prices.
- **Stock Receiving (Deliveries):** Multi-line deliveries with Total ↔ Unit cost calculation, **latest purchase price rule** (automatically recalculating recipe costs), stock movement history, and receipt undo/reversal.
- **Sales & Excel POS Import:** Upload UA Tax Office (ПРРО) exports or standard 4-column Excel sheets, filter by date range, duplicate fiscal receipt detection (`NumFiscal`), editable preview table, on-the-fly recipe/item creation + refresh rematch, manual sales entry, saved POS name mappings, automatic recipe & resale stock deductions, and sales batch undo/reversal.
- **Manual Write-offs:** Record spoiled/lost items with instant loss-at-cost calculation and movement reversal.
- **Inventory Count (Stocktake) & Period Report:** Physical count reconciliation with shortage/surplus calculation in units and money, stock adjustment + undo, and period inventory & revenue summary reports.
- **Finances:** Daily revenue tracking (cash, card/terminal, receipts count, average check), categorized operating expenses (recurring, purchases, one-off), and monthly financial summary.
- **Bilingual & Currency-Agnostic:** Instant **UA / EN** language toggle in the header, configurable currency symbol/name/position (default `$`), and one-click SQLite database backup.

## Running Locally

```powershell
# 1. Sync Python dependencies with uv (first time)
uv sync

# 2. Frontend build (first time or after UI changes)
Set-Location frontend
npm install
npm run build
Set-Location ..

# 3. Start the server (opens http://127.0.0.1:8000 in your browser automatically)
uv run app
# Or without auto-opening a browser tab:
uv run app --no-browser
```

*(You can also run `uv run shopmonitor` or `.venv\Scripts\python.exe scripts/run_app.py`.)*

### One-Command Windows Setup (Fresh PC)
Run `scripts/setup.ps1` on a fresh Windows machine (or inside an existing checkout) to automatically install Git and Node.js via `winget`, clone the public repo if needed, download a local copy of `uv` and a project-local Python (`3.12.10` under `.tools/python/`, without relying on global Python), create `.venv`, build the frontend, apply database migrations, and create `ShopMonitor.lnk`:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
# Or clone from a specific public repo URL and add Desktop + Start Menu shortcuts:
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -RepoUrl "https://github.com/Neketek/ShopMonitor.git" -CreateDesktopShortcut -CreateStartMenuShortcut
```

### Windows Taskbar Shortcut & Git Updater
ShopMonitor includes a native desktop launcher (`scripts/launcher.py`) with **Run** and **Update** buttons (no terminal window). If `.venv` is missing, the **Update** button automatically switches to **Install** (downloads local `uv`, installs the project-local Python copy via `uv`, creates `.venv`, builds the frontend if missing, and migrates the database):

```powershell
# Generate icon and create a Windows .lnk shortcut (pinnable to Taskbar)
.venv\Scripts\python.exe scripts/create_shortcut.py
# Or place directly on Desktop / Start Menu:
.venv\Scripts\python.exe scripts/create_shortcut.py --desktop --start-menu
```

Right-click `ShopMonitor.lnk` → **Pin to taskbar**.

Both the setup script (`scripts/setup.ps1`) and updater (`scripts/updater.py`) default to `https://github.com/Neketek/ShopMonitor.git` (overridable via git `origin` remote or `SHOPMONITOR_REPO_URL`). Before pulling updates, the updater automatically creates a SQLite backup in `data/backups/`, syncs dependencies, rebuilds the frontend if needed, and runs Alembic migrations.

### Frontend Development Mode (Hot Reload)
Run FastAPI in one terminal (`.venv\Scripts\python.exe scripts/run_app.py --no-browser`) and Vite in another:
```powershell
Set-Location frontend
npm run dev
```
Then open **http://127.0.0.1:5173** (proxies `/api` to FastAPI).

### Optional Environment Variables (for LAN / future hosting)
- `SHOPMONITOR_HOST` (default `127.0.0.1`, set to `0.0.0.0` for LAN/server hosting)
- `SHOPMONITOR_PORT` (default `8000`)
- `SHOPMONITOR_DB_PATH` (default `./data/shopmonitor.db`)
- `SHOPMONITOR_OPEN_BROWSER` (default `true`, set to `false` for headless/server hosting)

## Optional: Seed Sample Test Data

To populate the local SQLite database with sample coffee shop items and recipes (outside the app UI):

```powershell
.venv\Scripts\python.exe scripts/seed_demo.py
# Or wipe and re-seed:
.venv\Scripts\python.exe scripts/seed_demo.py --reset
```

## Database Migrations (Alembic + SQLAlchemy)

Migrations run automatically on server startup (`alembic upgrade head`). For manual CLI operations:

```powershell
# Apply latest migrations
.venv\Scripts\alembic.exe upgrade head

# Auto-generate a new migration after editing app/models.py
.venv\Scripts\alembic.exe revision --autogenerate -m "describe change"

# Check for schema drift between app/models.py and the database
.venv\Scripts\alembic.exe check
```

## Running Tests

```powershell
.venv\Scripts\python.exe -m pytest -v
```
