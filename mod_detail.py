"""In-launcher project detail page (TLauncher-style) for mods and modpacks.

Opened by clicking a catalog card. Loads full project info, description, gallery
and version list asynchronously (never blocks the UI), and offers an install
button that delegates back to the launcher.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import QObject, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import mod_manager
import modpack_manager

logger = logging.getLogger("mod_detail")

_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mod-detail")


class _FetchWorker(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, operation) -> None:
        super().__init__()
        self._operation = operation

    def run(self) -> None:
        try:
            self.done.emit(self._operation())
        except Exception as exc:
            self.failed.emit(str(exc))


class ModDetailDialog(QDialog):
    """Detail view for a Modrinth mod or modpack."""

    icon_ready = pyqtSignal(object)
    gallery_ready = pyqtSignal(object)

    def __init__(self, hit: dict, kind: str, parent=None, on_install=None,
                 version: str = "", loader: str = "") -> None:
        super().__init__(parent)
        self.hit = hit
        self.kind = kind
        self.on_install = on_install
        self.version = version
        self.loader = loader
        self.project_id = str(hit.get("project_id", hit.get("slug", "")))
        self._thread = None
        self._worker = None
        self.icon_ready.connect(self._set_icon)
        self.gallery_ready.connect(self._add_gallery)
        self.setWindowTitle("Modrinth · NeoLauncher")
        self.resize(860, 640)
        self.setMinimumSize(640, 480)
        self.setStyleSheet("QDialog { background-color: #0a0a0a; color: #d6d6d6; }")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Top bar: back + install ────────────────────────────────
        top = QFrame()
        top.setStyleSheet("QFrame { background-color: #000000; border-bottom: 2px solid #b30000; }")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(16, 10, 16, 10)
        top_layout.setSpacing(10)

        self.back_btn = QPushButton("← Back")
        self.back_btn.setFixedHeight(36)
        self.back_btn.setStyleSheet(
            "QPushButton { background-color: #161616; color: #d6d6d6; border: 1px solid #2a2a2a;"
            " border-radius: 2px; padding: 6px 14px; font-weight: bold; }"
            "QPushButton:hover { background-color: #ffb000; color: #0a0a0a; }"
        )
        self.back_btn.clicked.connect(self.accept)
        top_layout.addWidget(self.back_btn)
        top_layout.addStretch(1)

        self.install_btn = QPushButton("Install")
        self.install_btn.setFixedHeight(36)
        self.install_btn.setStyleSheet(
            "QPushButton { background-color: #b30000; color: #ffffff; border: 1px solid #ff2a2a;"
            " border-radius: 2px; padding: 6px 18px; font-weight: bold; }"
            "QPushButton:hover { background-color: #ff2a2a; }"
            "QPushButton:disabled { background-color: #111111; color: #606060; }"
        )
        self.install_btn.clicked.connect(self._trigger_install)
        top_layout.addWidget(self.install_btn)
        root.addWidget(top)

        # ── Scrollable body ────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(
            "QScrollArea { border: none; background: transparent; }"
            "QScrollBar:vertical { background: #0a0a0a; width: 10px; border-radius: 2px; }"
            "QScrollBar::handle:vertical { background: #2a2a2a; border-radius: 2px; min-height: 44px; }"
            "QScrollBar::handle:vertical:hover { background: #ffb000; }"
            "QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }"
            "QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }"
        )
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 20, 24, 20)
        body_layout.setSpacing(16)
        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

        # ── Header: icon + title + meta ────────────────────────────
        header = QFrame()
        header.setStyleSheet("background: transparent;")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(18)

        self.icon_label = QLabel()
        self.icon_label.setFixedSize(112, 112)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setStyleSheet(
            "QLabel { background-color: #111111; border-radius: 2px; border: 1px solid #2a2a2a; }"
        )
        initial = str(hit.get("title", hit.get("slug", "?")))[:1].upper() or "?"
        self.icon_label.setText(initial)
        h_layout.addWidget(self.icon_label)

        title_col = QFrame()
        title_col.setStyleSheet("background: transparent;")
        tc_layout = QVBoxLayout(title_col)
        tc_layout.setContentsMargins(0, 0, 0, 0)
        tc_layout.setSpacing(6)

        self.title_label = QLabel(str(hit.get("title", hit.get("slug", "Unknown"))))
        self.title_label.setStyleSheet("color: #ffffff; font-family: 'Oswald','Arial Narrow'; font-size: 24px; font-weight: 800; background: transparent;")
        self.title_label.setWordWrap(True)
        tc_layout.addWidget(self.title_label)

        author = QLabel(f"Author: {hit.get('author', 'Unknown')}")
        author.setStyleSheet("color: #7a7a7a; font-size: 13px; background: transparent;")
        tc_layout.addWidget(author)

        stats = QLabel(
            f"{int(hit.get('downloads', 0)):,} downloads  ·  {int(hit.get('follows', 0)):,} followers"
        )
        stats.setStyleSheet("color: #7a7a7a; font-size: 12px; background: transparent;")
        tc_layout.addWidget(stats)

        cats = hit.get("categories", []) or []
        if cats:
            cat_lbl = QLabel("  ·  ".join(str(c) for c in cats[:6]))
            cat_lbl.setStyleSheet("color: #ffb000; font-size: 11px; font-weight: bold; background: transparent;")
            cat_lbl.setWordWrap(True)
            tc_layout.addWidget(cat_lbl)

        tc_layout.addStretch(1)
        h_layout.addWidget(title_col, stretch=1)
        body_layout.addWidget(header)

        # ── Description ────────────────────────────────────────────
        self.desc_label = QLabel("Loading description…")
        self.desc_label.setStyleSheet(
            "color: #d6d6d6; font-size: 13px; background: #111111; border: 1px solid #2a2a2a;"
            " border-left: 2px solid #b30000; border-radius: 2px; padding: 16px;"
        )
        self.desc_label.setWordWrap(True)
        self.desc_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        body_layout.addWidget(self.desc_label)

        # ── Gallery ────────────────────────────────────────────────
        self.gallery_row = QFrame()
        self.gallery_row.setStyleSheet("background: transparent;")
        self.gallery_layout = QHBoxLayout(self.gallery_row)
        self.gallery_layout.setContentsMargins(0, 0, 0, 0)
        self.gallery_layout.setSpacing(12)
        self.gallery_layout.addStretch(1)
        body_layout.addWidget(self.gallery_row)

        # ── Versions ───────────────────────────────────────────────
        self.versions_label = QLabel("Loading versions…")
        self.versions_label.setStyleSheet(
            "color: #7a7a7a; font-size: 12px; background: #111111; border: 1px solid #2a2a2a;"
            " border-radius: 2px; padding: 12px;"
        )
        self.versions_label.setWordWrap(True)
        body_layout.addWidget(self.versions_label)

        body_layout.addStretch(1)

        self._start_fetch()

    # ── Async fetch ────────────────────────────────────────────────
    def _start_fetch(self) -> None:
        if self.kind == "mod":
            operation = lambda: (
                mod_manager.fetch_project(self.project_id),
                mod_manager.fetch_project_versions(self.project_id, self.version or None, self.loader or None),
            )
        else:
            operation = lambda: (
                mod_manager.fetch_project(self.project_id),
                modpack_manager._fetch_latest_pack_version(self.project_id)[0],
            )
        self._worker = _FetchWorker(operation)
        self._worker.done.connect(self._on_loaded)
        self._worker.failed.connect(self._on_failed)
        self._thread = threading.Thread(target=self._worker.run, daemon=True)
        self._thread.start()

    @pyqtSlot(object)
    def _on_loaded(self, payload) -> None:
        project, versions = payload
        description = str(project.get("description") or self.hit.get("description") or "")
        body = str(project.get("body") or "")
        text = description
        if body:
            text = f"{description}\n\n{body}" if description else body
        self.desc_label.setText(text[:4000] if text else "No description available.")

        icon_url = project.get("icon_url") or self.hit.get("icon_url", "")
        if icon_url:
            future = _POOL.submit(mod_manager.fetch_project_icon_cached, self.project_id, icon_url)
            future.add_done_callback(self._apply_icon)

        gallery = project.get("gallery") or []
        for item in gallery[:4]:
            url = item.get("url") if isinstance(item, dict) else None
            if not url:
                continue
            future = _POOL.submit(mod_manager.fetch_project_icon, url)
            future.add_done_callback(self._make_gallery_loader(url))

        if isinstance(versions, list):
            shown = 0
            lines = []
            for ver in versions[:8]:
                if not isinstance(ver, dict):
                    continue
                name = str(ver.get("name") or ver.get("version_number") or "?")
                gv = ", ".join(ver.get("game_versions", [])[:4])
                lines.append(f"• {name}  (Minecraft {gv})")
                shown += 1
            self.versions_label.setText("\n".join(lines) if lines else "No versions found.")

    def _make_gallery_loader(self, url: str):
        def completed(future) -> None:
            try:
                data = future.result()
            except Exception as exc:
                logger.warning("Failed to decode or load mod gallery image: %s", exc)
                return
            self.gallery_ready.emit(data)
        return completed

    def _apply_icon(self, future) -> None:
        try:
            data = future.result()
        except Exception:
            return
        self.icon_ready.emit(data)

    @pyqtSlot(object)
    def _set_icon(self, data: bytes) -> None:
        pix = self._bytes_to_pixmap(data)
        if pix is not None:
            self.icon_label.setPixmap(pix.scaled(112, 112, Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))
            self.icon_label.setText("")

    @pyqtSlot(object)
    def _add_gallery(self, data: bytes) -> None:
        pix = self._bytes_to_pixmap(data)
        if pix is None:
            return
        lbl = QLabel()
        lbl.setFixedSize(180, 110)
        lbl.setPixmap(pix.scaled(180, 110, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation))
        lbl.setStyleSheet("QLabel { background-color: #111111; border-radius: 2px; border: 1px solid #2a2a2a; }")
        self.gallery_layout.insertWidget(self.gallery_layout.count() - 1, lbl)

    @staticmethod
    def _bytes_to_pixmap(data: bytes):
        from PyQt6.QtGui import QImage
        image = QImage()
        if not image.loadFromData(data):
            return None
        return QPixmap.fromImage(image)

    @pyqtSlot(str)
    def _on_failed(self, message: str) -> None:
        logger.error("Detail fetch failed: %s", message)
        self.desc_label.setText(f"Failed to load description: {message}")
        self.versions_label.setText("Versions unavailable.")

    def _trigger_install(self) -> None:
        if self.on_install:
            self.on_install(self.hit)
        self.accept()

    def closeEvent(self, event) -> None:
        event.accept()