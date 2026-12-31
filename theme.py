"""Square neon theme: every colour and the global stylesheet live here."""

from __future__ import annotations

END_BG = "#05060a"
END_PANEL = "#0b0e17"
END_PANEL_RAISED = "#10131f"
END_BORDER = "#1d3354"
END_TEXT = "#e6f7ff"
END_MUTED = "#6f87a8"
END_PORTAL = "#00f0ff"       # primary neon: cyan
END_PORTAL_GLOW = "#8afbff"
END_STONE = "#ff2bd6"        # second neon: magenta
END_STONE_DIM = "#b81e9b"
END_CHORUS = "#39ff14"       # third neon: green
END_DANGER = "#ff2b5e"
END_DANGER_BG = "#1f0610"
END_DANGER_BG_HOVER = "#3a0b1d"
END_CONSOLE_BG = "#020308"
END_DISABLED_BG = "#0d0f16"
END_DISABLED_FG = "#44506a"

# variant -> (background, border/text colour)
_BUTTONS = {
    "primary": (END_BG, END_PORTAL),
    "secondary": (END_PANEL_RAISED, END_TEXT),
    "ghost": ("transparent", END_MUTED),
    "danger": (END_DANGER_BG, END_DANGER),
    "stone": (END_BG, END_STONE),
}


def button_stylesheet(variant: str) -> str:
    background, accent = _BUTTONS.get(variant, _BUTTONS["primary"])
    border = accent if variant in ("primary", "danger", "stone") else END_BORDER
    hover = accent if variant in ("primary", "danger", "stone") else END_PORTAL
    return f"""
        QPushButton {{
            background-color: {background}; color: {accent};
            border: 2px solid {border}; font-weight: bold;
            padding: 4px 14px; min-height: 22px;
        }}
        QPushButton:hover {{ background-color: {hover}; border-color: {hover}; color: {END_BG}; }}
        QPushButton:pressed {{ background-color: {END_PORTAL_GLOW}; color: {END_BG}; }}
        QPushButton:disabled {{
            background-color: {END_DISABLED_BG}; color: {END_DISABLED_FG};
            border-color: {END_DISABLED_BG};
        }}
    """


def app_stylesheet() -> str:
    return f"""
        QWidget {{ color: {END_TEXT}; font-family: 'Segoe UI', 'Arial Narrow', sans-serif; }}
        QMainWindow, QDialog, QMessageBox, QInputDialog {{ background-color: {END_BG}; }}
        QLineEdit, QSpinBox, QPlainTextEdit, QTextEdit, QListWidget {{
            background-color: {END_PANEL}; border: 1px solid {END_BORDER}; padding: 6px 10px;
            selection-background-color: {END_PORTAL}; selection-color: {END_BG};
        }}
        QLineEdit:focus, QSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
            border-color: {END_PORTAL};
        }}
        QListWidget::item {{ padding: 6px; }}
        QListWidget::item:selected {{ background-color: {END_PORTAL}; color: {END_BG}; }}
        QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {END_PORTAL}; background: {END_BG}; }}
        QCheckBox::indicator:checked {{ background: {END_PORTAL}; }}
        QMenu {{ background-color: {END_PANEL}; border: 1px solid {END_PORTAL}; padding: 4px; }}
        QMenu::item {{ padding: 8px 18px; }}
        QMenu::item:selected {{ background-color: {END_PORTAL}; color: {END_BG}; }}
        QToolTip {{ background: {END_PANEL}; color: {END_TEXT}; border: 1px solid {END_PORTAL}; }}
        QScrollBar:vertical {{ background: {END_BG}; width: 10px; }}
        QScrollBar:horizontal {{ background: {END_BG}; height: 10px; }}
        QScrollBar::handle {{ background: {END_BORDER}; min-height: 40px; min-width: 40px; }}
        QScrollBar::handle:hover {{ background: {END_PORTAL}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
        QSlider::groove:horizontal {{ height: 4px; background: {END_BORDER}; }}
        QSlider::handle:horizontal {{ width: 12px; margin: -6px 0; background: {END_PORTAL}; }}
    """
