from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.set_version import (
    ROOT_DIR,
    check_versions,
    normalize_version,
    read_versions,
    set_version,
)


def test_normalize_version_validation() -> None:
    assert normalize_version("1.2.3") == "1.2.3"
    assert normalize_version("v1.2.3") == "1.2.3"
    assert normalize_version("V2.0.0-rc.1+build.5") == "2.0.0-rc.1+build.5"

    for bad in ("", "1.2", "v1", "abc", "1.2.3.4"):
        with pytest.raises(ValueError):
            normalize_version(bad)


def test_set_version_updates_all_versioned_files_and_detects_drift(tmp_path: Path) -> None:
    # Create a miniature project tree matching the real layout
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "shopmonitor"\nversion = "1.0.0"\n',
        encoding="utf-8",
    )
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text(
        'app = FastAPI(\n    title="ShopMonitor",\n    version="1.0.0",\n)\n'
        'def health():\n    return {"status": "ok", "version": "1.0.0"}\n',
        encoding="utf-8",
    )
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text(
        '{\n  "name": "shopmonitor-frontend",\n  "version": "1.0.0",\n  "private": true\n}\n',
        encoding="utf-8",
    )
    (tmp_path / "frontend" / "package-lock.json").write_text(
        '{\n  "name": "shopmonitor-frontend",\n  "version": "1.0.0",\n  "packages": {\n'
        '    "": {\n      "name": "shopmonitor-frontend",\n      "version": "1.0.0"\n    }\n  }\n}\n',
        encoding="utf-8",
    )

    modified = set_version("v1.4.2", root_dir=tmp_path, update_uv_lock=False)
    assert modified == [
        "pyproject.toml",
        "app/main.py",
        "frontend/package.json",
        "frontend/package-lock.json",
    ]

    ok, versions = check_versions(tmp_path)
    assert ok is True
    assert set(versions.values()) == {"1.4.2"}

    # Ensure JSON files remain valid JSON
    pkg = json.loads((tmp_path / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((tmp_path / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    assert pkg["version"] == "1.4.2"
    assert lock["version"] == "1.4.2"
    assert lock["packages"][""]["version"] == "1.4.2"

    # Introduce drift in one file and confirm check_versions catches it
    (tmp_path / "frontend" / "package.json").write_text(
        '{\n  "name": "shopmonitor-frontend",\n  "version": "9.9.9"\n}\n',
        encoding="utf-8",
    )
    ok_after_drift, drifted = check_versions(tmp_path)
    assert ok_after_drift is False
    assert drifted["frontend/package.json"] == "9.9.9"


def test_repo_versions_are_in_sync() -> None:
    ok, versions = check_versions(ROOT_DIR)
    assert ok is True, f"Version mismatch across repo files: {versions}"
    assert len(read_versions(ROOT_DIR)) >= 5
