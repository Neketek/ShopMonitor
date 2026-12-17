"""Update ShopMonitor version across all versioned project files in one command.

Files managed:
  - pyproject.toml              ([project] version)
  - app/main.py                 (FastAPI app version & /api/health version)
  - frontend/package.json       (root "version")
  - frontend/package-lock.json  (root "version" and packages[""]."version")
  - uv.lock                     (refreshed via `uv lock --offline`, unless --no-lock)

Usage:
    .venv\\Scripts\\python.exe scripts/set_version.py 1.0.2
    .venv\\Scripts\\python.exe scripts/set_version.py v1.0.2 --no-lock
    .venv\\Scripts\\python.exe scripts/set_version.py --current
    .venv\\Scripts\\python.exe scripts/set_version.py --check
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")


def normalize_version(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith(("v", "V")):
        cleaned = cleaned[1:]
    if not SEMVER_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid version '{raw}'. Expected SemVer format like 1.0.2 or 1.1.0-rc.1.")
    return cleaned


def _replace_once(
    text: str,
    pattern: str,
    replacement: str,
    label: str,
    flags: int = 0,
) -> str:
    updated, count = re.subn(pattern, replacement, text, count=1, flags=flags)
    if count != 1:
        raise RuntimeError(f"Could not locate {label} to update.")
    return updated


def _read_raw_text(path: Path) -> str:
    """Read UTF-8 preserving exact original LF / CRLF line endings."""
    with path.open("r", encoding="utf-8", newline="") as f:
        return f.read()


def _write_raw_text(path: Path, content: str) -> None:
    """Write UTF-8 preserving exact original LF / CRLF line endings."""
    with path.open("w", encoding="utf-8", newline="") as f:
        f.write(content)


def read_versions(root_dir: Path = ROOT_DIR) -> dict[str, str]:
    """Read current version strings from every versioned file under root_dir."""
    found: dict[str, str] = {}

    pyproject = root_dir / "pyproject.toml"
    if pyproject.exists():
        text = pyproject.read_text(encoding="utf-8")
        # Constrain match to [project] section (do not cross into subsequent [sections])
        m = re.search(
            r'(?ms)^\[project\]\s*(?:(?!^\[).)*?^version\s*=\s*"([^"]+)"',
            text,
        )
        if m:
            found["pyproject.toml"] = m.group(1)

    main_py = root_dir / "app" / "main.py"
    if main_py.exists():
        text = main_py.read_text(encoding="utf-8")
        m_app = re.search(r'(?m)^\s*version="([^"]+)",', text)
        m_health = re.search(r'"version":\s*"([^"]+)"', text)
        if m_app:
            found["app/main.py (FastAPI)"] = m_app.group(1)
        if m_health:
            found["app/main.py (/api/health)"] = m_health.group(1)

    pkg_json = root_dir / "frontend" / "package.json"
    if pkg_json.exists():
        data = json.loads(pkg_json.read_text(encoding="utf-8"))
        if isinstance(data.get("version"), str):
            found["frontend/package.json"] = data["version"]

    pkg_lock = root_dir / "frontend" / "package-lock.json"
    if pkg_lock.exists():
        data = json.loads(pkg_lock.read_text(encoding="utf-8"))
        if isinstance(data.get("version"), str):
            found["frontend/package-lock.json (root)"] = data["version"]
        root_pkg = data.get("packages", {}).get("", {})
        if isinstance(root_pkg, dict) and isinstance(root_pkg.get("version"), str):
            found['frontend/package-lock.json (packages[""])'] = root_pkg["version"]

    uv_lock = root_dir / "uv.lock"
    if uv_lock.exists():
        text = uv_lock.read_text(encoding="utf-8")
        m_lock = re.search(
            r'(?ms)^\[\[package\]\]\s*\nname\s*=\s*"shopmonitor"\s*\nversion\s*=\s*"([^"]+)"',
            text,
        )
        if m_lock:
            found["uv.lock"] = m_lock.group(1)

    return found


def _canonical_pep440(version: str) -> str:
    """Normalize SemVer pre-release tags (e.g. 1.1.0-rc.1 -> 1.1.0rc1) for uv.lock parity comparison."""
    base = version.split("+", 1)[0]
    m = re.fullmatch(r"(\d+\.\d+\.\d+)(?:-(a|alpha|b|beta|rc)[.-]?(\d+))?", base, flags=re.IGNORECASE)
    if not m:
        return base.lower()
    core, pre_kind, pre_num = m.groups()
    if not pre_kind:
        return core
    short = {"a": "a", "alpha": "a", "b": "b", "beta": "b", "rc": "rc"}[pre_kind.lower()]
    return f"{core}{short}{int(pre_num)}"


def _expected_version_labels(root_dir: Path) -> set[str]:
    expected: set[str] = set()
    if (root_dir / "pyproject.toml").exists():
        expected.add("pyproject.toml")
    if (root_dir / "app" / "main.py").exists():
        expected.update({"app/main.py (FastAPI)", "app/main.py (/api/health)"})
    if (root_dir / "frontend" / "package.json").exists():
        expected.add("frontend/package.json")
    if (root_dir / "frontend" / "package-lock.json").exists():
        expected.update({"frontend/package-lock.json (root)", 'frontend/package-lock.json (packages[""])'})
    if (root_dir / "uv.lock").exists():
        expected.add("uv.lock")
    return expected


def check_versions(root_dir: Path = ROOT_DIR) -> tuple[bool, dict[str, str]]:
    """Return (all_match, versions_by_file), failing if any expected version field is missing."""
    versions = read_versions(root_dir)
    expected = _expected_version_labels(root_dir)
    if not versions or not expected.issubset(versions.keys()):
        return False, versions

    non_lock = {v for k, v in versions.items() if k != "uv.lock"}
    if len(non_lock) > 1:
        return False, versions
    if "uv.lock" in versions and non_lock:
        target_ver = next(iter(non_lock))
        if _canonical_pep440(versions["uv.lock"]) != _canonical_pep440(target_ver):
            return False, versions
    return True, versions


def set_version(
    version: str,
    *,
    root_dir: Path = ROOT_DIR,
    update_uv_lock: bool = True,
) -> list[str]:
    """Update version across all versioned project files and return modified labels."""
    normalized = normalize_version(version)
    staged: list[tuple[str, Path, str, str]] = []  # (label, path, old_text, new_text)

    # 1. pyproject.toml ([project] section only — never cross into later [sections])
    pyproject = root_dir / "pyproject.toml"
    if pyproject.exists():
        old_text = _read_raw_text(pyproject)
        new_text = _replace_once(
            old_text,
            r'(?ms)(^\[project\]\r?\n(?:(?!^\[).)*?^version\s*=\s*")[^"]+(")',
            rf"\g<1>{normalized}\g<2>",
            "pyproject.toml [project].version",
        )
        staged.append(("pyproject.toml", pyproject, old_text, new_text))

    # 2. app/main.py (FastAPI app version & /api/health payload)
    main_py = root_dir / "app" / "main.py"
    if main_py.exists():
        old_text = _read_raw_text(main_py)
        new_text = _replace_once(
            old_text,
            r'(?m)(^\s*version=")[^"]+(",)',
            rf"\g<1>{normalized}\g<2>",
            "app/main.py FastAPI version",
        )
        new_text = _replace_once(
            new_text,
            r'("version":\s*")[^"]+(")',
            rf"\g<1>{normalized}\g<2>",
            "app/main.py /api/health version",
        )
        staged.append(("app/main.py", main_py, old_text, new_text))

    # 3. frontend/package.json (targeted top-level replacement preserves exact formatting)
    pkg_json = root_dir / "frontend" / "package.json"
    if pkg_json.exists():
        old_text = _read_raw_text(pkg_json)
        new_text = _replace_once(
            old_text,
            r'(?m)(^  "version":\s*")[^"]+(")',
            rf"\g<1>{normalized}\g<2>",
            "frontend/package.json version",
        )
        staged.append(("frontend/package.json", pkg_json, old_text, new_text))

    # 4. frontend/package-lock.json (root version + packages[""].version — never cross '}' boundary)
    pkg_lock = root_dir / "frontend" / "package-lock.json"
    if pkg_lock.exists():
        old_text = _read_raw_text(pkg_lock)
        new_text = _replace_once(
            old_text,
            r'(?m)(^  "version":\s*")[^"]+(")',
            rf"\g<1>{normalized}\g<2>",
            "frontend/package-lock.json root version",
        )
        new_text = _replace_once(
            new_text,
            r'(?ms)(^    "":\s*\{[^}]*?\r?\n      "version":\s*")[^"]+(")',
            rf"\g<1>{normalized}\g<2>",
            'frontend/package-lock.json packages[""].version',
        )
        staged.append(("frontend/package-lock.json", pkg_lock, old_text, new_text))

    # Write all staged files once every regex match succeeded; rollback ALL written files on any error
    updated_files: list[str] = []
    written: list[tuple[Path, str]] = []
    try:
        for label, path, old_text, new_text in staged:
            _write_raw_text(path, new_text)
            written.append((path, old_text))
            updated_files.append(label)

        # 5. Refresh uv.lock offline
        if update_uv_lock and (root_dir / "uv.lock").exists():
            uv_exe = root_dir / ".tools" / "uv" / ("uv.exe" if sys.platform == "win32" else "uv")
            uv_cmd = str(uv_exe) if uv_exe.exists() else shutil.which("uv")
            if not uv_cmd:
                raise RuntimeError("uv executable not found; cannot refresh uv.lock (pass --no-lock to skip).")

            uv_env = os.environ.copy()
            local_cache = root_dir / ".tools" / "uv-cache"
            local_python = root_dir / ".tools" / "python"
            if local_cache.exists():
                uv_env["UV_CACHE_DIR"] = str(local_cache)
            if local_python.exists():
                uv_env["UV_PYTHON_INSTALL_DIR"] = str(local_python)
            res = subprocess.run(
                [uv_cmd, "lock", "--offline"],
                cwd=str(root_dir),
                env=uv_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if res.returncode != 0:
                err_text = (res.stderr or res.stdout or "").strip()
                raise RuntimeError(f"uv lock --offline failed: {err_text}")
            updated_files.append("uv.lock")
    except Exception:
        for path, old_text in reversed(written):
            with contextlib.suppress(OSError):
                _write_raw_text(path, old_text)
        raise

    return updated_files


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Set or verify the ShopMonitor version across all versioned project files."
    )
    parser.add_argument(
        "version",
        nargs="?",
        default=None,
        help="New SemVer version (e.g. 1.0.2 or v1.0.2).",
    )
    parser.add_argument(
        "--current",
        action="store_true",
        help="Print the current version in each versioned file.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify all versioned files have the exact same version (exits non-zero on mismatch).",
    )
    parser.add_argument(
        "--no-lock",
        action="store_true",
        help="Skip refreshing uv.lock.",
    )
    args = parser.parse_args()

    if args.current or args.check:
        ok, versions = check_versions(ROOT_DIR)
        for label, ver in versions.items():
            print(f"{label}: {ver}")
        if args.check and not ok:
            print("ERROR: Version mismatch detected across files.", file=sys.stderr)
            sys.exit(1)
        return

    if not args.version:
        parser.error("Provide a version (e.g. 1.0.2) or pass --current / --check.")

    try:
        normalized = normalize_version(args.version)
        modified = set_version(
            normalized,
            root_dir=ROOT_DIR,
            update_uv_lock=not args.no_lock,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Updated version to {normalized} in:")
    for item in modified:
        print(f"  - {item}")


if __name__ == "__main__":
    main()
