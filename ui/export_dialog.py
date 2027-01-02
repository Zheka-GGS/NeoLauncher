"""“Create modpack” dialog: turn an instance into a shareable .mrpack."""

from __future__ import annotations

from PyQt6.QtWidgets import QCheckBox, QDialog, QFileDialog, QFormLayout, QLineEdit, QVBoxLayout

import instance_manager
import pack_export
from ui.widgets import button, label

TITLES = {"config": "Mod configs", "defaultconfigs": "Default configs", "kubejs": "KubeJS scripts",
          "scripts": "CraftTweaker scripts", "options.txt": "Game options (keys, video)",
          "servers.dat": "Server list", "saves": "Worlds"}


class ExportDialog(QDialog):
    def __init__(self, window, profile: dict) -> None:
        super().__init__(window)
        self.window_ = window
        self.profile = profile
        self.setWindowTitle("Create modpack")
        self.resize(520, 480)
        layout = QVBoxLayout(self)
        layout.addWidget(label("CREATE MODPACK", "eyebrow"))
        layout.addWidget(label("Enabled mods, resource packs and shaders are always included.", "muted", True))
        form = QFormLayout()
        self.name = QLineEdit(profile["name"])
        self.version = QLineEdit("1.0")
        self.summary = QLineEdit()
        form.addRow("Name", self.name)
        form.addRow("Version", self.version)
        form.addRow("Description", self.summary)
        layout.addLayout(form)
        directory = window.profile_dir(profile)
        self.boxes = {}
        for key in pack_export.EXTRA_CHOICES:
            box = QCheckBox(TITLES[key])
            box.setChecked(key in pack_export.DEFAULT_EXTRAS and (directory / key).exists())
            box.setEnabled((directory / key).exists())
            self.boxes[key] = box
            layout.addWidget(box)
        layout.addStretch(1)
        layout.addWidget(button("Save as .mrpack…", self.save_pack, "primary"))
        layout.addWidget(button("Only copy the files to a .zip…", self.save_zip))

    def extras(self) -> list[str]:
        return [key for key, box in self.boxes.items() if box.isChecked()]

    def save_pack(self) -> None:
        target, _ = QFileDialog.getSaveFileName(
            self, "Save modpack", f"{self.profile['id']}.mrpack", "Modrinth pack (*.mrpack)")
        if target:
            self.export(target if target.lower().endswith(".mrpack") else target + ".mrpack")

    def export(self, target: str) -> None:
        window, profile = self.window_, self.profile
        directory = window.profile_dir(profile)
        values = (self.name.text(), self.version.text(), self.summary.text(), self.extras())

        def done(counts: dict) -> None:
            window.log(f"Modpack saved to {target}: {counts['linked']} downloadable, "
                       f"{counts['bundled']} packed inside.")
            window.status("Modpack created")

        if window.run_task(
                "Creating modpack",
                lambda: pack_export.export_mrpack(
                    directory, profile, target, *values, progress=window.report_progress),
                done, profile["id"]):
            self.accept()

    def save_zip(self) -> None:
        target, _ = QFileDialog.getSaveFileName(self, "Export files", f"{self.profile['id']}.zip", "Zip (*.zip)")
        if not target:
            return
        window, root, profile = self.window_, self.window_.game_dir, self.profile
        if window.run_task(
                "Exporting", lambda: instance_manager.export_profile(root, profile, target),
                lambda count: window.log(f"Exported {count} files to {target}"), profile["id"]):
            self.accept()
