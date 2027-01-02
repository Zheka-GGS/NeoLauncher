"""Rotatable 3D player model drawn with QPainter (no OpenGL needed).

The projection is orthographic, so every texture face maps to a parallelogram
with a plain affine transform.
"""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QImage, QPainter, QTransform
from PyQt6.QtWidgets import QWidget

from ui import style


def default_skin() -> QImage:
    """A neon mannequin for when no skin is chosen."""
    image = QImage(64, 64, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)

    def box(u, v, w, h, d, color):
        painter.fillRect(u + d, v, w * 2, d, QColor(color))
        painter.fillRect(u, v + d, 2 * (w + d), h, QColor(color))

    box(0, 0, 8, 8, 8, "#2b3450")
    box(16, 16, 8, 12, 4, "#1c2338")
    for u, v in ((40, 16), (32, 48)):
        box(u, v, 4, 12, 4, "#2b3450")
    for u, v in ((0, 16), (16, 48)):
        box(u, v, 4, 12, 4, "#141a2c")
    for x in (9, 13):
        painter.fillRect(x, 11, 2, 2, QColor(style.CYAN))
    painter.fillRect(20, 24, 8, 1, QColor(style.MAGENTA))
    painter.end()
    return image


# name: (x, y, z, width, height, depth, uv, overlay uv, legacy uv, pivot y, swing)
def _parts(slim: bool, legacy: bool):
    arm = 3 if slim and not legacy else 4
    return (
        ("head", -4, 24, -4, 8, 8, 8, (0, 0), (32, 0), None, 24, 0),
        ("body", -4, 12, -2, 8, 12, 4, (16, 16), (16, 32), None, 24, 0),
        ("right arm", -4 - arm, 12, -2, arm, 12, 4, (40, 16), (40, 32), None, 22, 1),
        ("left arm", 4, 12, -2, arm, 12, 4, (32, 48), (48, 48), (40, 16), 22, -1),
        ("right leg", -4, 0, -2, 4, 12, 4, (0, 16), (0, 32), None, 12, -1),
        ("left leg", 0, 0, -2, 4, 12, 4, (16, 48), (0, 48), (0, 16), 12, 1),
    )


def _faces(x0, y0, z0, x1, y1, z1, u, v, w, h, d):
    """(top-left, top-right, bottom-left, texture rect, normal) for each side."""
    return (
        ((x0, y1, z1), (x1, y1, z1), (x0, y0, z1), (u + d, v + d, w, h), (0, 0, 1)),
        ((x1, y1, z0), (x0, y1, z0), (x1, y0, z0), (u + 2 * d + w, v + d, w, h), (0, 0, -1)),
        ((x0, y1, z0), (x0, y1, z1), (x0, y0, z0), (u, v + d, d, h), (-1, 0, 0)),
        ((x1, y1, z1), (x1, y1, z0), (x1, y0, z1), (u + d + w, v + d, d, h), (1, 0, 0)),
        ((x0, y1, z0), (x1, y1, z0), (x0, y1, z1), (u + d, v, w, d), (0, 1, 0)),
        ((x0, y0, z1), (x1, y0, z1), (x0, y0, z0), (u + d + w, v, w, d), (0, -1, 0)),
    )


class SkinView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(240, 320)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Drag to rotate")
        self.yaw, self.pitch, self.phase = 0.5, 0.2, 0.0
        self.slim = False
        self._drag: QPointF | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._step)
        self.set_skin(None)

    def set_skin(self, path: str | None, slim: bool = False) -> bool:
        image = QImage(path) if path else default_skin()
        loaded = not image.isNull() and image.width() == 64 and image.height() in (32, 64)
        if not loaded:
            image = default_skin()
        self.slim = slim
        self.skin = image.convertToFormat(QImage.Format.Format_ARGB32)
        self.shaded = self.skin.copy()
        painter = QPainter(self.shaded)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        painter.fillRect(self.shaded.rect(), QColor(0, 0, 0, 80))
        painter.end()
        self.update()
        return loaded

    def _step(self) -> None:
        self.phase += 0.12
        if self._drag is None:
            self.yaw += 0.008
        self.update()

    def showEvent(self, event) -> None:
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()  # no work while the page is not visible
        super().hideEvent(event)

    def mousePressEvent(self, event) -> None:
        self._drag = event.position()

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None:
            delta = event.position() - self._drag
            self._drag = event.position()
            self.yaw += delta.x() * 0.012
            self.pitch = max(-0.9, min(0.9, self.pitch + delta.y() * 0.012))
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None

    def _rotate(self, x, y, z):
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        x, z = x * cy + z * sy, -x * sy + z * cy
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        return x, y * cp - z * sp, y * sp + z * cp

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        scale = min(self.width() / 26, self.height() / 40)
        centre_x, centre_y = self.width() / 2, self.height() / 2
        legacy = self.skin.height() == 32
        drawn = []
        for name, x, y, z, w, h, d, uv, over, legacy_uv, pivot, swing in _parts(self.slim, legacy):
            angle = math.sin(self.phase) * 0.45 * swing
            if legacy and legacy_uv:
                uv = legacy_uv
            layers = [(uv, 0.0)]
            if not legacy or name == "head":
                layers.append((over, 0.45))
            faces = []
            for (u, v), grow in layers:
                for *corners, rect, normal in _faces(
                        x - grow, y - grow, z - grow, x + w + grow, y + h + grow, z + d + grow, u, v, w, h, d):
                    facing = self._rotate(*self._swing(normal, angle, 0))
                    if facing[2] <= 0.001:
                        continue
                    points = [self._rotate(*self._move(self._swing(c, angle, pivot))) for c in corners]
                    faces.append(([QPointF(centre_x + p[0] * scale, centre_y - p[1] * scale) for p in points],
                                  rect, facing[2] < 0.75))
            depth = self._rotate(*self._move(self._swing((x + w / 2, y + h / 2, z + d / 2), angle, pivot)))[2]
            drawn.append((depth, faces))
        for _depth, faces in sorted(drawn, key=lambda item: item[0]):
            for (top_left, top_right, bottom_left), (u, v, w, h), dark in faces:
                painter.setTransform(QTransform(
                    (top_right.x() - top_left.x()) / w, (top_right.y() - top_left.y()) / w,
                    (bottom_left.x() - top_left.x()) / h, (bottom_left.y() - top_left.y()) / h,
                    top_left.x(), top_left.y()))
                painter.drawImage(QRectF(0, 0, w, h), self.shaded if dark else self.skin, QRectF(u, v, w, h))
        painter.end()

    @staticmethod
    def _swing(point, angle, pivot):
        """Rotate a limb around its shoulder or hip."""
        x, y, z = point
        y -= pivot
        c, s = math.cos(angle), math.sin(angle)
        return x, y * c - z * s + pivot, y * s + z * c

    @staticmethod
    def _move(point):
        return point[0], point[1] - 16, point[2]  # turn around the middle of the body
