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
from tkinter import messagebox, scrolledtext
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
    is_ssh_remote_url,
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
        "popupUpdateDoneBody": "ShopMonitor успішно оновлено ({old} → {new}).\nБазу даних оновлено та застосовано міграції.",
        "popupBackupLine": "Резервна копія БД: {path}",
        "popupUpToDateTitle": "Актуальна версія",
        "popupUpToDateBody": "Ви вже використовуєте останню версію ShopMonitor (v{version} @ {commit}).",
        "popupInstallDoneTitle": "Встановлення завершено",
        "popupInstallDoneBody": "Середовище ShopMonitor успішно встановлено. Тепер можна запускати застосунок.",
        "popupErrorTitle": "Помилка оновлення",
        "popupInstallErrorTitle": "Помилка встановлення",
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
        "popupUpdateDoneBody": "ShopMonitor has been updated ({old} → {new}).\nDatabase backup and migrations completed.",
        "popupBackupLine": "Database backup: {path}",
        "popupUpToDateTitle": "Up to Date",
        "popupUpToDateBody": "You are already on the latest version of ShopMonitor (v{version} @ {commit}).",
        "popupInstallDoneTitle": "Installation Complete",
        "popupInstallDoneBody": "ShopMonitor environment is installed and ready to run.",
        "popupErrorTitle": "Update Error",
        "popupInstallErrorTitle": "Installation Error",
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
    host = os.environ.get(
        "SHOPMONITOR_HOST", dotenv.get("SHOPMONITOR_HOST", "127.0.0.1")
    ).strip()
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    raw_port = os.environ.get(
        "SHOPMONITOR_PORT", dotenv.get("SHOPMONITOR_PORT", "8000")
    ).strip()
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
        # Remote check status: "idle" | "checking" | "up_to_date" | "available" | "check_failed" | "updated" | "ssh_disabled" | "error"
        self.remote_status: str = "idle"
        self.remote_commits_behind: int = 0
        self.remote_short_commit: str = ""
        self.repo_url: str = get_configured_repo_url()
        self.ssh_remote: bool = is_ssh_remote_url(self.repo_url)

        self.root = tk.Tk()
        self.root.title("ShopMonitor")
        self.root.geometry("520x430")
        self.root.minsize(480, 380)
        self.root.configure(bg="#f7f4ef")

        ico_path = ROOT_DIR / "assets" / "shopmonitor.ico"
        if ico_path.exists():
            try:
                self.root.iconbitmap(str(ico_path))
            except Exception:
                pass

        if self.ssh_remote:
            self.remote_status = "ssh_disabled"

        self._build_ui()
        self._refresh_texts()
        self._log(f"ShopMonitor v{get_app_version()} ({get_git_short_commit()})")
        self._log(f"Repo: {self.repo_url}")
        if not has_venv():
            self._log("Virtual environment (.venv) not found — click Install to set up.")
        elif self.ssh_remote:
            self._log("Automatic update unavailable for SSH remote. Switch remote to HTTPS.")
        else:
            self.root.after(150, self._check_updates_on_startup)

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
            self.status_lbl.config(text=self.t("statusNeedsInstall"), fg="#9a5b13")
            return

        if self.remote_status == "checking":
            self.status_lbl.config(text=self.t("statusChecking"), fg="#6e6357")
        elif self.remote_status == "up_to_date":
            self.status_lbl.config(text=f"✓ {self.t('statusUpToDate')}", fg="#246c49")
        elif self.remote_status == "available":
            suffix = (
                f" ({self.remote_commits_behind})"
                if self.remote_commits_behind > 0
                else ""
            )
            self.status_lbl.config(
                text=f"⬆ {self.t('statusUpdateAvailable')}{suffix}", fg="#b45309"
            )
        elif self.remote_status == "updated":
            self.status_lbl.config(text=f"✓ {self.t('statusUpdateDone')}", fg="#246c49")
        elif self.remote_status == "ssh_disabled":
            self.status_lbl.config(text=self.t("statusSshDisabled"), fg="#9a5b13")
        elif self.remote_status == "check_failed":
            self.status_lbl.config(text=self.t("statusCheckFailed"), fg="#9a5b13")
        elif self.remote_status == "error":
            self.status_lbl.config(text=self.t("updateFailed"), fg="#b42318")
        else:
            self.status_lbl.config(text=self.t("statusReady"), fg="#734227")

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
                self._apply_idle_status(installed)

        # Show/hide SSH remote notice banner
        if installed and self.ssh_remote:
            self.ssh_notice_lbl.config(text=self.t("sshNotice"))
            if not self.ssh_notice_lbl.winfo_ismapped():
                self.ssh_notice_lbl.pack(
                    fill="x", pady=(0, 6), before=self.log_title_lbl
                )
        elif self.ssh_notice_lbl.winfo_ismapped():
            self.ssh_notice_lbl.pack_forget()

        # Action button switches between Install (when .venv missing) and Update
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
        elif self.ssh_remote:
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

        self.run_btn.config(
            state="disabled" if (is_busy or not installed) else "normal"
        )

    def _check_updates_on_startup(self) -> None:
        if self.busy_mode is not None or not has_venv() or self.ssh_remote:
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

                self.root.after(0, on_done)
            except Exception as exc:
                self._log(f"Startup update check skipped/failed: {exc}")

                def on_err() -> None:
                    if self.busy_mode is not None:
                        return
                    self.remote_status = "check_failed"
                    self._refresh_texts()

                self.root.after(0, on_err)

        threading.Thread(target=worker, daemon=True).start()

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
        if mode == "update" and self.ssh_remote:
            return
        self.busy_mode = mode
        self.status_lbl.config(
            text=self.t("statusInstalling" if mode == "install" else "statusUpdating"),
            fg="#9a5b13",
        )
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

            def finish() -> None:
                self.busy_mode = None
                if error_msg is not None:
                    self.remote_status = "error"
                    self._refresh_texts()
                    self.status_lbl.config(
                        text=self.t(
                            "installFailed" if mode == "install" else "updateFailed"
                        ),
                        fg="#b42318",
                    )
                    popup_title = self.t(
                        "popupInstallErrorTitle"
                        if mode == "install"
                        else "popupErrorTitle"
                    )
                    messagebox.showerror(popup_title, error_msg, parent=self.root)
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
