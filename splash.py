"""Animated launcher splash screen with Nether Wastes background."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QFrame, QLabel, QProgressBar, QVBoxLayout, QWidget

import paths

END_BG = "#050508"
END_PANEL = "#0f0f1a"
END_PORTAL = "#bc13fe"
END_CHORUS = "#7a0ec7"
END_TEXT = "#e8eaf6"
END_MUTED = "#8a8a9e"
END_BORDER = "#2d1b4d"


class SplashPanel(QFrame):
    """Panel that paints the Nether Wastes background with a dark overlay."""

    def __init__(self, background: QPixmap) -> None:
        super().__init__()
        self._background = background
        self.setStyleSheet(
            f"QFrame {{ background-color: transparent; border: 1px solid {END_BORDER};"
            f" border-radius: 20px; }}"
        )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipRect(self.rect())
        if not self._background.isNull():
            scaled = self._background.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            painter.drawPixmap(0, 0, scaled)
        painter.fillRect(self.rect(), QColor(5, 5, 8, 205))
        painter.end()
        super().paintEvent(event)


class SplashScreen(QWidget):
    def __init__(self, version: str = "2.0.0") -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(480, 320)

        screen = self.screen().availableGeometry() if self.screen() else None
        if screen is not None:
            self.move(
                screen.center().x() - self.width() // 2,
                screen.center().y() - self.height() // 2,
            )

        background = QPixmap(str(paths.app_dir() / "icons" / "Nether_Wastes.png"))

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        panel = SplashPanel(background)
        panel.setFixedSize(480, 320)
        p_layout = QVBoxLayout(panel)
        p_layout.setContentsMargins(40, 36, 40, 32)
        p_layout.setSpacing(10)

        logo = QLabel("N")
        logo.setFixedSize(72, 72)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet(
            f"QLabel {{ color: #14142b; font-size: 40px; font-weight: 900;"
            f" background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {END_PORTAL}, stop:1 {END_CHORUS});"
            f" border-radius: 18px; }}"
        )
        p_layout.addWidget(logo, alignment=Qt.AlignmentFlag.AlignCenter)
        p_layout.addSpacing(8)

        title = QLabel("NeoLauncher")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(f"QLabel {{ color: {END_TEXT}; font-size: 26px; font-weight: 800; background: transparent; }}")
        p_layout.addWidget(title)

        subtitle = QLabel("MINECRAFT LAUNCHER")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet(
            f"QLabel {{ color: {END_PORTAL}; font-size: 10px; font-weight: bold;"
            f" letter-spacing: 3px; background: transparent; }}"
        )
        p_layout.addWidget(subtitle)
        p_layout.addSpacing(18)

        self.status = QLabel("Loading…")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet(f"QLabel {{ color: {END_TEXT}; font-size: 12px; background: transparent; }}")
        p_layout.addWidget(self.status)

        self.bar = QProgressBar()
        self.bar.setFixedHeight(6)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.bar.setStyleSheet(
            f"QProgressBar {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER};"
            f" border-radius: 3px; height: 6px; }}"
            f"QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0,"
            f" stop:0 {END_PORTAL}, stop:1 {END_CHORUS}); border-radius: 3px; }}"
        )
        p_layout.addWidget(self.bar)

        version_lbl = QLabel(f"v{version}")
        version_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        version_lbl.setStyleSheet(f"QLabel {{ color: {END_MUTED}; font-size: 10px; background: transparent; }}")
        p_layout.addWidget(version_lbl)
        p_layout.addStretch(1)

        root.addWidget(panel)

        self._dots = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(350)

    def _tick(self) -> None:
        self._dots = (self._dots + 1) % 4
        self.status.setText("Loading" + "." * self._dots)

    def finish(self) -> None:
        self._timer.stop()
        self.bar.setRange(0, 100)
        self.bar.setValue(100)
        self.status.setText("Ready")
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(280)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.Type.InQuad)
        anim.finished.connect(self.close)
        anim.start()
        self._fade = anim