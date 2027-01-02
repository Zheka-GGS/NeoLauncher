"""Application entry point for NeoLauncher."""

import sys
import logging
import traceback

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon

from ui import APP_VERSION, style
from ui.window import MainWindow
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
    # Parallel downloads overflow the pool; that is harmless noise in the log.
    logging.getLogger("urllib3.connectionpool").setLevel(logging.ERROR)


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
        app.setStyleSheet(style.stylesheet())

        # ── Animated splash screen while the main window boots ──────
        from splash import SplashScreen
        splash = SplashScreen(APP_VERSION)
        splash.show()
        app.processEvents()

        window = MainWindow()
        window.show()
        logging.info("Main window shown")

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