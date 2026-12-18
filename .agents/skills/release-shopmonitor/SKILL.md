---
name: release-shopmonitor
description: >-
  Step-by-step release, version bump, and git tagging runbook for ShopMonitor.
  Use when the user asks to bump the app version, cut a release, or tag a new
  ShopMonitor version.
---

# Release ShopMonitor

Follow this exact order before every version bump or release tag.

## Steps

1. **Check database schema & migrations first (release gate):**
   - If `app/models.py` changed, verify with the user whether the app is live before editing `alembic/versions/0001_initial_schema.py` vs. generating a new Alembic revision.
   - Verify zero schema drift:
     ```powershell
     .venv\Scripts\python.exe -m pytest tests/test_migrations.py -v
     ```

2. **Lint, format-check, and rebuild frontend:**
   ```powershell
   .venv\Scripts\ruff.exe check .
   .venv\Scripts\ruff.exe format --check .
   Set-Location frontend; npm run lint; npm run build
   ```

3. **Bump version consistently across all versioned files:**
   - **Versioning rule:** Any release that introduces a new Alembic database migration requires at least a **minor** version bump (`X.(Y+1).0`), never a patch bump.
   ```powershell
   .venv\Scripts\python.exe scripts/set_version.py <X.Y.Z>
   .venv\Scripts\python.exe scripts/set_version.py --check
   ```
   This updates `pyproject.toml`, `app/main.py`, `frontend/package.json`, `frontend/package-lock.json`, and `uv.lock` together.

4. **Run the full test suite (including `test_repo_versions_are_in_sync`):**
   ```powershell
   .venv\Scripts\python.exe -m pytest -v
   ```

5. **Commit and create annotated tag:**
   - Review `git status` to ensure no database files (`data/*.db`), `.lnk`, or `.tools/` artifacts are staged.
   - Commit and create an annotated tag `v<X.Y.Z>`:
     ```powershell
     git add -A
     git commit -m "v<X.Y.Z>: <summary>"
     git tag -a v<X.Y.Z> -m "Release v<X.Y.Z>"
     ```
   - Do **not** push to `origin` unless the user explicitly asks, and never change the local SSH `origin` remote.
