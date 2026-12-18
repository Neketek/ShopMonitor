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
import ast
import contextlib
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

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
UV_DOWNLOAD_URL_X64 = "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip"
UV_DOWNLOAD_URL_ARM64 = "https://github.com/astral-sh/uv/releases/latest/download/uv-aarch64-pc-windows-msvc.zip"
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


@dataclass
class DatabaseStatus:
    state: str  # "up_to_date" | "upgrade_required" | "not_initialized" | "error"
    db_path: Path
    current_revision: str = ""
    head_revision: str = ""
    pending_count: int = 0
    error: str = ""


_ANSI_RE = re.compile(r"\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _format_cmd_for_log(cmd: list[str]) -> str:
    parts: list[str] = []
    for idx, part in enumerate(cmd):
        display = Path(part).name if idx == 0 and ("/" in part or "\\" in part) else part
        parts.append(f'"{display}"' if " " in display else display)
    return " ".join(parts)


def _subprocess_kwargs(env: dict[str, str] | None = None) -> dict:
    kwargs: dict = {
        "cwd": str(ROOT_DIR),
        "stdin": subprocess.DEVNULL,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "capture_output": True,
    }
    if env is not None:
        kwargs["env"] = env
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def _cmd_error_text(res: subprocess.CompletedProcess[str]) -> str:
    err = (res.stderr or "").strip()
    out = (res.stdout or "").strip()
    if err and out:
        return f"{err}\n{out}"
    return err or out or f"exit code {res.returncode}"


def _run(
    cmd: list[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    *,
    log: LogFn | None = None,
    timeout: float | None = 300.0,
) -> subprocess.CompletedProcess[str]:
    child_env = (env if env is not None else os.environ).copy()
    child_env.setdefault("GIT_TERMINAL_PROMPT", "0")
    child_env.setdefault("PYTHONUTF8", "1")
    child_env.setdefault("PYTHONIOENCODING", "utf-8")
    if log is not None:
        child_env.setdefault("PYTHONUNBUFFERED", "1")
        child_env.setdefault("NO_COLOR", "1")

    kwargs = _subprocess_kwargs(env=child_env)
    if cwd is not None:
        kwargs["cwd"] = str(cwd)

    if log is None:
        try:
            return subprocess.run(cmd, timeout=timeout, **kwargs)
        except subprocess.TimeoutExpired as exc:
            out_txt = exc.stdout if isinstance(exc.stdout, str) else ""
            err_txt = exc.stderr if isinstance(exc.stderr, str) else ""
            timeout_msg = f"Command timed out after {int(timeout or 0)}s"
            combined_err = f"{err_txt.strip()}\n{timeout_msg}".strip()
            return subprocess.CompletedProcess(cmd, 124, stdout=out_txt, stderr=combined_err)

    # Stream merged stdout + stderr live to `log` so the launcher Log window displays real-time output
    kwargs.pop("capture_output", None)
    kwargs["stdout"] = subprocess.PIPE
    kwargs["stderr"] = subprocess.STDOUT
    kwargs["bufsize"] = 1

    log(f"> {_format_cmd_for_log(cmd)}")
    output_lines: list[str] = []
    try:
        proc = subprocess.Popen(cmd, **kwargs)
    except OSError as exc:
        err = f"Failed to run {cmd[0]}: {exc}"
        log(f"ERROR: {err}")
        return subprocess.CompletedProcess(cmd, 127, stdout="", stderr=err)

    timed_out = threading.Event()
    timer: threading.Timer | None = None
    if timeout is not None and timeout > 0:

        def _on_timeout() -> None:
            timed_out.set()
            with contextlib.suppress(Exception):
                proc.terminate()
            with contextlib.suppress(Exception):
                proc.kill()

        timer = threading.Timer(timeout, _on_timeout)
        timer.daemon = True
        timer.start()

    assert proc.stdout is not None
    try:
        for raw_line in proc.stdout:
            cleaned = _strip_ansi(raw_line).strip()
            if cleaned:
                output_lines.append(cleaned)
                log(cleaned)
    finally:
        if timer is not None:
            timer.cancel()
        proc.stdout.close()
    returncode = proc.wait()
    if timed_out.is_set():
        timeout_msg = f"Command timed out after {int(timeout or 0)}s."
        log(f"ERROR: {timeout_msg}")
        return subprocess.CompletedProcess(cmd, 124, stdout="\n".join(output_lines), stderr=timeout_msg)
    if returncode != 0:
        log(f"Command exited with code {returncode}.")
    return subprocess.CompletedProcess(cmd, returncode, stdout="\n".join(output_lines), stderr="")


def get_venv_python(root_dir: Path = ROOT_DIR) -> Path:
    if os.name == "nt":
        return root_dir / ".venv" / "Scripts" / "python.exe"
    return root_dir / ".venv" / "bin" / "python"


def has_venv(root_dir: Path = ROOT_DIR) -> bool:
    return get_venv_python(root_dir).exists()


def find_standalone_python(root_dir: Path = ROOT_DIR, *, gui: bool = False) -> Path | None:
    """Find a top-level managed Python binary under .tools/python (never Lib/venv stubs)."""
    tools_py = root_dir / ".tools" / "python"
    if not tools_py.exists():
        return None
    exe_name = ("pythonw.exe" if gui else "python.exe") if os.name == "nt" else "python3"
    direct_candidates = [tools_py / exe_name]
    for child in sorted(tools_py.iterdir(), reverse=True):
        if child.is_dir():
            direct_candidates.append(child / exe_name)
            direct_candidates.append(child / "bin" / exe_name)
    for cand in direct_candidates:
        if cand.is_file():
            return cand
    return None


def is_environment_ready(root_dir: Path = ROOT_DIR) -> bool:
    """Return True only when .venv exists and frontend/dist is built (if frontend exists)."""
    if not has_venv(root_dir):
        return False
    frontend_dir = root_dir / "frontend"
    return not ((frontend_dir / "package.json").exists() and not (frontend_dir / "dist" / "index.html").exists())


def _read_dotenv_values(root_dir: Path = ROOT_DIR) -> dict[str, str]:
    values: dict[str, str] = {}
    env_file = root_dir / ".env"
    if not env_file.exists():
        return values
    try:
        for raw_line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            val = v.strip()
            if val and val[0] in ('"', "'"):
                quote = val[0]
                end_idx = val.find(quote, 1)
                if end_idx != -1:
                    trailing = val[end_idx + 1 :].strip()
                    if not trailing or trailing.startswith("#"):
                        val = val[1:end_idx]
            else:
                if " #" in val:
                    val = val.split(" #", 1)[0].strip()
                elif "\t#" in val:
                    val = val.split("\t#", 1)[0].strip()
            values[k.strip().upper()] = val
    except OSError:
        pass
    return values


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
    # Avoid uv CLI conflict between --managed-python / UV_MANAGED_PYTHON and UV_PYTHON_PREFERENCE
    env.pop("UV_MANAGED_PYTHON", None)
    env.pop("UV_NO_MANAGED_PYTHON", None)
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
                req = urllib.request.Request(url, headers={"User-Agent": "ShopMonitor-Updater/1.0"})
                with urllib.request.urlopen(req, timeout=60) as resp, zip_path.open("wb") as out:
                    shutil.copyfileobj(resp, out)

                with zipfile.ZipFile(zip_path) as zf:
                    extracted_uv = False
                    for member in zf.namelist():
                        base = Path(member).name.lower()
                        if base in ("uv.exe", "uvx.exe"):
                            target = local_uv.parent / Path(member).name
                            tmp_target = local_uv.parent / f".{Path(member).name}.tmp"
                            try:
                                with zf.open(member) as src, tmp_target.open("wb") as dst:
                                    shutil.copyfileobj(src, dst)
                                os.replace(tmp_target, target)
                            finally:
                                tmp_target.unlink(missing_ok=True)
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
        log=log,
    )
    if res.returncode != 0:
        raise RuntimeError(f"uv could not install local Python {PYTHON_VERSION}: {_cmd_error_text(res)}")
    return local_python_dir


def get_app_version(root_dir: Path = ROOT_DIR) -> str:
    pyproject = root_dir / "pyproject.toml"
    if pyproject.exists():
        match = re.search(
            r'^version\s*=\s*"([^"]+)"',
            pyproject.read_text(encoding="utf-8"),
            flags=re.MULTILINE,
        )
        if match:
            return match.group(1)
    return "unknown"


def get_git_short_commit(root_dir: Path = ROOT_DIR) -> str:
    if not shutil.which("git"):
        return "unknown"
    res = _run(["git", "rev-parse", "--short", "HEAD"], cwd=root_dir)
    return (res.stdout or "").strip() if res.returncode == 0 else "unknown"


def get_configured_repo_url(root_dir: Path = ROOT_DIR) -> str:
    env_url = os.environ.get("SHOPMONITOR_REPO_URL", "").strip()
    if env_url:
        return env_url
    dotenv_url = _read_dotenv_values(root_dir).get("SHOPMONITOR_REPO_URL", "").strip()
    if dotenv_url:
        return dotenv_url
    if shutil.which("git"):
        res = _run(["git", "remote", "get-url", "origin"], cwd=root_dir)
        if res.returncode == 0 and (res.stdout or "").strip():
            return (res.stdout or "").strip()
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


def _resolve_db_path(root_dir: Path = ROOT_DIR) -> Path:
    if root_dir == ROOT_DIR:
        # Respect app.config.settings ONLY if already loaded (e.g. in tests),
        # avoiding eager imports of pydantic_core/.venv binaries in the stdlib updater.
        cfg_mod = sys.modules.get("app.config")
        cfg_settings = getattr(cfg_mod, "settings", None) if cfg_mod is not None else None
        if cfg_settings is not None and getattr(cfg_settings, "db_path", None):
            return Path(cfg_settings.db_path)

    env_path = os.environ.get("SHOPMONITOR_DB_PATH", "").strip()
    if not env_path:
        env_path = _read_dotenv_values(root_dir).get("SHOPMONITOR_DB_PATH", "").strip()
    if env_path:
        p = Path(env_path)
        return p if p.is_absolute() else (root_dir / p).resolve()
    return root_dir / "data" / "shopmonitor.db"


def _load_migration_graph(root_dir: Path = ROOT_DIR) -> tuple[dict[str, set[str]], list[str]]:
    """Parse Alembic revision/down_revision metadata using stdlib ast only."""
    versions_dir = root_dir / "alembic" / "versions"
    graph: dict[str, set[str]] = {}
    if not versions_dir.exists():
        return graph, []

    for path in sorted(versions_dir.glob("*.py")):
        if path.name.startswith("__"):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError):
            continue
        rev: str | None = None
        down_raw: object = None
        for node in tree.body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
                name = node.target.id
                if name in ("revision", "down_revision"):
                    with contextlib.suppress(ValueError):
                        val = ast.literal_eval(node.value)
                        if name == "revision" and isinstance(val, str):
                            rev = val
                        elif name == "down_revision":
                            down_raw = val
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in ("revision", "down_revision"):
                        with contextlib.suppress(ValueError):
                            val = ast.literal_eval(node.value)
                            if target.id == "revision" and isinstance(val, str):
                                rev = val
                            elif target.id == "down_revision":
                                down_raw = val
        if not rev:
            continue
        parents: set[str] = set()
        if isinstance(down_raw, str) and down_raw:
            parents.add(down_raw)
        elif isinstance(down_raw, (tuple, list)):
            parents.update(p for p in down_raw if isinstance(p, str) and p)
        graph[rev] = parents

    all_parents = {p for ps in graph.values() for p in ps}
    heads = sorted(rev for rev in graph if rev not in all_parents)
    return graph, heads


def _collect_ancestors(starts: set[str], graph: dict[str, set[str]]) -> set[str]:
    visited: set[str] = set()
    stack = list(starts)
    while stack:
        cur = stack.pop()
        if cur in visited:
            continue
        visited.add(cur)
        stack.extend(graph.get(cur, ()))
    return visited


def get_database_status(root_dir: Path = ROOT_DIR, db_path: Path | None = None) -> DatabaseStatus:
    """Inspect SQLite database migration status using Python stdlib only."""
    fallback_target = db_path or (root_dir / "data" / "shopmonitor.db")
    graph, heads = _load_migration_graph(root_dir)
    head_label = ", ".join(heads)

    try:
        target = (db_path or _resolve_db_path(root_dir)).resolve()
        if not graph or not heads:
            return DatabaseStatus(
                state="error",
                db_path=target,
                head_revision=head_label,
                error="No Alembic migration files found in alembic/versions",
            )

        if not target.exists() or target.stat().st_size == 0:
            return DatabaseStatus(
                state="not_initialized",
                db_path=target,
                head_revision=head_label,
                pending_count=len(graph),
            )

        conn = sqlite3.connect(str(target), timeout=1.5)
        try:
            conn.execute("PRAGMA busy_timeout=1500;")
            tables = {
                str(row[0])
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            user_tables = tables - {"alembic_version"}
            if not user_tables:
                return DatabaseStatus(
                    state="not_initialized",
                    db_path=target,
                    head_revision=head_label,
                    pending_count=len(graph),
                )

            if "alembic_version" not in tables:
                return DatabaseStatus(
                    state="error",
                    db_path=target,
                    current_revision="untracked",
                    head_revision=head_label,
                    error="Database has existing tables without alembic_version metadata (unsupported legacy DB)",
                )

            current_revs = {str(row[0]) for row in conn.execute("SELECT version_num FROM alembic_version").fetchall()}
            current_label = ", ".join(sorted(current_revs))
            head_set = set(heads)
            if not current_revs:
                return DatabaseStatus(
                    state="error",
                    db_path=target,
                    current_revision="empty",
                    head_revision=head_label,
                    error=(
                        "Database has existing tables with empty alembic_version metadata "
                        "(corrupted or unsupported legacy DB)"
                    ),
                )

            unknown_revs = current_revs - set(graph.keys())
            if unknown_revs:
                return DatabaseStatus(
                    state="error",
                    db_path=target,
                    current_revision=current_label,
                    head_revision=head_label,
                    error=(
                        f"Database revision ({current_label}) is newer or unknown for this app version "
                        f"(expected <= {head_label})"
                    ),
                )

            if current_revs != head_set:
                head_anc = _collect_ancestors(head_set, graph)
                cur_anc = _collect_ancestors(current_revs, graph)
                pending = max(1, len(head_anc - cur_anc))
                return DatabaseStatus(
                    state="upgrade_required",
                    db_path=target,
                    current_revision=current_label,
                    head_revision=head_label,
                    pending_count=pending,
                )

            return DatabaseStatus(
                state="up_to_date",
                db_path=target,
                current_revision=current_label,
                head_revision=head_label,
                pending_count=0,
            )
        finally:
            conn.close()
    except Exception as exc:
        return DatabaseStatus(
            state="error",
            db_path=fallback_target,
            head_revision=head_label,
            error=str(exc),
        )


def backup_database(log: LogFn = print, root_dir: Path = ROOT_DIR) -> Path | None:
    db_path = _resolve_db_path(root_dir)
    if not db_path.exists():
        return None

    backups_dir = db_path.parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    backup_file = backups_dir / f"shopmonitor-pre-update-{stamp}.db"
    tmp_file = backups_dir / f".shopmonitor-pre-update-{stamp}.tmp"

    deadline = time.monotonic() + 15.0
    src: sqlite3.Connection | None = None
    dst: sqlite3.Connection | None = None
    try:
        src = sqlite3.connect(str(db_path), timeout=5.0)
        src.execute("PRAGMA busy_timeout=5000;")
        src.execute("SELECT 1 FROM sqlite_master LIMIT 1;").fetchone()
        dst = sqlite3.connect(str(tmp_file), timeout=5.0)

        def _check_deadline(_status: int, _remaining: int, _total: int) -> None:
            if time.monotonic() > deadline:
                raise TimeoutError(f"Timed out backing up database: {db_path}")

        src.backup(dst, pages=64, progress=_check_deadline, sleep=0.05)
    except BaseException:
        if dst is not None:
            with contextlib.suppress(Exception):
                dst.close()
        if src is not None:
            with contextlib.suppress(Exception):
                src.close()
        tmp_file.unlink(missing_ok=True)
        raise
    else:
        try:
            dst.close()
        finally:
            with contextlib.suppress(Exception):
                src.close()
        try:
            os.replace(tmp_file, backup_file)
        except BaseException:
            tmp_file.unlink(missing_ok=True)
            raise

    try:
        display_path = str(backup_file.relative_to(root_dir))
    except ValueError:
        display_path = str(backup_file)
    log(f"Database backed up to {display_path}")
    return backup_file


@contextlib.contextmanager
def _migration_lock(db_path: Path, timeout: float = 15.0) -> Iterator[None]:
    """Acquire the cross-process migration lock file matching app/db.py (stdlib-only)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = db_path.parent / f"{db_path.name}.migrate.lock"
    lock_file = lock_path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            lock_file.seek(0)
            if lock_path.stat().st_size == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            deadline = time.monotonic() + timeout
            while True:
                try:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for database migration lock: {lock_path}") from None
                    time.sleep(0.1)
            try:
                yield
            finally:
                with contextlib.suppress(OSError):
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out waiting for database migration lock: {lock_path}") from None
                    time.sleep(0.1)
            try:
                yield
            finally:
                with contextlib.suppress(OSError):
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    finally:
        lock_file.close()


def _restore_database_backup(backup_path: Path, log: LogFn, root_dir: Path = ROOT_DIR) -> None:
    """Restore a pre-update SQLite backup via the online backup API under the migration lock."""
    if not backup_path.exists():
        return
    db_path = _resolve_db_path(root_dir)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _migration_lock(db_path, timeout=15.0):
        deadline = time.monotonic() + 30.0
        src: sqlite3.Connection | None = None
        dst: sqlite3.Connection | None = None
        try:
            src = sqlite3.connect(str(backup_path), timeout=5.0)
            src.execute("PRAGMA busy_timeout=5000;")
            dst = sqlite3.connect(str(db_path), timeout=5.0)
            dst.execute("PRAGMA busy_timeout=5000;")

            def _check_deadline(_status: int, _remaining: int, _total: int) -> None:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"Timed out restoring database backup: {backup_path}")

            src.backup(dst, pages=64, progress=_check_deadline, sleep=0.05)
            with contextlib.suppress(sqlite3.OperationalError):
                dst.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except BaseException:
            if dst is not None:
                with contextlib.suppress(Exception):
                    dst.close()
            if src is not None:
                with contextlib.suppress(Exception):
                    src.close()
            raise
        else:
            try:
                dst.close()
            finally:
                with contextlib.suppress(Exception):
                    src.close()
    log(f"Restored database from pre-update backup: {backup_path.name}")


def _ensure_origin_remote(repo_url: str, log: LogFn, root_dir: Path = ROOT_DIR) -> str:
    """Return the git remote/URL target to fetch & pull from without silently ignoring repo_url."""
    res = _run(["git", "remote", "get-url", "origin"], cwd=root_dir)
    if res.returncode != 0:
        log(f"Configuring git remote 'origin' -> {repo_url}")
        add = _run(["git", "remote", "add", "origin", repo_url], cwd=root_dir, log=log)
        if add.returncode != 0:
            raise RuntimeError(_cmd_error_text(add))
        return "origin"
    origin_url = (res.stdout or "").strip()
    if origin_url == repo_url:
        return "origin"
    return repo_url


def _is_running_from_venv(root_dir: Path = ROOT_DIR) -> bool:
    try:
        venv_dir = (root_dir / ".venv").resolve()
        exe = Path(sys.executable).resolve()
        return venv_dir in exe.parents
    except OSError:
        return False


def _run_migrations(log: LogFn, root_dir: Path = ROOT_DIR) -> None:
    python_exe = get_venv_python(root_dir)
    if not python_exe.exists():
        python_exe = Path(sys.executable)
    log("Applying database migrations...")
    mig = _run(
        [str(python_exe), "-c", "from app.db import init_db; init_db()"],
        cwd=root_dir,
        log=log,
    )
    if mig.returncode != 0:
        raise RuntimeError(f"Database migration failed: {_cmd_error_text(mig)}")


def _sync_python_env(
    log: LogFn,
    root_dir: Path = ROOT_DIR,
    *,
    force_managed: bool = False,
) -> None:
    uv_exe = ensure_local_uv(log=log, root_dir=root_dir)
    local_python_present = find_standalone_python(root_dir) is not None
    if force_managed or not has_venv(root_dir) or local_python_present:
        ensure_local_python(uv_exe, log=log, root_dir=root_dir)
        uv_env = get_uv_env(root_dir, only_managed=True)
    else:
        uv_env = get_uv_env(root_dir, only_managed=False)

    log("Syncing Python dependencies with uv...")
    sync = _run([str(uv_exe), "sync"], cwd=root_dir, env=uv_env, log=log)
    if sync.returncode != 0:
        detail = _cmd_error_text(sync)
        if os.name == "nt" and _is_running_from_venv(root_dir):
            detail += (
                "\nHint: Launcher is running from .venv\\Scripts\\pythonw.exe which can lock files on Windows. "
                "Re-run scripts/create_shortcut.py so ShopMonitor.lnk uses .tools\\python\\...\\pythonw.exe."
            )
        raise RuntimeError(f"uv sync failed: {detail}")


def _build_frontend_bundle(
    log: LogFn,
    root_dir: Path = ROOT_DIR,
    *,
    install_deps: bool = False,
) -> None:
    frontend_dir = root_dir / "frontend"
    if not (frontend_dir / "package.json").exists():
        return
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    if not shutil.which(npm_cmd):
        raise RuntimeError(
            "Node.js / npm is required to build the frontend bundle. "
            "Run scripts/setup.ps1 to install Node.js automatically."
        )

    need_install = install_deps or not (frontend_dir / "node_modules").exists()
    if need_install:
        log("Installing frontend packages...")
        ni = _run([npm_cmd, "install"], cwd=frontend_dir, log=log)
        if ni.returncode != 0:
            raise RuntimeError(f"npm install failed: {_cmd_error_text(ni)}")

    log("Building frontend bundle...")
    nb = _run([npm_cmd, "run", "build"], cwd=frontend_dir, log=log)
    if nb.returncode != 0:
        raise RuntimeError(f"npm run build failed: {_cmd_error_text(nb)}")


def install_environment(
    *,
    log: LogFn = print,
    root_dir: Path = ROOT_DIR,
    build_frontend: bool = True,
) -> UpdateResult:
    """Install local uv, local managed Python, .venv, frontend bundle, and DB schema."""
    version = get_app_version(root_dir)
    commit = get_git_short_commit(root_dir)

    _sync_python_env(log=log, root_dir=root_dir, force_managed=True)

    if not has_venv(root_dir):
        raise RuntimeError("uv sync finished but .venv Python was not found.")

    frontend_dir = root_dir / "frontend"
    dist_missing = not (frontend_dir / "dist" / "index.html").exists()
    if build_frontend and dist_missing and (frontend_dir / "package.json").exists():
        _build_frontend_bundle(log=log, root_dir=root_dir, install_deps=True)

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


def _apply_post_pull_steps(
    changed_files: set[str],
    *,
    log: LogFn = print,
    root_dir: Path = ROOT_DIR,
) -> None:
    """Run dependency sync, frontend rebuild (before DB migrations), DB migrations, and shortcut refresh."""
    if not has_venv(root_dir) or (changed_files & {"pyproject.toml", "uv.lock", "requirements.txt", ".python-version"}):
        _sync_python_env(log=log, root_dir=root_dir)

    # Build frontend BEFORE mutating the database so a failed npm/Vite build leaves the DB untouched.
    # Keep .dist.prev until AFTER DB migrations succeed so a migration rollback also restores the previous bundle.
    frontend_dir = root_dir / "frontend"
    frontend_changed = any(f.startswith("frontend/") for f in changed_files)
    dist_dir = frontend_dir / "dist"
    dist_missing = not (dist_dir / "index.html").exists()

    dist_backup: Path | None = None
    had_dist_backup = False
    if (frontend_changed or dist_missing) and (frontend_dir / "package.json").exists():
        pkg_changed = bool(changed_files & {"frontend/package.json", "frontend/package-lock.json"})
        dist_backup = frontend_dir / ".dist.prev"
        if dist_backup.exists():
            shutil.rmtree(dist_backup, ignore_errors=True)
        if dist_backup.exists():
            dist_backup = frontend_dir / f".dist.prev.{os.getpid()}.{int(time.time())}"
        if dist_dir.exists():
            try:
                dist_dir.rename(dist_backup)
                had_dist_backup = True
            except OSError as exc:
                log(f"WARNING: Could not back up previous frontend/dist ({exc}); rebuilding in place.")
                had_dist_backup = False
        try:
            _build_frontend_bundle(log=log, root_dir=root_dir, install_deps=pkg_changed)
        except Exception:
            if had_dist_backup and dist_backup is not None and dist_backup.exists():
                if dist_dir.exists():
                    shutil.rmtree(dist_dir, ignore_errors=True)
                try:
                    dist_backup.rename(dist_dir)
                except OSError as restore_exc:
                    log(f"WARNING: Could not restore previous frontend/dist ({restore_exc}).")
            raise

    try:
        _run_migrations(log=log, root_dir=root_dir)
    except Exception:
        if had_dist_backup and dist_backup is not None and dist_backup.exists():
            if dist_dir.exists():
                shutil.rmtree(dist_dir, ignore_errors=True)
            try:
                dist_backup.rename(dist_dir)
            except OSError as restore_exc:
                log(f"WARNING: Could not restore previous frontend/dist ({restore_exc}).")
        raise
    else:
        if had_dist_backup and dist_backup is not None and dist_backup.exists():
            shutil.rmtree(dist_backup, ignore_errors=True)

    # Best-effort shortcut refresh on Windows when launcher/shortcut/icon files changed
    if (
        os.name == "nt"
        and (root_dir / "ShopMonitor.lnk").exists()
        and (changed_files & {"scripts/create_shortcut.py", "scripts/launcher.py", "assets/shopmonitor.ico"})
    ):
        py_cmd = str(find_standalone_python(root_dir, gui=False) or sys.executable)
        sc_res = _run([py_cmd, str(root_dir / "scripts" / "create_shortcut.py")], cwd=root_dir, log=log)
        if sc_res.returncode != 0:
            log(f"WARNING: Could not refresh ShopMonitor.lnk: {_cmd_error_text(sc_res)}")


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

    remote_target = _ensure_origin_remote(resolved_url, log)

    log(f"Fetching updates from {resolved_url} ({branch})...")
    fetch = _run(["git", "fetch", "--tags", remote_target, branch], log=log)
    if fetch.returncode != 0:
        raise RuntimeError(f"git fetch failed: {_cmd_error_text(fetch)}")

    remote_ref = f"origin/{branch}" if remote_target == "origin" else "FETCH_HEAD"
    local_hash_res = _run(["git", "rev-parse", "HEAD"])
    remote_hash_res = _run(["git", "rev-parse", remote_ref])
    if local_hash_res.returncode != 0 or remote_hash_res.returncode != 0:
        err = (
            (local_hash_res.stderr or "").strip()
            or (remote_hash_res.stderr or "").strip()
            or f"Could not resolve HEAD or {remote_ref}"
        )
        raise RuntimeError(err)

    local_hash = (local_hash_res.stdout or "").strip()
    remote_hash = (remote_hash_res.stdout or "").strip()
    remote_short = remote_hash[:7]

    if local_hash == remote_hash:
        # If a previous install/update left .venv or frontend/dist incomplete, finish repair when apply_update=True
        if apply_update and not is_environment_ready():
            log("Repository is at latest commit, repairing incomplete local environment...")
            if not has_venv():
                _sync_python_env(log=log)
            frontend_dir = ROOT_DIR / "frontend"
            if (frontend_dir / "package.json").exists() and not (frontend_dir / "dist" / "index.html").exists():
                _build_frontend_bundle(log=log)
            _run_migrations(log=log)
            return UpdateResult(
                updated=True,
                update_available=False,
                message=f"Repaired environment on v{old_version} ({old_commit}).",
                old_version=old_version,
                new_version=old_version,
                old_commit=old_commit,
                new_commit=old_commit,
                remote_commit=remote_short,
                commits_behind=0,
            )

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

    behind_res = _run(["git", "rev-list", "--count", f"HEAD..{remote_ref}"])
    if behind_res.returncode != 0:
        raise RuntimeError(f"Could not compare against {remote_ref}: {_cmd_error_text(behind_res)}")

    commits_behind = int((behind_res.stdout or "").strip() or "0")
    if commits_behind == 0:
        log(f"Already up to date (local {old_commit} is ahead of {remote_ref} @ {remote_short}).")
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

    log(f"Update available: {commits_behind} new commit(s) on {remote_ref} ({old_commit} -> {remote_short}).")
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

    # Verify repository is on the expected branch (not detached HEAD or another branch)
    branch_res = _run(["git", "symbolic-ref", "--short", "-q", "HEAD"])
    if branch_res.returncode != 0 or not (branch_res.stdout or "").strip():
        raise RuntimeError(f"Repository is in detached HEAD state. Checkout '{branch}' before updating.")
    current_branch = (branch_res.stdout or "").strip()
    if current_branch != branch:
        raise RuntimeError(
            f"Repository is on branch '{current_branch}', expected '{branch}'. Switch to '{branch}' before updating."
        )

    # Ensure working tree has no uncommitted edits to tracked files (ignore untracked user exports/files)
    dirty = _run(["git", "status", "--porcelain", "--untracked-files=no"])
    if dirty.returncode != 0:
        raise RuntimeError(f"git status failed: {_cmd_error_text(dirty)}")
    if (dirty.stdout or "").strip():
        raise RuntimeError("Working directory has local uncommitted changes. Commit or stash them before updating.")

    # Inspect changed files against the exact fetched commit hash (eliminates TOCTOU vs a second fetch/pull)
    diff_res = _run(["git", "-c", "core.quotepath=false", "diff", "--name-only", f"HEAD..{remote_hash}"])
    if diff_res.returncode != 0:
        raise RuntimeError(f"git diff failed: {_cmd_error_text(diff_res)}")
    changed_files = {line.strip() for line in (diff_res.stdout or "").splitlines() if line.strip()}

    backup_path = backup_database(log)

    log(f"Applying latest changes (fast-forward to {remote_short})...")
    merge_res = _run(["git", "merge", "--ff-only", remote_hash], log=log)
    if merge_res.returncode != 0:
        raise RuntimeError(f"git merge --ff-only failed: {_cmd_error_text(merge_res)}")

    # Execute post-pull migration & build steps; if updater.py itself changed, run the newly pulled copy
    # in a fresh subprocess so post-pull logic uses the updated code instead of stale in-memory functions.
    try:
        if "scripts/updater.py" in changed_files:
            py_cmd = str(find_standalone_python(ROOT_DIR, gui=False) or sys.executable)
            changed_tmp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    suffix=".json",
                    encoding="utf-8",
                    delete=False,
                ) as tmp_f:
                    json.dump(sorted(changed_files), tmp_f)
                    changed_tmp_path = Path(tmp_f.name)
                post_res = _run(
                    [
                        py_cmd,
                        str(ROOT_DIR / "scripts" / "updater.py"),
                        "--post-pull-changed-file",
                        str(changed_tmp_path),
                    ],
                    cwd=ROOT_DIR,
                    log=log,
                )
            finally:
                if changed_tmp_path is not None:
                    changed_tmp_path.unlink(missing_ok=True)
            if post_res.returncode != 0:
                raise RuntimeError(f"Post-pull updater step failed: {_cmd_error_text(post_res)}")
        else:
            _apply_post_pull_steps(changed_files, log=log, root_dir=ROOT_DIR)
    except Exception as exc:
        log(f"Post-pull step failed ({exc}); rolling back repository to {old_commit}...")
        if backup_path is not None and backup_path.exists():
            try:
                _restore_database_backup(backup_path, log=log, root_dir=ROOT_DIR)
            except Exception as restore_exc:
                log(f"WARNING: Could not restore database backup during rollback: {restore_exc}")
        rb = _run(["git", "reset", "--hard", local_hash], log=log)
        if rb.returncode != 0:
            log(f"WARNING: git rollback failed: {_cmd_error_text(rb)}")
        raise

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


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(Exception):
                reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Git-based updater & local environment installer for ShopMonitor.")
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
    parser.add_argument(
        "--post-pull-changed",
        default=None,
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--post-pull-changed-file",
        default=None,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args()

    try:
        if args.post_pull_changed_file is not None:
            raw = Path(args.post_pull_changed_file).read_text(encoding="utf-8")
            changed = set(json.loads(raw))
            _apply_post_pull_steps(changed, log=print, root_dir=ROOT_DIR)
            return
        if args.post_pull_changed is not None:
            changed = set(json.loads(args.post_pull_changed))
            _apply_post_pull_steps(changed, log=print, root_dir=ROOT_DIR)
            return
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
