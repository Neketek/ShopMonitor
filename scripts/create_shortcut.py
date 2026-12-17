"""Generate the ShopMonitor icon and create a Windows shortcut (.lnk) pinnable to the Taskbar.

Usage:
    .venv\\Scripts\\python.exe scripts/create_shortcut.py
    .venv\\Scripts\\python.exe scripts/create_shortcut.py --desktop --start-menu
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"
ICON_PATH = ASSETS_DIR / "shopmonitor.ico"
APP_USER_MODEL_ID = "ShopMonitor.Launcher.1"


def _encode_png(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    raw_rows = bytearray()
    stride = width * 4
    for y in range(height):
        raw_rows.append(0)
        raw_rows.extend(rgba[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw_rows), 9))
        + chunk(b"IEND", b"")
    )


def _draw_coffee_icon_rgba(size: int) -> bytes:
    """Render a crisp rounded-square espresso badge with a cream coffee cup."""
    buf = bytearray(size * size * 4)

    def set_px(x: int, y: int, r: int, g: int, b: int, a: int = 255) -> None:
        if 0 <= x < size and 0 <= y < size:
            idx = (y * size + x) * 4
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b
            buf[idx + 3] = a

    rad = size * 0.22
    for y in range(size):
        for x in range(size):
            # Rounded square mask
            dx = max(rad - x - 0.5, 0.0, x + 0.5 - (size - rad))
            dy = max(rad - y - 0.5, 0.0, y + 0.5 - (size - rad))
            if dx * dx + dy * dy <= rad * rad:
                # Warm espresso vertical gradient
                t = y / max(1, size - 1)
                r = int(146 - 46 * t)
                g = int(88 - 32 * t)
                b = int(52 - 20 * t)
                set_px(x, y, r, g, b, 255)

            nx = (x + 0.5) / size
            ny = (y + 0.5) / size

            # Cream coffee cup body
            in_cup = 0.24 <= nx <= 0.66 and 0.40 <= ny <= 0.76
            if in_cup:
                # Subtle taper at bottom
                bottom_inset = max(0.0, (ny - 0.62) * 0.28)
                if 0.24 + bottom_inset <= nx <= 0.66 - bottom_inset:
                    set_px(x, y, 249, 244, 236, 255)

            # Cup handle ring
            hx, hy = nx - 0.66, ny - 0.55
            dist_h = (hx * hx + (hy * 1.1) ** 2) ** 0.5
            if hx >= 0 and 0.08 <= dist_h <= 0.145:
                set_px(x, y, 249, 244, 236, 255)

            # Saucer
            if 0.22 <= nx <= 0.72 and 0.79 <= ny <= 0.84:
                set_px(x, y, 242, 224, 198, 255)

            # Two gentle steam strokes above cup
            for sx in (0.37, 0.52):
                if 0.19 <= ny <= 0.34 and abs(nx - sx) <= 0.026:
                    set_px(x, y, 242, 224, 198, 230)

    return bytes(buf)


def generate_icon(path: Path = ICON_PATH) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sizes = [16, 32, 48, 64]
    images = [_encode_png(s, s, _draw_coffee_icon_rgba(s)) for s in sizes]

    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    directory = bytearray()
    for s, png_data in zip(sizes, images, strict=True):
        w = 0 if s >= 256 else s
        h = 0 if s >= 256 else s
        directory.extend(struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png_data), offset))
        offset += len(png_data)

    path.write_bytes(header + bytes(directory) + b"".join(images))
    return path


def _get_windows_desktop_dir() -> Path:
    """Resolve the real Windows Desktop folder (handles OneDrive Known Folder Move)."""
    if os.name == "nt":
        try:
            import uuid

            class _GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", ctypes.c_uint32),
                    ("Data2", ctypes.c_uint16),
                    ("Data3", ctypes.c_uint16),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

            # FOLDERID_Desktop = {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
            guid_bytes = uuid.UUID("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}").bytes_le
            guid = _GUID.from_buffer_copy(guid_bytes)
            path_ptr = ctypes.c_wchar_p()
            hr = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path_ptr))
            if hr == 0 and path_ptr.value:
                result = Path(path_ptr.value)
                ctypes.windll.ole32.CoTaskMemFree(path_ptr)
                return result
        except Exception:
            pass
    return Path.home() / "Desktop"


def _resolve_launcher_pythonw(root_dir: Path = ROOT_DIR) -> Path:
    """Prefer project-local managed pythonw.exe so the shortcut still works if .venv is missing."""
    local_python_dir = root_dir / ".tools" / "python"
    if local_python_dir.exists():
        # Match top-level managed Python installations (e.g. .tools/python/cpython-3.12.*/pythonw.exe),
        # never nested Lib/venv/scripts/nt/pythonw.exe venv-launcher stubs that fail without pyvenv.cfg.
        for candidate in sorted(local_python_dir.glob("*/pythonw.exe")):
            if candidate.is_file():
                return candidate

        nested_candidates = [
            p
            for p in sorted(
                local_python_dir.rglob("pythonw.exe"),
                key=lambda candidate: (len(candidate.relative_to(local_python_dir).parts), str(candidate).lower()),
            )
            if p.is_file()
            and not ({"venv", "lib"} & {part.lower() for part in p.relative_to(local_python_dir).parts[:-1]})
        ]
        if nested_candidates:
            return nested_candidates[0]

    venv_pythonw = root_dir / ".venv" / "Scripts" / "pythonw.exe"
    if venv_pythonw.exists():
        return venv_pythonw

    current_pythonw = Path(sys.executable).with_name("pythonw.exe")
    if current_pythonw.exists():
        return current_pythonw
    return Path(sys.executable)


def create_windows_shortcut(shortcut_path: Path, icon_path: Path = ICON_PATH) -> Path:
    if os.name != "nt":
        raise RuntimeError("Windows .lnk shortcut creation is only supported on Windows.")

    if not icon_path.exists():
        generate_icon(icon_path)

    pythonw = _resolve_launcher_pythonw(ROOT_DIR)

    shortcut_path = shortcut_path.resolve()
    launcher_script = ROOT_DIR / "scripts" / "launcher.py"
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)

    # Pass all paths via environment variables to avoid PowerShell string-quoting bugs
    # (ASCII quotes, Unicode Ukrainian apostrophes U+2019, $, backticks, spaces).
    ps_env = os.environ.copy()
    ps_env["SM_SC_PATH"] = str(shortcut_path)
    ps_env["SM_SC_TARGET"] = str(pythonw)
    ps_env["SM_SC_ARGS"] = f'"{launcher_script}"'
    ps_env["SM_SC_WORKDIR"] = str(ROOT_DIR)
    ps_env["SM_SC_ICON"] = f"{icon_path},0"
    ps_env["SM_SC_AUMID"] = APP_USER_MODEL_ID

    cs_aumid_helper = (
        "using System;\n"
        "using System.Runtime.InteropServices;\n"
        "public static class SmAumid {\n"
        "  [StructLayout(LayoutKind.Sequential, Pack = 4)]\n"
        "  public struct PROPERTYKEY { public Guid fmtid; public uint pid; }\n"
        "  [StructLayout(LayoutKind.Sequential)]\n"
        "  public struct PROPVARIANT {\n"
        "    public ushort vt, r1, r2, r3;\n"
        "    public IntPtr ptr, ptr2;\n"
        "  }\n"
        '  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"),\n'
        "   InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
        "  interface IPropertyStore {\n"
        "    [PreserveSig] int GetCount(out uint cProps);\n"
        "    [PreserveSig] int GetAt(uint iProp, out PROPERTYKEY pkey);\n"
        "    [PreserveSig] int GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);\n"
        "    [PreserveSig] int SetValue(ref PROPERTYKEY key, ref PROPVARIANT pv);\n"
        "    [PreserveSig] int Commit();\n"
        "  }\n"
        '  [DllImport("shell32.dll", CharSet = CharSet.Unicode)]\n'
        "  static extern int SHGetPropertyStoreFromParsingName(\n"
        "    string pszPath, IntPtr pbc, uint flags, ref Guid riid, out IPropertyStore ppv);\n"
        '  [DllImport("ole32.dll")]\n'
        "  static extern int PropVariantClear(ref PROPVARIANT pvar);\n"
        "  public static void Set(string lnkPath, string aumid) {\n"
        '    Guid iid = new Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99");\n'
        "    IPropertyStore store;\n"
        "    if (SHGetPropertyStoreFromParsingName(lnkPath, IntPtr.Zero, 2, ref iid, out store) != 0) return;\n"
        "    PROPERTYKEY key = new PROPERTYKEY {\n"
        '      fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5\n'
        "    };\n"
        "    PROPVARIANT pv = new PROPVARIANT {\n"
        "      vt = 31, ptr = Marshal.StringToCoTaskMemUni(aumid)\n"
        "    };\n"
        "    try { store.SetValue(ref key, ref pv); store.Commit(); }\n"
        "    finally { PropVariantClear(ref pv); Marshal.ReleaseComObject(store); }\n"
        "  }\n"
        "}\n"
    )
    ps_script = (
        "$ErrorActionPreference = 'Stop'; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($env:SM_SC_PATH); "
        "$sc.TargetPath = $env:SM_SC_TARGET; "
        "$sc.Arguments = $env:SM_SC_ARGS; "
        "$sc.WorkingDirectory = $env:SM_SC_WORKDIR; "
        "$sc.IconLocation = $env:SM_SC_ICON; "
        "$sc.Description = 'ShopMonitor - Launcher & Updater'; "
        "$sc.Save(); "
        "try { "
        f"Add-Type -TypeDefinition @'\n{cs_aumid_helper}'@ -ErrorAction Stop; "
        "[SmAumid]::Set($env:SM_SC_PATH, $env:SM_SC_AUMID) "
        "} catch { }"
    )
    run_kwargs: dict = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "env": ps_env,
    }
    if os.name == "nt":
        run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        **run_kwargs,
    )
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        raise RuntimeError(f"Failed to create shortcut: {err}")
    return shortcut_path


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(Exception):
                reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Create ShopMonitor Windows shortcut(s) pinnable to the taskbar.")
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Create shortcut on the current user's Desktop.",
    )
    parser.add_argument(
        "--start-menu",
        action="store_true",
        help="Create shortcut in the Start Menu Programs folder.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Create shortcut at a custom .lnk path.",
    )
    parser.add_argument(
        "--icon-only",
        action="store_true",
        help="Only generate assets/shopmonitor.ico without creating .lnk files.",
    )
    parser.add_argument(
        "--regenerate-icon",
        action="store_true",
        help="Force regeneration of assets/shopmonitor.ico even if it already exists.",
    )
    args = parser.parse_args()

    icon = generate_icon(ICON_PATH) if args.icon_only or args.regenerate_icon or not ICON_PATH.exists() else ICON_PATH
    print(f"Icon ready: {icon}")
    if args.icon_only:
        return

    targets: list[Path] = []
    if args.output:
        targets.append(args.output)
    else:
        # Always maintain the project-root shortcut unless a custom --output path was explicitly requested
        targets.append(ROOT_DIR / "ShopMonitor.lnk")
    if args.desktop:
        targets.append(_get_windows_desktop_dir() / "ShopMonitor.lnk")
    if args.start_menu:
        appdata = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        targets.append(appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "ShopMonitor.lnk")

    for target in targets:
        created = create_windows_shortcut(target, icon)
        print(f"Created shortcut: {created}")

    print(
        "\nTo pin to Windows Taskbar: right-click ShopMonitor.lnk -> "
        "'Pin to taskbar' (on Windows 11: Show more options -> Pin to taskbar)."
    )


if __name__ == "__main__":
    main()
