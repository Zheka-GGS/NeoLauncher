"""Main window: navigation, shared state, background tasks and running games."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import requests
from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIcon
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import achievements
import app_config
import audio_manager
import content
import crash_analyzer
import game_manager
import instance_manager
import launcher_core
import paths
import tasks
from ui import APP_VERSION, GITHUB_REPO
from ui.account import AccountPage
from ui.achievements_page import AchievementsPage
from ui import checks
from ui.browse import BrowsePage
from ui.library import LibraryPage
from ui.settings import SettingsPage
from ui.widgets import button, label

logger = logging.getLogger("ui")

CONFIG_FILE = paths.writable_dir() / "config.json"
PAGES = ("library", "browse", "account", "settings", "achievements", "log")


def _version_tuple(text: str) -> tuple[int, ...]:
    return tuple(int(part) if part.isdigit() else 0 for part in text.lstrip("v").split("."))


class MainWindow(QMainWindow):
    profiles_changed = pyqtSignal()
    games_changed = pyqtSignal()
    progress = pyqtSignal(str, int, int)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("NeoLauncher")
        self.setWindowIcon(QIcon(str(paths.app_dir() / "icons" / "program_icon" / "sga_n.png")))
        self.resize(1280, 800)
        self.setMinimumSize(1040, 660)

        self.config = app_config.Config(CONFIG_FILE)
        self.achievements = achievements.AchievementEngine(self.config.data, self.config.save)
        self.tasks = tasks.TaskRunner(self)
        self.images = tasks.TaskRunner(self)
        self.games = game_manager.GameManager()
        self.audio = audio_manager.AudioManager()
        self.audio.music_enabled = bool(self.config.get("background_music", True))
        self.audio.sfx_enabled = bool(self.config.get("easter_egg_sound", True))
        self.profiles: list[dict] = []
        self.selected_id = str(self.config.get("selected_profile", ""))
        self.busy_label = ""
        self.busy_instance = ""  # instance the running task changes, "*" for all
        self.preparing: set[str] = set()
        self._running: dict[str, dict] = {}
        self._versions: dict[str, list[str]] = {}
        self._last_progress = (0.0, "")

        self._build()
        self.progress.connect(self._show_progress)
        self._game_timer = QTimer(self)
        self._game_timer.timeout.connect(self.poll_games)
        self._game_timer.start(200)

        self.reload()
        self.show_page("library")
        self.track("launches")
        self.announce(self.achievements.touch_day())
        if self.config.warning:
            self.log(self.config.warning)
        QTimer.singleShot(200, self.pages["settings"].check_updates)
        QTimer.singleShot(600, self.audio.start_background)

    # ── layout ────────────────────────────────────────────────
    def _build(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(central)

        header = QFrame()
        header.setObjectName("header")
        bar = QHBoxLayout(header)
        bar.setContentsMargins(24, 0, 24, 0)
        bar.setSpacing(2)
        bar.addWidget(label("NEOLAUNCHER", "brand"))
        bar.addSpacing(28)
        self.nav = QButtonGroup(self)
        self.nav_buttons = {}
        for name in PAGES:
            tab = button(name.upper(), lambda n=name: self.show_page(n), "nav")
            tab.setCheckable(True)
            self.nav.addButton(tab)
            self.nav_buttons[name] = tab
            bar.addWidget(tab)
        bar.addStretch(1)
        self.player_label = label("", "muted")
        bar.addWidget(self.player_label)
        root.addWidget(header)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)

        self.pages = {
            "library": LibraryPage(self),
            "browse": BrowsePage(self),
            "account": AccountPage(self),
            "settings": SettingsPage(self),
            "achievements": AchievementsPage(self),
        }
        log_page = QWidget()
        log_layout = QVBoxLayout(log_page)
        log_layout.setContentsMargins(24, 20, 24, 20)
        log_layout.addWidget(label("LIVE OUTPUT", "eyebrow"))
        log_layout.addWidget(self.log_view)
        self.pages["log"] = log_page

        self.stack = QStackedWidget()
        for name in PAGES:
            self.stack.addWidget(self.pages[name])
        root.addWidget(self.stack, 1)

        footer = QFrame()
        footer.setObjectName("footer")
        strip = QHBoxLayout(footer)
        strip.setContentsMargins(24, 8, 24, 8)
        self.status_label = label("Ready", "mono")
        strip.addWidget(self.status_label)
        strip.addStretch(1)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedSize(320, 6)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 100)
        strip.addWidget(self.progress_bar)
        strip.addSpacing(16)
        strip.addWidget(label(f"v{APP_VERSION}", "mono"))
        root.addWidget(footer)
        self.update_player()

    def show_page(self, name: str) -> None:
        changed = self.stack.currentWidget() is not self.pages[name]
        self.stack.setCurrentWidget(self.pages[name])
        self.nav_buttons[name].setChecked(True)
        if changed:
            self.audio.play_teleport()
        refresh = getattr(self.pages[name], "refresh", None)
        if refresh:
            refresh()

    def update_player(self) -> None:
        self.player_label.setText(f"{self.config.get('username', 'Player')}  ·  offline")

    # ── state ─────────────────────────────────────────────────
    @property
    def game_dir(self) -> Path:
        return self.config.game_dir

    def reload(self, select: str = "") -> None:
        try:
            self.profiles = instance_manager.list_profiles(self.game_dir)
        except Exception as exc:
            logger.error("Failed to list instances", exc_info=True)
            self.log(f"ERROR: {exc}")
            self.profiles = []
        wanted = select or self.selected_id
        ids = [p["id"] for p in self.profiles]
        self.selected_id = wanted if wanted in ids else (ids[0] if ids else "")
        self.config.set(selected_profile=self.selected_id)
        self.profiles_changed.emit()

    def profile(self, profile_id: str | None = None) -> dict | None:
        wanted = self.selected_id if profile_id is None else profile_id
        return next((p for p in self.profiles if p["id"] == wanted), None)

    def select(self, profile_id: str) -> None:
        if profile_id != self.selected_id:
            self.selected_id = profile_id
            self.config.set(selected_profile=profile_id)

    def profile_dir(self, profile: dict) -> Path:
        return instance_manager.profile_directory(self.game_dir, profile)

    def open_folder(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def with_versions(self, version_type: str, callback) -> None:
        """Version list from Mojang, cached per type."""
        if version_type in self._versions:
            callback(self._versions[version_type])
            return

        def done(versions: list[str]) -> None:
            self._versions[version_type] = versions
            callback(versions)

        def failed(message: str) -> None:
            self.log(f"Could not load versions: {message}")
            callback([])

        self.tasks.submit(lambda: launcher_core.available_versions(version_type), done, failed)

    # ── feedback ──────────────────────────────────────────────
    def log(self, message: str) -> None:
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {message}")

    def status(self, text: str) -> None:
        self.status_label.setText(text[:110])

    def report_progress(self, status: str, current: int, total: int) -> None:
        """Thread-safe and throttled: downloads call this for every chunk."""
        now = time.monotonic()
        last_time, last_status = self._last_progress
        if status == last_status and current < total and now - last_time < 0.1:
            return
        self._last_progress = (now, status)
        self.progress.emit(status, current, total)

    def _show_progress(self, status: str, current: int, total: int) -> None:
        self.status(status)
        if total > 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(int(min(100, max(0, current * 100 / total))))

    def error(self, message: str) -> None:
        logger.error("%s", message)
        self.log(f"ERROR: {message}")
        self.status("Error: see the log")
        QMessageBox.critical(self, "NeoLauncher", message)

    # ── tasks ─────────────────────────────────────────────────
    def run_task(self, title: str, operation, done=None, instance: str = "") -> bool:
        """One file-changing task at a time; searches and other games are not blocked."""
        if self.busy_label:
            QMessageBox.information(self, "NeoLauncher", f"Wait for '{self.busy_label}' to finish.")
            return False
        # Checked again here: a game may have started while a dialog was open.
        if self.is_active(instance) or (instance == "*" and (self.preparing or self.games.running())):
            QMessageBox.information(self, "NeoLauncher", "Stop the game first.")
            return False
        self.busy_instance = instance
        self.busy_label = title
        self.status(title)
        self.progress_bar.setRange(0, 0)

        def finish() -> None:
            self.busy_label = self.busy_instance = ""
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.status("Ready")

        def succeeded(result) -> None:
            finish()
            if done:
                done(result)

        def failed(message: str) -> None:
            finish()
            self.error(message)

        self.tasks.submit(operation, succeeded, failed)
        return True

    # ── achievements ──────────────────────────────────────────
    def track(self, key: str, amount: int = 1) -> None:
        self.announce(self.achievements.track(key, amount))

    def track_distinct(self, key: str, seen_key: str, value: str) -> None:
        self.announce(self.achievements.track_distinct(key, seen_key, value))

    def announce(self, unlocked: list[dict]) -> None:
        for item in unlocked:
            self.log(f"Achievement unlocked: {item['title']}")
            self.status(f"Achievement unlocked: {item['title']}")

    def content_changed(self, instance_dir: Path) -> None:
        enabled = sum(1 for item in content.list_items(instance_dir, "mod") if item.enabled)
        self.announce(self.achievements.set_max("mods_enabled_max", enabled))
        self.reload()

    # ── games ─────────────────────────────────────────────────
    def is_active(self, profile_id: str) -> bool:
        return profile_id in self.preparing or self.games.is_running(profile_id)

    def is_busy(self, profile_id: str) -> bool:
        return self.busy_instance in (profile_id, "*")

    def require_stopped(self, profile: dict) -> bool:
        """True when nothing is running in or writing to this instance."""
        if self.is_active(profile["id"]):
            QMessageBox.information(self, "NeoLauncher", "Stop the game first.")
            return False
        if self.is_busy(profile["id"]):
            QMessageBox.information(self, "NeoLauncher", f"Wait for '{self.busy_label}' to finish.")
            return False
        return True

    def toggle_game(self, profile: dict, checked: bool = False) -> None:
        key = profile["id"]
        if self.games.is_running(key):
            self.games.stop(key)
            self.log(f"Stopping {profile['name']}…")
            return
        if key in self.preparing:
            return
        if self.is_busy(key):
            QMessageBox.information(self, "NeoLauncher", f"Wait for '{self.busy_label}' to finish.")
            return
        if profile.get("runtime_missing"):
            self.error("This instance's Minecraft version is not installed. Use Reinstall.")
            return
        if not checked and profile["loader"] != "Vanilla" and self.config.get("check_mods_before_launch", True):
            checks.before_launch(self, profile)
            return
        root = self.game_dir
        config = self.config
        username = str(config.get("username", ""))
        ram = int(profile.get("ram_gb") or config["ram_gb"])
        width = int(profile.get("window_width") or config["window_width"])
        height = int(profile.get("window_height") or config["window_height"])
        jvm_args = str(profile.get("jvm_args") or "") or config.jvm_args()
        instance_java = str(profile.get("java_path") or "")
        global_java = str(config.get("java_path", ""))
        backup = bool(config.get("auto_backup_saves", True))

        def prepare():
            if backup:
                try:
                    instance_manager.backup_saves(root, profile)
                except OSError as exc:
                    logger.warning("Automatic backup failed: %s", exc)
            java = launcher_core.resolve_java(
                root, profile["version"], instance_java, global_java, self.report_progress)
            command = launcher_core.build_command(
                profile["version"], root, username, ram, instance_id=profile["instance_key"],
                java_path=java, width=width, height=height, jvm_args=jvm_args,
            )
            return command, instance_manager.profile_directory(root, profile)

        def start(result) -> None:
            command, directory = result
            self.preparing.discard(key)
            try:
                self.games.start(key, command, directory)
            except (OSError, RuntimeError) as exc:
                self.error(str(exc))
            else:
                self._running[key] = profile
                self.audio.pause_music()
                self.log(f"Launched {profile['name']}.")
                self.status(f"Playing {profile['name']}")
                self.progress_bar.setValue(0)
            self.games_changed.emit()

        def failed(message: str) -> None:
            self.preparing.discard(key)
            self.games_changed.emit()
            self.error(message)

        self.preparing.add(key)
        self.status(f"Preparing {profile['name']}…")
        self.games_changed.emit()
        self.tasks.submit(prepare, start, failed)

    def poll_games(self) -> None:
        lines, exits = self.games.poll()
        if lines:
            self.log_view.appendPlainText("\n".join(lines[-500:]))
        for item in exits:
            self._game_exited(item)

    def _game_exited(self, item: game_manager.Exit) -> None:
        profile = self._running.pop(item.key, None)
        self.log(f"Minecraft exited (code {item.return_code}).")
        self.status("Ready")
        if not self.games.running():
            self.audio.resume_music()
        self.games_changed.emit()
        self.track("game_launches")
        if item.duration > 0:
            stats = self.config.data.setdefault("stats", {})
            stats["play_time_seconds"] = int(stats.get("play_time_seconds", 0)) + item.duration
            self.config.save()
            self.announce(self.achievements.evaluate())
        if item.return_code == 0 or item.stopped_by_user or not profile:
            return
        self.track("game_crashes")
        directory = self.profile_dir(profile)
        since = time.time() - item.duration - 5
        self.tasks.submit(
            lambda: crash_analyzer.analyze(directory, since),
            lambda report: self._show_crash(directory, report),
            self.log,
        )

    def _show_crash(self, directory: Path, report: dict) -> None:
        mod = report.get("mod")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(report.get("title", "Game crashed"))
        box.setText(report.get("hint", "") + (f"\n\nSuspected mod: {mod}" if mod else ""))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.addButton(QMessageBox.StandardButton.Ok)
        matches = [
            item for item in content.list_items(directory, "mod")
            if mod and item.enabled and mod.lower() in item.path.name.lower()
        ]
        disable = box.addButton("Disable suspected mod", QMessageBox.ButtonRole.ActionRole) if matches else None
        folder = box.addButton("Open folder", QMessageBox.ButtonRole.ActionRole)
        box.exec()
        if disable is not None and box.clickedButton() is disable:
            for item in matches:
                content.set_enabled(item, False)
                self.log(f"Disabled mod: {item.path.name}")
            self.reload()
        elif box.clickedButton() is folder:
            self.open_folder(directory)

    # ── updates ───────────────────────────────────────────────
    def check_release(self, done, failed) -> None:
        def fetch():
            response = requests.get(
                f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
                headers={"User-Agent": "NeoLauncher"}, timeout=15,
            )
            if response.status_code != 200:
                return None
            data = response.json()
            if _version_tuple(str(data.get("tag_name", ""))) > _version_tuple(APP_VERSION):
                return data
            return None

        self.track("update_checks")
        self.tasks.submit(fetch, done, failed)

    def closeEvent(self, event) -> None:
        self._game_timer.stop()  # running games keep going on their own
        self.audio.stop()
        self.tasks.shutdown()
        self.images.shutdown()
        event.accept()
