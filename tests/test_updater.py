from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.config import settings
from app.db import init_db
from scripts.create_shortcut import _resolve_launcher_pythonw, generate_icon
from scripts.updater import (
    DEFAULT_REPO_URL,
    PYTHON_VERSION,
    ROOT_DIR,
    UV_DOWNLOAD_URL_ARM64,
    UV_DOWNLOAD_URL_X64,
    backup_database,
    check_or_update,
    get_app_version,
    get_uv_download_url,
    get_uv_env,
    get_venv_python,
    has_venv,
    install_environment,
    is_placeholder_url,
    is_ssh_remote_url,
)


def test_updater_version_placeholder_and_backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert get_app_version() != "unknown"
    assert DEFAULT_REPO_URL == "https://github.com/Neketek/ShopMonitor.git"
    assert is_placeholder_url(DEFAULT_REPO_URL) is False
    assert is_placeholder_url("https://github.com/YOUR_USERNAME/ShopMonitor.git") is True

    # Placeholder URL raises a friendly clear error
    with pytest.raises(RuntimeError, match="placeholder"):
        check_or_update(
            apply_update=False,
            repo_url="https://github.com/YOUR_USERNAME/ShopMonitor.git",
            log=lambda _: None,
        )

    # Pre-update SQLite backup creates a valid SQLite copy
    db_file = tmp_path / "shopmonitor.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    init_db(db_file)
    logs: list[str] = []
    bkp = backup_database(log=logs.append)
    assert bkp is not None and bkp.exists()
    assert bkp.read_bytes().startswith(b"SQLite format 3\x00")


def test_local_uv_config_venv_detection_and_install_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Venv detection switches Install vs Update mode
    assert has_venv(tmp_path) is False
    venv_py = get_venv_python(tmp_path)
    venv_py.parent.mkdir(parents=True, exist_ok=True)
    venv_py.write_bytes(b"")
    assert has_venv(tmp_path) is True

    # UV environment forces project-local managed Python copy and clears conflicting flags
    monkeypatch.setenv("UV_MANAGED_PYTHON", "1")
    monkeypatch.setenv("UV_NO_MANAGED_PYTHON", "1")
    env = get_uv_env(tmp_path, only_managed=True)
    assert env["UV_PYTHON_INSTALL_DIR"] == str(tmp_path / ".tools" / "python")
    assert env["UV_PYTHON_PREFERENCE"] == "only-managed"
    assert env["UV_PYTHON_DOWNLOADS"] == "automatic"
    assert env["UV_CACHE_DIR"] == str(tmp_path / ".tools" / "uv-cache")
    assert "UV_MANAGED_PYTHON" not in env
    assert "UV_NO_MANAGED_PYTHON" not in env

    # Direct uv download URL constants are valid HTTPS GitHub zip URLs
    assert get_uv_download_url() in (UV_DOWNLOAD_URL_X64, UV_DOWNLOAD_URL_ARM64)
    assert UV_DOWNLOAD_URL_X64.startswith("https://") and UV_DOWNLOAD_URL_X64.endswith(".zip")

    # Verify install_environment orchestrates local uv -> local Python -> uv sync -> migrations
    install_root = tmp_path / "fresh_app"
    install_root.mkdir()
    fake_uv = install_root / ".tools" / "uv" / "uv.exe"
    fake_uv.parent.mkdir(parents=True, exist_ok=True)
    fake_uv.write_bytes(b"")

    recorded_cmds: list[tuple[list[str], dict[str, str] | None]] = []

    def fake_run(
        cmd: list[str],
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        *,
        log: object = None,
    ) -> subprocess.CompletedProcess[str]:
        recorded_cmds.append((cmd, env))
        if len(cmd) >= 2 and cmd[1] == "sync":
            vp = get_venv_python(install_root)
            vp.parent.mkdir(parents=True, exist_ok=True)
            vp.write_bytes(b"")
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr("scripts.updater._run", fake_run)

    result = install_environment(
        log=lambda _: None,
        root_dir=install_root,
        build_frontend=False,
    )
    assert result.updated is True
    assert has_venv(install_root) is True

    install_cmds = [(c, e) for c, e in recorded_cmds if c[0] != "git"]
    assert len(install_cmds) == 3

    # 1. Local managed Python install into .tools/python with --no-bin --no-registry
    py_cmd, py_env = install_cmds[0]
    assert py_cmd[:4] == [str(fake_uv), "python", "install", PYTHON_VERSION]
    assert "--no-bin" in py_cmd and "--no-registry" in py_cmd
    assert py_env is not None and py_env["UV_PYTHON_PREFERENCE"] == "only-managed"

    # 2. uv sync (controlled via UV_PYTHON_PREFERENCE=only-managed; never combine with --managed-python)
    sync_cmd, sync_env = install_cmds[1]
    assert sync_cmd == [str(fake_uv), "sync"]
    assert sync_env is not None
    assert sync_env["UV_PYTHON_INSTALL_DIR"] == str(install_root / ".tools" / "python")
    assert sync_env["UV_PYTHON_PREFERENCE"] == "only-managed"

    # 3. DB migrations via freshly created .venv python
    mig_cmd, _ = install_cmds[2]
    assert mig_cmd[0] == str(get_venv_python(install_root))
    assert "init_db()" in mig_cmd[2]


def test_setup_ps1_exposes_top_level_download_constants() -> None:
    setup_ps1 = ROOT_DIR / "scripts" / "setup.ps1"
    assert setup_ps1.exists()
    content = setup_ps1.read_text(encoding="utf-8")
    for token in (
        "$DEFAULT_REPO_URL",
        "$PYTHON_VERSION",
        "$UV_DOWNLOAD_URL_X64",
        "$UV_DOWNLOAD_URL_ARM64",
        "$WINGET_GIT_ID",
        "$WINGET_NODE_ID",
        "UV_PYTHON_INSTALL_DIR",
        "only-managed",
    ):
        assert token in content
    # --managed-python conflicts with UV_PYTHON_PREFERENCE in uv CLI
    assert "--managed-python" not in content
    # Must never recursively match Lib/venv/scripts/nt/pythonw.exe stubs
    assert '-Filter "pythonw.exe" -Recurse' not in content


def test_shortcut_prefers_local_managed_pythonw(tmp_path: Path) -> None:
    install_dir = tmp_path / ".tools" / "python" / "cpython-3.12.10-windows-x86_64-none"
    # Regression: Lib/venv/scripts/nt/pythonw.exe sorts before pythonw.exe in ASCII ('L' < 'p')
    # and is a venvlauncher stub that crashes with "No pyvenv.cfg file" if invoked directly.
    venv_stub_pyw = install_dir / "Lib" / "venv" / "scripts" / "nt" / "pythonw.exe"
    venv_stub_pyw.parent.mkdir(parents=True, exist_ok=True)
    venv_stub_pyw.write_bytes(b"")

    local_pyw = install_dir / "pythonw.exe"
    local_pyw.write_bytes(b"")

    venv_pyw = tmp_path / ".venv" / "Scripts" / "pythonw.exe"
    venv_pyw.parent.mkdir(parents=True, exist_ok=True)
    venv_pyw.write_bytes(b"")

    assert _resolve_launcher_pythonw(tmp_path) == local_pyw

    # If only the venv stub existed under .tools/python, fall back to .venv/Scripts/pythonw.exe
    local_pyw.unlink()
    assert _resolve_launcher_pythonw(tmp_path) == venv_pyw


def test_icon_generator_produces_valid_ico(tmp_path: Path) -> None:
    ico = generate_icon(tmp_path / "test.ico")
    data = ico.read_bytes()
    # ICO header starts with 0x0000 0x0001 (type=1 icon) and count=4
    assert data[:6] == b"\x00\x00\x01\x00\x04\x00"
    assert len(data) > 500


def test_remote_commit_comparison_and_update_with_backup_and_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "shopmonitor.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    init_db(db_file)

    local_sha = "1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    remote_sha = "2222222bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    state = {"remote": local_sha, "pulled": False, "migrated": False}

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
            cur = remote_sha[:7] if state["pulled"] else local_sha[:7]
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{cur}\n", stderr="")
        if cmd == ["git", "rev-parse", "HEAD"]:
            cur = remote_sha if state["pulled"] else local_sha
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{cur}\n", stderr="")
        if cmd == ["git", "rev-parse", "origin/main"]:
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{state['remote']}\n", stderr="")
        if cmd[:3] == ["git", "rev-list", "--count"]:
            count = "0" if state["remote"] == local_sha else "2"
            return subprocess.CompletedProcess(cmd, 0, stdout=f"{count}\n", stderr="")
        if cmd[:3] == ["git", "symbolic-ref", "--short"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="main\n", stderr="")
        if cmd[:2] == ["git", "status"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if "diff" in cmd and "--name-only" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="app/main.py\n", stderr="")
        if cmd[:3] == ["git", "merge", "--ff-only"]:
            state["pulled"] = True
            return subprocess.CompletedProcess(cmd, 0, stdout="Updating...\n", stderr="")
        if len(cmd) >= 3 and "init_db()" in cmd[2]:
            state["migrated"] = True
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr("scripts.updater._run", fake_run)

    # 1. Same commit hash -> already up to date
    up_to_date = check_or_update(apply_update=False, log=lambda _: None)
    assert up_to_date.updated is False
    assert up_to_date.update_available is False
    assert "already up to date" in up_to_date.message.lower()

    # 2. Remote has newer commit hash -> update available
    state["remote"] = remote_sha
    available = check_or_update(apply_update=False, log=lambda _: None)
    assert available.updated is False
    assert available.update_available is True
    assert available.commits_behind == 2
    assert available.remote_commit == remote_sha[:7]

    # 3. Apply update -> backs up DB, pulls repo, runs DB migrations
    applied = check_or_update(apply_update=True, log=lambda _: None)
    assert applied.updated is True
    assert applied.update_available is False
    assert state["pulled"] is True
    assert state["migrated"] is True
    assert applied.backup_path is not None and applied.backup_path.exists()
    assert applied.new_commit == remote_sha[:7]


def test_ssh_remote_disables_automatic_update() -> None:
    assert is_ssh_remote_url("git@github.com:Neketek/ShopMonitor.git") is True
    assert is_ssh_remote_url("git@github.com-personal:Neketek/ShopMonitor.git") is True
    assert is_ssh_remote_url("ssh://git@github.com/Neketek/ShopMonitor.git") is True
    assert is_ssh_remote_url("https://github.com/Neketek/ShopMonitor.git") is False
    assert is_ssh_remote_url("http://example.com/ShopMonitor.git") is False

    with pytest.raises(RuntimeError, match="SSH"):
        check_or_update(
            apply_update=False,
            repo_url="git@github.com:Neketek/ShopMonitor.git",
            log=lambda _: None,
        )


def test_updater_run_streams_stdout_stderr_and_strips_ansi() -> None:
    import sys

    from scripts.updater import _run

    logs: list[str] = []
    code = (
        "import sys; "
        "print('\\x1b[32mhello stdout\\x1b[0m'); "
        "print('\\x1b[31mboom stderr\\x1b[0m', file=sys.stderr); "
        "sys.exit(3)"
    )
    res = _run([sys.executable, "-c", code], log=logs.append)
    assert res.returncode == 3
    assert any(line.startswith("> ") for line in logs)
    assert "hello stdout" in logs
    assert "boom stderr" in logs
    assert all("\x1b[" not in line for line in logs)
    assert any("exited with code 3" in line for line in logs)


def test_launcher_start_server_streams_logs_and_handles_port_collision(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket
    import sys

    import scripts.launcher as launcher_mod

    # Build a headless ShopMonitorLauncher instance without requiring a real Tk display
    inst = launcher_mod.ShopMonitorLauncher.__new__(launcher_mod.ShopMonitorLauncher)
    inst.lang = "en"
    inst.server_proc = None
    inst.server_ready = False
    inst._stopping_procs = set()
    inst._closing = False
    inst._job_handle = None
    inst.root = None  # type: ignore[assignment]
    inst.status_lbl = type("FakeLbl", (), {"config": lambda self, **kw: None})()  # type: ignore[assignment]

    import threading

    logged: list[str] = []
    popups: list[tuple[str, str]] = []
    exit_done = threading.Event()
    inst._log = logged.append  # type: ignore[method-assign]
    inst._refresh_texts = lambda: None  # type: ignore[method-assign]

    def run_ui_cb(fn: object) -> None:
        assert callable(fn)
        fn()
        if inst.server_proc is None:
            exit_done.set()

    inst._ui_call = run_ui_cb  # type: ignore[method-assign]

    monkeypatch.setattr(launcher_mod, "is_environment_ready", lambda: True)
    monkeypatch.setattr(launcher_mod.messagebox, "showerror", lambda title, msg, **kw: popups.append((title, msg)))

    # 1. Port collision on an occupied non-ShopMonitor TCP port shows error popup cleanly (no AttributeError)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        busy_port = srv.getsockname()[1]
        monkeypatch.setattr(launcher_mod, "_get_host_and_port", lambda: ("127.0.0.1", busy_port))
        inst._start_server()

    assert any(f"Port {busy_port} is already in use" in line for line in logged)
    assert len(popups) == 1
    assert "Port Already in Use" in popups[0][0]

    # 2. Launching a child process streams stdout/stderr lines and logs unexpected exit code
    logged.clear()
    popups.clear()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as free_sock:
        free_sock.bind(("127.0.0.1", 0))
        free_port = free_sock.getsockname()[1]
    monkeypatch.setattr(launcher_mod, "_get_host_and_port", lambda: ("127.0.0.1", free_port))
    monkeypatch.setattr(launcher_mod, "get_venv_python", lambda: Path(sys.executable))

    real_popen = subprocess.Popen

    def fake_popen(cmd: list[str], **kwargs: object) -> subprocess.Popen[str]:
        assert "-u" in cmd
        assert kwargs.get("bufsize") == 1
        env = kwargs.get("env")
        assert isinstance(env, dict) and env.get("PYTHONUNBUFFERED") == "1"
        child_code = "import sys; print('server boot line'); print('fatal boot err', file=sys.stderr); sys.exit(2)"
        return real_popen([sys.executable, "-u", "-c", child_code], **kwargs)  # type: ignore[arg-type]

    exit_done.clear()
    monkeypatch.setattr(launcher_mod.subprocess, "Popen", fake_popen)
    inst._start_server()
    proc = inst.server_proc
    assert proc is not None
    proc.wait(timeout=10)
    assert exit_done.wait(timeout=5.0)

    assert "server boot line" in logged
    assert "fatal boot err" in logged
    assert any("exit code 2" in line for line in logged)
    assert len(popups) == 1
    assert "fatal boot err" in popups[0][1]

    # 3. _TeeLogStream and _handle_tk_exception forward output & tracebacks into _log
    logged.clear()
    popups.clear()
    tee = launcher_mod._TeeLogStream(logged.append)
    tee.write("line one\nline two\n")
    assert logged == ["line one", "line two"]

    try:
        raise ValueError("boom callback")
    except ValueError as err:
        inst._handle_tk_exception(type(err), err, err.__traceback__)
    assert any("Unhandled UI exception: boom callback" in line for line in logged)
    assert any("ValueError: boom callback" in line for line in logged)
    assert len(popups) == 1


def test_database_status_detection_and_launcher_labels(tmp_path: Path) -> None:
    import sqlite3

    from alembic import command

    import scripts.launcher as launcher_mod
    from app.db import HEAD_REVISION, make_alembic_config
    from scripts.updater import get_database_status

    # 1. Missing DB -> not_initialized
    missing_db = tmp_path / "missing.db"
    st_missing = get_database_status(ROOT_DIR, db_path=missing_db)
    assert st_missing.state == "not_initialized"
    assert st_missing.head_revision == HEAD_REVISION
    assert not missing_db.exists()

    # 2. Outdated Alembic revision (0002 -> HEAD) -> upgrade_required
    old_db = tmp_path / "old.db"
    cfg = make_alembic_config(old_db)
    cfg.attributes["backup_done"] = True
    command.upgrade(cfg, "0002_integrity_hardening")
    st_old = get_database_status(ROOT_DIR, db_path=old_db)
    head_short = HEAD_REVISION.split("_", 1)[0]
    expected_pending = int(head_short) - 2
    assert st_old.state == "upgrade_required"
    assert st_old.current_revision == "0002_integrity_hardening"
    assert st_old.head_revision == HEAD_REVISION
    assert st_old.pending_count == expected_pending

    # 3. Upgraded to HEAD -> up_to_date
    init_db(old_db)
    st_ok = get_database_status(ROOT_DIR, db_path=old_db)
    assert st_ok.state == "up_to_date"
    assert st_ok.current_revision == HEAD_REVISION
    assert st_ok.pending_count == 0

    # 4. Untracked DB without alembic_version -> error (legacy pre-Alembic adoption removed)
    legacy_db = tmp_path / "legacy_status.db"
    conn = sqlite3.connect(str(legacy_db))
    try:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        conn.commit()
    finally:
        conn.close()
    st_legacy = get_database_status(ROOT_DIR, db_path=legacy_db)
    assert st_legacy.state == "error"
    assert st_legacy.current_revision == "untracked"

    # 4b. Unknown/future revision in alembic_version -> error (never misreported as upgrade_required)
    future_db = tmp_path / "future_status.db"
    init_db(future_db)
    fconn = sqlite3.connect(str(future_db))
    try:
        fconn.execute("UPDATE alembic_version SET version_num = '9999_future_schema'")
        fconn.commit()
    finally:
        fconn.close()
    st_future = get_database_status(ROOT_DIR, db_path=future_db)
    assert st_future.state == "error"
    assert "newer or unknown" in st_future.error.lower()

    # 5. Corrupt non-SQLite file -> error
    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"not a sqlite database file at all")
    st_bad = get_database_status(ROOT_DIR, db_path=bad_db)
    assert st_bad.state == "error"

    # 6. Launcher _apply_db_status renders both EN and UK strings cleanly
    recorded: dict[str, dict[str, object]] = {"title": {}, "status": {}}

    class _CapLbl:
        def __init__(self, slot: str) -> None:
            self.slot = slot

        def config(self, **kw: object) -> None:
            recorded[self.slot].update(kw)

    inst = launcher_mod.ShopMonitorLauncher.__new__(launcher_mod.ShopMonitorLauncher)
    inst.db_title_lbl = _CapLbl("title")  # type: ignore[assignment]
    inst.db_status_lbl = _CapLbl("status")  # type: ignore[assignment]

    inst.lang = "en"
    inst._db_status = st_old
    inst._apply_db_status()
    assert f"0002 → {head_short}" in str(recorded["title"]["text"])
    assert f"Upgrade required ({expected_pending})" in str(recorded["status"]["text"])

    inst.lang = "uk"
    inst._db_status = st_ok
    inst._apply_db_status()
    assert str(recorded["title"]["text"]) == f"База даних ({head_short})"
    assert "Актуальна" in str(recorded["status"]["text"])


def test_round3_updater_launcher_shortcut_and_set_version_hardening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json
    import queue
    import socket
    import sqlite3

    import app.cli as cli_mod
    import scripts.create_shortcut as sc_mod
    import scripts.launcher as launcher_mod
    from scripts.set_version import check_versions, set_version
    from scripts.updater import (
        _apply_post_pull_steps,
        _read_dotenv_values,
        _resolve_db_path,
        _sync_python_env,
    )

    # 1. C2: _apply_post_pull_steps builds frontend BEFORE running DB migrations
    fake_root = tmp_path / "order_check"
    (fake_root / ".venv" / "Scripts").mkdir(parents=True)
    (fake_root / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    (fake_root / "frontend" / "dist").mkdir(parents=True)
    (fake_root / "frontend" / "package.json").write_text("{}", encoding="utf-8")
    (fake_root / "frontend" / "dist" / "index.html").write_text("OLD", encoding="utf-8")
    call_order: list[str] = []

    def fail_frontend(**_kw: object) -> None:
        call_order.append("frontend")
        raise RuntimeError("npm build crashed")

    def mark_migrations(**_kw: object) -> None:
        call_order.append("migrations")

    monkeypatch.setattr("scripts.updater._build_frontend_bundle", fail_frontend)
    monkeypatch.setattr("scripts.updater._run_migrations", mark_migrations)
    with pytest.raises(RuntimeError, match="npm build crashed"):
        _apply_post_pull_steps({"frontend/src/App.tsx"}, log=lambda _: None, root_dir=fake_root)
    assert call_order == ["frontend"]  # migrations never ran!
    assert (fake_root / "frontend" / "dist" / "index.html").read_text(encoding="utf-8") == "OLD"

    # 2. C2 rollback restores pre-update DB backup if post-pull step mutates DB then fails
    db_file = tmp_path / "rollback.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    init_db(db_file)
    conn = sqlite3.connect(str(db_file))
    try:
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES ('rollback_marker', 'before') "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
        )
        conn.commit()
    finally:
        conn.close()

    local_sha = "1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    remote_sha = "2222222bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
    reset_cmds: list[list[str]] = []

    def fake_git(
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
            return subprocess.CompletedProcess(cmd, 0, stdout="1111111\n", stderr="")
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
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[:3] == ["git", "reset", "--hard"]:
            reset_cmds.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        raise AssertionError(f"Unexpected cmd: {cmd}")

    def mutate_db_then_fail(_changed: set[str], **_kw: object) -> None:
        mconn = sqlite3.connect(str(db_file))
        try:
            mconn.execute("UPDATE app_settings SET value = 'mutated_after_pull' WHERE key = 'rollback_marker'")
            mconn.commit()
        finally:
            mconn.close()
        raise RuntimeError("post-pull exploded")

    monkeypatch.setattr("scripts.updater._run", fake_git)
    monkeypatch.setattr("scripts.updater._apply_post_pull_steps", mutate_db_then_fail)
    with pytest.raises(RuntimeError, match="post-pull exploded"):
        check_or_update(apply_update=True, log=lambda _: None)
    assert reset_cmds == [["git", "reset", "--hard", local_sha]]
    vconn = sqlite3.connect(str(db_file))
    try:
        marker = vconn.execute("SELECT value FROM app_settings WHERE key = 'rollback_marker'").fetchone()[0]
        assert marker == "before"
    finally:
        vconn.close()

    # 3. L4 + M11: _read_dotenv_values handles quoted values with trailing # comments; _resolve_db_path respects it
    env_root = tmp_path / "env_root"
    env_root.mkdir()
    (env_root / ".env").write_text(
        'SHOPMONITOR_DB_PATH="data/custom.db" # comment after quote\nSHOPMONITOR_HOST="::" # ipv6\n',
        encoding="utf-8",
    )
    parsed_env = _read_dotenv_values(env_root)
    assert parsed_env["SHOPMONITOR_DB_PATH"] == "data/custom.db"
    assert parsed_env["SHOPMONITOR_HOST"] == "::"
    assert _resolve_db_path(env_root) == (env_root / "data" / "custom.db").resolve()

    # 4. M15: _sync_python_env does not treat .tools/python/.lock as an installed Python
    lock_root = tmp_path / "lock_only"
    (lock_root / ".venv" / "Scripts").mkdir(parents=True)
    (lock_root / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    (lock_root / ".tools" / "python").mkdir(parents=True)
    (lock_root / ".tools" / "python" / ".lock").write_text("", encoding="utf-8")
    (lock_root / ".tools" / "uv").mkdir(parents=True)
    (lock_root / ".tools" / "uv" / "uv.exe").write_bytes(b"")
    installed_local_py = []
    monkeypatch.setattr("scripts.updater.ensure_local_python", lambda *a, **k: installed_local_py.append(True))
    monkeypatch.setattr(
        "scripts.updater._run",
        lambda cmd, cwd=None, env=None, *, log=None: subprocess.CompletedProcess(cmd, 0, stdout="", stderr=""),
    )
    _sync_python_env(log=lambda _: None, root_dir=lock_root, force_managed=False)
    assert installed_local_py == []

    # 5. H14: IPv6 "::" maps to "::1" in both launcher and cli, and WSAEACCES (10013) is detected
    monkeypatch.setenv("SHOPMONITOR_HOST", "::")
    monkeypatch.setenv("SHOPMONITOR_PORT", "8085")
    assert launcher_mod._get_host_and_port() == ("::1", 8085)
    assert cli_mod._format_browser_url("::", 8085) == "http://[::1]:8085"

    class _WinAccessDeniedSocket:
        def __enter__(self) -> _WinAccessDeniedSocket:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def setsockopt(self, *args: object) -> None:
            return None

        def bind(self, _addr: object) -> None:
            err = PermissionError(13, "Permission denied")
            err.winerror = 10013
            raise err

    monkeypatch.setattr(socket, "socket", lambda *a, **k: _WinAccessDeniedSocket())
    assert launcher_mod._is_port_in_use("127.0.0.1", 8085) is True

    # 6. H13: launcher _ui_call enqueues onto _ui_queue without touching root.after from worker thread
    inst = launcher_mod.ShopMonitorLauncher.__new__(launcher_mod.ShopMonitorLauncher)
    inst._closing = False
    inst._ui_queue = queue.SimpleQueue()
    scheduled: list[int] = []
    inst.root = type("FakeRoot", (), {"after": lambda self, ms, fn: scheduled.append(ms)})()  # type: ignore[assignment]
    ran: list[str] = []
    inst._ui_call(lambda: ran.append("ok"))
    assert scheduled == []  # worker call did NOT touch Tk root.after
    inst._drain_ui_queue()
    assert ran == ["ok"]
    assert scheduled == [30]

    # 7. M15: create_shortcut.py does not overwrite existing assets/shopmonitor.ico by default
    existing_ico = tmp_path / "existing.ico"
    existing_ico.write_bytes(b"SENTINEL_ICO")
    monkeypatch.setattr(sc_mod, "ICON_PATH", existing_ico)
    created_paths: list[Path] = []
    monkeypatch.setattr(
        sc_mod,
        "create_windows_shortcut",
        lambda target, icon=existing_ico: created_paths.append(target) or target,
    )
    monkeypatch.setattr("sys.argv", ["create_shortcut.py", "--output", str(tmp_path / "out.lnk")])
    sc_mod.main()
    assert existing_ico.read_bytes() == b"SENTINEL_ICO"
    assert len(created_paths) == 1

    # 8. H9 + M9: set_version.py handles SemVer pre-release vs PEP 440 uv.lock and detects missing entries
    ver_root = tmp_path / "ver_repo"
    (ver_root / "app").mkdir(parents=True)
    (ver_root / "frontend").mkdir(parents=True)
    (ver_root / "pyproject.toml").write_text(
        '[project]\nname = "shopmonitor"\nversion = "1.2.0-rc.1"\n', encoding="utf-8"
    )
    (ver_root / "app" / "main.py").write_text(
        'app = FastAPI(\n    version="1.2.0-rc.1",\n)\nSTATUS = {"version": "1.2.0-rc.1"}\n',
        encoding="utf-8",
    )
    (ver_root / "frontend" / "package.json").write_text(
        json.dumps({"name": "shopmonitor-frontend", "version": "1.2.0-rc.1"}, indent=2) + "\n",
        encoding="utf-8",
    )
    (ver_root / "frontend" / "package-lock.json").write_text(
        json.dumps(
            {"name": "shopmonitor-frontend", "version": "1.2.0-rc.1", "packages": {"": {"version": "1.2.0-rc.1"}}},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    # uv lock normalizes 1.2.0-rc.1 -> 1.2.0rc1 in uv.lock
    (ver_root / "uv.lock").write_text('[[package]]\nname = "shopmonitor"\nversion = "1.2.0rc1"\n', encoding="utf-8")
    ok_pre, _ = check_versions(ver_root)
    assert ok_pre is True

    # Missing version entry fails check_versions (M9)
    (ver_root / "app" / "main.py").write_text("app = FastAPI()\n", encoding="utf-8")
    ok_missing, missing_map = check_versions(ver_root)
    assert ok_missing is False
    assert "app/main.py (FastAPI)" not in missing_map

    # set_version restores target cleanly
    (ver_root / "app" / "main.py").write_text(
        'app = FastAPI(\n    version="1.0.0",\n)\nSTATUS = {"version": "1.0.0"}\n',
        encoding="utf-8",
    )
    set_version("1.3.0", root_dir=ver_root, update_uv_lock=False)
    (ver_root / "uv.lock").write_text('[[package]]\nname = "shopmonitor"\nversion = "1.3.0"\n', encoding="utf-8")
    ok_sync, _ = check_versions(ver_root)
    assert ok_sync is True

    # 9. H11 + H15 + L5: setup.ps1 contains UTF-8 native wrapper, PS 5.1 git capture, and env/CWD finally block
    setup_text = (ROOT_DIR / "scripts" / "setup.ps1").read_text(encoding="utf-8-sig")
    assert "Invoke-GitCapture" in setup_text
    assert '$env:PYTHONUTF8 = "1"' in setup_text
    assert "$origLocation" in setup_text
    assert "$savedUvEnv" in setup_text


def test_updater_and_launcher_db_safety_hardening(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sqlite3

    import scripts.launcher as launcher_mod
    from scripts.updater import (
        _apply_post_pull_steps,
        _restore_database_backup,
        get_database_status,
    )

    # 1. M13: Existing user tables with empty alembic_version -> state="error" (not upgrade_required)
    empty_ver_db = tmp_path / "empty_ver.db"
    init_db(empty_ver_db)
    conn = sqlite3.connect(str(empty_ver_db))
    try:
        conn.execute("DELETE FROM alembic_version")
        conn.commit()
    finally:
        conn.close()
    st_empty = get_database_status(ROOT_DIR, db_path=empty_ver_db)
    assert st_empty.state == "error"
    assert st_empty.current_revision == "empty"

    # 2. H10: _apply_post_pull_steps keeps .dist.prev until AFTER migrations succeed and restores it on migration fail
    mig_fail_root = tmp_path / "dist_rollback"
    (mig_fail_root / ".venv" / "Scripts").mkdir(parents=True)
    (mig_fail_root / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    (mig_fail_root / "frontend" / "dist").mkdir(parents=True)
    (mig_fail_root / "frontend" / "package.json").write_text("{}", encoding="utf-8")
    (mig_fail_root / "frontend" / "dist" / "index.html").write_text("OLD_BUNDLE", encoding="utf-8")

    def succeed_build(*, root_dir: Path, **_kw: object) -> None:
        (root_dir / "frontend" / "dist").mkdir(parents=True, exist_ok=True)
        (root_dir / "frontend" / "dist" / "index.html").write_text("NEW_BUNDLE", encoding="utf-8")

    def fail_migrations(**_kw: object) -> None:
        raise RuntimeError("alembic migration crashed")

    monkeypatch.setattr("scripts.updater._build_frontend_bundle", succeed_build)
    monkeypatch.setattr("scripts.updater._run_migrations", fail_migrations)
    with pytest.raises(RuntimeError, match="alembic migration crashed"):
        _apply_post_pull_steps({"frontend/src/App.tsx"}, log=lambda _: None, root_dir=mig_fail_root)
    assert (mig_fail_root / "frontend" / "dist" / "index.html").read_text(encoding="utf-8") == "OLD_BUNDLE"
    assert not (mig_fail_root / "frontend" / ".dist.prev").exists()

    # 3. H10: _restore_database_backup restores a WAL-mode SQLite DB cleanly via online backup API
    wal_db = tmp_path / "wal_restore.db"
    monkeypatch.setattr(settings, "db_path", wal_db)
    init_db(wal_db)
    wconn = sqlite3.connect(str(wal_db))
    try:
        wconn.execute("PRAGMA journal_mode=WAL;")
        wconn.execute(
            "INSERT INTO app_settings (key, value) VALUES ('wal_marker', 'original') "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
        )
        wconn.commit()
    finally:
        wconn.close()

    bkp = backup_database(log=lambda _: None)
    assert bkp is not None and bkp.exists()

    wconn2 = sqlite3.connect(str(wal_db))
    try:
        wconn2.execute("UPDATE app_settings SET value = 'mutated' WHERE key = 'wal_marker'")
        wconn2.commit()
    finally:
        wconn2.close()

    _restore_database_backup(bkp, log=lambda _: None)
    check_conn = sqlite3.connect(str(wal_db))
    try:
        assert check_conn.execute("SELECT value FROM app_settings WHERE key = 'wal_marker'").fetchone()[0] == "original"
        assert check_conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    finally:
        check_conn.close()

    # 4. H10: Launcher refuses to start update if an external ShopMonitor server is already listening
    inst = launcher_mod.ShopMonitorLauncher.__new__(launcher_mod.ShopMonitorLauncher)
    inst.lang = "en"
    inst.busy_mode = None
    inst.remote_status = "available"
    inst.server_proc = None
    inst.ssh_remote = False
    inst.root = None  # type: ignore[assignment]
    logged: list[str] = []
    popups: list[tuple[str, str]] = []
    inst._log = logged.append  # type: ignore[method-assign]
    inst._refresh_texts = lambda: None  # type: ignore[method-assign]
    monkeypatch.setattr(launcher_mod, "is_environment_ready", lambda: True)
    monkeypatch.setattr(launcher_mod, "_get_host_and_port", lambda: ("127.0.0.1", 8123))
    monkeypatch.setattr(launcher_mod, "_is_external_shopmonitor_running", lambda h, p: True)
    monkeypatch.setattr(launcher_mod.messagebox, "showerror", lambda title, msg, **kw: popups.append((title, msg)))

    inst._on_install_or_update()
    assert inst.busy_mode is None
    assert len(popups) == 1
    assert "External Server Running" in popups[0][0]
    assert any("External ShopMonitor server is running" in line for line in logged)
