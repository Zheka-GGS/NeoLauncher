"""Application entry point for NeoLauncher."""

import sys
import logging
import traceback

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon

from gui import (
    NeoLauncherApp,
    CURRENT_VERSION,
    END_BG,
    END_PANEL,
    END_PANEL_RAISED,
    END_BORDER,
    END_TEXT,
    END_PORTAL,
    END_PORTAL_GLOW,
    END_STONE,
    END_CHORUS,
    END_DANGER,
    END_DANGER_BG,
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

        # NeoLauncher industrial neon theme.
        window = NeoLauncherApp()
        window.show()
        logging.info("Main window shown")
        window.setStyleSheet(f"""
            QMainWindow {{
                background-color: {END_BG};
                color: {END_TEXT};
                font-family: 'Segoe UI', 'Arial Narrow', sans-serif;
                border: none;
            }}
            QFrame {{ background: transparent; }}
            QPushButton {{
                background-color: {END_PANEL};
                color: {END_TEXT};
                border: 1px solid {END_BORDER};
                border-radius: 2px;
                padding: 8px 14px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {END_PORTAL_GLOW};
                color: #ffffff;
                border-color: {END_PORTAL_GLOW};
            }}
            QPushButton:pressed {{
                background-color: {END_CHORUS};
            }}
            QLineEdit {{
                background-color: {END_PANEL_RAISED};
                border: 1px solid {END_BORDER};
                border-radius: 2px;
                padding: 8px 12px;
                color: {END_TEXT};
                font-size: 14px;
            }}
            QLineEdit:focus {{
                border: 1px solid {END_CHORUS};
            }}
            QProgressBar {{
                background-color: {END_PANEL_RAISED};
                border-radius: 3px;
                height: 4px;
            }}
            QProgressBar::chunk {{
                background: {END_PORTAL};
                border-radius: 2px;
            }}
            QScrollArea {{ border: none; background: transparent; }}
            QScrollBar:vertical {{ background: {END_BG}; width: 10px; border-radius: 2px; }}
            QScrollBar::handle:vertical {{ background: {END_BORDER}; border-radius: 2px; min-height: 44px; }}
            QScrollBar::handle:vertical:hover {{ background: {END_PORTAL}; }}
            QScrollBar:horizontal {{ background: {END_PANEL}; height: 12px; border-radius: 6px; }}
            QScrollBar::handle:horizontal {{ background: {END_PANEL_RAISED}; border-radius: 6px; min-width: 44px; }}
            QScrollBar::handle:horizontal:hover {{ background: {END_STONE}; }}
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