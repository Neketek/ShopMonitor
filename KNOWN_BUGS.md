# Known Bugs & Remaining Limitations

**Last Updated:** `2026-12-17`

## Active Known Limitations

### 1. Windows `.venv` binary lock when `.tools/python` is absent
- **Severity:** Low (Windows OS constraint)
- **Where:** `scripts/launcher.py`, `scripts/updater.py`
- **Details:** Shortcuts prefer `.tools/python/pythonw.exe`, and `launcher.py` automatically re-executes itself outside `.venv` whenever `.tools/python` exists. However, if `.tools/python` has been removed and the launcher is started directly with `.venv\Scripts\pythonw.exe`, Windows locks the running interpreter binary; an update that recreates `.venv` or replaces locked binaries will fail with `WinError 5`/`32` (resolved by closing the launcher and running `scripts/setup.ps1`).

---

## Recently Resolved (Known Bugs Pass)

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
