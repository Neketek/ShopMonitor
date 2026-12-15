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
import json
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
        raise ValueError(
            f"Invalid version '{raw}'. Expected SemVer format like 1.0.2 or 1.1.0-rc.1."
        )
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


def read_versions(root_dir: Path = ROOT_DIR) -> dict[str, str]:
    """Read current version strings from every versioned file under root_dir."""
    found: dict[str, str] = {}

    pyproject = root_dir / "pyproject.toml"
    if pyproject.exists():
        text = pyproject.read_text(encoding="utf-8")
        m = re.search(
            r'(?ms)^\[project\]\s.*?^version\s*=\s*"([^"]+)"',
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

    return found


def check_versions(root_dir: Path = ROOT_DIR) -> tuple[bool, dict[str, str]]:
    """Return (all_match, versions_by_file)."""
    versions = read_versions(root_dir)
    unique = set(versions.values())
    return (len(unique) == 1 and bool(versions)), versions


def set_version(
    version: str,
    *,
    root_dir: Path = ROOT_DIR,
    update_uv_lock: bool = True,
) -> list[str]:
    """Update version across all versioned project files and return modified labels."""
    normalized = normalize_version(version)
    updated_files: list[str] = []

    # 1. pyproject.toml ([project] section only)
    pyproject = root_dir / "pyproject.toml"
    if pyproject.exists():
        text = pyproject.read_text(encoding="utf-8")
        new_text = _replace_once(
            text,
            r'(?ms)(^\[project\]\s.*?^version\s*=\s*")[^"]+(")',
            rf"\g<1>{normalized}\g<2>",
            "pyproject.toml [project].version",
        )
        pyproject.write_text(new_text, encoding="utf-8")
        updated_files.append("pyproject.toml")

    # 2. app/main.py (FastAPI app version & /api/health payload)
    main_py = root_dir / "app" / "main.py"
    if main_py.exists():
        text = main_py.read_text(encoding="utf-8")
        new_text = _replace_once(
            text,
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
        main_py.write_text(new_text, encoding="utf-8")
        updated_files.append("app/main.py")

    # 3. frontend/package.json (targeted top-level replacement preserves exact formatting)
    pkg_json = root_dir / "frontend" / "package.json"
    if pkg_json.exists():
        text = pkg_json.read_text(encoding="utf-8")
        new_text = _replace_once(
            text,
            r'(?m)(^  "version":\s*")[^"]+(")',
            rf"\g<1>{normalized}\g<2>",
            "frontend/package.json version",
        )
        pkg_json.write_text(new_text, encoding="utf-8")
        updated_files.append("frontend/package.json")

    # 4. frontend/package-lock.json (root version + packages[""].version)
    pkg_lock = root_dir / "frontend" / "package-lock.json"
    if pkg_lock.exists():
        text = pkg_lock.read_text(encoding="utf-8")
        new_text = _replace_once(
            text,
            r'(?m)(^  "version":\s*")[^"]+(")',
            rf"\g<1>{normalized}\g<2>",
            "frontend/package-lock.json root version",
        )
        new_text = _replace_once(
            new_text,
            r'(?ms)(^    "":\s*\{.*?\n      "version":\s*")[^"]+(")',
            rf"\g<1>{normalized}\g<2>",
            'frontend/package-lock.json packages[""].version',
        )
        pkg_lock.write_text(new_text, encoding="utf-8")
        updated_files.append("frontend/package-lock.json")

    # 5. Refresh uv.lock offline if uv is available
    if update_uv_lock and (root_dir / "uv.lock").exists():
        uv_exe = root_dir / ".tools" / "uv" / ("uv.exe" if sys.platform == "win32" else "uv")
        uv_cmd = str(uv_exe) if uv_exe.exists() else shutil.which("uv")
        if uv_cmd:
            res = subprocess.run(
                [uv_cmd, "lock", "--offline"],
                cwd=str(root_dir),
                capture_output=True,
                text=True,
            )
            if res.returncode != 0:
                raise RuntimeError(
                    f"uv lock --offline failed: {res.stderr.strip() or res.stdout.strip()}"
                )
            updated_files.append("uv.lock")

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
