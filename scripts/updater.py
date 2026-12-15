"""Git-based updater & local environment installer for ShopMonitor.

Uses strictly the Python standard library so it can run even before `.venv`
exists (e.g., when invoked by scripts/launcher.py in Install mode).

Configure your public Git repository URL in one of three ways:
  1. Set git remote: `git remote add origin https://github.com/<user>/ShopMonitor.git`
  2. Set env var:    `SHOPMONITOR_REPO_URL=https://github.com/<user>/ShopMonitor.git`
  3. Replace `DEFAULT_REPO_URL` below before distributing.

Usage:
    python scripts/updater.py --install   # Download local uv + local Python + create .venv
    python scripts/updater.py             # Pull & apply updates
    python scripts/updater.py --check     # Check only
"""
from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# ==============================================================================
# Configuration & Direct Download URLs (visible constants — update before release)
# ==============================================================================
DEFAULT_REPO_URL = "https://github.com/Neketek/ShopMonitor.git"
DEFAULT_BRANCH = "main"
PYTHON_VERSION = "3.12.10"

# Direct official uv release archives (keeps uv & Python self-contained under .tools/)
UV_DOWNLOAD_URL_X64 = (
    "https://github.com/astral-sh/uv/releases/latest/download/"
    "uv-x86_64-pc-windows-msvc.zip"
)
UV_DOWNLOAD_URL_ARM64 = (
    "https://github.com/astral-sh/uv/releases/latest/download/"
    "uv-aarch64-pc-windows-msvc.zip"
)
# ==============================================================================

TOOLS_DIR = ROOT_DIR / ".tools"
LOCAL_UV_DIR = TOOLS_DIR / "uv"
LOCAL_PYTHON_DIR = TOOLS_DIR / "python"
LOCAL_UV_CACHE_DIR = TOOLS_DIR / "uv-cache"

LogFn = Callable[[str], None]


@dataclass
class UpdateResult:
    updated: bool
    message: str
    old_version: str
    new_version: str
    old_commit: str
    new_commit: str
    commits_behind: int = 0
    backup_path: Path | None = None
    remote_commit: str = ""
    update_available: bool = False


def _subprocess_kwargs(env: dict[str, str] | None = None) -> dict:
    kwargs: dict = {"cwd": str(ROOT_DIR), "text": True, "capture_output": True}
    if env is not None:
        kwargs["env"] = env
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def _run(
    cmd: list[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    kwargs = _subprocess_kwargs(env=env)
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    return subprocess.run(cmd, **kwargs)


def get_venv_python(root_dir: Path = ROOT_DIR) -> Path:
    if os.name == "nt":
        return root_dir / ".venv" / "Scripts" / "python.exe"
    return root_dir / ".venv" / "bin" / "python"


def has_venv(root_dir: Path = ROOT_DIR) -> bool:
    return get_venv_python(root_dir).exists()


def get_local_uv_path(root_dir: Path = ROOT_DIR) -> Path:
    exe_name = "uv.exe" if os.name == "nt" else "uv"
    return root_dir / ".tools" / "uv" / exe_name


def get_uv_download_url() -> str:
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return UV_DOWNLOAD_URL_ARM64
    return UV_DOWNLOAD_URL_X64


def get_uv_env(
    root_dir: Path = ROOT_DIR,
    *,
    only_managed: bool = True,
) -> dict[str, str]:
    """Build an environment that keeps uv's Python copy local inside .tools/python."""
    env = os.environ.copy()
    env["UV_PYTHON_INSTALL_DIR"] = str(root_dir / ".tools" / "python")
    env["UV_PYTHON_PREFERENCE"] = "only-managed" if only_managed else "managed"
    env["UV_PYTHON_DOWNLOADS"] = "automatic"
    env["UV_CACHE_DIR"] = str(root_dir / ".tools" / "uv-cache")
    return env


def ensure_local_uv(log: LogFn = print, root_dir: Path = ROOT_DIR) -> Path:
    """Ensure a local uv binary exists in .tools/uv/, downloading it directly if needed."""
    local_uv = get_local_uv_path(root_dir)
    if local_uv.exists():
        return local_uv

    if os.name == "nt":
        url = get_uv_download_url()
        local_uv.parent.mkdir(parents=True, exist_ok=True)
        log(f"Downloading local uv from {url} ...")
        try:
            with tempfile.TemporaryDirectory() as tmp:
                zip_path = Path(tmp) / "uv.zip"
                req = urllib.request.Request(
                    url, headers={"User-Agent": "ShopMonitor-Updater/1.0"}
                )
                with urllib.request.urlopen(req, timeout=60) as resp, zip_path.open(
                    "wb"
                ) as out:
                    shutil.copyfileobj(resp, out)

                with zipfile.ZipFile(zip_path) as zf:
                    extracted_uv = False
                    for member in zf.namelist():
                        base = Path(member).name.lower()
                        if base in ("uv.exe", "uvx.exe"):
                            target = local_uv.parent / Path(member).name
                            with zf.open(member) as src, target.open("wb") as dst:
                                shutil.copyfileobj(src, dst)
                            if base == "uv.exe":
                                extracted_uv = True
                    if not extracted_uv:
                        raise RuntimeError("Downloaded archive did not contain uv.exe.")
            log(f"Installed local uv to {local_uv}")
            return local_uv
        except Exception as exc:
            log(f"Direct uv download failed ({exc}); checking system PATH...")

    system_uv = shutil.which("uv")
    if system_uv:
        log(f"Using uv from PATH: {system_uv}")
        return Path(system_uv)

    raise RuntimeError(
        "Could not download uv and no 'uv' executable was found in PATH. "
        "Run scripts/setup.ps1 to install prerequisites."
    )


def ensure_local_python(
    uv_exe: Path,
    log: LogFn = print,
    root_dir: Path = ROOT_DIR,
) -> Path:
    """Install a project-local Python copy via uv without relying on global system Python."""
    local_python_dir = root_dir / ".tools" / "python"
    local_python_dir.mkdir(parents=True, exist_ok=True)
    uv_env = get_uv_env(root_dir, only_managed=True)

    log(f"Setting up local Python {PYTHON_VERSION} in {local_python_dir} ...")
    res = _run(
        [
            str(uv_exe),
            "python",
            "install",
            PYTHON_VERSION,
            "--install-dir",
            str(local_python_dir),
            "--no-bin",
            "--no-registry",
        ],
        cwd=root_dir,
        env=uv_env,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"uv could not install local Python {PYTHON_VERSION}: "
            f"{res.stderr.strip() or res.stdout.strip()}"
        )
    return local_python_dir


def get_app_version() -> str:
    pyproject = ROOT_DIR / "pyproject.toml"
    if pyproject.exists():
        match = re.search(
            r'^version\s*=\s*"([^"]+)"',
            pyproject.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        )
        if match:
            return match.group(1)
    return "unknown"


def get_git_short_commit() -> str:
    if not shutil.which("git"):
        return "unknown"
    res = _run(["git", "rev-parse", "--short", "HEAD"])
    return res.stdout.strip() if res.returncode == 0 else "unknown"


def get_configured_repo_url() -> str:
    env_url = os.environ.get("SHOPMONITOR_REPO_URL", "").strip()
    if env_url:
        return env_url
    if shutil.which("git"):
        res = _run(["git", "remote", "get-url", "origin"])
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    return DEFAULT_REPO_URL


def is_placeholder_url(url: str) -> bool:
    return "YOUR_USERNAME" in url or not url.strip()


def is_ssh_remote_url(url: str) -> bool:
    cleaned = url.strip()
    if not cleaned:
        return False
    lower = cleaned.lower()
    if lower.startswith(("http://", "https://")):
        return False
    if lower.startswith("ssh://"):
        return True
    # Standard SCP-like Git SSH syntax: user@host:org/repo.git
    return bool(re.match(r"^[^/\s]+@[^/\s:]+:.+", cleaned))


def _resolve_db_path() -> Path:
    # Respect app.config.settings if available (including test monkeypatches)
    try:
        from app.config import settings

        return Path(settings.db_path)
    except Exception:
        pass

    env_path = os.environ.get("SHOPMONITOR_DB_PATH", "").strip()
    if env_path:
        return Path(env_path)
    return ROOT_DIR / "data" / "shopmonitor.db"


def backup_database(log: LogFn = print) -> Path | None:
    db_path = _resolve_db_path()
    if not db_path.exists():
        return None

    backups_dir = db_path.parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    backup_file = backups_dir / f"shopmonitor-pre-update-{stamp}.db"

    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(backup_file))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    try:
        display_path = str(backup_file.relative_to(ROOT_DIR))
    except ValueError:
        display_path = str(backup_file)
    log(f"Database backed up to {display_path}")
    return backup_file


def _ensure_origin_remote(repo_url: str, log: LogFn) -> None:
    res = _run(["git", "remote", "get-url", "origin"])
    if res.returncode != 0:
        log(f"Configuring git remote 'origin' -> {repo_url}")
        add = _run(["git", "remote", "add", "origin", repo_url])
        if add.returncode != 0:
            raise RuntimeError(add.stderr.strip() or "Failed to configure git remote")


def _run_migrations(log: LogFn, root_dir: Path = ROOT_DIR) -> None:
    python_exe = get_venv_python(root_dir)
    if not python_exe.exists():
        python_exe = Path(sys.executable)
    log("Applying database migrations...")
    mig = _run(
        [str(python_exe), "-c", "from app.db import init_db; init_db()"],
        cwd=root_dir,
    )
    if mig.returncode != 0:
        raise RuntimeError(
            f"Database migration failed: {mig.stderr.strip() or mig.stdout.strip()}"
        )


def install_environment(
    *,
    log: LogFn = print,
    root_dir: Path = ROOT_DIR,
    build_frontend: bool = True,
) -> UpdateResult:
    """Install local uv, local managed Python, .venv, frontend bundle, and DB schema."""
    version = get_app_version()
    commit = get_git_short_commit()

    uv_exe = ensure_local_uv(log=log, root_dir=root_dir)
    ensure_local_python(uv_exe, log=log, root_dir=root_dir)

    uv_env = get_uv_env(root_dir, only_managed=True)
    log("Creating virtual environment (.venv) with local Python via uv sync...")
    sync = _run([str(uv_exe), "sync", "--managed-python"], cwd=root_dir, env=uv_env)
    if sync.returncode != 0:
        raise RuntimeError(
            f"uv sync failed: {sync.stderr.strip() or sync.stdout.strip()}"
        )

    if not has_venv(root_dir):
        raise RuntimeError("uv sync finished but .venv Python was not found.")

    frontend_dir = root_dir / "frontend"
    dist_missing = not (frontend_dir / "dist" / "index.html").exists()
    if build_frontend and dist_missing and (frontend_dir / "package.json").exists():
        npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
        if not shutil.which(npm_cmd):
            raise RuntimeError(
                "Node.js / npm is required to build the frontend bundle. "
                "Run scripts/setup.ps1 to install Node.js automatically."
            )
        log("Installing frontend packages...")
        ni = _run([npm_cmd, "install"], cwd=frontend_dir)
        if ni.returncode != 0:
            raise RuntimeError(f"npm install failed: {ni.stderr.strip()}")
        log("Building frontend bundle...")
        nb = _run([npm_cmd, "run", "build"], cwd=frontend_dir)
        if nb.returncode != 0:
            raise RuntimeError(f"npm run build failed: {nb.stderr.strip()}")

    _run_migrations(log=log, root_dir=root_dir)

    log(f"Installation complete: ShopMonitor v{version} ({commit}) is ready.")
    return UpdateResult(
        updated=True,
        message=f"Installed v{version} (.venv ready).",
        old_version=version,
        new_version=version,
        old_commit=commit,
        new_commit=commit,
        commits_behind=0,
    )


def check_or_update(
    *,
    apply_update: bool = True,
    branch: str = DEFAULT_BRANCH,
    repo_url: str | None = None,
    log: LogFn = print,
) -> UpdateResult:
    if not shutil.which("git"):
        raise RuntimeError("Git is not installed or not in PATH.")

    old_version = get_app_version()
    old_commit = get_git_short_commit()

    resolved_url = (repo_url or get_configured_repo_url()).strip()
    if is_placeholder_url(resolved_url):
        raise RuntimeError(
            "Repository URL is still set to the placeholder "
            f"({DEFAULT_REPO_URL}). Configure 'git remote add origin <url>' "
            "or update DEFAULT_REPO_URL in scripts/updater.py."
        )
    if is_ssh_remote_url(resolved_url):
        raise RuntimeError(
            "Automatic update unavailable: remote uses SSH "
            f"({resolved_url}). Switch remote to HTTPS to enable automatic updates."
        )

    _ensure_origin_remote(resolved_url, log)

    log(f"Fetching updates from {resolved_url} ({branch})...")
    fetch = _run(["git", "fetch", "--tags", "origin", branch])
    if fetch.returncode != 0:
        raise RuntimeError(
            f"git fetch failed: {fetch.stderr.strip() or fetch.stdout.strip()}"
        )

    local_hash_res = _run(["git", "rev-parse", "HEAD"])
    remote_hash_res = _run(["git", "rev-parse", f"origin/{branch}"])
    if local_hash_res.returncode != 0 or remote_hash_res.returncode != 0:
        err = (
            local_hash_res.stderr.strip()
            or remote_hash_res.stderr.strip()
            or f"Could not resolve HEAD or origin/{branch}"
        )
        raise RuntimeError(err)

    local_hash = local_hash_res.stdout.strip()
    remote_hash = remote_hash_res.stdout.strip()
    remote_short = remote_hash[:7]

    if local_hash == remote_hash:
        log(f"You are already up to date (v{old_version} @ {old_commit}).")
        return UpdateResult(
            updated=False,
            update_available=False,
            message=f"You are already up to date (v{old_version} @ {old_commit}).",
            old_version=old_version,
            new_version=old_version,
            old_commit=old_commit,
            new_commit=old_commit,
            remote_commit=remote_short,
            commits_behind=0,
        )

    behind_res = _run(["git", "rev-list", "--count", f"HEAD..origin/{branch}"])
    if behind_res.returncode != 0:
        raise RuntimeError(
            f"Could not compare against origin/{branch}: {behind_res.stderr.strip()}"
        )

    commits_behind = int(behind_res.stdout.strip() or "0")
    if commits_behind == 0:
        log(
            f"Already up to date (local {old_commit} is ahead of origin/{branch} @ {remote_short})."
        )
        return UpdateResult(
            updated=False,
            update_available=False,
            message=f"You are already up to date (v{old_version} @ {old_commit}).",
            old_version=old_version,
            new_version=old_version,
            old_commit=old_commit,
            new_commit=old_commit,
            remote_commit=remote_short,
            commits_behind=0,
        )

    log(
        f"Update available: {commits_behind} new commit(s) on origin/{branch} "
        f"({old_commit} -> {remote_short})."
    )
    if not apply_update:
        return UpdateResult(
            updated=False,
            update_available=True,
            message=f"Update available ({commits_behind} new commit(s), {old_commit} -> {remote_short}).",
            old_version=old_version,
            new_version=old_version,
            old_commit=old_commit,
            new_commit=old_commit,
            remote_commit=remote_short,
            commits_behind=commits_behind,
        )

    # Ensure working tree has no uncommitted edits before pulling
    dirty = _run(["git", "status", "--porcelain"])
    if dirty.stdout.strip():
        raise RuntimeError(
            "Working directory has local uncommitted changes. "
            "Commit or stash them before updating."
        )

    # Inspect changed files before pull so we know which build steps are needed
    diff_res = _run(["git", "diff", "--name-only", f"HEAD..origin/{branch}"])
    changed_files = {
        line.strip() for line in diff_res.stdout.splitlines() if line.strip()
    }

    backup_path = backup_database(log)

    log(f"Pulling latest changes (fast-forward from origin/{branch})...")
    pull = _run(["git", "pull", "--ff-only", "origin", branch])
    if pull.returncode != 0:
        raise RuntimeError(
            f"git pull failed: {pull.stderr.strip() or pull.stdout.strip()}"
        )

    # Re-sync Python dependencies if manifests changed or .venv is missing
    if not has_venv() or (
        changed_files & {"pyproject.toml", "uv.lock", "requirements.txt", ".python-version"}
    ):
        uv_exe = ensure_local_uv(log=log)
        local_python_present = LOCAL_PYTHON_DIR.exists() and any(
            LOCAL_PYTHON_DIR.iterdir()
        )
        if not has_venv() or local_python_present:
            ensure_local_python(uv_exe, log=log)
            uv_env = get_uv_env(only_managed=True)
            sync_cmd = [str(uv_exe), "sync", "--managed-python"]
        else:
            uv_env = get_uv_env(only_managed=False)
            sync_cmd = [str(uv_exe), "sync"]

        log("Syncing Python dependencies with uv...")
        sync = _run(sync_cmd, env=uv_env)
        if sync.returncode != 0:
            raise RuntimeError(f"uv sync failed: {sync.stderr.strip() or sync.stdout.strip()}")

    # Rebuild frontend if frontend sources changed or dist is missing
    frontend_dir = ROOT_DIR / "frontend"
    frontend_changed = any(f.startswith("frontend/") for f in changed_files)
    dist_missing = not (frontend_dir / "dist" / "index.html").exists()

    if frontend_changed or dist_missing:
        npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
        if not shutil.which(npm_cmd):
            raise RuntimeError("npm is required to rebuild the updated frontend.")

        if changed_files & {"frontend/package.json", "frontend/package-lock.json"}:
            log("Installing updated frontend packages...")
            ni = _run([npm_cmd, "install"], cwd=frontend_dir)
            if ni.returncode != 0:
                raise RuntimeError(f"npm install failed: {ni.stderr.strip()}")

        log("Building updated frontend bundle...")
        nb = _run([npm_cmd, "run", "build"], cwd=frontend_dir)
        if nb.returncode != 0:
            raise RuntimeError(f"npm run build failed: {nb.stderr.strip()}")

    _run_migrations(log=log)

    new_version = get_app_version()
    new_commit = get_git_short_commit()
    log(f"Update complete: v{old_version} ({old_commit}) -> v{new_version} ({new_commit}).")

    return UpdateResult(
        updated=True,
        update_available=False,
        message=f"Updated to v{new_version} ({new_commit}).",
        old_version=old_version,
        new_version=new_version,
        old_commit=old_commit,
        new_commit=new_commit,
        remote_commit=new_commit,
        commits_behind=commits_behind,
        backup_path=backup_path,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Git-based updater & local environment installer for ShopMonitor."
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="Download local uv & local Python copy, create .venv, build frontend, and migrate DB.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check whether updates are available without pulling.",
    )
    parser.add_argument(
        "--branch",
        default=DEFAULT_BRANCH,
        help=f"Git branch to track (default: {DEFAULT_BRANCH}).",
    )
    parser.add_argument(
        "--repo",
        default=None,
        help="Override repository URL.",
    )
    args = parser.parse_args()

    try:
        if args.install:
            res = install_environment(log=print)
        else:
            res = check_or_update(
                apply_update=not args.check,
                branch=args.branch,
                repo_url=args.repo,
                log=print,
            )
        print(res.message)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
