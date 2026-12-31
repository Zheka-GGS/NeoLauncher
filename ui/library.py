"""Library: instance tiles on the left, the selected instance on the right."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

import app_config
import instance_manager
import launcher_core
import mod_manager
import modpack_manager
from ui import style
from ui.instance import InstanceDialog
from ui.widgets import ID_ROLE, InstanceTile, button, confirm, label, panel

VERSION_TYPES = (("Releases", "release"), ("Snapshots", "snapshot"), ("Old beta", "old_beta"),
                 ("Old alpha", "old_alpha"), ("Everything", "all"))


class NewInstanceDialog(QDialog):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window_ = window
        self.setWindowTitle("New instance")
        self.resize(480, 620)
        layout = QVBoxLayout(self)
        layout.addWidget(label("NEW INSTANCE", "eyebrow"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("Name (optional)")
        layout.addWidget(self.name)

        row = QHBoxLayout()
        self.kind = QComboBox()
        for title, key in VERSION_TYPES:
            self.kind.addItem(title, key)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter versions")
        row.addWidget(self.kind)
        row.addWidget(self.filter, 1)
        layout.addLayout(row)
        self.versions = QListWidget()
        self.versions.setUniformItemSizes(True)
        layout.addWidget(self.versions, 1)

        form = QFormLayout()
        self.loader = QComboBox()
        self.loader.addItems(app_config.LOADERS)
        self.build = QComboBox()
        self.optimize = QCheckBox("Add performance mods (Sodium / Lithium / Embeddium)")
        form.addRow("Mod loader", self.loader)
        form.addRow("Loader version", self.build)
        form.addRow(self.optimize)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.create = buttons.addButton("Create", QDialogButtonBox.ButtonRole.AcceptRole)
        self.create.setObjectName("primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._all: list[str] = []
        self._build_request = 0
        self.kind.currentIndexChanged.connect(lambda _i: self._load())
        self.filter.textChanged.connect(lambda _t: self._fill())
        self.loader.currentIndexChanged.connect(lambda _i: self._load_builds())
        self.versions.currentTextChanged.connect(lambda _t: self._load_builds())
        self._load()

    def _load(self) -> None:
        kind = self.kind.currentData()
        self._all = []
        self._fill()

        def done(versions: list[str]) -> None:
            if kind == self.kind.currentData():
                self._all = versions
                self._fill()

        self.window_.with_versions(kind, done)

    def _fill(self) -> None:
        needle = self.filter.text().strip().lower()
        self.versions.clear()
        self.versions.addItems([v for v in self._all if needle in v.lower()])
        self.versions.setCurrentRow(0)
        self.create.setEnabled(self.versions.count() > 0)

    def _load_builds(self) -> None:
        self._build_request += 1
        request = self._build_request
        self.build.clear()
        self.build.addItem("Latest", None)
        loader, version = self.loader.currentText(), self.version()
        self.build.setEnabled(loader != "Vanilla")
        if loader == "Vanilla" or not version:
            return

        def done(builds: list[str]) -> None:
            if request == self._build_request:
                for item in builds[:60]:
                    self.build.addItem(item, item)

        self.window_.tasks.submit(
            lambda: launcher_core.loader_versions(loader, version), done, self.window_.log)

    def version(self) -> str:
        item = self.versions.currentItem()
        return item.text() if item else ""


class LibraryPage(QWidget):
    def __init__(self, window) -> None:
        super().__init__()
        self.window_ = window
        root = QHBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(20)

        left = QVBoxLayout()
        toolbar = QHBoxLayout()
        toolbar.addWidget(label("LIBRARY", "h1"))
        toolbar.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find an instance")
        self.search.setFixedWidth(220)
        self.search.textChanged.connect(lambda _t: self.fill())
        toolbar.addWidget(self.search)
        toolbar.addWidget(button("Import .mrpack", self.import_pack))
        toolbar.addWidget(button("+ New instance", self.new_instance, "primary"))
        left.addLayout(toolbar)

        self.grid = QListWidget()
        self.grid.setObjectName("grid")
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setSpacing(6)
        self.grid.setUniformItemSizes(True)
        self.grid.setMouseTracking(True)
        self.grid.setItemDelegate(InstanceTile(window.profile, window.games.is_running, self.grid))
        self.grid.currentItemChanged.connect(self._picked)
        self.grid.itemDoubleClicked.connect(lambda _item: self.play())
        left.addWidget(self.grid, 1)
        self.empty = label("No instances yet. Press “+ New instance” to create your first one.", "muted", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.empty, 1)
        root.addLayout(left, 1)

        self.side = panel()
        self.side.setFixedWidth(320)
        side = QVBoxLayout(self.side)
        side.setContentsMargins(20, 20, 20, 20)
        self.block = label("")
        self.block.setFixedHeight(120)
        self.block.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side.addWidget(self.block)
        self.title = label("", "h2", True)
        side.addWidget(self.title)
        self.meta = label("", "mono", True)
        side.addWidget(self.meta)
        side.addSpacing(12)
        self.play_button = button("PLAY", self.play, "play")
        glow = QGraphicsDropShadowEffect(self.play_button)
        glow.setBlurRadius(32)
        glow.setOffset(0, 0)
        glow.setColor(QColor(style.CYAN))
        self.play_button.setGraphicsEffect(glow)
        side.addWidget(self.play_button)
        side.addSpacing(16)

        actions = QGridLayout()
        entries = (
            ("Manage", lambda: self.manage("content")), ("Settings", lambda: self.manage("settings")),
            ("Get content", self.browse), ("Open folder", self.folder),
            ("Rename", self.rename), ("Duplicate", self.duplicate),
            ("Export", self.export), ("Import files", self.import_files),
            ("Reinstall", self.reinstall), ("Delete", self.delete),
        )
        self.actions = []
        for index, (text, slot) in enumerate(entries):
            widget = button(text, slot, "danger" if text == "Delete" else "")
            actions.addWidget(widget, index // 2, index % 2)
            self.actions.append(widget)
        side.addLayout(actions)
        side.addStretch(1)
        root.addWidget(self.side)

        window.profiles_changed.connect(self.fill)
        window.games_changed.connect(self.show_selected)

    # ── list ──────────────────────────────────────────────────
    def fill(self) -> None:
        needle = self.search.text().strip().lower()
        self.grid.blockSignals(True)
        self.grid.clear()
        for profile in self.window_.profiles:
            if needle not in f"{profile['name']} {profile['game_version']} {profile['loader']}".lower():
                continue
            item = QListWidgetItem()
            item.setData(ID_ROLE, profile["id"])
            item.setSizeHint(QSize(InstanceTile.SIZE))
            item.setToolTip(profile["name"])
            self.grid.addItem(item)
            if profile["id"] == self.window_.selected_id:
                self.grid.setCurrentItem(item)
        self.grid.blockSignals(False)
        self.empty.setVisible(not self.window_.profiles)
        self.grid.setVisible(bool(self.window_.profiles))
        self.show_selected()

    def _picked(self, item, _previous) -> None:
        if item is not None:
            self.window_.select(item.data(ID_ROLE))
            self.show_selected()

    def show_selected(self) -> None:
        profile = self.window_.profile()
        self.side.setVisible(profile is not None)
        self.grid.viewport().update()
        if profile is None:
            return
        accent = style.LOADER_COLORS.get(profile["loader"], style.CYAN)
        self.block.setText((profile["name"][:1] or "?").upper())
        self.block.setStyleSheet(f"background: {accent}; color: {style.BG}; font-size: 64px; font-weight: 700;")
        self.title.setText(profile["name"])
        ram = profile.get("ram_gb") or self.window_.config["ram_gb"]
        self.meta.setText(
            f"Minecraft {profile['game_version']}\n{profile['loader']}  ·  {ram} GB RAM\n"
            f"{profile.get('mods_count', 0)} mods")
        running = self.window_.games.is_running(profile["id"])
        preparing = profile["id"] in self.window_.preparing
        self.play_button.setText("STOP" if running else "LOADING" if preparing else "PLAY")
        self.play_button.setEnabled(not preparing and not profile.get("runtime_missing"))
        self.play_button.setProperty("running", "true" if running else "false")
        self.play_button.style().unpolish(self.play_button)
        self.play_button.style().polish(self.play_button)

    # ── actions ───────────────────────────────────────────────
    def play(self) -> None:
        profile = self.window_.profile()
        if profile:
            self.window_.toggle_game(profile)

    def manage(self, tab: str) -> None:
        profile = self.window_.profile()
        if profile:
            InstanceDialog(self.window_, profile, tab).exec()
            self.window_.reload()

    def browse(self) -> None:
        self.window_.show_page("browse")

    def folder(self) -> None:
        profile = self.window_.profile()
        if profile:
            self.window_.open_folder(self.window_.profile_dir(profile))

    def new_instance(self) -> None:
        dialog = NewInstanceDialog(self.window_)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.version():
            return
        self.create_instance(
            dialog.name.text().strip(), dialog.version(), dialog.loader.currentText(),
            dialog.build.currentData(), dialog.optimize.isChecked())

    def create_instance(self, name: str, version: str, loader: str, build=None, optimize=False) -> None:
        window = self.window_
        root = window.game_dir

        def operation():
            runtime = launcher_core.install_profile(version, loader, root, window.report_progress, build)
            record = instance_manager.create_instance(
                root, name or f"{loader} {version}", runtime, version, loader)
            failures = []
            if optimize and loader != "Vanilla":
                wanted = ("sodium", "lithium") if loader in ("Fabric", "Quilt") else ("embeddium",)
                target = instance_manager.profile_directory(root, {"instance_key": record["id"]})
                for slug in wanted:
                    try:
                        mod_manager.install_mod(slug, version, loader, target, title=slug.title())
                    except Exception as exc:  # the instance itself is fine
                        failures.append(f"{slug}: {exc}")
            return record, failures

        def done(result) -> None:
            record, failures = result
            window.track("instances_created")
            window.track_distinct("loaders_used", "loaders_seen", loader)
            for failure in failures:
                window.log(f"Performance mod not installed: {failure}")
            window.reload(record["id"])

        window.run_task(f"Installing Minecraft {version}", operation, done)

    def import_pack(self) -> None:
        archive, _ = QFileDialog.getOpenFileName(self, "Import modpack", "", "Modrinth pack (*.mrpack)")
        if not archive or not confirm(self, "Import modpack", "Mods are executable code. Import only packs you trust."):
            return
        window = self.window_
        root = window.game_dir

        def done(pack: dict) -> None:
            window.track("modpacks_installed")
            window.reload(pack["id"])

        window.run_task(
            "Importing modpack",
            lambda: modpack_manager.install_local_modpack(archive, root, window.report_progress), done)

    def rename(self) -> None:
        profile = self.window_.profile()
        if not profile:
            return
        name, accepted = QInputDialog.getText(
            self, "Rename", "New name:", QLineEdit.EchoMode.Normal, profile["name"])
        if accepted and name.strip():
            try:
                instance_manager.rename_profile(self.window_.game_dir, profile["id"], name)
            except (OSError, RuntimeError, ValueError) as exc:
                self.window_.error(str(exc))
            self.window_.reload()

    def duplicate(self) -> None:
        profile = self.window_.profile()
        if not profile or not self.window_.require_stopped(profile):
            return
        name, accepted = QInputDialog.getText(
            self, "Duplicate", "Name of the copy:", QLineEdit.EchoMode.Normal, f"{profile['name']} copy")
        if accepted and name.strip():
            root = self.window_.game_dir
            self.window_.run_task(
                "Duplicating instance",
                lambda: instance_manager.duplicate_profile(root, profile, name),
                lambda record: self.window_.reload(record["id"]), profile["id"])

    def export(self) -> None:
        profile = self.window_.profile()
        if not profile:
            return
        target, _ = QFileDialog.getSaveFileName(self, "Export content", f"{profile['id']}.zip", "Zip (*.zip)")
        if target:
            root = self.window_.game_dir
            self.window_.run_task(
                "Exporting", lambda: instance_manager.export_profile(root, profile, target),
                lambda count: self.window_.log(f"Exported {count} files to {target}"), profile["id"])

    def import_files(self) -> None:
        profile = self.window_.profile()
        if not profile or not self.window_.require_stopped(profile):
            return
        source, _ = QFileDialog.getOpenFileName(self, "Import content", "", "Zip (*.zip)")
        if source:
            root = self.window_.game_dir

            def done(count: int) -> None:
                self.window_.log(f"Imported {count} files.")
                self.window_.content_changed(self.window_.profile_dir(profile))

            self.window_.run_task(
                "Importing", lambda: instance_manager.import_profile(root, profile, source), done,
                profile["id"])

    def reinstall(self) -> None:
        profile = self.window_.profile()
        if not profile or not self.window_.require_stopped(profile):
            return
        if not confirm(self, "Reinstall", f"Reinstall “{profile['name']}”?\nIts mods, worlds and settings will be LOST."):
            return
        window = self.window_
        root = window.game_dir

        def operation():
            if profile["kind"] == "modpack":
                if not profile.get("project_id") or profile["project_id"].startswith("local-"):
                    raise RuntimeError("This pack was imported from a file. Delete it and import the file again.")
                # The old instance comes back if the download fails.
                with instance_manager.set_aside(root, profile):
                    return modpack_manager.install_modpack(
                        profile["project_id"], root, window.report_progress,
                        profile.get("pack_version", ""))["id"]
            # Install first: a failed download must not destroy the instance.
            build = launcher_core.loader_build(profile["version"], profile["game_version"], profile["loader"])
            runtime = launcher_core.install_profile(
                profile["game_version"], profile["loader"], root, window.report_progress, build)
            instance_manager.reset_instance(root, profile)
            if profile["kind"] != "version" and runtime != profile["version"]:
                instance_manager.update_settings(root, profile["id"], version=runtime)
            return profile["id"]

        window.run_task("Reinstalling", operation, window.reload, profile["id"])

    def delete(self) -> None:
        profile = self.window_.profile()
        if not profile or not self.window_.require_stopped(profile):
            return
        if not confirm(self, "Delete instance",
                       f"Delete “{profile['name']}” with its mods, worlds and settings?"):
            return
        root = self.window_.game_dir
        self.window_.run_task(
            "Deleting instance", lambda: instance_manager.remove_profile(root, profile["id"]),
            lambda _freed: self.window_.reload(), profile["id"])
