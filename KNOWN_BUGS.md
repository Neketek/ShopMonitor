# Known Bugs & Remaining Limitations

**Last Updated:** `2026-12-18`

## Active Known Limitations

### 1. Windows `.venv` binary lock when `.tools/python` is absent
- **Severity:** Low (Windows OS constraint)
- **Where:** `scripts/launcher.py`, `scripts/updater.py`
- **Details:** Shortcuts prefer `.tools/python/pythonw.exe`, and `launcher.py` automatically re-executes itself outside `.venv` whenever `.tools/python` exists. However, if `.tools/python` has been removed and the launcher is started directly with `.venv\Scripts\pythonw.exe`, Windows locks the running interpreter binary; an update that recreates `.venv` or replaces locked binaries will fail with `WinError 5`/`32` (resolved by closing the launcher and running `scripts/setup.ps1`).

---

## Recently Resolved

### Round 3 Bug Hunt & Database Integrity Hardening
- **Legacy pre-Alembic DB adoption removed & schema integrity repaired (`app/db.py`, `scripts/updater.py`, `alembic/versions/0006_schema_integrity_repair.py`)** — databases must be initialized/tracked via Alembic; `0006` restores `COLLATE "NOCASE"` on `items.name`/`recipes.name`, normalizes double-prefixed CHECK constraint names from `0003`, preserves `AUTOINCREMENT` & `sqlite_sequence`, guarantees `ON DELETE SET NULL`/`RESTRICT` FKs, and cleans up any `imported_at`/orphaned temp table drift.
- **Database backup, locking & snapshot safety (`app/db.py`, `alembic/env.py`, `scripts/seed_demo.py`, `scripts/set_version.py`)** — bounded backup deadline with safe handle cleanup, direct CLI migration locking & WAL setup under lock, read-only `BEGIN DEFERRED` snapshots, safe `.db`-first unlink order in `seed_demo.py --reset`, and PEP 440 pre-release handling & atomic rollback in `set_version.py`.
- **Backend accounting, ledger, parser & logo hardening (`app/services/stock.py`, `items.py`, `sales.py`, `finances.py`, `pos_parser.py`, `settings.py`, `schemas.py`)** — fixed backdated/interleaved receipt `purchase_price` & `sale_price` reversal chains, enforced stocktake chronology on `initial` receipts, same-second timestamps (microsecond `utc_now_iso()` + tie-breaker), and manual stock edits, made `PATCH /api/finances/revenues/{id}` truly partial, blocked sales of recipes with archived tracked ingredients, excluded 0-component placeholder recipes from dashboard average margin, hardened POS Excel zip-bomb/row/rounding consistency, and tightened PNG/JPEG/WebP/GIF validators.
- **Windows updater, launcher, shortcut & setup hardening (`scripts/updater.py`, `launcher.py`, `create_shortcut.py`, `setup.ps1`, `app/cli.py`)** — frontend now builds before DB migrations with automatic DB backup restoration on rollback, `get_database_status` rejects untracked & unknown/future revisions, `updater.py` avoids eagerly importing `app.config` and uses `git merge --ff-only <sha>` + JSON temp file for changed paths + subprocess timeouts, `launcher.py` uses a non-blocking `queue.SimpleQueue` instead of cross-thread `root.after`, fixed `WSAEACCES` (`10013`) & IPv6 `:: -> ::1` port probing, forced UTF-8 stdio in piped PowerShell/CLI execution, and fixed PowerShell 5.1 `2>$null` stderr crashes & env/CWD cleanup in `setup.ps1`.
- **Frontend data safety, keyboard & UI polish (`StocktakePage.tsx`, `ItemModal.tsx`, `SalesPage.tsx`, `FinancesPage.tsx`, `ReceivingPage.tsx`, `WriteoffsPage.tsx`, `DecimalInput.tsx`, `Searchable*Select.tsx`, `SupplierSelectWithCreate.tsx`, `queries.ts`, `index.css`)** — Stocktake "Pre-fill Expected" merges into existing drafts and disables negative-stock matching, blocked unintended `Enter` form submits in filter/inline inputs, kept `ItemModal` open on partial package save failure and prevented blank-stock zeroing, fixed `useCreateItem`/`useCreateRecipe` cache race, added capture-phase `Escape` to searchable popovers, fixed `DecimalInput` caret & malformed-value recovery, hardened `FinancesPage` month/receipts inputs & double-submit guard, and defined missing `espresso-400`/`espresso-900` Tailwind theme tokens.

### Previous Pass (Known Bugs Pass)

All 12 items previously tracked in this file have been addressed:
- **SQL-level POS mappings pagination (`app/services/sales.py`)** — `list_mappings` & `list_mappings_paged` now join `recipes`/`items`, filter with `PY_LOWER` + `ESCAPE '\'`, and sort/paginate in SQL (`LIMIT`/`OFFSET`).
- **In-place daily revenue date edit (`app/routers/finances.py`, `FinancesPage.tsx`)** — added `PATCH /api/finances/revenues/{rev_id}` with `409` duplicate-date protection and unlocked Date during Edit.
- **SQLite `AUTOINCREMENT` on `items` and `recipes` (`app/models.py`, `alembic/versions/0004_sqlite_autoincrement.py`)** — deleted IDs are never reused.
- **Deep stdlib image validation (`app/services/settings.py`)** — PNG chunk CRC32 + bounded zlib `IDAT` decompression, JPEG SOF/SOS/EOI segment walking, WebP RIFF/chunk bounds, and GIF GCT/polyglot checks.
- **Launcher outside-`.venv` re-exec & non-ShopMonitor port-busy detection (`scripts/launcher.py`, `app/cli.py`)** — verifies `/api/health` JSON `"status": "ok"` and reports port conflicts cleanly before spawning `uvicorn`.
- **Updater branch guard, self-update subprocess, shortcut refresh & `frontend/dist` backup/restore (`scripts/updater.py`)** — blocks detached HEAD / wrong branch, executes newly pulled `updater.py` in a subprocess when `scripts/updater.py` changes, restores `.dist.prev` on failed builds, and refreshes `ShopMonitor.lnk`.
- **`setup.ps1` existing-checkout `-RepoUrl` / `-Branch` handling (`scripts/setup.ps1`)** — warns on remote mismatch and switches clean checkouts when `-Branch` is explicitly passed.
- **Transactional package editing in `ItemModal` (`frontend/src/components/ItemModal.tsx`)** — additions and removals in edit mode are staged locally and discarded cleanly on Cancel.
- **Comma-decimal (`1,5`) support (`frontend/src/components/DecimalInput.tsx`)** — normalizes `,` and thousands separators across all decimal forms.
- **Searchable, alphabetically sorted catalog pickers (`ReceivingPage.tsx`, `WriteoffsPage.tsx`, `SalesPage.tsx`, `SearchableTargetSelect.tsx`)** — replaced plain `<select>` lists across all transactional pages.
- **Monthly unfiltered Expenses tab badge (`app/services/finances.py`, `FinancesPage.tsx`)** — `FinanceSummary.expenses_count` supplies the true monthly expense total regardless of category filter.
