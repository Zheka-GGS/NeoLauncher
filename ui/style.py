"""Square neon design system. Selectors target object names or widget classes,
never bare QFrame, so a panel's border cannot leak onto its children."""

from __future__ import annotations

BG = "#07080d"
SURFACE = "#0d1019"
RAISED = "#141927"
LINE = "#252e45"
TEXT = "#eaf6ff"
MUTED = "#8291ab"
CYAN = "#00f0ff"
MAGENTA = "#ff2bd6"
LIME = "#b6ff3b"
AMBER = "#ffb000"
VIOLET = "#a06bff"
DANGER = "#ff3b6b"

LOADER_COLORS = {"Vanilla": LIME, "Fabric": CYAN, "Forge": AMBER, "NeoForge": MAGENTA, "Quilt": VIOLET}

FONT = "'Bahnschrift', 'Segoe UI', sans-serif"
MONO = "'Cascadia Mono', 'Consolas', monospace"


def stylesheet() -> str:
    return f"""
    QWidget {{ color: {TEXT}; font-family: {FONT}; font-size: 13px; }}
    QMainWindow, QDialog, QMessageBox, QInputDialog, QStackedWidget > QWidget {{ background: {BG}; }}
    QLabel {{ background: transparent; border: none; }}
    QLabel#h1 {{ font-size: 26px; font-weight: 700; letter-spacing: 1px; }}
    QLabel#h2 {{ font-size: 17px; font-weight: 700; }}
    QLabel#muted {{ color: {MUTED}; }}
    QLabel#eyebrow {{ color: {CYAN}; font-size: 11px; font-weight: 700; letter-spacing: 3px; }}
    QLabel#brand {{ font-size: 20px; font-weight: 700; letter-spacing: 4px; }}
    QLabel#mono {{ font-family: {MONO}; color: {MUTED}; font-size: 12px; }}

    QFrame#header {{ background: {SURFACE}; border-bottom: 2px solid {CYAN}; }}
    QFrame#footer {{ background: {SURFACE}; border-top: 1px solid {LINE}; }}
    QFrame#panel {{ background: {SURFACE}; border: 1px solid {LINE}; }}

    QPushButton {{
        background: {RAISED}; border: 1px solid {LINE}; padding: 7px 14px; font-weight: 600;
    }}
    QPushButton:hover {{ border-color: {CYAN}; color: {CYAN}; }}
    QPushButton:pressed {{ background: {CYAN}; color: {BG}; }}
    QPushButton:disabled {{ color: #4a556e; border-color: {RAISED}; }}
    QPushButton#primary {{ background: {CYAN}; color: {BG}; border: 1px solid {CYAN}; }}
    QPushButton#primary:hover {{ background: #8afbff; color: {BG}; }}
    QPushButton#primary:disabled {{ background: {RAISED}; color: #4a556e; border-color: {RAISED}; }}
    QPushButton#danger {{ color: {DANGER}; border-color: #5a1b30; background: transparent; }}
    QPushButton#danger:hover {{ background: {DANGER}; color: {BG}; }}
    QPushButton#play {{
        background: {CYAN}; color: {BG}; border: none;
        font-size: 22px; font-weight: 700; letter-spacing: 6px; min-height: 40px;
    }}
    QPushButton#play:hover {{ background: #8afbff; }}
    QPushButton#play[running="true"] {{ background: {MAGENTA}; }}
    QPushButton#play:disabled {{ background: {RAISED}; color: #4a556e; }}
    QPushButton#nav {{
        background: transparent; border: none; border-bottom: 3px solid transparent;
        color: {MUTED}; font-weight: 700; letter-spacing: 2px; padding: 18px 16px 14px 16px;
    }}
    QPushButton#nav:hover {{ color: {TEXT}; }}
    QPushButton#nav:checked {{ color: {CYAN}; border-bottom-color: {CYAN}; }}

    QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextBrowser {{
        background: {SURFACE}; border: 1px solid {LINE}; padding: 6px 10px;
        selection-background-color: {CYAN}; selection-color: {BG};
    }}
    QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {CYAN}; }}
    QPlainTextEdit {{ font-family: {MONO}; font-size: 12px; }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{
        background: {SURFACE}; border: 1px solid {CYAN};
        selection-background-color: {CYAN}; selection-color: {BG};
    }}

    QListWidget, QTableWidget {{ background: {BG}; border: 1px solid {LINE}; outline: none; }}
    QListWidget#grid {{ border: none; }}
    QListWidget::item {{ padding: 6px; }}
    QListWidget::item:selected {{ background: {RAISED}; color: {CYAN}; }}
    QTableWidget {{ gridline-color: {LINE}; }}
    QTableWidget::item:selected {{ background: {RAISED}; color: {CYAN}; }}
    QHeaderView::section {{
        background: {SURFACE}; color: {MUTED}; border: none; border-bottom: 1px solid {LINE};
        padding: 8px; font-weight: 700;
    }}

    QTabWidget::pane {{ border: none; border-top: 1px solid {LINE}; }}
    QTabBar::tab {{
        background: transparent; color: {MUTED}; padding: 9px 18px; font-weight: 700;
        border-bottom: 2px solid transparent;
    }}
    QTabBar::tab:selected {{ color: {CYAN}; border-bottom-color: {CYAN}; }}

    QCheckBox {{ spacing: 8px; }}
    QCheckBox::indicator, QTableWidget::indicator {{
        width: 14px; height: 14px; border: 1px solid {CYAN}; background: {BG};
    }}
    QCheckBox::indicator:checked, QTableWidget::indicator:checked {{ background: {CYAN}; }}

    QProgressBar {{ background: {RAISED}; border: none; }}
    QProgressBar::chunk {{ background: {CYAN}; }}
    QSlider::groove:horizontal {{ height: 4px; background: {LINE}; }}
    QSlider::sub-page:horizontal {{ background: {CYAN}; }}
    QSlider::handle:horizontal {{ width: 12px; margin: -7px 0; background: {CYAN}; }}

    QScrollArea {{ border: none; background: transparent; }}
    QScrollBar:vertical {{ background: {BG}; width: 10px; }}
    QScrollBar:horizontal {{ background: {BG}; height: 10px; }}
    QScrollBar::handle {{ background: {LINE}; min-height: 40px; min-width: 40px; }}
    QScrollBar::handle:hover {{ background: {CYAN}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    QMenu {{ background: {SURFACE}; border: 1px solid {CYAN}; }}
    QMenu::item:selected {{ background: {CYAN}; color: {BG}; }}
    QToolTip {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {CYAN}; }}
    """
