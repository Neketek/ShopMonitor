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
)


def test_updater_version_placeholder_and_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert get_app_version() == "1.0.0"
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


def test_local_uv_config_venv_detection_and_install_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Venv detection switches Install vs Update mode
    assert has_venv(tmp_path) is False
    venv_py = get_venv_python(tmp_path)
    venv_py.parent.mkdir(parents=True, exist_ok=True)
    venv_py.write_bytes(b"")
    assert has_venv(tmp_path) is True

    # UV environment forces project-local managed Python copy
    env = get_uv_env(tmp_path, only_managed=True)
    assert env["UV_PYTHON_INSTALL_DIR"] == str(tmp_path / ".tools" / "python")
    assert env["UV_PYTHON_PREFERENCE"] == "only-managed"
    assert env["UV_PYTHON_DOWNLOADS"] == "automatic"
    assert env["UV_CACHE_DIR"] == str(tmp_path / ".tools" / "uv-cache")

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

    # 2. uv sync --managed-python
    sync_cmd, sync_env = install_cmds[1]
    assert sync_cmd == [str(fake_uv), "sync", "--managed-python"]
    assert sync_env is not None and sync_env["UV_PYTHON_INSTALL_DIR"] == str(
        install_root / ".tools" / "python"
    )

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


def test_shortcut_prefers_local_managed_pythonw(tmp_path: Path) -> None:
    local_pyw = (
        tmp_path / ".tools" / "python" / "cpython-3.12.10-windows-x86_64-none" / "pythonw.exe"
    )
    local_pyw.parent.mkdir(parents=True, exist_ok=True)
    local_pyw.write_bytes(b"")

    venv_pyw = tmp_path / ".venv" / "Scripts" / "pythonw.exe"
    venv_pyw.parent.mkdir(parents=True, exist_ok=True)
    venv_pyw.write_bytes(b"")

    assert _resolve_launcher_pythonw(tmp_path) == local_pyw


def test_icon_generator_produces_valid_ico(tmp_path: Path) -> None:
    ico = generate_icon(tmp_path / "test.ico")
    data = ico.read_bytes()
    # ICO header starts with 0x0000 0x0001 (type=1 icon) and count=4
    assert data[:6] == b"\x00\x00\x01\x00\x04\x00"
    assert len(data) > 500
