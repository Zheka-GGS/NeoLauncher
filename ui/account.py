"""Offline player name and local skin."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

import instance_manager
import skin_manager
from ui.skin_view import SkinView
from ui.widgets import button, label, left, panel

USERNAME = re.compile(r"^[A-Za-z0-9_]{3,16}$")


class AccountPage(QWidget):
    def __init__(self, window) -> None:
        super().__init__()
        self.window_ = window
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.addWidget(label("ACCOUNT", "h1"))
        row = QHBoxLayout()

        card = panel()
        form = QFormLayout(card)
        form.setContentsMargins(24, 24, 24, 24)
        form.setVerticalSpacing(14)
        self.name = QLineEdit()
        self.name.setMaxLength(16)
        self.name.returnPressed.connect(self.save_name)
        form.addRow("Player name", self.name)
        form.addRow("", label("3–16 Latin letters, digits or _. Offline accounts work in"
                              "\nsingle-player and offline-mode servers.", "muted"))
        form.addRow("", left(button("Save name", self.save_name, "primary")))
        self.model = QComboBox()
        self.model.addItems(["Classic", "Slim"])
        self.model.currentTextChanged.connect(self.set_model)
        form.addRow("Arm model", self.model)
        form.addRow("Skin file", left(button("Choose PNG…", self.choose_skin)))
        form.addRow("", left(button("Apply to selected instance", self.apply_skin, "primary")))
        self.caption = label("", "muted", True)
        form.addRow("", self.caption)
        row.addWidget(card, 1)

        preview = panel()
        preview.setFixedWidth(340)
        box = QVBoxLayout(preview)
        box.addWidget(label("PREVIEW", "eyebrow"), alignment=Qt.AlignmentFlag.AlignHCenter)
        self.figure = SkinView()
        box.addWidget(self.figure, 1)
        self.hint = label("", "muted", True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.hint)
        row.addWidget(preview)
        root.addLayout(row, 1)

    def skin_source(self) -> str:
        profile = self.window_.profile()
        return str((profile or {}).get("skin_path") or self.window_.config.get("skin_path", ""))

    def refresh(self) -> None:
        self.name.setText(str(self.window_.config.get("username", "Player")))
        self.model.blockSignals(True)
        self.model.setCurrentText(str(self.window_.config.get("skin_model", "Classic")))
        self.model.blockSignals(False)
        source = self.skin_source()
        profile = self.window_.profile()
        self.caption.setText(f"Selected instance: {profile['name']}" if profile else "No instance selected.")
        self.show_skin()

    def set_model(self, text: str) -> None:
        self.window_.config.set(skin_model=text)
        self.show_skin()

    def show_skin(self) -> None:
        source = self.skin_source()
        chosen = source if source and Path(source).is_file() else None
        loaded = self.figure.set_skin(chosen, self.model.currentText() == "Slim")
        self.hint.setText("Drag to rotate" if chosen and loaded else "No skin selected. Drag to rotate.")

    def save_name(self) -> None:
        name = self.name.text().strip()
        if not USERNAME.fullmatch(name):
            self.window_.error("The name must be 3–16 characters: A–Z, digits or _.")
            return
        self.window_.config.set(username=name)
        self.window_.update_player()
        self.window_.status("Name saved")

    def choose_skin(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(self, "Choose skin", "", "PNG skin (*.png)")
        if not selected:
            return
        try:
            skin_manager.validate_skin(selected)
            self.window_.config.set(skin_path=selected)
            profile = self.window_.profile()
            if profile:
                instance_manager.update_settings(self.window_.game_dir, profile["id"], skin_path=selected)
                profile["skin_path"] = selected
        except (OSError, RuntimeError, ValueError) as exc:
            self.window_.error(str(exc))
        self.refresh()

    def apply_skin(self) -> None:
        window = self.window_
        profile = window.profile()
        source = self.skin_source()
        if not profile or profile["loader"] == "Vanilla":
            window.error("Local skins need a Fabric, Forge, NeoForge or Quilt instance. Select one in the Library.")
            return
        if not source or not Path(source).is_file():
            window.error("Choose a PNG skin first.")
            return
        username = str(window.config.get("username", "Player"))
        model = str(window.config.get("skin_model", "Classic"))
        directory = window.profile_dir(profile)

        def operation():
            directory.mkdir(parents=True, exist_ok=True)
            skin_manager.configure_skin(
                source, username, model, directory, profile["game_version"], profile["loader"])
            return hashlib.sha1(Path(source).read_bytes()).hexdigest()

        def done(digest: str) -> None:
            window.track("skins_applied")
            window.track_distinct("skins_distinct", "skins_seen", digest)
            window.log(f"Skin applied to {profile['name']}.")
            window.content_changed(directory)

        window.run_task("Applying skin", operation, done, profile["id"])
