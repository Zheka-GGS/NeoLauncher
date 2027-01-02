"""Background tasks whose callbacks run on the Qt main thread."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from PyQt6.QtCore import QObject, pyqtSignal

logger = logging.getLogger("tasks")


class TaskRunner(QObject):
    _finished = pyqtSignal(object, object)

    def __init__(self, parent: QObject | None = None, workers: int = 4) -> None:
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="neo-task")
        self._finished.connect(self._dispatch)

    def submit(self, operation: Callable, on_done: Callable, on_error: Callable) -> None:
        def work() -> None:
            try:
                result = operation()
            except Exception as exc:  # reported to the UI, not swallowed
                logger.warning("Background task failed", exc_info=True)
                self._emit(on_error, str(exc))
            else:
                self._emit(on_done, result)

        self._pool.submit(work)

    def _emit(self, callback: Callable, payload: object) -> None:
        try:
            self._finished.emit(callback, payload)
        except RuntimeError:  # the launcher is closing
            pass

    def _dispatch(self, callback: Callable, payload: object) -> None:
        try:
            callback(payload)
        except RuntimeError as exc:
            if "has been deleted" not in str(exc):  # its dialog was closed meanwhile
                raise

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
