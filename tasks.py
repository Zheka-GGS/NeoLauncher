"""Background tasks whose callbacks run on the Qt main thread."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from PyQt6.QtCore import QObject, pyqtSignal

logger = logging.getLogger("tasks")


class TaskRunner(QObject):
    _finished = pyqtSignal(object, object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="neo-task")
        self._finished.connect(self._dispatch)

    def submit(self, operation: Callable, on_done: Callable, on_error: Callable) -> None:
        def work() -> None:
            try:
                result = operation()
            except Exception as exc:  # reported to the UI, not swallowed
                logger.exception("Background task failed")
                self._finished.emit(on_error, str(exc))
            else:
                self._finished.emit(on_done, result)

        self._pool.submit(work)

    def _dispatch(self, callback: Callable, payload: object) -> None:
        callback(payload)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
