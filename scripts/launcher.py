"""Desktop launcher & updater GUI for ShopMonitor (Windows taskbar friendly).

Uses strictly the Python standard library so it can launch even when `.venv`
does not exist yet — in that case, the Update button automatically switches to
Install (downloading local uv + local managed Python and creating `.venv`).

Launch via:
    .venv\\Scripts\\pythonw.exe scripts\\launcher.py
    uv run python scripts/launcher.py
"""
from __future__ import annotations

import ctypes
import os
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import scrolledtext
import webbrowser

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.updater import (
    check_or_update,
    get_app_version,
    get_configured_repo_url,
    get_git_short_commit,
    get_venv_python,
    has_venv,
    install_environment,
)

STRINGS: dict[str, dict[str, str]] = {
    "uk": {
        "subtitle": "Облік кав’ярні · Запуск та оновлення",
        "version": "Версія",
        "run": "Запустити",
        "stop": "Зупинити сервер",
        "open": "Відкрити в браузері",
        "update": "Оновити",
        "updating": "Оновлення...",
        "install": "Встановити",
        "installing": "Встановлення...",
        "statusReady": "Готово до запуску",
        "statusNeedsInstall": "Потрібне встановлення (.venv відсутнє)",
        "statusStarting": "Запуск сервера...",
        "statusRunning": "Сервер працює",
        "statusUpdating": "Перевірка та завантаження оновлень...",
        "statusInstalling": "Встановлення uv, локального Python та .venv...",
        "statusStopped": "Сервер зупинено",
        "stopBeforeUpdate": "Спочатку зупиніть сервер перед оновленням.",
        "updateFailed": "Помилка оновлення",
        "installFailed": "Помилка встановлення",
        "logTitle": "Журнал",
    },
    "en": {
        "subtitle": "Coffee Shop Accounting · Launcher & Updater",
        "version": "Version",
        "run": "Run",
        "stop": "Stop Server",
        "open": "Open in Browser",
        "update": "Update",
        "updating": "Updating...",
        "install": "Install",
        "installing": "Installing...",
        "statusReady": "Ready to launch",
        "statusNeedsInstall": "Installation required (.venv missing)",
        "statusStarting": "Starting server...",
        "statusRunning": "Server running",
        "statusUpdating": "Checking & applying updates...",
        "statusInstalling": "Installing uv, local Python & .venv...",
        "statusStopped": "Server stopped",
        "stopBeforeUpdate": "Stop the running server before updating.",
        "updateFailed": "Update failed",
        "installFailed": "Installation failed",
        "logTitle": "Log",
    },
}


def _read_dotenv_values() -> dict[str, str]:
    values: dict[str, str] = {}
    env_file = ROOT_DIR / ".env"
    if not env_file.exists():
        return values
    try:
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def _get_host_and_port() -> tuple[str, int]:
    dotenv = _read_dotenv_values()
    host = os.environ.get("SHOPMONITOR_HOST", dotenv.get("SHOPMONITOR_HOST", "127.0.0.1")).strip()
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    raw_port = os.environ.get("SHOPMONITOR_PORT", dotenv.get("SHOPMONITOR_PORT", "8000")).strip()
    try:
        port = int(raw_port)
    except ValueError:
        port = 8000
    return host, port


class ShopMonitorLauncher:
    def __init__(self) -> None:
        if os.name == "nt":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    "ShopMonitor.Launcher.1"
                )
            except Exception:
                pass

        self.lang = "uk"
        self.server_proc: subprocess.Popen[str] | None = None
        self.busy_mode: str | None = None  # "install" | "update" | None

        self.root = tk.Tk()
        self.root.title("ShopMonitor")
        self.root.geometry("500x400")
        self.root.minsize(460, 360)
        self.root.configure(bg="#f7f4ef")

        ico_path = ROOT_DIR / "assets" / "shopmonitor.ico"
        if ico_path.exists():
            try:
                self.root.iconbitmap(str(ico_path))
            except Exception:
                pass

        self._build_ui()
        self._refresh_texts()
        self._log(f"ShopMonitor v{get_app_version()} ({get_git_short_commit()})")
        self._log(f"Repo: {get_configured_repo_url()}")
        if not has_venv():
            self._log("Virtual environment (.venv) not found — click Install to set up.")

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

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

        self.version_lbl = tk.Label(
            info,
            text="",
            font=("Segoe UI", 10, "bold"),
            fg=text_dark,
            bg=card_bg,
            anchor="w",
        )
        self.version_lbl.pack(side="left")

        self.status_lbl = tk.Label(
            info,
            text="",
            font=("Segoe UI", 9, "bold"),
            fg="#734227",
            bg=card_bg,
            anchor="e",
        )
        self.status_lbl.pack(side="right")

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

    def _refresh_texts(self) -> None:
        installed = has_venv()
        is_running = self.server_proc is not None and self.server_proc.poll() is None
        is_busy = self.busy_mode is not None

        self.subtitle_lbl.config(text=self.t("subtitle"))
        self.lang_btn.config(text="EN" if self.lang == "uk" else "UA")
        self.version_lbl.config(
            text=f"{self.t('version')}: v{get_app_version()} ({get_git_short_commit()})"
        )
        self.log_title_lbl.config(text=self.t("logTitle"))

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
            self.status_lbl.config(text=self.t("statusRunning"), fg="#246c49")
        else:
            self.run_btn.config(
                text=f"▶  {self.t('run')}",
                bg="#734227" if installed else "#b5a99c",
                activebackground="#5c341f",
                fg="#ffffff",
            )
            if self.open_btn.winfo_ismapped():
                self.open_btn.pack_forget()
            if not is_busy:
                if installed:
                    self.status_lbl.config(text=self.t("statusReady"), fg="#734227")
                else:
                    self.status_lbl.config(
                        text=self.t("statusNeedsInstall"), fg="#9a5b13"
                    )

        # Action button switches between Install (when .venv missing) and Update
        if self.busy_mode == "install":
            self.update_btn.config(
                text=self.t("installing"),
                state="disabled",
                bg="#734227",
                fg="#ffffff",
            )
        elif self.busy_mode == "update":
            self.update_btn.config(
                text=self.t("updating"),
                state="disabled",
                bg="#ffffff",
                fg="#241e19",
            )
        elif not installed:
            self.update_btn.config(
                text=f"⬇  {self.t('install')}",
                state="normal",
                bg="#734227",
                activebackground="#5c341f",
                fg="#ffffff",
                activeforeground="#ffffff",
            )
        else:
            self.update_btn.config(
                text=f"↻  {self.t('update')}",
                state="normal",
                bg="#ffffff",
                activebackground="#ede6db",
                fg="#241e19",
                activeforeground="#241e19",
            )

        self.run_btn.config(
            state="disabled" if (is_busy or not installed) else "normal"
        )

    def _browser_url(self) -> str:
        host, port = _get_host_and_port()
        return f"http://{host}:{port}"

    def _log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")

        def append() -> None:
            self.log_box.config(state="normal")
            self.log_box.insert("end", f"[{stamp}] {text}\n")
            self.log_box.see("end")
            self.log_box.config(state="disabled")

        self.root.after(0, append)

    def _open_browser(self) -> None:
        webbrowser.open(self._browser_url())

    def _on_run_or_stop(self) -> None:
        if self.server_proc is not None and self.server_proc.poll() is None:
            self._stop_server()
        else:
            self._start_server()

    def _start_server(self) -> None:
        if not has_venv():
            self._log("Cannot start server: .venv is missing. Click Install first.")
            self._refresh_texts()
            return

        python_exe = get_venv_python()
        cmd = [str(python_exe), str(ROOT_DIR / "scripts" / "run_app.py"), "--no-browser"]
        kwargs: dict = {
            "cwd": str(ROOT_DIR),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        self.status_lbl.config(text=self.t("statusStarting"), fg="#9a5b13")
        self._log(f"Starting ShopMonitor on {self._browser_url()} ...")
        self.server_proc = subprocess.Popen(cmd, **kwargs)
        self._refresh_texts()

        threading.Thread(target=self._wait_ready_and_open, daemon=True).start()
        threading.Thread(target=self._stream_server_output, daemon=True).start()

    def _wait_ready_and_open(self) -> None:
        host, port = _get_host_and_port()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if self.server_proc is None or self.server_proc.poll() is not None:
                return
            try:
                with socket.create_connection((host, port), timeout=0.25):
                    self._log(f"Server ready -> opening {self._browser_url()}")
                    webbrowser.open(self._browser_url())
                    return
            except OSError:
                time.sleep(0.2)

    def _stream_server_output(self) -> None:
        proc = self.server_proc
        if not proc or not proc.stdout:
            return
        for line in proc.stdout:
            cleaned = line.strip()
            if cleaned:
                self._log(cleaned)
        self.root.after(0, self._on_server_exited)

    def _on_server_exited(self) -> None:
        self.server_proc = None
        self.status_lbl.config(text=self.t("statusStopped"), fg="#6e6357")
        self._refresh_texts()

    def _stop_server(self) -> None:
        proc = self.server_proc
        if proc and proc.poll() is None:
            self._log("Stopping server...")
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        self.server_proc = None
        self.status_lbl.config(text=self.t("statusStopped"), fg="#6e6357")
        self._refresh_texts()

    def _on_install_or_update(self) -> None:
        if self.server_proc is not None and self.server_proc.poll() is None:
            self._log(self.t("stopBeforeUpdate"))
            self._stop_server()

        mode = "install" if not has_venv() else "update"
        self.busy_mode = mode
        self.status_lbl.config(
            text=self.t("statusInstalling" if mode == "install" else "statusUpdating"),
            fg="#9a5b13",
        )
        self._refresh_texts()

        def worker() -> None:
            try:
                if mode == "install":
                    result = install_environment(log=self._log)
                else:
                    result = check_or_update(apply_update=True, log=self._log)
                self._log(result.message)
                status_text = result.message
                status_color = "#246c49"
            except Exception as exc:
                self._log(f"ERROR: {exc}")
                status_text = self.t(
                    "installFailed" if mode == "install" else "updateFailed"
                )
                status_color = "#b42318"
            finally:
                def finish() -> None:
                    self.busy_mode = None
                    self._refresh_texts()
                    self.status_lbl.config(text=status_text, fg=status_color)

                self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def _on_close(self) -> None:
        self._stop_server()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    app = ShopMonitorLauncher()
    app.run()


if __name__ == "__main__":
    main()
