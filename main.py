"""Application entry point for NeoLauncher."""

import sys
import os
import logging
import traceback
from pathlib import Path

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon, QPixmap

from gui import (
    NeoLauncherApp,
    CURRENT_VERSION,
    END_BG,
    END_PANEL,
    END_PANEL_RAISED,
    END_BORDER,
    END_TEXT,
    END_MUTED,
    END_PORTAL,
    END_PORTAL_GLOW,
    END_STONE,
    END_STONE_DIM,
    END_CHORUS,
    END_DANGER,
    END_DANGER_BG,
    END_DANGER_BG_HOVER,
    END_CONSOLE_BG,
    END_DISABLED_BG,
    END_DISABLED_FG,
)
import paths


LOG_FILE = paths.writable_dir() / "neolauncher.log"

APP_ICON = paths.app_dir() / "icons" / "program_icon" / "sga_n.png"


def _setup_logging() -> None:
    logging.basicConfig(
        filename=str(LOG_FILE),
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        encoding="utf-8",
    )


def _handle_exception(exc_type, exc_value, exc_tb) -> None:
    logging.critical(
        "Uncaught exception",
        exc_info=(exc_type, exc_value, exc_tb),
    )
    # Also print to console so user sees it immediately
    traceback.print_exception(exc_type, exc_value, exc_tb)


def main() -> None:
    _setup_logging()
    sys.excepthook = _handle_exception

    logging.info("NeoLauncher starting")

    try:
        app = QApplication(sys.argv)
        app.setStyle("Fusion")

        # ── Animated splash screen while the main window boots ──────
        from splash import SplashScreen
        splash = SplashScreen(CURRENT_VERSION)
        splash.show()
        app.processEvents()

        # Modern dark theme style sheet — End dimension / Tracker-inspired layout
        window = NeoLauncherApp()
        window.show()
        logging.info("Main window shown")
        window.setStyleSheet(f"""
            QMainWindow {{
                background-color: {END_BG};
                color: {END_TEXT};
                font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
                border: none;
            }}
            QFrame {{ background: transparent; }}
            QPushButton {{
                background-color: {END_PANEL};
                color: {END_TEXT};
                border: 1px solid {END_BORDER};
                border-radius: 8px;
                padding: 6px 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {END_PORTAL};
                color: {END_TEXT};
            }}
            QPushButton:pressed {{
                background-color: {END_CHORUS};
            }}
            QLineEdit {{
                background-color: {END_PANEL_RAISED};
                border: 1px solid {END_BORDER};
                border-radius: 8px;
                padding: 6px 10px;
                color: {END_TEXT};
                font-size: 14px;
            }}
            QLineEdit:focus {{
                border: 2px solid {END_PORTAL};
            }}
            QProgressBar {{
                background-color: {END_PANEL_RAISED};
                border-radius: 4px;
                height: 4px;
            }}
            QProgressBar::chunk {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {END_PORTAL}, stop:1 {END_CHORUS});
                border-radius: 2px;
            }}
            QScrollArea {{ border: none; background: transparent; }}
            QScrollBar:vertical {{ background: {END_PANEL}; width: 12px; border-radius: 6px; }}
            QScrollBar::handle:vertical {{ background: {END_PANEL_RAISED}; border-radius: 6px; min-height: 44px; }}
            QScrollBar::handle:vertical:hover {{ background: {END_PORTAL}; }}
            QScrollBar:horizontal {{ background: {END_PANEL}; height: 12px; border-radius: 6px; }}
            QScrollBar::handle:horizontal {{ background: {END_PANEL_RAISED}; border-radius: 6px; min-width: 44px; }}
            QScrollBar::handle:horizontal:hover {{ background: {END_PORTAL}; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
            QDialog {{ background-color: {END_BG}; }}
            QMessageBox {{ background-color: {END_BG}; color: {END_TEXT}; }}
            QLabel {{ color: {END_TEXT}; background: transparent; }}
            QFrame {{ background: transparent; }}
            QStackedWidget {{ background: transparent; }}
            QGridLayout {{ containment: QRect(0,0,width(),height()); }}
        """)

        if APP_ICON.exists():
            app.setWindowIcon(QIcon(str(APP_ICON)))

        splash.finish()
        sys.exit(app.exec())
    except Exception:
        logging.critical("Failed to start NeoLauncher", exc_info=True)
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()