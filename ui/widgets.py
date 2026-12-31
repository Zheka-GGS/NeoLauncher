"""Small building blocks and the painted tiles shared by the pages."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
)

from ui import style

ID_ROLE = Qt.ItemDataRole.UserRole


def label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if role:
        widget.setObjectName(role)
    widget.setWordWrap(wrap)
    return widget


def button(text: str, slot: Callable | None = None, role: str = "") -> QPushButton:
    widget = QPushButton(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if role:
        widget.setObjectName(role)
    if slot is not None:
        widget.clicked.connect(lambda _checked=False: slot())
    return widget


def panel() -> QFrame:
    frame = QFrame()
    frame.setObjectName("panel")
    return frame


def confirm(parent, title: str, text: str) -> bool:
    yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
    return QMessageBox.question(parent, title, text, yes | no, no) == yes


def human_size(size: float) -> str:
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def pil_to_pixmap(image) -> QPixmap:
    image = image.convert("RGBA")
    data = image.tobytes("raw", "RGBA")
    qimage = QImage(data, image.width, image.height, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimage.copy())


def _font(size: int, bold: bool = False) -> QFont:
    font = QFont("Bahnschrift")
    font.setPixelSize(size)
    font.setBold(bold)
    return font


def _corners(painter: QPainter, rect: QRect, color: str, length: int = 16) -> None:
    """Neon corner brackets: the selection mark of the whole launcher."""
    painter.setPen(QPen(QColor(color), 3))
    left, top, right, bottom = rect.left() + 1, rect.top() + 1, rect.right() - 1, rect.bottom() - 1
    for x, y, dx, dy in ((left, top, 1, 1), (right, top, -1, 1), (left, bottom, 1, -1), (right, bottom, -1, -1)):
        painter.drawLine(x, y, x + dx * length, y)
        painter.drawLine(x, y, x, y + dy * length)


def _elide(painter: QPainter, rect: QRect, text: str, flags=Qt.AlignmentFlag.AlignLeft) -> None:
    clipped = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, rect.width())
    painter.drawText(rect, flags | Qt.AlignmentFlag.AlignVCenter, clipped)


class InstanceTile(QStyledItemDelegate):
    SIZE = QSize(216, 168)

    def __init__(self, lookup: Callable[[str], dict | None], is_running: Callable[[str], bool], parent=None):
        super().__init__(parent)
        self.lookup = lookup
        self.is_running = is_running

    def sizeHint(self, option, index) -> QSize:
        return self.SIZE

    def paint(self, painter: QPainter, option, index) -> None:
        profile = self.lookup(index.data(ID_ROLE))
        if profile is None:
            return
        painter.save()
        rect = option.rect.adjusted(2, 2, -2, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        accent = style.LOADER_COLORS.get(profile["loader"], style.CYAN)
        painter.fillRect(rect, QColor(style.RAISED if selected or hovered else style.SURFACE))
        painter.setPen(QPen(QColor(accent if selected else style.LINE), 1))
        painter.drawRect(rect)

        block = QRect(rect.left() + 14, rect.top() + 14, 56, 56)
        painter.fillRect(block, QColor(accent))
        painter.setPen(QColor(style.BG))
        painter.setFont(_font(30, True))
        painter.drawText(block, Qt.AlignmentFlag.AlignCenter, (profile["name"][:1] or "?").upper())

        x, width = rect.left() + 14, rect.width() - 28
        painter.setPen(QColor(style.TEXT))
        painter.setFont(_font(16, True))
        _elide(painter, QRect(x, rect.top() + 82, width, 22), profile["name"])
        painter.setPen(QColor(style.MUTED))
        painter.setFont(_font(12))
        _elide(painter, QRect(x, rect.top() + 106, width, 18), f"{profile['game_version']}  /  {profile['loader']}")
        mods = profile.get("mods_count", 0)
        _elide(painter, QRect(x, rect.top() + 126, width, 18), f"{mods} mod{'' if mods == 1 else 's'}")

        badge = ""
        if self.is_running(profile["id"]):
            badge, color = "RUNNING", style.LIME
        elif profile.get("runtime_missing"):
            badge, color = "MISSING", style.DANGER
        elif profile.get("kind") == "modpack":
            badge, color = "PACK", style.MAGENTA
        if badge:
            painter.setPen(QColor(color))
            painter.setFont(_font(11, True))
            painter.drawText(QRect(x, rect.top() + 14, width, 16), Qt.AlignmentFlag.AlignRight, badge)
        if selected:
            _corners(painter, rect, accent)
        painter.restore()


class ProjectRow(QStyledItemDelegate):
    """One catalog result, painted so hundreds of rows stay cheap."""

    def __init__(self, lookup, icon_for, is_installed, parent=None):
        super().__init__(parent)
        self.lookup = lookup
        self.icon_for = icon_for
        self.is_installed = is_installed

    def sizeHint(self, option, index) -> QSize:
        return QSize(320, 84)

    def paint(self, painter: QPainter, option, index) -> None:
        hit = self.lookup(index.data(ID_ROLE))
        if hit is None:
            return
        painter.save()
        rect = option.rect.adjusted(3, 3, -3, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.fillRect(rect, QColor(style.RAISED if selected or hovered else style.SURFACE))
        painter.setPen(QPen(QColor(style.CYAN if selected else style.LINE), 1))
        painter.drawRect(rect)

        block = QRect(rect.left() + 10, rect.top() + 11, 56, 56)
        icon = self.icon_for(hit)
        if icon is None:
            painter.fillRect(block, QColor(style.LINE))
            painter.setPen(QColor(style.CYAN))
            painter.setFont(_font(26, True))
            painter.drawText(block, Qt.AlignmentFlag.AlignCenter, str(hit.get("title", "?"))[:1].upper())
        else:
            painter.drawPixmap(block, icon)

        x = block.right() + 14
        width = rect.right() - x - 12
        installed = self.is_installed(hit)
        painter.setPen(QColor(style.TEXT))
        painter.setFont(_font(15, True))
        _elide(painter, QRect(x, rect.top() + 8, width - 110, 22), str(hit.get("title", hit.get("slug", "?"))))
        painter.setFont(_font(11, True))
        painter.setPen(QColor(style.LIME if installed else style.MUTED))
        right = "INSTALLED" if installed else f"{int(hit.get('downloads', 0)):,} dl"
        painter.drawText(QRect(x, rect.top() + 11, width, 16), Qt.AlignmentFlag.AlignRight, right)
        painter.setFont(_font(12))
        painter.setPen(QColor(style.MUTED))
        _elide(painter, QRect(x, rect.top() + 32, width, 18), str(hit.get("description", "")))
        _elide(painter, QRect(x, rect.top() + 52, width, 18), f"by {hit.get('author', 'unknown')}")
        if selected:
            _corners(painter, rect, style.CYAN, 10)
        painter.restore()


def left(widget) -> QHBoxLayout:
    """Keep a button at its natural width inside a form row."""
    row = QHBoxLayout()
    row.addWidget(widget)
    row.addStretch(1)
    return row
