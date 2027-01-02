"""Global settings: game, Java, launcher, updates and maintenance."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import app_config
import instance_manager
import java_install
import paths
from ui import APP_VERSION, GITHUB_REPO
from ui.widgets import button, confirm, human_size, label, left


class SettingsPage(QWidget):
    def __init__(self, window) -> None:
        super().__init__()
        self.window_ = window
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.addWidget(label("SETTINGS", "h1"))
        self.tabs = QTabWidget()
        for title, build in (("Game", self._game), ("Java", self._java), ("Launcher", self._launcher),
                             ("Updates", self._updates), ("Storage", self._storage)):
            self.tabs.addTab(build(), title)
        self.tabs.currentChanged.connect(lambda _i: self.refresh())
        root.addWidget(self.tabs, 1)

    @staticmethod
    def _page() -> tuple[QWidget, QFormLayout]:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(4, 20, 4, 4)
        form.setVerticalSpacing(14)
        return page, form

    def _game(self) -> QWidget:
        page, form = self._page()
        config = self.window_.config
        folder = QHBoxLayout()
        self.game_dir = QLineEdit(str(config.game_dir))
        folder.addWidget(self.game_dir, 1)
        folder.addWidget(button("Browse…", self.pick_game_dir))
        form.addRow("Game folder", folder)
        ram = QHBoxLayout()
        self.ram = QSlider(Qt.Orientation.Horizontal)
        self.ram.setRange(2, 32)
        self.ram.setValue(config["ram_gb"])
        self.ram_label = label(f"{config['ram_gb']} GB", "mono")
        self.ram_label.setMinimumWidth(52)
        self.ram_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.ram.valueChanged.connect(lambda v: self.ram_label.setText(f"{v} GB"))
        ram.addWidget(self.ram, 1)
        ram.addWidget(self.ram_label)
        form.addRow("Memory (RAM)", ram)
        size = QHBoxLayout()
        self.win_w, self.win_h = QSpinBox(), QSpinBox()
        for box, low, high, key in ((self.win_w, 320, 7680, "window_width"),
                                    (self.win_h, 240, 4320, "window_height")):
            box.setRange(low, high)
            box.setValue(config[key])
            box.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            box.setFixedWidth(100)
            size.addWidget(box)
        size.addStretch(1)
        form.addRow("Game window", size)
        self.preset = QComboBox()
        self.preset.addItems(list(app_config.JVM_PRESETS))
        self.preset.setCurrentText(str(config.get("jvm_preset")))
        form.addRow("JVM preset", self.preset)
        self.backup = QCheckBox("Back up worlds before launch (only when they changed)")
        self.backup.setChecked(bool(config.get("auto_backup_saves")))
        form.addRow("", self.backup)
        self.check_mods = QCheckBox("Check for missing mod dependencies before launch")
        self.check_mods.setChecked(bool(config.get("check_mods_before_launch", True)))
        form.addRow("", self.check_mods)
        form.addRow("", left(button("Save", self.save_game, "primary")))
        return page

    def pick_game_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Game folder", self.game_dir.text())
        if folder:
            self.game_dir.setText(folder)

    def save_game(self) -> None:
        folder = self.game_dir.text().strip()
        if not folder or self.window_.games.running():
            self.window_.error("Set a game folder and stop running games before saving.")
            return
        self.window_.config.set(
            game_dir=folder, ram_gb=self.ram.value(), window_width=self.win_w.value(),
            window_height=self.win_h.value(), jvm_preset=self.preset.currentText(),
            auto_backup_saves=self.backup.isChecked(),
            check_mods_before_launch=self.check_mods.isChecked())
        self.window_.reload()
        self.window_.status("Settings saved")

    def _java(self) -> QWidget:
        page, form = self._page()
        self.java_status = label("", "mono", True)
        form.addRow("Detected", self.java_status)
        form.addRow("", label("Each instance automatically uses the Java that its Minecraft version needs. "
                              "The path below is only a fallback.", "muted", True))
        row = QHBoxLayout()
        self.java_path = QLineEdit(str(self.window_.config.get("java_path", "")))
        row.addWidget(self.java_path, 1)
        row.addWidget(button("Browse…", self.pick_java))
        row.addWidget(button("Save", self.save_java, "primary"))
        form.addRow("Fallback Java", row)
        downloads = QHBoxLayout()
        for version in java_install.VERSIONS:
            downloads.addWidget(button(f"Java {version}", lambda v=version: self.download_java(v)))
        downloads.addStretch(1)
        form.addRow("Download JDK", downloads)
        return page

    def pick_java(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(self, "Java executable")
        if selected:
            self.java_path.setText(selected)

    def save_java(self) -> None:
        self.window_.config.set(java_path=self.java_path.text().strip())
        self.refresh()

    def download_java(self, version: str) -> None:
        window = self.window_
        root = window.game_dir

        def done(path: Path) -> None:
            window.config.set(java_path=str(path))
            self.java_path.setText(str(path))
            window.track_distinct("java_versions", "java_seen", version)
            window.log(f"Java {version} installed: {path}")
            self.refresh()

        window.run_task(
            f"Downloading Java {version}",
            lambda: java_install.install_java(version, root, window.report_progress), done)

    def _launcher(self) -> QWidget:
        page, form = self._page()
        config = self.window_.config
        self.music = QCheckBox("Background music")
        self.music.setChecked(bool(config.get("background_music")))
        self.music.toggled.connect(self.set_music)
        self.sfx = QCheckBox("Sound when switching pages")
        self.sfx.setChecked(bool(config.get("easter_egg_sound")))
        self.sfx.toggled.connect(self.set_sfx)
        form.addRow("", self.music)
        form.addRow("", self.sfx)
        row = QHBoxLayout()
        self.cf_key = QLineEdit(str(config.get("curseforge_api_key", "")))
        self.cf_key.setEchoMode(QLineEdit.EchoMode.Password)
        row.addWidget(self.cf_key, 1)
        row.addWidget(button("Save", lambda: config.set(curseforge_api_key=self.cf_key.text().strip()), "primary"))
        form.addRow("CurseForge API key", row)
        return page

    def set_music(self, on: bool) -> None:
        self.window_.config.set(background_music=on)
        audio = self.window_.audio
        audio.music_enabled = on
        if on:
            audio.stop()
            audio.start_background()
        else:
            audio.pause_music()

    def set_sfx(self, on: bool) -> None:
        self.window_.config.set(easter_egg_sound=on)
        self.window_.audio.sfx_enabled = on

    def _updates(self) -> QWidget:
        page, form = self._page()
        self.update_status = label(f"Installed version {APP_VERSION}", "h2")
        form.addRow(self.update_status)
        row = QHBoxLayout()
        row.addWidget(button("Check for updates", self.check_updates, "primary"))
        row.addWidget(button("Open releases page", lambda: QDesktopServices.openUrl(
            QUrl(f"https://github.com/{GITHUB_REPO}/releases"))))
        row.addStretch(1)
        form.addRow(row)
        self.changelog = QPlainTextEdit()
        self.changelog.setReadOnly(True)
        form.addRow(self.changelog)
        return page

    def check_updates(self) -> None:
        self.update_status.setText("Checking…")

        def done(release) -> None:
            if release:
                self.update_status.setText(f"Update available: {release.get('tag_name')}")
                self.changelog.setPlainText(str(release.get("body") or "")[:4000])
                self.window_.status("A launcher update is available (Settings › Updates)")
            else:
                self.update_status.setText(f"You have the latest version ({APP_VERSION})")

        self.window_.check_release(done, lambda message: self.update_status.setText(f"Check failed: {message}"))

    def _storage(self) -> QWidget:
        page, form = self._page()
        self.storage_label = label("", "mono", True)
        form.addRow("Usage", self.storage_label)
        row = QHBoxLayout()
        row.addWidget(button("Clear download cache", self.clear_cache))
        row.addWidget(button("Clean logs, crash reports, screenshots", self.clear_temp))
        row.addStretch(1)
        form.addRow("Cleanup", row)
        danger = QHBoxLayout()
        danger.addWidget(button("Uninstall NeoLauncher", self.uninstall, "danger"))
        danger.addStretch(1)
        form.addRow("Danger zone", danger)
        return page

    def measure_storage(self) -> None:
        root = self.window_.game_dir
        self.storage_label.setText("Calculating…")

        def operation():
            info = instance_manager.get_storage_info(root)
            junk = instance_manager.junk_size(root)
            try:
                free = shutil.disk_usage(info["game_dir"]).free
            except OSError:
                free = 0
            return info, junk, free

        def done(result) -> None:
            info, junk, free = result
            self.storage_label.setText(
                f"Game folder {human_size(info['game_dir_size'])}  ·  junk {human_size(junk['total'])}  ·  "
                f"{info['profiles_count']} instances  ·  {human_size(free)} free")

        self.window_.images.submit(operation, done, self.storage_label.setText)

    def clear_cache(self) -> None:
        root = self.window_.game_dir
        self.window_.run_task(
            "Clearing cache", lambda: instance_manager.clean_download_cache(root), self._cleaned)

    def clear_temp(self) -> None:
        if self.window_.games.running():
            self.window_.error("Stop running games first.")
            return
        if confirm(self, "Clean", "Delete logs, crash reports and SCREENSHOTS of all instances?"):
            root = self.window_.game_dir
            self.window_.run_task(
                "Cleaning", lambda: instance_manager.clean_all_instance_temp(root), self._cleaned, "*")

    def _cleaned(self, freed: int) -> None:
        self.window_.log(f"Freed {human_size(freed)}.")
        self.measure_storage()

    def uninstall(self) -> None:
        if self.window_.games.running():
            self.window_.error("Stop running games first.")
            return
        if not confirm(self, "Uninstall NeoLauncher",
                       "All NeoLauncher instances (mods, worlds), their backups and the launcher will be deleted.\n"
                       "Other files in the game folder are kept. Continue?"):
            return
        root = self.window_.game_dir

        def done(_result) -> None:
            if paths.is_frozen():
                subprocess.Popen(
                    f'timeout /t 3 >nul & del /f /q "{sys.executable}"', shell=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.window_.close()

        def operation():
            instance_manager.remove_launcher_data(root)
            for name in ("config.json", "neolauncher.log"):
                try:
                    (paths.writable_dir() / name).unlink(missing_ok=True)
                except OSError:
                    pass

        self.window_.run_task("Uninstalling", operation, done, "*")

    def refresh(self) -> None:
        current = self.tabs.tabText(self.tabs.currentIndex())
        if current == "Java":
            path = str(self.window_.config.get("java_path", ""))
            found = path if path and Path(path).is_file() else shutil.which("java")
            self.java_status.setText(found or "No system Java found (automatic runtimes still work).")
        elif current == "Storage":
            self.measure_storage()
