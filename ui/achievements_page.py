"""Achievement list with real progress."""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import achievements
import paths
from ui.widgets import label


class AchievementsPage(QWidget):
    def __init__(self, window) -> None:
        super().__init__()
        self.window_ = window
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        self.title = label("ACHIEVEMENTS", "h1")
        root.addWidget(self.title)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Achievement", "How to unlock", "Tier", "Progress"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for column, width in ((0, 230), (2, 100), (3, 170)):
            header.resizeSection(column, width)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setIconSize(QSize(32, 32))
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        root.addWidget(self.table)
        self._icons: dict[str, QIcon] = {}

    def _icon(self, name: str) -> QIcon:
        if name not in self._icons:
            pixmap = QPixmap(str(paths.app_dir() / "icons" / name))
            self._icons[name] = QIcon(pixmap.scaled(
                32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        return self._icons[name]

    def refresh(self) -> None:
        engine = self.window_.achievements
        self.title.setText(f"ACHIEVEMENTS  {len(engine.unlocked_ids())}/{len(achievements.ACHIEVEMENTS)}")
        self.table.setRowCount(len(achievements.ACHIEVEMENTS))
        for row, item in enumerate(achievements.ACHIEVEMENTS):
            current, target, unlocked, date = engine.progress(item)
            shown = min(current, target)
            if unlocked:
                state = f"✔ {date}"
            elif item["stat"] == "play_time_seconds":
                state = f"{achievements.format_play_time(shown)} / {achievements.format_play_time(target)}"
            else:
                state = f"{shown} / {target}"
            name = QTableWidgetItem(self._icon(item["icon"]), item["title"])
            for column, cell in enumerate((name, QTableWidgetItem(item["desc"]),
                                           QTableWidgetItem(item["tier"].title()), QTableWidgetItem(state))):
                if not unlocked:
                    cell.setForeground(Qt.GlobalColor.gray)
                self.table.setItem(row, column, cell)
