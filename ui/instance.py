"""Manage one instance: content, worlds, screenshots, configs, log, settings."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QIcon
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QHeaderView,
    QLineEdit,
    QListView,
    QListWidget,
    QPlainTextEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import content
import instance_manager
import mod_manager
from ui import checks
from ui.config_editor import ConfigEditor
from ui.widgets import button, confirm, human_size, label

KIND_TITLES = (("Mods", "mod"), ("Resource packs", "resourcepack"), ("Shaders", "shader"))


class InstanceDialog(QDialog):
    TABS = ("content", "worlds", "screenshots", "configs", "log", "settings")

    def __init__(self, window, profile: dict, tab: str = "content") -> None:
        super().__init__(window)
        self.window_ = window
        self.profile = profile
        self.directory = window.profile_dir(profile)
        self.items: list[content.Item] = []
        self.updates: dict[Path, content.Update] = {}
        self.setWindowTitle(f"{profile['name']} · NeoLauncher")
        self.resize(940, 640)
        layout = QVBoxLayout(self)
        layout.addWidget(label(f"{profile['game_version']} / {profile['loader']}".upper(), "eyebrow"))
        layout.addWidget(label(profile["name"], "h1"))
        self.tabs = QTabWidget()
        for name in self.TABS:
            self.tabs.addTab(getattr(self, f"_build_{name}")(), name.title())
        self.tabs.setCurrentIndex(self.TABS.index(tab))
        layout.addWidget(self.tabs, 1)

    # ── content ───────────────────────────────────────────────
    def _build_content(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        self.kind = QComboBox()
        for title, key in KIND_TITLES:
            self.kind.addItem(title, key)
        self.kind.currentIndexChanged.connect(lambda _i: self.fill_content())
        row.addWidget(self.kind)
        row.addStretch(1)
        row.addWidget(button("Add files", self.add_files))
        row.addWidget(button("Delete selected", self.delete_selected, "danger"))
        self.check_button = button("Check updates", self.check_updates)
        row.addWidget(self.check_button)
        self.update_button = button("Update all", self.update_all, "primary")
        row.addWidget(self.update_button)
        layout.addLayout(row)

        tools = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter installed files")
        self.filter.textChanged.connect(lambda _t: self._apply_filter())
        tools.addWidget(self.filter, 1)
        tools.addWidget(button("Change version", self.change_version))
        tools.addWidget(button("Check dependencies", self.check_dependencies))
        tools.addWidget(button("Get more", self.get_more))
        layout.addLayout(tools)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Name", "Size", "Update"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().resizeSection(2, 180)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemChanged.connect(self._toggled)
        layout.addWidget(self.table)
        self.content_note = label("", "muted")
        layout.addWidget(self.content_note)
        self.fill_content()
        return page

    def fill_content(self) -> None:
        kind = self.kind.currentData()
        self.items = content.list_items(self.directory, kind)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            name = QTableWidgetItem(item.title)
            name.setToolTip(item.path.name)
            name.setFlags(name.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            name.setCheckState(Qt.CheckState.Checked if item.enabled else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 1, QTableWidgetItem(human_size(item.size)))
            update = self.updates.get(item.path)
            self.table.setItem(row, 2, QTableWidgetItem(update.version_number if update else ""))
        self.table.blockSignals(False)
        self.content_note.setText(
            f"{len(self.items)} files. Untick to disable." if self.items
            else "Nothing here yet. Use “Add files” or the Browse page.")
        self.update_button.setEnabled(any(item.path in self.updates for item in self.items))
        self._apply_filter()

    def _apply_filter(self) -> None:
        needle = self.filter.text().strip().lower()
        for row, item in enumerate(self.items):
            self.table.setRowHidden(row, needle not in f"{item.title} {item.path.name}".lower())

    def check_dependencies(self) -> None:
        checks.check(self.window_, self.profile, after=self.fill_content)

    def get_more(self) -> None:
        self.window_.select(self.profile["id"])
        self.reject()
        if not self.isVisible():
            self.window_.show_page("browse")

    def change_version(self) -> None:
        row = self.table.currentRow()
        if row < 0 or row >= len(self.items) or not self.window_.require_stopped(self.profile):
            return
        item, kind = self.items[row], self.kind.currentData()
        if not item.project_id or item.project_id.startswith("cf-"):
            self.content_note.setText("Versions can be changed for files installed from Modrinth.")
            return
        self.content_note.setText("Loading versions…")
        game, loader = self.profile["game_version"], self.profile["loader"]

        def done(versions: list) -> None:
            if not self.isVisible():
                return
            names = [f"{v.get('version_number', '?')}  [{v.get('id')}]" for v in versions[:80]]
            self.fill_content()
            if not names:
                self.content_note.setText("No compatible versions.")
                return
            chosen, accepted = QInputDialog.getItem(self, item.title, "Version:", names, 0, False)
            if accepted and self.window_.require_stopped(self.profile):
                self._install_version(item, kind, versions[names.index(chosen)]["id"])

        self.window_.tasks.submit(
            lambda: mod_manager.fetch_project_versions(item.project_id, game, loader if kind == "mod" else None),
            done, self.window_.error)

    def _install_version(self, item, kind: str, version_id: str) -> None:
        directory, window, profile = self.directory, self.window_, self.profile

        def done(_path) -> None:
            self.updates.clear()
            self.fill_content()
            window.content_changed(directory)

        window.run_task(
            f"Changing version of {item.title}",
            lambda: mod_manager.install_mod(
                item.project_id, profile["game_version"], profile["loader"], directory, None, kind,
                title=item.title, version_id=version_id),
            done, profile["id"])

    def _toggled(self, cell: QTableWidgetItem) -> None:
        if cell.column() != 0 or not self.window_.require_stopped(self.profile):
            self.fill_content()
            return
        item = self.items[cell.row()]
        try:
            content.set_enabled(item, cell.checkState() == Qt.CheckState.Checked)
        except OSError as exc:
            self.window_.error(str(exc))
        self.updates.pop(item.path, None)
        self.fill_content()
        self.window_.content_changed(self.directory)

    def add_files(self) -> None:
        if not self.window_.require_stopped(self.profile):
            return
        kind = self.kind.currentData()
        pattern = "Mods (*.jar)" if kind == "mod" else "Packs (*.zip)"
        files, _ = QFileDialog.getOpenFileNames(self, "Add files", "", pattern)
        if not files:
            return
        try:
            target = content.directory(self.directory, kind)
            target.mkdir(parents=True, exist_ok=True)
            for source in map(Path, files):
                destination = target / source.name
                if destination.exists():
                    self.window_.log(f"Skipped {source.name}: already present.")
                    continue
                destination.write_bytes(source.read_bytes())
        except (OSError, RuntimeError) as exc:
            self.window_.error(str(exc))
        self.fill_content()
        self.window_.content_changed(self.directory)

    def delete_selected(self) -> None:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if not rows or not self.window_.require_stopped(self.profile):
            return
        if not confirm(self, "Delete", f"Delete {len(rows)} selected file(s)?"):
            return
        try:
            for row in rows:
                content.delete(self.directory, self.items[row])
        except (OSError, ValueError) as exc:
            self.window_.error(str(exc))
        self.fill_content()
        self.window_.content_changed(self.directory)

    def check_updates(self) -> None:
        kind = self.kind.currentData()
        self.check_button.setEnabled(False)
        self.content_note.setText("Asking Modrinth…")

        def done(updates: list) -> None:
            self.check_button.setEnabled(True)
            self.updates = {update.item.path: update for update in updates}
            self.fill_content()
            self.content_note.setText(f"{len(updates)} update(s) available." if updates else "Everything is up to date.")

        def failed(message: str) -> None:
            self.check_button.setEnabled(True)
            self.content_note.setText(f"Update check failed: {message}")

        self.window_.tasks.submit(
            lambda: content.find_updates(
                self.directory, kind, self.profile["game_version"], self.profile["loader"]),
            done, failed)

    def update_all(self) -> None:
        if not self.window_.require_stopped(self.profile):
            return
        kind = self.kind.currentData()
        updates = [self.updates[item.path] for item in self.items if item.path in self.updates]
        directory, window = self.directory, self.window_

        def operation():
            for update in updates:
                content.apply_update(
                    directory, kind, update,
                    lambda current, total, u=update: window.report_progress(f"Updating {u.item.title}", current, total))
            return len(updates)

        def done(count: int) -> None:
            window.log(f"Updated {count} file(s).")
            self.updates.clear()
            self.fill_content()
            window.content_changed(directory)

        window.run_task("Updating content", operation, done, self.profile["id"])

    # ── worlds ────────────────────────────────────────────────
    def _build_worlds(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.worlds = QListWidget()
        layout.addWidget(self.worlds)
        row = QHBoxLayout()
        row.addWidget(button("Back up", self.backup_world, "primary"))
        row.addWidget(button("Open saves folder", lambda: self.window_.open_folder(self.directory / "saves")))
        row.addStretch(1)
        row.addWidget(button("Delete world", self.delete_world, "danger"))
        layout.addLayout(row)
        self.fill_worlds()
        return page

    def fill_worlds(self) -> None:
        self.world_paths = instance_manager.list_worlds(self.window_.game_dir, self.profile)
        self.worlds.clear()
        self.worlds.addItems([path.name for path in self.world_paths])

    def backup_world(self) -> None:
        row = self.worlds.currentRow()
        if row < 0 or not self.window_.require_stopped(self.profile):
            return
        root, world = self.window_.game_dir, self.world_paths[row]
        self.window_.run_task(
            "Backing up world", lambda: instance_manager.backup_world(root, self.profile, world),
            lambda path: self.window_.log(f"World saved to {path}"), self.profile["id"])

    def delete_world(self) -> None:
        row = self.worlds.currentRow()
        if row < 0 or not self.window_.require_stopped(self.profile):
            return
        world = self.world_paths[row]
        if confirm(self, "Delete world", f"Permanently delete “{world.name}”?"):
            root = self.window_.game_dir
            self.window_.run_task(
                "Deleting world", lambda: instance_manager.delete_world(root, self.profile, world),
                lambda _result: self.fill_worlds(), self.profile["id"])

    # ── screenshots ───────────────────────────────────────────
    def _build_screenshots(self) -> QWidget:
        gallery = QListWidget()
        gallery.setViewMode(QListView.ViewMode.IconMode)
        gallery.setResizeMode(QListView.ResizeMode.Adjust)
        gallery.setMovement(QListView.Movement.Static)
        gallery.setIconSize(QSize(200, 112))
        folder = self.directory / "screenshots"
        files = sorted(folder.glob("*.png"), reverse=True)[:60] if folder.is_dir() else []
        for path in files:
            gallery.addItem(path.name)
            gallery.item(gallery.count() - 1).setIcon(QIcon(str(path)))  # decoded lazily by Qt
        gallery.itemDoubleClicked.connect(
            lambda item: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder / item.text()))))
        return gallery

    # ── configs ───────────────────────────────────────────────
    def _build_configs(self) -> QWidget:
        self.configs = ConfigEditor(self.window_, self.directory)
        return self.configs

    def reject(self) -> None:
        if self.configs.confirm_discard():
            super().reject()

    def closeEvent(self, event) -> None:
        if self.configs.confirm_discard():
            event.accept()
        else:
            event.ignore()

    # ── log ───────────────────────────────────────────────────
    def _build_log(self) -> QWidget:
        view = QPlainTextEdit()
        view.setReadOnly(True)
        path = self.directory / "logs" / "neolauncher-game.log"
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as source:
                source.seek(max(0, path.stat().st_size - 200_000))
                view.setPlainText(source.read().decode("utf-8", "replace"))
        else:
            view.setPlainText("The game has not been launched yet.")
        return view

    # ── settings ──────────────────────────────────────────────
    def _build_settings(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        config = self.window_.config

        def number(value, maximum: int, suffix: str = "") -> QSpinBox:
            box = QSpinBox()
            box.setRange(0, maximum)
            box.setSpecialValueText("Use global")
            box.setSuffix(suffix)
            box.setValue(int(value or 0))
            return box

        self.ram = number(self.profile.get("ram_gb"), 32, " GB")
        self.width_box = number(self.profile.get("window_width"), 7680)
        self.height_box = number(self.profile.get("window_height"), 4320)
        self.java = QLineEdit(str(self.profile.get("java_path") or ""))
        self.java.setPlaceholderText("Automatic (matches the Minecraft version)")
        self.jvm = QLineEdit(str(self.profile.get("jvm_args") or ""))
        self.jvm.setPlaceholderText(f"Global preset: {config.get('jvm_preset')}")
        form.addRow("RAM", self.ram)
        form.addRow("Window width", self.width_box)
        form.addRow("Window height", self.height_box)
        form.addRow("Java executable", self.java)
        form.addRow("JVM arguments", self.jvm)
        form.addRow(button("Save settings", self.save_settings, "primary"))
        return page

    def save_settings(self) -> None:
        fields = {
            "ram_gb": self.ram.value() or None,
            "window_width": self.width_box.value() or None,
            "window_height": self.height_box.value() or None,
            "java_path": self.java.text().strip(),
            "jvm_args": self.jvm.text().strip(),
        }
        try:
            instance_manager.update_settings(self.window_.game_dir, self.profile["id"], **fields)
        except (OSError, RuntimeError) as exc:
            self.window_.error(str(exc))
            return
        self.profile.update(fields)
        self.window_.status("Instance settings saved")
