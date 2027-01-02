"""Bring in Minecraft set up by another launcher."""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QVBoxLayout,
)

import app_config
import launcher_import
from ui.widgets import button, label


class ImportDialog(QDialog):
    def __init__(self, window) -> None:
        super().__init__(window)
        self.window_ = window
        self.items: list[launcher_import.Found] = []
        self.setWindowTitle("Import from another launcher")
        self.resize(760, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(label("FOUND ON THIS COMPUTER", "eyebrow"))
        layout.addWidget(label("Mods, worlds, configs and packs are copied into a new instance. "
                               "The originals are not changed.", "muted", True))
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._picked)
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(label("Minecraft version"))
        self.version = QLineEdit()
        self.version.setPlaceholderText("e.g. 1.20.1")
        self.version.setFixedWidth(140)
        row.addWidget(self.version)
        row.addWidget(label("Mod loader"))
        self.loader = QComboBox()
        self.loader.addItems(app_config.LOADERS)
        row.addWidget(self.loader)
        row.addStretch(1)
        layout.addLayout(row)
        self.note = label("Searching…", "muted")
        layout.addWidget(self.note)
        buttons = QHBoxLayout()
        buttons.addWidget(button("Choose a folder…", self.choose_folder))
        buttons.addStretch(1)
        buttons.addWidget(button("Close", self.reject))
        self.import_button = button("Import", self.do_import, "primary")
        self.import_button.setEnabled(False)
        buttons.addWidget(self.import_button)
        layout.addLayout(buttons)
        root = window.game_dir
        window.images.submit(lambda: self._describe(launcher_import.scan(root)), self.show_found, self.note.setText)

    @staticmethod
    def _describe(items):
        return [(item, item.summary()) for item in items]

    def show_found(self, found) -> None:
        for item, text in found:
            self.items.append(item)
            self.list.addItem(text)
        self.note.setText(f"{len(self.items)} found." if self.items
                          else "Nothing found in the usual places. Choose the game folder yourself.")
        if self.items and self.list.currentRow() < 0:
            self.list.setCurrentRow(0)

    def choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Minecraft or launcher folder")
        if not folder:
            return
        found = launcher_import.scan_folder(folder)
        if not found:
            self.note.setText("There is no Minecraft data in that folder.")
            return
        first = len(self.items)
        self.show_found(self._describe(found))
        self.list.setCurrentRow(first)

    def _picked(self, row: int) -> None:
        self.import_button.setEnabled(row >= 0)
        if row >= 0:
            item = self.items[row]
            self.version.setText(item.game_version)
            self.loader.setCurrentText(item.loader)

    def do_import(self) -> None:
        row = self.list.currentRow()
        version = self.version.text().strip()
        if row < 0 or not version:
            self.note.setText("Enter the Minecraft version of this setup.")
            return
        window, item, loader = self.window_, self.items[row], self.loader.currentText()
        root = window.game_dir

        def done(record: dict) -> None:
            window.log(f"Imported {item.name}: {record['copied']} files.")
            window.track("instances_created")
            window.reload(record["id"])

        if window.run_task(
                f"Importing {item.name}",
                lambda: launcher_import.import_found(root, item, version, loader, window.report_progress), done):
            self.accept()
