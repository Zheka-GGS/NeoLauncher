"""Application entry point for NeoLauncher."""

import sys
import os
import logging
import traceback
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from gui import NeoLauncherApp

LOG_FILE = Path(__file__).resolve().parent / "neolauncher.log"


def _setup_logging() -> None:
    logging.basicConfig(
        filename=str(LOG_FILE),
        level=logging.DEBUG,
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
        window = NeoLauncherApp()
        window.show()
        logging.info("Main window shown")
        sys.exit(app.exec())
    except Exception:
        logging.critical("Failed to start NeoLauncher", exc_info=True)
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()
