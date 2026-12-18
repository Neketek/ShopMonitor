"""Desktop launcher & updater GUI for ShopMonitor (Windows taskbar friendly).

Uses strictly the Python standard library so it can launch even when `.venv`
does not exist yet — in that case, the Update button automatically switches to
Install (downloading local uv + local managed Python and creating `.venv`).

Launch via:
    .venv\\Scripts\\pythonw.exe scripts\\launcher.py
    uv run python scripts/launcher.py
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import json
import os
import queue
import signal
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
import urllib.request
import webbrowser
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, scrolledtext
from types import TracebackType

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.updater import (
    DatabaseStatus,
    _format_cmd_for_log,
    _strip_ansi,
    check_or_update,
    find_standalone_python,
    get_app_version,
    get_configured_repo_url,
    get_database_status,
    get_git_short_commit,
    get_venv_python,
    install_environment,
    is_environment_ready,
    is_ssh_remote_url,
)
from scripts.updater import _read_dotenv_values as _updater_read_dotenv_values

STRINGS: dict[str, dict[str, str]] = {
    "uk": {
        "subtitle": "Облік кав’ярні · Запуск та оновлення",
        "version": "Версія",
        "dbLabel": "База даних",
        "dbUpToDate": "Актуальна",
        "dbUpgradeRequired": "Потрібне оновлення",
        "dbNotInitialized": "Не ініціалізована",
        "dbError": "Помилка перевірки БД",
        "run": "Запустити",
        "stop": "Зупинити сервер",
        "open": "Відкрити в браузері",
        "update": "Оновити",
        "updating": "Оновлення...",
        "install": "Встановити",
        "installing": "Встановлення...",
        "statusReady": "Готово до запуску",
        "statusChecking": "Перевірка оновлень...",
        "statusUpToDate": "Ви вже на останній версії",
        "statusUpdateAvailable": "Доступне оновлення",
        "statusCheckFailed": "Не вдалося перевірити оновлення",
        "statusUpdateDone": "Оновлення завершено",
        "statusSshDisabled": "Автооновлення недоступне (SSH)",
        "sshNotice": "Автоматичне оновлення недоступне для SSH remote — перемкніть remote на HTTPS.",
        "statusNeedsInstall": "Потрібне встановлення (.venv відсутнє)",
        "statusStarting": "Запуск сервера...",
        "statusRunning": "Сервер працює",
        "statusUpdating": "Оновлення репозиторію, бекап та міграція БД...",
        "statusInstalling": "Встановлення uv, локального Python та .venv...",
        "statusStopped": "Сервер зупинено",
        "stopBeforeUpdate": "Спочатку зупиніть сервер перед оновленням.",
        "updateFailed": "Помилка оновлення",
        "installFailed": "Помилка встановлення",
        "popupUpdateDoneTitle": "Оновлення завершено",
        "popupUpdateDoneBody": (
            "ShopMonitor успішно оновлено ({old} → {new}).\nБазу даних оновлено та застосовано міграції."
        ),
        "popupBackupLine": "Резервна копія БД: {path}",
        "popupUpToDateTitle": "Актуальна версія",
        "popupUpToDateBody": "Ви вже використовуєте останню версію ShopMonitor (v{version} @ {commit}).",
        "popupInstallDoneTitle": "Встановлення завершено",
        "popupInstallDoneBody": "Середовище ShopMonitor успішно встановлено. Тепер можна запускати застосунок.",
        "popupErrorTitle": "Помилка оновлення",
        "popupInstallErrorTitle": "Помилка встановлення",
        "popupBusyCloseTitle": "Триває операція",
        "popupBusyCloseBody": "Зачекайте завершення встановлення або оновлення перед закриттям лаунчера.",
        "popupStartErrorTitle": "Не вдалося запустити сервер",
        "popupServerExitedBody": "Сервер несподівано завершив роботу (код {code}).\nПеревірте журнал для деталей.",
        "popupUnexpectedErrorTitle": "Помилка лаунчера",
        "popupPortBusyTitle": "Порт уже зайнятий",
        "popupPortBusyBody": (
            "Порт {port} уже використовується іншою програмою.\nЗакрийте її або змініть SHOPMONITOR_PORT у файлі .env."
        ),
        "popupExternalServerTitle": "Сервер уже запущено",
        "popupExternalServerBody": (
            "На {url} уже працює зовнішній екземпляр ShopMonitor.\n"
            "Спочатку зупиніть його, щоб безпечно оновити базу даних і застосунок."
        ),
        "logTitle": "Журнал",
    },
    "en": {
        "subtitle": "Coffee Shop Accounting · Launcher & Updater",
        "version": "Version",
        "dbLabel": "Database",
        "dbUpToDate": "Up to date",
        "dbUpgradeRequired": "Upgrade required",
        "dbNotInitialized": "Not initialized",
        "dbError": "DB check error",
        "run": "Run",
        "stop": "Stop Server",
        "open": "Open in Browser",
        "update": "Update",
        "updating": "Updating...",
        "install": "Install",
        "installing": "Installing...",
        "statusReady": "Ready to launch",
        "statusChecking": "Checking for updates...",
        "statusUpToDate": "You are already up to date",
        "statusUpdateAvailable": "Update available",
        "statusCheckFailed": "Could not check for updates",
        "statusUpdateDone": "Update complete",
        "statusSshDisabled": "Auto-update unavailable (SSH)",
        "sshNotice": "Automatic update unavailable for SSH remote — switch remote to HTTPS.",
        "statusNeedsInstall": "Installation required (.venv missing)",
        "statusStarting": "Starting server...",
        "statusRunning": "Server running",
        "statusUpdating": "Updating repo, backing up & migrating DB...",
        "statusInstalling": "Installing uv, local Python & .venv...",
        "statusStopped": "Server stopped",
        "stopBeforeUpdate": "Stop the running server before updating.",
        "updateFailed": "Update failed",
        "installFailed": "Installation failed",
        "popupUpdateDoneTitle": "Update Complete",
        "popupUpdateDoneBody": (
            "ShopMonitor has been updated ({old} → {new}).\nDatabase backup and migrations completed."
        ),
        "popupBackupLine": "Database backup: {path}",
        "popupUpToDateTitle": "Up to Date",
        "popupUpToDateBody": "You are already on the latest version of ShopMonitor (v{version} @ {commit}).",
        "popupInstallDoneTitle": "Installation Complete",
        "popupInstallDoneBody": "ShopMonitor environment is installed and ready to run.",
        "popupErrorTitle": "Update Error",
        "popupInstallErrorTitle": "Installation Error",
        "popupBusyCloseTitle": "Operation in Progress",
        "popupBusyCloseBody": "Please wait for the current install or update to finish before closing the launcher.",
        "popupStartErrorTitle": "Failed to Start Server",
        "popupServerExitedBody": (
            "The server exited unexpectedly (exit code {code}).\nCheck the log window for details."
        ),
        "popupUnexpectedErrorTitle": "Launcher Error",
        "popupPortBusyTitle": "Port Already in Use",
        "popupPortBusyBody": (
            "Port {port} is already in use by another program.\nClose that program or set SHOPMONITOR_PORT in .env."
        ),
        "popupExternalServerTitle": "External Server Running",
        "popupExternalServerBody": (
            "Another ShopMonitor server is already running at {url}.\n"
            "Stop it first before updating to protect the database."
        ),
        "logTitle": "Log",
    },
}


def _read_dotenv_values() -> dict[str, str]:
    return _updater_read_dotenv_values(ROOT_DIR)


def _get_host_and_port() -> tuple[str, int]:
    dotenv = _read_dotenv_values()
    host = os.environ.get("SHOPMONITOR_HOST", dotenv.get("SHOPMONITOR_HOST", "127.0.0.1")).strip()
    if host in ("0.0.0.0", ""):
        host = "127.0.0.1"
    elif host == "::":
        host = "::1"
    raw_port = os.environ.get("SHOPMONITOR_PORT", dotenv.get("SHOPMONITOR_PORT", "8000")).strip()
    try:
        port = int(raw_port)
    except ValueError:
        port = 8000
    return host, port


def _is_port_in_use(host: str, port: int) -> bool:
    """Return True if another process already holds host:port (Windows & POSIX safe)."""
    if host in ("0.0.0.0", ""):
        probe_host = "127.0.0.1"
    elif host == "::":
        probe_host = "::1"
    else:
        probe_host = host

    busy_errnos = {errno.EADDRINUSE, errno.EACCES, 10048, 10013}
    busy_winerrors = {10048, 10013}
    targets: list[tuple[int, str]]
    if ":" in probe_host:
        targets = [(socket.AF_INET6, probe_host)]
    else:
        targets = [(socket.AF_INET, probe_host)]
        if probe_host.lower() == "localhost":
            targets.append((socket.AF_INET6, "::1"))

    for family, addr in targets:
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                sock.bind((addr, port))
        except OSError as exc:
            if exc.errno in busy_errnos or getattr(exc, "winerror", None) in busy_winerrors:
                return True

    # Catch wildcard listeners (0.0.0.0 / ::) on POSIX or permissive sockets without probing 0.0.0.0 directly
    try:
        with socket.create_connection((probe_host, port), timeout=0.06):
            return True
    except OSError:
        return False


def _is_external_shopmonitor_running(host: str, port: int) -> bool:
    """Return True if an existing ShopMonitor server responds to /api/health on host:port."""
    if not _is_port_in_use(host, port):
        return False
    url = f"http://[{host}]:{port}" if (":" in host and not host.startswith("[")) else f"http://{host}:{port}"
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"{url}/api/health", timeout=0.5) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                return isinstance(payload, dict) and payload.get("status") == "ok"
    except Exception:
        return False
    return False


def _truncate_popup_error(text: str, max_lines: int = 25, max_chars: int = 1800) -> str:
    cleaned = text.strip()
    lines = cleaned.splitlines()
    truncated = False
    if len(lines) > max_lines:
        cleaned = "\n".join(lines[-max_lines:])
        truncated = True
    if len(cleaned) > max_chars:
        cleaned = cleaned[-max_chars:]
        truncated = True
    if truncated:
        return f"...\n{cleaned}"
    return cleaned


def _create_windows_kill_on_close_job() -> int | None:
    """Create a Win32 Job Object so child & grandchild server processes die with the launcher."""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        kernel32.SetInformationJobObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        kernel32.SetInformationJobObject.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None

        class _IO_COUNTERS(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("r", "w", "o", "rb", "wb", "ob")]

        class _BASIC_LIMIT(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint32),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", ctypes.c_uint32),
                ("SchedulingClass", ctypes.c_uint32),
            ]

        class _EXTENDED_LIMIT(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BASIC_LIMIT),
                ("IoInfo", _IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        info = _EXTENDED_LIMIT()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(ctypes.c_void_p(job), 9, ctypes.byref(info), ctypes.sizeof(info))
        if not ok:
            kernel32.CloseHandle(ctypes.c_void_p(job))
            return None
        return int(job)
    except Exception:
        return None


def _assign_process_to_job(job_handle: int | None, proc: subprocess.Popen[str]) -> None:
    if os.name != "nt" or not job_handle:
        return
    with contextlib.suppress(Exception):
        handle = getattr(proc, "_handle", None)
        if handle:
            kernel32 = ctypes.windll.kernel32
            kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            kernel32.AssignProcessToJobObject.restype = ctypes.c_int
            kernel32.AssignProcessToJobObject(ctypes.c_void_p(job_handle), ctypes.c_void_p(int(handle)))


class _TeeLogStream:
    """Thread-safe stdout/stderr stream adapter that tees output into the launcher Log window."""

    encoding = "utf-8"

    def __init__(self, log_fn: Callable[[str], None], original: object | None = None) -> None:
        self._log_fn = log_fn
        self._original = original
        self._buf = ""
        self._lock = threading.Lock()

    def write(self, data: str) -> int:
        if not data:
            return 0
        if self._original is not None:
            with contextlib.suppress(Exception):
                self._original.write(data)  # type: ignore[attr-defined]
        lines: list[str] = []
        with self._lock:
            self._buf += data.replace("\r\n", "\n").replace("\r", "\n")
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                if line.strip():
                    lines.append(line)
        for line in lines:
            self._log_fn(line)
        return len(data)

    def flush(self) -> None:
        if self._original is not None:
            with contextlib.suppress(Exception):
                self._original.flush()  # type: ignore[attr-defined]
        leftover = ""
        with self._lock:
            if self._buf.strip():
                leftover = self._buf
            self._buf = ""
        if leftover:
            self._log_fn(leftover)

    def isatty(self) -> bool:
        return False


class ShopMonitorLauncher:
    def __init__(self) -> None:
        if os.name == "nt":
            with contextlib.suppress(Exception):
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ShopMonitor.Launcher.1")

        self.lang = "uk"
        self.server_proc: subprocess.Popen[str] | None = None
        self.server_ready: bool = False
        self._stopping_procs: set[subprocess.Popen[str]] = set()
        self._stopped_by_user: bool = False
        self._closing: bool = False
        self._ui_queue: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._job_handle: int | None = _create_windows_kill_on_close_job()
        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr
        self._orig_thread_excepthook = threading.excepthook
        self.busy_mode: str | None = None  # "install" | "update" | None
        # Remote status: idle | checking | up_to_date | available | check_failed | updated | ssh_disabled
        #                | error | install_error
        self.remote_status: str = "idle"
        self.remote_commits_behind: int = 0
        self.remote_short_commit: str = ""
        self.repo_url: str = get_configured_repo_url()
        self.ssh_remote: bool = is_ssh_remote_url(self.repo_url)
        self._cached_version: str = get_app_version()
        self._cached_commit: str = get_git_short_commit()
        self._db_status: DatabaseStatus = get_database_status()

        self.root = tk.Tk()
        self.root.title("ShopMonitor")
        self.root.geometry("540x485")
        self.root.minsize(480, 420)
        self.root.configure(bg="#f7f4ef")

        ico_path = ROOT_DIR / "assets" / "shopmonitor.ico"
        if ico_path.exists():
            with contextlib.suppress(Exception):
                self.root.iconbitmap(str(ico_path))

        if self.ssh_remote:
            self.remote_status = "ssh_disabled"

        self._build_ui()
        # Capture all GUI exceptions, thread crashes, and stray stdout/stderr into the Log window
        self.root.report_callback_exception = self._handle_tk_exception
        sys.stdout = _TeeLogStream(self._log, self._orig_stdout)  # type: ignore[assignment]
        sys.stderr = _TeeLogStream(self._log, self._orig_stderr)  # type: ignore[assignment]
        threading.excepthook = self._handle_thread_exception
        self.root.after(30, self._drain_ui_queue)

        self._refresh_texts()
        self._log(f"ShopMonitor v{self._cached_version} ({self._cached_commit})")
        self._log(f"Repo: {self.repo_url}")
        self._log(self._format_db_status_log(self._db_status))
        if not is_environment_ready():
            self._log("Environment incomplete (.venv or frontend build missing) — click Install to set up.")
        elif self.ssh_remote:
            self._log("Automatic update unavailable for SSH remote. Switch remote to HTTPS.")
        else:
            self.root.after(150, self._check_updates_on_startup)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _handle_tk_exception(
        self,
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_tb: TracebackType | None,
    ) -> None:
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb)).strip()
        self._log(f"ERROR: Unhandled UI exception: {exc_value}")
        if tb_text:
            self._log(tb_text)
        if not self._closing:
            with contextlib.suppress(Exception):
                messagebox.showerror(self.t("popupUnexpectedErrorTitle"), str(exc_value), parent=self.root)

    def _handle_thread_exception(self, args: threading.ExceptHookArgs) -> None:
        tb_text = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)).strip()
        self._log(f"ERROR: Unhandled background error: {args.exc_value}")
        if tb_text:
            self._log(tb_text)

    def _ui_call(self, fn: Callable[[], None]) -> None:
        if self._closing:
            return
        self._ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        if self._closing:
            return
        for _ in range(100):
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as exc:
                self._handle_tk_exception(type(exc), exc, exc.__traceback__)
        if not self._closing:
            with contextlib.suppress(RuntimeError, tk.TclError):
                self.root.after(30, self._drain_ui_queue)

    def t(self, key: str) -> str:
        return STRINGS[self.lang].get(key, key)

    def _build_ui(self) -> None:
        bg = "#f7f4ef"
        card_bg = "#ffffff"
        text_dark = "#241e19"
        text_muted = "#6e6357"

        # Header
        header = tk.Frame(self.root, bg="#231a15", padx=18, pady=14)
        header.pack(fill="x")

        title_col = tk.Frame(header, bg="#231a15")
        title_col.pack(side="left", fill="x", expand=True)

        tk.Label(
            title_col,
            text="☕  ShopMonitor",
            font=("Segoe UI", 14, "bold"),
            fg="#ffffff",
            bg="#231a15",
            anchor="w",
        ).pack(anchor="w")

        self.subtitle_lbl = tk.Label(
            title_col,
            text="",
            font=("Segoe UI", 9),
            fg="#c9bdb0",
            bg="#231a15",
            anchor="w",
        )
        self.subtitle_lbl.pack(anchor="w", pady=(2, 0))

        self.lang_btn = tk.Button(
            header,
            text="EN",
            command=self._toggle_lang,
            font=("Segoe UI", 9, "bold"),
            fg="#ffffff",
            bg="#443329",
            activebackground="#5c4538",
            activeforeground="#ffffff",
            relief="flat",
            padx=10,
            pady=4,
            cursor="hand2",
        )
        self.lang_btn.pack(side="right")

        # Main body
        body = tk.Frame(self.root, bg=bg, padx=18, pady=14)
        body.pack(fill="both", expand=True)

        # Status & Version card
        info = tk.Frame(
            body,
            bg=card_bg,
            highlightbackground="#e5ddd0",
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        info.pack(fill="x", pady=(0, 12))

        app_row = tk.Frame(info, bg=card_bg)
        app_row.pack(fill="x")

        self.version_lbl = tk.Label(
            app_row,
            text="",
            font=("Segoe UI", 10, "bold"),
            fg=text_dark,
            bg=card_bg,
            anchor="w",
        )
        self.version_lbl.pack(side="left")

        self.status_lbl = tk.Label(
            app_row,
            text="",
            font=("Segoe UI", 9, "bold"),
            fg="#734227",
            bg=card_bg,
            anchor="e",
        )
        self.status_lbl.pack(side="right")

        tk.Frame(info, bg="#efe8dd", height=1).pack(fill="x", pady=7)

        db_row = tk.Frame(info, bg=card_bg)
        db_row.pack(fill="x")

        self.db_title_lbl = tk.Label(
            db_row,
            text="",
            font=("Segoe UI", 9, "bold"),
            fg=text_muted,
            bg=card_bg,
            anchor="w",
        )
        self.db_title_lbl.pack(side="left")

        self.db_status_lbl = tk.Label(
            db_row,
            text="",
            font=("Segoe UI", 9, "bold"),
            fg=text_muted,
            bg=card_bg,
            anchor="e",
        )
        self.db_status_lbl.pack(side="right")

        # Primary Action Buttons (Run & Install/Update)
        btn_row = tk.Frame(body, bg=bg)
        btn_row.pack(fill="x", pady=(0, 8))

        self.run_btn = tk.Button(
            btn_row,
            text="",
            command=self._on_run_or_stop,
            font=("Segoe UI", 11, "bold"),
            fg="#ffffff",
            bg="#734227",
            activebackground="#5c341f",
            activeforeground="#ffffff",
            relief="flat",
            pady=10,
            cursor="hand2",
        )
        self.run_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.update_btn = tk.Button(
            btn_row,
            text="",
            command=self._on_install_or_update,
            font=("Segoe UI", 11, "bold"),
            fg=text_dark,
            bg="#ffffff",
            activebackground="#ede6db",
            activeforeground=text_dark,
            highlightbackground="#d3c7b4",
            highlightthickness=1,
            relief="solid",
            bd=1,
            pady=9,
            cursor="hand2",
        )
        self.update_btn.pack(side="left", fill="x", expand=True, padx=(6, 0))

        # Secondary Open Browser button (shown while server is running)
        self.open_btn = tk.Button(
            body,
            text="",
            command=self._open_browser,
            font=("Segoe UI", 9, "bold"),
            fg="#246c49",
            bg="#e6f4ec",
            activebackground="#d2ebd9",
            activeforeground="#1d573b",
            relief="flat",
            pady=6,
            cursor="hand2",
        )

        # Notice banner when SSH remote disables automatic updates
        self.ssh_notice_lbl = tk.Label(
            body,
            text="",
            font=("Segoe UI", 8),
            fg="#9a5b13",
            bg="#fdf3e7",
            highlightbackground="#f0d5b3",
            highlightthickness=1,
            padx=10,
            pady=5,
            anchor="w",
            justify="left",
            wraplength=460,
        )

        # Log area
        self.log_title_lbl = tk.Label(
            body,
            text="",
            font=("Segoe UI", 8, "bold"),
            fg=text_muted,
            bg=bg,
            anchor="w",
        )
        self.log_title_lbl.pack(fill="x", pady=(6, 2))

        self.log_box = scrolledtext.ScrolledText(
            body,
            height=9,
            font=("Consolas", 8),
            bg="#ffffff",
            fg="#362f29",
            relief="solid",
            bd=1,
            state="disabled",
            wrap="word",
        )
        self.log_box.pack(fill="both", expand=True)

    def _toggle_lang(self) -> None:
        self.lang = "en" if self.lang == "uk" else "uk"
        self._refresh_texts()

    def _apply_idle_status(self, installed: bool) -> None:
        if not installed:
            if self.remote_status == "install_error":
                self.status_lbl.config(text=self.t("installFailed"), fg="#b42318")
            else:
                self.status_lbl.config(text=self.t("statusNeedsInstall"), fg="#9a5b13")
            return

        if self._stopped_by_user:
            self.status_lbl.config(text=self.t("statusStopped"), fg="#6e6357")
        elif self.remote_status == "checking":
            self.status_lbl.config(text=self.t("statusChecking"), fg="#6e6357")
        elif self.remote_status == "up_to_date":
            self.status_lbl.config(text=f"✓ {self.t('statusUpToDate')}", fg="#246c49")
        elif self.remote_status == "available":
            suffix = f" ({self.remote_commits_behind})" if self.remote_commits_behind > 0 else ""
            self.status_lbl.config(text=f"⬆ {self.t('statusUpdateAvailable')}{suffix}", fg="#b45309")
        elif self.remote_status == "updated":
            self.status_lbl.config(text=f"✓ {self.t('statusUpdateDone')}", fg="#246c49")
        elif self.remote_status == "ssh_disabled":
            self.status_lbl.config(text=self.t("statusSshDisabled"), fg="#9a5b13")
        elif self.remote_status == "check_failed":
            self.status_lbl.config(text=self.t("statusCheckFailed"), fg="#9a5b13")
        elif self.remote_status == "install_error":
            self.status_lbl.config(text=self.t("installFailed"), fg="#b42318")
        elif self.remote_status == "error":
            self.status_lbl.config(text=self.t("updateFailed"), fg="#b42318")
        else:
            self.status_lbl.config(text=self.t("statusReady"), fg="#734227")

    @staticmethod
    def _short_rev(rev: str) -> str:
        if not rev:
            return ""
        parts = [p.strip() for p in rev.split(",") if p.strip()]
        shortened = []
        for part in parts:
            prefix = part.split("_", 1)[0]
            shortened.append(prefix if prefix.isdigit() else part[:12])
        return ", ".join(shortened)

    @staticmethod
    def _format_db_status_log(status: DatabaseStatus) -> str:
        if status.state == "up_to_date":
            return f"Database: up to date ({status.current_revision})"
        if status.state == "upgrade_required":
            return f"Database: upgrade required ({status.current_revision} -> {status.head_revision})"
        if status.state == "not_initialized":
            return f"Database: not initialized yet ({status.db_path.name})"
        return f"Database: status check error ({status.error})"

    def _apply_db_status(self) -> None:
        st = self._db_status
        label = self.t("dbLabel")
        cur_short = self._short_rev(st.current_revision)
        head_short = self._short_rev(st.head_revision)

        if st.state == "up_to_date":
            left = f"{label} ({cur_short})" if cur_short else label
            self.db_title_lbl.config(text=left)
            self.db_status_lbl.config(text=f"✓ {self.t('dbUpToDate')}", fg="#246c49")
        elif st.state == "upgrade_required":
            if cur_short and head_short and cur_short != head_short:
                left = f"{label} ({cur_short} → {head_short})"
            elif head_short:
                left = f"{label} (→ {head_short})"
            else:
                left = label
            suffix = f" ({st.pending_count})" if st.pending_count > 0 else ""
            self.db_title_lbl.config(text=left)
            self.db_status_lbl.config(text=f"⬆ {self.t('dbUpgradeRequired')}{suffix}", fg="#b45309")
        elif st.state == "not_initialized":
            self.db_title_lbl.config(text=label)
            self.db_status_lbl.config(text=self.t("dbNotInitialized"), fg="#6e6357")
        else:
            self.db_title_lbl.config(text=label)
            self.db_status_lbl.config(text=self.t("dbError"), fg="#b42318")

    def _refresh_texts(self) -> None:
        installed = is_environment_ready()
        is_running = self.server_proc is not None and self.server_proc.poll() is None
        is_busy = self.busy_mode is not None

        self.subtitle_lbl.config(text=self.t("subtitle"))
        self.lang_btn.config(text="EN" if self.lang == "uk" else "UA")
        self.version_lbl.config(text=f"{self.t('version')}: v{self._cached_version} ({self._cached_commit})")
        self.log_title_lbl.config(text=self.t("logTitle"))
        self._apply_db_status()

        if is_running:
            self.run_btn.config(
                text=self.t("stop"),
                bg="#b42318",
                activebackground="#911b12",
                fg="#ffffff",
            )
            self.open_btn.config(text=f"↗  {self.t('open')} ({self._browser_url()})")
            if not self.open_btn.winfo_ismapped():
                self.open_btn.pack(fill="x", pady=(0, 6), before=self.log_title_lbl)
            if self.server_ready:
                self.status_lbl.config(text=self.t("statusRunning"), fg="#246c49")
            else:
                self.status_lbl.config(text=self.t("statusStarting"), fg="#9a5b13")
        else:
            self.run_btn.config(
                text=f"▶  {self.t('run')}",
                bg="#734227" if installed else "#b5a99c",
                activebackground="#5c341f",
                fg="#ffffff",
            )
            if self.open_btn.winfo_ismapped():
                self.open_btn.pack_forget()
            if is_busy:
                self.status_lbl.config(
                    text=self.t("statusInstalling" if self.busy_mode == "install" else "statusUpdating"),
                    fg="#9a5b13",
                )
            else:
                self._apply_idle_status(installed)

        # Show/hide SSH remote notice banner
        if installed and self.ssh_remote:
            self.ssh_notice_lbl.config(text=self.t("sshNotice"))
            if not self.ssh_notice_lbl.winfo_ismapped():
                self.ssh_notice_lbl.pack(fill="x", pady=(0, 6), before=self.log_title_lbl)
        elif self.ssh_notice_lbl.winfo_ismapped():
            self.ssh_notice_lbl.pack_forget()

        # Action button switches between Install (when .venv or frontend build missing) and Update
        if self.busy_mode == "install":
            self.update_btn.config(
                text=self.t("installing"),
                state="disabled",
                bg="#734227",
                fg="#ffffff",
                cursor="arrow",
            )
        elif self.busy_mode == "update":
            self.update_btn.config(
                text=self.t("updating"),
                state="disabled",
                bg="#b45309",
                fg="#ffffff",
                cursor="arrow",
            )
        elif not installed:
            self.update_btn.config(
                text=f"⬇  {self.t('install')}",
                state="normal",
                bg="#734227",
                activebackground="#5c341f",
                fg="#ffffff",
                activeforeground="#ffffff",
                cursor="hand2",
            )
        elif self.ssh_remote or self.remote_status == "checking":
            self.update_btn.config(
                text=f"↻  {self.t('update')}",
                state="disabled",
                bg="#ece6dc",
                fg="#8c8175",
                disabledforeground="#8c8175",
                cursor="arrow",
            )
        elif self.remote_status == "available":
            self.update_btn.config(
                text=f"⬇  {self.t('update')}",
                state="normal",
                bg="#b45309",
                activebackground="#92400e",
                fg="#ffffff",
                activeforeground="#ffffff",
                cursor="hand2",
            )
        else:
            self.update_btn.config(
                text=f"↻  {self.t('update')}",
                state="normal",
                bg="#ffffff",
                activebackground="#ede6db",
                fg="#241e19",
                activeforeground="#241e19",
                cursor="hand2",
            )

        self.run_btn.config(state="disabled" if (is_busy or not installed) else "normal")

    def _check_updates_on_startup(self) -> None:
        if self.busy_mode is not None or not is_environment_ready() or self.ssh_remote:
            return

        self.remote_status = "checking"
        self._refresh_texts()

        def worker() -> None:
            try:
                res = check_or_update(apply_update=False, log=self._log)

                def on_done() -> None:
                    if self.busy_mode is not None:
                        return
                    if res.update_available:
                        self.remote_status = "available"
                        self.remote_commits_behind = res.commits_behind
                        self.remote_short_commit = res.remote_commit
                    else:
                        self.remote_status = "up_to_date"
                        self.remote_commits_behind = 0
                        self.remote_short_commit = res.remote_commit
                    self._refresh_texts()

                self._ui_call(on_done)
            except Exception as exc:
                self._log(f"Startup update check skipped/failed: {exc}")

                def on_err() -> None:
                    if self.busy_mode is not None:
                        return
                    self.remote_status = "check_failed"
                    self._refresh_texts()

                self._ui_call(on_err)

        threading.Thread(target=worker, daemon=True).start()

    def _browser_url(self, host: str | None = None, port: int | None = None) -> str:
        if host is None or port is None:
            host, port = _get_host_and_port()
        if ":" in host and not host.startswith("["):
            return f"http://[{host}]:{port}"
        return f"http://{host}:{port}"

    def _log(self, text: str) -> None:
        cleaned = _strip_ansi(str(text))
        lines = [line for line in cleaned.splitlines() if line.strip()]
        if not lines:
            return
        stamp = datetime.now().strftime("%H:%M:%S")
        formatted = "".join(f"[{stamp}] {line}\n" for line in lines)

        def append() -> None:
            if not hasattr(self, "log_box"):
                return
            self.log_box.config(state="normal")
            self.log_box.insert("end", formatted)
            # Keep memory & Tk text rendering fast during long server sessions
            total_lines = int(self.log_box.index("end-1c").split(".")[0])
            if total_lines > 2000:
                self.log_box.delete("1.0", f"{total_lines - 1800}.0")
            self.log_box.see("end")
            self.log_box.config(state="disabled")

        self._ui_call(append)

    def _open_browser(self) -> None:
        webbrowser.open(self._browser_url())

    def _on_run_or_stop(self) -> None:
        if self.server_proc is not None and self.server_proc.poll() is None:
            self._stop_server()
        else:
            self._start_server()

    def _start_server(self) -> None:
        if not is_environment_ready():
            self._log("Cannot start server: environment is incomplete. Click Install first.")
            self._refresh_texts()
            return

        python_exe = get_venv_python()
        cmd = [str(python_exe), "-u", str(ROOT_DIR / "scripts" / "run_app.py"), "--no-browser"]
        child_env = os.environ.copy()
        child_env["PYTHONUNBUFFERED"] = "1"
        child_env["PYTHONUTF8"] = "1"
        child_env["PYTHONIOENCODING"] = "utf-8"
        child_env.setdefault("NO_COLOR", "1")
        kwargs: dict = {
            "cwd": str(ROOT_DIR),
            "env": child_env,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )

        self.server_ready = False
        self._stopped_by_user = False
        host, port = _get_host_and_port()
        url = self._browser_url(host, port)
        # Check if something is already bound to host:port before spawning uvicorn
        if _is_port_in_use(host, port):
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(f"{url}/api/health", timeout=0.5) as resp:
                    if resp.status == 200:
                        payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                        if isinstance(payload, dict) and payload.get("status") == "ok":
                            self._log(f"ShopMonitor is already running on {url} -> opening browser.")
                            webbrowser.open(url)
                            return
            except Exception:
                pass

            msg = self.t("popupPortBusyBody").format(port=port)
            self._log(f"ERROR: Port {port} is already in use by another application.")
            messagebox.showerror(self.t("popupPortBusyTitle"), msg, parent=self.root)
            return

        self._log(f"Starting ShopMonitor on {url} ...")
        self._log(f"> {_format_cmd_for_log(cmd)}")
        try:
            proc = subprocess.Popen(cmd, **kwargs)
        except OSError as exc:
            self._log(f"ERROR: Failed to launch server process: {exc}")
            messagebox.showerror(self.t("popupStartErrorTitle"), str(exc), parent=self.root)
            self._refresh_texts()
            return

        _assign_process_to_job(self._job_handle, proc)
        self.server_proc = proc
        self._refresh_texts()

        threading.Thread(target=self._wait_ready_and_open, args=(proc, url), daemon=True).start()
        threading.Thread(target=self._stream_server_output, args=(proc,), daemon=True).start()

    def _wait_ready_and_open(self, proc: subprocess.Popen[str], url: str) -> None:
        health_url = f"{url}/api/health"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline:
            if self._closing or self.server_proc is not proc or proc.poll() is not None:
                return
            try:
                with opener.open(health_url, timeout=0.4) as resp:
                    if resp.status == 200:
                        payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                        if not (isinstance(payload, dict) and payload.get("status") == "ok"):
                            time.sleep(0.2)
                            continue
                        if self.server_proc is not proc or proc.poll() is not None:
                            return

                        new_db_status = get_database_status()

                        def mark_ready(db_status: DatabaseStatus = new_db_status) -> None:
                            if self.server_proc is proc and proc.poll() is None:
                                self.server_ready = True
                                self._db_status = db_status
                                self._refresh_texts()

                        self._ui_call(mark_ready)
                        self._log(f"Server ready -> opening {url}")
                        webbrowser.open(url)
                        return
            except Exception:
                time.sleep(0.2)

        if not self._closing and self.server_proc is proc and proc.poll() is None:
            self._log(f"Server is still starting after 45s. Check logs or open {url} manually once ready.")

    def _stream_server_output(self, proc: subprocess.Popen[str]) -> None:
        recent_lines: deque[str] = deque(maxlen=25)
        if proc.stdout:
            try:
                for line in proc.stdout:
                    cleaned = _strip_ansi(line).strip()
                    if cleaned:
                        recent_lines.append(cleaned)
                        self._log(cleaned)
            except Exception as exc:
                self._log(f"Log stream warning: {exc}")
            finally:
                with contextlib.suppress(Exception):
                    proc.stdout.close()
        returncode = proc.wait()
        self._ui_call(lambda: self._on_server_exited(proc, returncode, list(recent_lines)))

    def _on_server_exited(self, proc: subprocess.Popen[str], returncode: int, recent_lines: list[str]) -> None:
        was_stopping = proc in self._stopping_procs
        self._stopping_procs.discard(proc)

        if self.server_proc is not proc:
            if not was_stopping:
                self._log(f"Server process exited (exit code {returncode}).")
            return

        was_ready = self.server_ready
        self.server_proc = None
        self.server_ready = False
        self._stopped_by_user = was_stopping
        self._db_status = get_database_status()
        self._refresh_texts()

        if was_stopping:
            self._log(f"Server stopped (exit code {returncode}).")
            return

        if returncode != 0:
            self._log(f"ERROR: Server exited unexpectedly (exit code {returncode}).")
        else:
            self._log("Server exited (exit code 0).")

        if not was_ready and not self._closing:
            body = self.t("popupServerExitedBody").format(code=returncode)
            if recent_lines:
                tail = "\n".join(recent_lines[-12:])
                body = f"{body}\n\n{tail}"
            messagebox.showerror(self.t("popupStartErrorTitle"), body, parent=self.root)

    def _stop_server(self) -> None:
        proc = self.server_proc
        stopped_active = False
        if proc and proc.poll() is None:
            stopped_active = True
            self._stopping_procs.add(proc)
            self._log("Stopping server...")
            # Try graceful shutdown first so Uvicorn finishes in-flight requests and closes SQLite cleanly
            graceful_sent = False
            if os.name == "nt":
                ctrl_break = getattr(signal, "CTRL_BREAK_EVENT", None)
                if ctrl_break is not None:
                    try:
                        proc.send_signal(ctrl_break)
                        graceful_sent = True
                    except Exception:
                        graceful_sent = False
            else:
                with contextlib.suppress(Exception):
                    proc.terminate()
                    graceful_sent = True

            if graceful_sent:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=3.0)

            if proc.poll() is None and os.name == "nt":
                # Fallback: terminate full process tree (handles uvicorn --reload grandchildren too)
                with contextlib.suppress(Exception):
                    kill_res = subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        timeout=5,
                    )
                    if kill_res.returncode != 0 and proc.poll() is None:
                        err_txt = (kill_res.stderr or kill_res.stdout or "").strip()
                        if err_txt:
                            self._log(f"taskkill: {err_txt}")
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        self.server_proc = None
        self.server_ready = False
        if stopped_active:
            self._stopped_by_user = True
            self._log("Server stopped.")
        self._db_status = get_database_status()
        self._refresh_texts()

    def _on_install_or_update(self) -> None:
        if self.busy_mode is not None or self.remote_status == "checking":
            return
        if self.server_proc is not None and self.server_proc.poll() is None:
            self._log(self.t("stopBeforeUpdate"))
            self._stop_server()

        mode = "install" if not is_environment_ready() else "update"
        if mode == "update" and self.ssh_remote:
            return
        host, port = _get_host_and_port()
        if _is_external_shopmonitor_running(host, port):
            url = self._browser_url(host, port)
            self._log(f"ERROR: External ShopMonitor server is running at {url}. Stop it before updating.")
            messagebox.showerror(
                self.t("popupExternalServerTitle"),
                self.t("popupExternalServerBody").format(url=url),
                parent=self.root,
            )
            return
        self._stopped_by_user = False
        self.busy_mode = mode
        self._refresh_texts()

        def worker() -> None:
            error_msg: str | None = None
            result = None
            try:
                if mode == "install":
                    result = install_environment(log=self._log)
                else:
                    result = check_or_update(apply_update=True, log=self._log)
                self._log(result.message)
            except Exception as exc:
                error_msg = str(exc)
                self._log(f"ERROR: {error_msg}")
                if not isinstance(exc, RuntimeError):
                    self._log(traceback.format_exc())

            new_ver = get_app_version()
            new_sha = get_git_short_commit()
            new_db_status = get_database_status()

            def finish() -> None:
                self.busy_mode = None
                self._cached_version = new_ver
                self._cached_commit = new_sha
                self._db_status = new_db_status
                if error_msg is not None:
                    self.remote_status = "install_error" if mode == "install" else "error"
                    self._refresh_texts()
                    popup_title = self.t("popupInstallErrorTitle" if mode == "install" else "popupErrorTitle")
                    messagebox.showerror(popup_title, _truncate_popup_error(error_msg), parent=self.root)
                    return

                assert result is not None
                if mode == "install":
                    self.remote_status = "ssh_disabled" if self.ssh_remote else "idle"
                    self._refresh_texts()
                    messagebox.showinfo(
                        self.t("popupInstallDoneTitle"),
                        self.t("popupInstallDoneBody"),
                        parent=self.root,
                    )
                    if not self.ssh_remote:
                        self.root.after(150, self._check_updates_on_startup)
                elif result.updated:
                    self.remote_status = "updated"
                    self.remote_commits_behind = 0
                    self.remote_short_commit = result.new_commit
                    self._refresh_texts()
                    body = self.t("popupUpdateDoneBody").format(
                        old=f"v{result.old_version} ({result.old_commit})",
                        new=f"v{result.new_version} ({result.new_commit})",
                    )
                    if result.backup_path is not None:
                        try:
                            rel_backup = str(result.backup_path.relative_to(ROOT_DIR))
                        except ValueError:
                            rel_backup = str(result.backup_path)
                        body = f"{body}\n\n{self.t('popupBackupLine').format(path=rel_backup)}"
                    messagebox.showinfo(
                        self.t("popupUpdateDoneTitle"),
                        body,
                        parent=self.root,
                    )
                else:
                    self.remote_status = "up_to_date"
                    self.remote_commits_behind = 0
                    self.remote_short_commit = result.remote_commit
                    self._refresh_texts()
                    messagebox.showinfo(
                        self.t("popupUpToDateTitle"),
                        self.t("popupUpToDateBody").format(
                            version=result.new_version,
                            commit=result.new_commit,
                        ),
                        parent=self.root,
                    )

            self._ui_call(finish)

        threading.Thread(target=worker, daemon=True).start()

    def _on_close(self) -> None:
        if self.busy_mode is not None:
            messagebox.showwarning(
                self.t("popupBusyCloseTitle"),
                self.t("popupBusyCloseBody"),
                parent=self.root,
            )
            return
        self._closing = True
        self._stop_server()
        sys.stdout = self._orig_stdout
        sys.stderr = self._orig_stderr
        threading.excepthook = self._orig_thread_excepthook
        if os.name == "nt" and self._job_handle:
            with contextlib.suppress(Exception):
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._job_handle))
            self._job_handle = None
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def _reexec_outside_venv_if_possible() -> None:
    """Re-launch outside `.venv` via `.tools/python` on Windows so updates never lock `.venv`."""
    if os.name != "nt" or os.environ.get("SHOPMONITOR_REEXEC") == "1":
        return
    try:
        exe_path = Path(sys.executable).resolve()
        venv_dir = (ROOT_DIR / ".venv").resolve()
        if venv_dir not in exe_path.parents:
            return
        standalone = find_standalone_python(ROOT_DIR, gui=exe_path.name.lower() == "pythonw.exe")
        if standalone is None or standalone.resolve() == exe_path:
            return
        env = os.environ.copy()
        env["SHOPMONITOR_REEXEC"] = "1"
        env.pop("VIRTUAL_ENV", None)
        venv_scripts_norm = str((venv_dir / "Scripts").resolve()).lower()
        if "PATH" in env:
            env["PATH"] = os.pathsep.join(
                entry
                for entry in env["PATH"].split(os.pathsep)
                if entry and entry.rstrip("\\/").lower() != venv_scripts_norm
            )
        subprocess.Popen([str(standalone), str(Path(__file__).resolve()), *sys.argv[1:]], cwd=str(ROOT_DIR), env=env)
        sys.exit(0)
    except Exception:
        return


def _show_fatal_startup_error(tb_text: str) -> None:
    if sys.stderr is not None:
        with contextlib.suppress(Exception):
            sys.stderr.write(tb_text + "\n")
    if os.name == "nt":
        with contextlib.suppress(Exception):
            ctypes.windll.user32.MessageBoxW(0, tb_text[:3000], "ShopMonitor Launcher Error", 0x10)


def main() -> None:
    try:
        _reexec_outside_venv_if_possible()
        app = ShopMonitorLauncher()
        app.run()
    except Exception:
        _show_fatal_startup_error(traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
