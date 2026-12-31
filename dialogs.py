"""Small dialogs: searchable version picker and per-instance settings."""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QListWidget,
    QSpinBox,
    QVBoxLayout,
)


def pick_version(parent, versions: list[str]) -> str | None:
    """A single list widget stays fast even with hundreds of versions."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Minecraft version")
    dialog.resize(360, 520)
    layout = QVBoxLayout(dialog)
    search = QLineEdit()
    search.setPlaceholderText("Filter, e.g. 1.21")
    items = QListWidget()
    items.setUniformItemSizes(True)
    items.addItems(versions)
    layout.addWidget(search)
    layout.addWidget(items)

    def refilter(text: str) -> None:
        items.clear()
        items.addItems([value for value in versions if text.strip().lower() in value.lower()])

    search.textChanged.connect(refilter)
    items.itemClicked.connect(lambda _item: dialog.accept())
    items.itemActivated.connect(lambda _item: dialog.accept())
    if dialog.exec() != QDialog.DialogCode.Accepted or items.currentItem() is None:
        return None
    return items.currentItem().text()


def edit_instance_settings(parent, profile: dict, default_ram: int) -> dict | None:
    """Return the changed fields. Empty text or 0 means 'use the global value'."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(f"Settings: {profile['name']}")
    dialog.resize(520, 260)
    form = QFormLayout(dialog)

    def number(value, maximum: int) -> QSpinBox:
        box = QSpinBox()
        box.setRange(0, maximum)
        box.setSpecialValueText("Global")
        box.setValue(int(value or 0))
        return box

    ram = number(profile.get("ram_gb"), 32)
    ram.setSuffix(" GB")
    ram.setToolTip(f"Global value: {default_ram} GB")
    width = number(profile.get("window_width"), 7680)
    height = number(profile.get("window_height"), 4320)
    java = QLineEdit(str(profile.get("java_path") or ""))
    java.setPlaceholderText("Automatic (matches the Minecraft version)")
    jvm = QLineEdit(str(profile.get("jvm_args") or ""))
    jvm.setPlaceholderText("Global JVM preset")
    form.addRow("RAM", ram)
    form.addRow("Window width", width)
    form.addRow("Window height", height)
    form.addRow("Java executable", java)
    form.addRow("JVM arguments", jvm)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return {
        "ram_gb": ram.value() or None,
        "window_width": width.value() or None,
        "window_height": height.value() or None,
        "java_path": java.text().strip(),
        "jvm_args": jvm.text().strip(),
    }
