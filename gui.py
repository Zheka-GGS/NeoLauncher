"""NeoLauncher desktop interface — Minecraft End theme (PyQt6)."""

from __future__ import annotations

import io
import json
import logging
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Callable

import requests
from PIL import Image
from PyQt6.QtCore import (
    QEasingCurve,
    QObject,
    QPropertyAnimation,
    Qt,
    QThread,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import QColor, QFont, QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import instance_manager
import launcher_core
import mod_manager
import modpack_manager
import skin_manager


APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = APP_DIR / "config.json"
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,16}$")
LOADERS = ("Vanilla", "Fabric", "Forge", "NeoForge", "Quilt")
MOD_LOADERS = ("Fabric", "Forge", "NeoForge", "Quilt")

END_BG = "#050508"
END_PANEL = "#0f0f1a"
END_PANEL_RAISED = "#1a1a2e"
END_BORDER = "#2d1b4d"
END_TEXT = "#e8eaf6"
END_MUTED = "#8a8a9e"
END_PORTAL = "#bc13fe"
END_PORTAL_GLOW = "#d336ff"
END_STONE = "#d8c7a8"
END_STONE_DIM = "#8e7d61"
END_CHORUS = "#7a0ec7"

GITHUB_REPO = "Zheka-GGS/NeoLauncher"
GITHUB_API = f"https://api.github.com/repos/{GITHUB_REPO}"
CURRENT_VERSION = "2.0.0"
UPDATE_CHECK_INTERVAL = 600  # seconds between automatic update checks (10 minutes)

logger = logging.getLogger("gui")

JAVA_VERSIONS = [
    ("Java 17 (LTS)", "17", "https://api.adoptium.net/v3/assets/latest/17/hotspot"),
    ("Java 21 (LTS)", "21", "https://api.adoptium.net/v3/assets/latest/21/hotspot"),
]


def _game_version(profile: dict) -> str:
    return str(profile.get("game_version", profile.get("version", "")))


class EndSignal(QObject):
    log = pyqtSignal(str)
    progress = pyqtSignal(str, int, int)
    busy = pyqtSignal(bool)
    task_result = pyqtSignal(object)
    task_error = pyqtSignal(str)
    icon = pyqtSignal(str, str, object)


class TaskWorker(QObject):
    def __init__(self, operation: Callable) -> None:
        super().__init__()
        self.signals = EndSignal()
        self._operation = operation

    @pyqtSlot()
    def run(self) -> None:
        self.signals.busy.emit(True)
        try:
            result = self._operation()
            self.signals.task_result.emit(result)
        except Exception as exc:
            self.signals.task_error.emit(str(exc))
        finally:
            self.signals.busy.emit(False)


class EndButton(QPushButton):
    def __init__(self, text: str = "", variant: str = "primary", parent=None) -> None:
        super().__init__(text, parent)
        self.variant = variant
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._base_color = END_PORTAL
        self._hover_color = END_PORTAL_GLOW
        self._text_color = "#ffffff"
        self._apply_style()

    def _apply_style(self) -> None:
        if self.variant == "primary":
            self._base_color = END_PORTAL
            self._hover_color = END_PORTAL_GLOW
            self._text_color = "#ffffff"
        elif self.variant == "secondary":
            self._base_color = END_PANEL_RAISED
            self._hover_color = END_BORDER
            self._text_color = END_TEXT
        elif self.variant == "danger":
            self._base_color = "#3a1a1a"
            self._hover_color = "#5a2a2a"
            self._text_color = "#ffaaaa"
        elif self.variant == "ghost":
            self._base_color = "transparent"
            self._hover_color = END_PANEL_RAISED
            self._text_color = END_TEXT
        elif self.variant == "stone":
            self._base_color = END_STONE
            self._hover_color = "#e4d3b8"
            self._text_color = "#1a1a12"
        else:
            self._base_color = END_PORTAL
            self._hover_color = END_PORTAL_GLOW
            self._text_color = "#ffffff"

        super().setStyleSheet(self._get_stylesheet())

    def _get_stylesheet(self) -> str:
        return f"""
            QPushButton {{
                background-color: {self._base_color};
                color: {self._text_color};
                border: none;
                border-radius: 6px;
                font-weight: bold;
                padding: 8px 16px;
                min-height: 36px;
            }}
            QPushButton:hover {{
                background-color: {self._hover_color};
            }}
            QPushButton:disabled {{
                background-color: #2a2a40;
                color: #555566;
            }}
        """

    def setVariant(self, variant: str) -> None:
        self.variant = variant
        self._apply_style()

    def set_base_color(self, bg: str) -> None:
        self._base_color = bg
        super().setStyleSheet(self._get_stylesheet())

    def set_hover_color(self, color: str) -> None:
        self._hover_color = color
        super().setStyleSheet(self._get_stylesheet())

    def set_text_color(self, color: str) -> None:
        self._text_color = color
        super().setStyleSheet(self._get_stylesheet())


class EndPanel(QFrame):
    def __init__(self, raised: bool = False, parent=None) -> None:
        super().__init__(parent)
        bg = END_PANEL_RAISED if raised else END_PANEL
        self.setStyleSheet(
            f"""
            QFrame {{
                background-color: {bg};
                border: 1px solid {END_BORDER};
                border-radius: 8px;
            }}
            """
        )
        if raised:
            effect = QGraphicsDropShadowEffect(self)
            effect.setBlurRadius(16)
            effect.setColor(QColor("#000000"))
            effect.setOffset(0, 4)
            self.setGraphicsEffect(effect)


class EndLabel(QLabel):
    def __init__(self, text: str = "", kind: str = "text", parent=None) -> None:
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        colors = {
            "text": END_TEXT,
            "muted": END_MUTED,
            "portal": END_PORTAL,
            "stone": END_STONE,
            "chorus": END_CHORUS,
            "danger": "#ffaaaa",
        }
        self.setStyleSheet(f"color: {colors.get(kind, END_TEXT)}; background: transparent;")
        self.setWordWrap(True)


class SkinImageLabel(QLabel):
    def __init__(self, placeholder_text: str = "", parent=None) -> None:
        super().__init__(placeholder_text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(f"color: {END_MUTED}; background: transparent; border: none; font-size: 10px;")
        self.setPixmap(QPixmap())

    def set_placeholder(self, text: str) -> None:
        self.setPixmap(QPixmap())
        self.setText(text)


class IconLabel(QLabel):
    def __init__(self, initial: str = "N", parent=None) -> None:
        super().__init__(initial, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(
            f"background-color: {END_PANEL_RAISED}; color: {END_PORTAL}; "
            f"border-radius: 8px; border: 1px solid {END_PORTAL}; font-size: 20px; font-weight: bold;"
        )

    def set_image(self, pixmap: QPixmap) -> None:
        self.setPixmap(
            pixmap.scaled(60, 60, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )
        self.setText("")


class MinecraftLauncherApp(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("NeoLauncher — Minecraft Launcher")
        self.resize(1400, 900)
        self.setMinimumSize(1000, 750)
        self.setStyleSheet(f"QMainWindow {{ background-color: {END_BG}; }}")

        self.image_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="neo-image")
        self.image_widgets: dict[tuple[str, str], IconLabel] = {}
        self.image_refs: dict[tuple[str, str], QPixmap] = {}
        self.profiles: list[dict] = []
        self.remote_versions: list[str] = []
        self.selected_profile_id = ""
        self.current_page = "home"
        self.settings_window = None
        self.skin_texture_image = None
        self.skin_head_image = None
        self.nav_buttons: dict[str, list[EndButton]] = {
            key: [] for key in ("home", "profiles", "mods", "packs", "java", "updates")
        }
        self._current_thread = None
        self._last_update_check = 0
        self.version_type = "release"

        self._load_config()
        self._build_shell()
        self._build_pages()
        self._show_page("home")
        self._update_skin_preview()
        # Defer background data fetch until event loop is running so signals deliver properly
        QTimer.singleShot(0, self._refresh_launcher_data)
        QTimer.singleShot(100, self._check_for_updates_silent)

        # Wire progress callback from worker threads to UI
        self.signals_progress.connect(self._on_progress)

    def _load_config(self) -> None:
        self.config_data = {
            "username": "Player",
            "ram_gb": 4,
            "game_dir": str(launcher_core.default_game_directory()),
            "selected_profile": "",
            "version": "",
            "loader": "Fabric",
            "skin_path": "",
            "skin_model": "Classic",
            "java_path": "",
            "java_auto_download": True,
        }
        try:
            if CONFIG_FILE.exists():
                if CONFIG_FILE.is_symlink() or getattr(CONFIG_FILE, "is_junction", lambda: False)():
                    raise OSError("config.json is a link")
                if CONFIG_FILE.stat().st_size > 1024 * 1024:
                    raise OSError("config.json exceeds the 1 MB limit")
                saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    self.config_data.update(saved)
        except (OSError, json.JSONDecodeError):
            self.config_data["config_warning"] = "config.json is corrupted. New settings will be created."
        
        try:
            self.config_data["ram_gb"] = min(32, max(2, int(self.config_data["ram_gb"])))
        except (TypeError, ValueError):
            self.config_data["ram_gb"] = 4
            
        if self.config_data.get("loader") not in LOADERS:
            self.config_data["loader"] = "Fabric"
        if self.config_data.get("skin_model") not in {"Classic", "Slim"}:
            self.config_data["skin_model"] = "Classic"

    def _save_config(self) -> None:
        temporary = CONFIG_FILE.with_name(f".{CONFIG_FILE.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(self.config_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(CONFIG_FILE)
        except OSError as exc:
            self._log(f"Failed to save settings: {exc}")
            temporary.unlink(missing_ok=True)

    def _build_shell(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.header = QFrame()
        self.header.setFixedHeight(64)
        self.header.setStyleSheet(f"QFrame {{ background-color: {END_BG}; border-bottom: 1px solid {END_BORDER}; }}")
        hlayout = QHBoxLayout(self.header)
        hlayout.setContentsMargins(24, 0, 24, 0)
        hlayout.setSpacing(16)

        logo_layout = QHBoxLayout()
        logo_layout.setContentsMargins(0, 0, 0, 0)
        logo_layout.setSpacing(12)
        
        mark = QLabel("N")
        mark.setFixedSize(36, 36)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(
            f"color: #1a1a12; background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {END_PORTAL}, stop:1 {END_CHORUS}); "
            f"border-radius: 8px; font-size: 20px; font-weight: bold;"
        )
        logo_effect = QGraphicsDropShadowEffect(mark)
        logo_effect.setBlurRadius(12)
        logo_effect.setColor(QColor(END_PORTAL))
        mark.setGraphicsEffect(logo_effect)
        logo_layout.addWidget(mark)

        brand_text = QFrame()
        brand_text.setStyleSheet("background: transparent;")
        bt_layout = QVBoxLayout(brand_text)
        bt_layout.setContentsMargins(0, 0, 0, 0)
        bt_layout.setSpacing(2)
        
        lb1 = QLabel("NeoLauncher")
        lb1.setStyleSheet(f"color: {END_TEXT}; font-size: 18px; font-weight: bold; background: transparent;")
        lb2 = QLabel("MINECRAFT LAUNCHER • END EDITION")
        lb2.setStyleSheet(f"color: {END_PORTAL}; font-size: 9px; font-weight: bold; letter-spacing: 2px; background: transparent;")
        
        bt_layout.addWidget(lb1)
        bt_layout.addWidget(lb2)
        logo_layout.addWidget(brand_text)
        hlayout.addLayout(logo_layout)
        hlayout.addStretch(1)

        self.status_pill = QLabel("●  CONNECTING…")
        self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_pill.setStyleSheet(
            f"color: {END_PORTAL}; background-color: {END_PANEL_RAISED}; border-radius: 12px; "
            f"padding: 6px 16px; font-size: 11px; font-weight: bold; border: 1px solid {END_PORTAL};"
        )
        hlayout.addWidget(self.status_pill, alignment=Qt.AlignmentFlag.AlignVCenter)

        settings_btn = EndButton("Settings", variant="ghost")
        settings_btn.setFixedSize(36, 36)
        settings_btn.clicked.connect(self.open_settings)
        hlayout.addWidget(settings_btn, alignment=Qt.AlignmentFlag.AlignVCenter)

        root.addWidget(self.header)

        self.body = QFrame()
        self.body.setStyleSheet("background: transparent;")
        body_layout = QHBoxLayout(self.body)
        body_layout.setContentsMargins(20, 16, 20, 16)
        body_layout.setSpacing(16)

        self.sidebar = EndPanel(raised=True)
        self.sidebar.setFixedWidth(220)
        s_layout = QVBoxLayout(self.sidebar)
        s_layout.setContentsMargins(0, 18, 0, 18)
        s_layout.setSpacing(0)

        ws_label = EndLabel("WORKSPACE", kind="muted")
        ws_label.setStyleSheet("font-size: 10px; font-weight: bold; letter-spacing: 1.5px; background: transparent;")
        s_layout.addWidget(ws_label, alignment=Qt.AlignmentFlag.AlignLeft)
        s_layout.addSpacing(16)

        self.sidebar_nav = QFrame()
        self.sidebar_nav.setStyleSheet("background: transparent;")
        self.sidebar_nav_layout = QVBoxLayout(self.sidebar_nav)
        self.sidebar_nav_layout.setContentsMargins(10, 0, 10, 0)
        self.sidebar_nav_layout.setSpacing(8)
        s_layout.addWidget(self.sidebar_nav)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background-color: {END_BORDER};")
        s_layout.addWidget(sep)
        s_layout.addSpacing(16)

        prof_label = EndLabel("OFFLINE PROFILE", kind="muted")
        prof_label.setStyleSheet("font-size: 10px; font-weight: bold; letter-spacing: 1.5px; background: transparent;")
        s_layout.addWidget(prof_label, alignment=Qt.AlignmentFlag.AlignLeft)
        s_layout.addSpacing(10)

        self.sidebar_user = EndLabel("Player", kind="text")
        self.sidebar_user.setStyleSheet("font-size: 16px; font-weight: bold; background: transparent;")
        s_layout.addWidget(self.sidebar_user, alignment=Qt.AlignmentFlag.AlignLeft)

        self.sidebar_ram = EndLabel("4 GB RAM", kind="portal")
        self.sidebar_ram.setStyleSheet("font-size: 12px; font-weight: bold; background: transparent;")
        s_layout.addWidget(self.sidebar_ram, alignment=Qt.AlignmentFlag.AlignLeft)
        s_layout.addStretch(1)

        ver_label = EndLabel("NEOLAUNCHER  •  2.0.0", kind="muted")
        ver_label.setStyleSheet("font-size: 9px; background: transparent;")
        s_layout.addWidget(ver_label, alignment=Qt.AlignmentFlag.AlignLeft)

        body_layout.addWidget(self.sidebar)

        self.view_container = QFrame()
        self.view_container.setStyleSheet("background: transparent;")
        view_layout = QVBoxLayout(self.view_container)
        view_layout.setContentsMargins(0, 0, 0, 0)
        view_layout.setSpacing(0)

        self.page_stack = QStackedWidget()
        self.page_stack.setStyleSheet("background: transparent;")
        view_layout.addWidget(self.page_stack)
        body_layout.addWidget(self.view_container, stretch=1)
        root.addWidget(self.body, stretch=1)

        self.global_progress = QProgressBar()
        self.global_progress.setFixedHeight(4)
        self.global_progress.setTextVisible(False)
        self.global_progress.setStyleSheet(
            f"QProgressBar {{ background-color: {END_PANEL_RAISED}; border-radius: 2px; height: 4px; }} "
            f"QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {END_PORTAL}, stop:1 {END_CHORUS}); border-radius: 2px; }}"
        )
        self.global_progress.setValue(0)
        root.addWidget(self.global_progress)

        self.console_frame = EndPanel(raised=True)
        self.console_frame.setFixedHeight(0)
        console_layout = QVBoxLayout(self.console_frame)
        console_layout.setContentsMargins(16, 12, 16, 12)
        console_layout.setSpacing(6)
        
        console_header = QFrame()
        console_header.setStyleSheet("background: transparent;")
        ch_layout = QHBoxLayout(console_header)
        ch_layout.setContentsMargins(0, 0, 0, 0)
        
        ch_label = EndLabel("LIVE CONSOLE", kind="muted")
        ch_label.setStyleSheet("font-size: 10px; font-weight: bold; background: transparent;")
        ch_layout.addWidget(ch_label)
        ch_layout.addStretch(1)
        
        self.console_toggle = EndButton("Hide", variant="ghost")
        self.console_toggle.setFixedSize(70, 26)
        self.console_toggle.clicked.connect(self._toggle_console)
        ch_layout.addWidget(self.console_toggle)
        console_layout.addWidget(console_header)

        self.log_box = QLabel("")
        self.log_box.setStyleSheet(
            f"background-color: #040407; color: {END_MUTED}; border-radius: 6px; padding: 10px; "
            f"font-size: 11px; font-family: 'Consolas', 'Monospace'; border: 1px solid {END_BORDER};"
        )
        self.log_box.setWordWrap(True)
        self.log_box.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.log_box.setMinimumHeight(100)
        self.console_open = False
        self.log_box.hide()
        console_layout.addWidget(self.log_box)
        root.addWidget(self.console_frame)

        self._create_nav()

    def _create_nav(self) -> None:
        items = [
            ("home", "Home", "Home"),
            ("profiles", "Profiles", "Profiles"),
            ("mods", "Mods", "Mods"),
            ("packs", "Modpacks", "Modpacks"),
            ("java", "Java", "Java"),
            ("updates", "Updates", "Updates"),
        ]
        for key, icon, title in items:
            button = EndButton(f"{icon}", variant="ghost")
            button.setCheckable(True)
            button.setFixedHeight(44)
            button.setProperty("navKey", key)
            button.setStyleSheet(
                f"QPushButton {{ background-color: transparent; border-radius: 8px; "
                f"text-align: left; font-weight: bold; font-size: 14px; padding-left: 16px; color: {END_MUTED}; }}"
            )
            button.clicked.connect(lambda checked, page=key: self._show_page(page))
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.sidebar_nav_layout.addWidget(button, alignment=Qt.AlignmentFlag.AlignLeft)
            self.nav_buttons[key].append(button)
        self.sidebar_nav_layout.addStretch(1)

    def _build_pages(self) -> None:
        self.pages = {}
        for key in ("home", "profiles", "mods", "packs", "java", "updates"):
            page = QWidget()
            page.setStyleSheet("background: transparent;")
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(0)
            
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setStyleSheet(
                f"QScrollArea {{ border: none; background: transparent; }} "
                f"QScrollBar:vertical {{ background: transparent; width: 10px; border-radius: 5px; }} "
                f"QScrollBar::handle:vertical {{ background: {END_BORDER}; border-radius: 5px; min-height: 40px; }} "
                f"QScrollBar::handle:vertical:hover {{ background: {END_PANEL_RAISED}; }}"
            )
            
            content = QWidget()
            content.setStyleSheet("background: transparent;")
            content_layout = QVBoxLayout(content)
            content_layout.setContentsMargins(0, 0, 0, 0)
            content_layout.setSpacing(0)
            content_layout.addStretch(1)
            
            scroll.setWidget(content)
            page_layout.addWidget(scroll)
            setattr(self, f"_{key}_content", content)
            setattr(self, f"_{key}_content_layout", content_layout)
            self.pages[key] = page
            self.page_stack.addWidget(page)

        self._build_home(self._home_content_layout)
        self._build_profiles(self._profiles_content_layout)
        self._build_mods(self._mods_content_layout)
        self._build_packs(self._packs_content_layout)
        self._build_java(self._java_content_layout)
        self._build_updates(self._updates_content_layout)

    def _add_heading(self, layout, title: str, subtitle: str) -> QFrame:
        heading = QFrame()
        heading.setStyleSheet("background: transparent;")
        h_layout = QVBoxLayout(heading)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(6)
        
        lt = EndLabel(title, kind="text")
        lt.setStyleSheet("font-size: 28px; font-weight: bold; background: transparent;")
        ls = EndLabel(subtitle, kind="muted")
        ls.setStyleSheet("font-size: 13px; background: transparent;")
        
        h_layout.addWidget(lt)
        h_layout.addWidget(ls)
        layout.addWidget(heading)
        return heading

    def _add_section(self, layout, title: str, subtitle: str = "") -> QFrame:
        section = QFrame()
        section.setStyleSheet("background: transparent;")
        s_layout = QVBoxLayout(section)
        s_layout.setContentsMargins(0, 0, 0, 0)
        s_layout.setSpacing(10)
        
        if title:
            lt = EndLabel(title, kind="text")
            lt.setStyleSheet("font-size: 17px; font-weight: bold; background: transparent;")
            s_layout.addWidget(lt)
        if subtitle:
            ls = EndLabel(subtitle, kind="muted")
            ls.setStyleSheet("font-size: 12px; background: transparent;")
            s_layout.addWidget(ls)
        
        # Depth separator line
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {END_BORDER};")
        s_layout.addWidget(line)
        
        layout.addWidget(section)
        return section

    def _depth_card(self, widget: QFrame) -> QFrame:
        wrapper = QFrame()
        wrapper.setStyleSheet(
            f"""
            QFrame {{
                background-color: {END_PANEL};
                border: 1px solid {END_BORDER};
                border-radius: 10px;
            }}
            """
        )
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.setSpacing(0)
        wrapper_layout.addWidget(widget)
        return wrapper

    def _stat_card(self, parent_layout, number: str, label: str, desc: str) -> None:
        card = EndPanel(raised=True)
        card.setFixedWidth(200)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(6)

        num = EndLabel(number, kind="portal")
        num.setStyleSheet("font-size: 22px; font-weight: 800; background: transparent;")
        c_layout.addWidget(num)

        lbl = EndLabel(label, kind="text")
        lbl.setStyleSheet("font-size: 13px; font-weight: bold; background: transparent;")
        c_layout.addWidget(lbl)
        c_layout.addSpacing(2)

        dsc = EndLabel(desc, kind="muted")
        dsc.setStyleSheet("font-size: 11px; background: transparent;")
        dsc.setWordWrap(True)
        c_layout.addWidget(dsc)
        c_layout.addStretch(1)

        parent_layout.addWidget(card)

    def _mod_card(self, hit: dict, version: str, loader: str, installed: bool = False,
                  compatible: bool = True, on_install=None) -> QFrame:
        card = EndPanel(raised=True)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(8)

        # Header row with title and compatibility badge
        header = QFrame()
        header.setStyleSheet("background: transparent;")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(8)

        title = EndLabel(hit.get("title", "Unknown Mod"), kind="text")
        title.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        h_layout.addWidget(title)
        h_layout.addStretch(1)

        compat_color = END_STONE if compatible else "#ffaaaa"
        compat_text = "Compatible" if compatible else "Incompatible"
        badge = EndLabel(f"{compat_text}  ·  {version}  ·  {loader}", kind="muted")
        badge.setStyleSheet(
            f"font-size: 10px; font-weight: bold; background-color: {compat_color}; "
            f"color: #1a1a12; border-radius: 4px; padding: 2px 8px;"
        )
        h_layout.addWidget(badge)
        c_layout.addWidget(header)

        # Description
        desc = EndLabel(hit.get("description", "")[:160] + ("…" if len(hit.get("description", "")) > 160 else ""),
                        kind="muted")
        desc.setStyleSheet("font-size: 12px; background: transparent;")
        desc.setWordWrap(True)
        c_layout.addWidget(desc)
        c_layout.addSpacing(6)

        # Author / downloads
        meta = QFrame()
        meta.setStyleSheet("background: transparent;")
        m_layout = QHBoxLayout(meta)
        m_layout.setContentsMargins(0, 0, 0, 0)
        m_layout.setSpacing(12)

        author = EndLabel(hit.get("author", "Unknown"), kind="muted")
        author.setStyleSheet("font-size: 11px; background: transparent;")
        m_layout.addWidget(author)

        downloads = EndLabel(str(hit.get("downloads", 0)), kind="muted")
        downloads.setStyleSheet("font-size: 11px; background: transparent;")
        m_layout.addWidget(downloads)

        m_layout.addStretch(1)
        c_layout.addWidget(meta)

        # Action button
        if installed:
            action_btn = EndButton("Installed", variant="ghost")
            action_btn.setEnabled(False)
        elif compatible:
            action_btn = EndButton("Install", variant="primary")
            action_btn.setFixedHeight(32)
            if on_install:
                action_btn.clicked.connect(lambda: on_install(hit))
        else:
            action_btn = EndButton("Incompatible", variant="ghost")
            action_btn.setEnabled(False)
        action_btn.setFixedHeight(32)
        c_layout.addWidget(action_btn)

        return card

    def _info_card(self, title: str, subtitle: str, content_widget: QWidget) -> QFrame:
        card = EndPanel(raised=True)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(20, 16, 20, 16)
        c_layout.setSpacing(10)

        t = EndLabel(title, kind="text")
        t.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        c_layout.addWidget(t)

        s = EndLabel(subtitle, kind="muted")
        s.setStyleSheet("font-size: 12px; background: transparent;")
        s.setWordWrap(True)
        c_layout.addWidget(s)
        c_layout.addSpacing(8)

        c_layout.addWidget(content_widget)
        return card

    def _build_home(self, layout) -> None:
        # ── Hero section ──────────────────────────────────────────
        hero = QFrame()
        hero.setStyleSheet(
            f"""
            QFrame {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
                    stop:0 {END_PORTAL}, stop:0.5 {END_CHORUS}, stop:1 {END_BG});
                border-radius: 16px;
            }}
            """
        )
        hero.setFixedHeight(260)
        h_layout = QVBoxLayout(hero)
        h_layout.setContentsMargins(40, 30, 40, 30)
        h_layout.setSpacing(12)

        # Eyebrow
        eyebrow = EndLabel("NeoLauncher · Minecraft Launcher", kind="portal")
        eyebrow.setStyleSheet(
            "font-size: 11px; font-weight: bold; letter-spacing: 3px; background: transparent;"
        )
        h_layout.addWidget(eyebrow)

        # Headline
        headline = EndLabel("Your World. Your Rules.", kind="text")
        headline.setStyleSheet(
            "font-size: 40px; font-weight: 900; background: transparent; color: #ffffff;"
        )
        headline.setWordWrap(True)
        h_layout.addWidget(headline)

        # Subheadline
        sub = EndLabel(
            "Install versions, manage mods, and run modpacks in one clean, modern launcher. "
            "No hassle, no complications.",
            kind="text",
        )
        sub.setStyleSheet("font-size: 16px; background: transparent; color: #e0e0e0;")
        sub.setWordWrap(True)
        h_layout.addWidget(sub)
        h_layout.addSpacing(16)

        # CTA buttons
        cta_row = QFrame()
        cta_row.setStyleSheet("background: transparent;")
        cta_layout = QHBoxLayout(cta_row)
        cta_layout.setContentsMargins(0, 0, 0, 0)
        cta_layout.setSpacing(12)

        self.home_profile_btn = EndButton("Select Profile", variant="secondary")
        self.home_profile_btn.setFixedHeight(48)
        self.home_profile_btn.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 10px; "
            f"color: {END_TEXT}; font-size: 15px; font-weight: bold; text-align: left; padding-left: 20px; }}"
        )
        self.home_profile_btn.clicked.connect(self._open_profile_menu)
        cta_layout.addWidget(self.home_profile_btn)

        self.play_button = EndButton("▶  Play Minecraft", variant="primary")
        self.play_button.setFixedSize(200, 48)
        self.play_button.clicked.connect(self._launch_game)
        cta_layout.addWidget(self.play_button)

        cta_layout.addStretch(1)
        h_layout.addWidget(cta_row)
        layout.addWidget(hero)
        layout.addSpacing(16)

        # ── Stats row ─────────────────────────────────────────────
        stats = QFrame()
        stats.setStyleSheet("background: transparent;")
        s_layout = QHBoxLayout(stats)
        s_layout.setContentsMargins(0, 0, 0, 0)
        s_layout.setSpacing(20)

        self._stat_card(s_layout, "0", "Versions Available", "Minecraft releases and snapshots")
        self._stat_card(s_layout, "0", "Mods Managed", "From Modrinth catalog")
        self._stat_card(s_layout, "0", "Instances", "Isolated game profiles")
        self._stat_card(s_layout, "0 GB", "RAM Allocated", "For smooth gameplay")

        layout.addWidget(stats)
        layout.addSpacing(24)

        # ── Feature grid ──────────────────────────────────────────
        feat_title = EndLabel("Features", kind="text")
        feat_title.setStyleSheet("font-size: 22px; font-weight: bold; background: transparent;")
        layout.addWidget(feat_title)
        layout.addSpacing(12)

        features = QFrame()
        features.setStyleSheet("background: transparent;")
        f_layout = QGridLayout(features)
        f_layout.setContentsMargins(0, 0, 0, 0)
        f_layout.setHorizontalSpacing(16)
        f_layout.setVerticalSpacing(16)

        feature_items = [
            ("◆", "Versions", "Vanilla, Fabric, Forge, NeoForge, Quilt — any release or snapshot.",
             lambda: self._show_page("profiles")),
            ("Mods", "Mods", "Browse and install mods from Modrinth with one click.",
             lambda: self._show_page("mods")),
            ("Modpacks", "Modpacks", "Import .mrpack modpacks into isolated instances.",
             lambda: self._show_page("packs")),
            ("Java", "Java", "Automatic Java 17/21 download and management.",
             lambda: self._show_page("java")),
            ("Skins", "Skins", "Custom skin support via CustomSkinLoader.",
             lambda: self._show_page("home")),
            ("Updates", "Updates", "Automatic launcher update checks from GitHub.",
             lambda: self._show_page("updates")),
        ]

        for i, (icon, title, desc, action) in enumerate(feature_items):
            card = self._feature_card(icon, title, desc, action)
            r, c = divmod(i, 3)
            f_layout.addWidget(card, r, c)

        layout.addWidget(features)
        layout.addSpacing(24)

        # ── Quick access ──────────────────────────────────────────
        qa_title = EndLabel("Quick Actions", kind="text")
        qa_title.setStyleSheet("font-size: 22px; font-weight: bold; background: transparent;")
        layout.addWidget(qa_title)
        layout.addSpacing(12)

        quick = QFrame()
        quick.setStyleSheet("background: transparent;")
        q_layout = QHBoxLayout(quick)
        q_layout.setContentsMargins(0, 0, 0, 0)
        q_layout.setSpacing(12)

        self._quick_card(q_layout, "Play", "Launch your selected instance", "Play", lambda: self._launch_game())
        self._quick_card(q_layout, "New Profile", "Create a game instance", "+", lambda: self._show_page("profiles"))
        self._quick_card(q_layout, "Mods", "Browse Modrinth catalog", "Mods", lambda: self._show_page("mods"))
        self._quick_card(q_layout, "Java", "Install or change Java", "Java", lambda: self._show_page("java"))

        layout.addWidget(quick)
        layout.addStretch(1)

    def _stat_card(self, parent_layout, number: str, label: str, desc: str) -> None:
        card = EndPanel(raised=True)
        card.setFixedWidth(200)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(6)

        num = EndLabel(number, kind="portal")
        num.setStyleSheet("font-size: 22px; font-weight: 800; background: transparent;")
        c_layout.addWidget(num)

        lbl = EndLabel(label, kind="text")
        lbl.setStyleSheet("font-size: 13px; font-weight: bold; background: transparent;")
        c_layout.addWidget(lbl)
        c_layout.addSpacing(2)

        dsc = EndLabel(desc, kind="muted")
        dsc.setStyleSheet("font-size: 11px; background: transparent;")
        dsc.setWordWrap(True)
        c_layout.addWidget(dsc)
        c_layout.addStretch(1)

        parent_layout.addWidget(card)

    def _feature_card(self, icon: str, title: str, desc: str, action) -> QFrame:
        card = EndPanel(raised=True)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(18, 16, 18, 16)
        c_layout.setSpacing(10)

        top = QFrame()
        top.setStyleSheet("background: transparent;")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(0)

        ico = EndLabel(icon, kind="portal")
        ico.setStyleSheet("font-size: 20px; background: transparent;")
        top_layout.addWidget(ico)
        top_layout.addStretch(1)
        c_layout.addWidget(top)

        t = EndLabel(title, kind="text")
        t.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        c_layout.addWidget(t)

        d = EndLabel(desc, kind="muted")
        d.setStyleSheet("font-size: 12px; background: transparent;")
        d.setWordWrap(True)
        c_layout.addWidget(d)
        c_layout.addStretch(1)

        card.setFixedHeight(140)
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.mousePressEvent = lambda event: action()
        return card

    def _quick_card(self, parent_layout, title: str, desc: str, icon: str, action) -> None:
        card = EndPanel(raised=True)
        card.setFixedWidth(200)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(8)

        top = QFrame()
        top.setStyleSheet("background: transparent;")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(0)

        ico = EndLabel(icon, kind="portal")
        ico.setStyleSheet("font-size: 20px; background: transparent;")
        top_layout.addWidget(ico)
        top_layout.addStretch(1)
        c_layout.addWidget(top)

        t = EndLabel(title, kind="text")
        t.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        c_layout.addWidget(t)

        d = EndLabel(desc, kind="muted")
        d.setStyleSheet("font-size: 12px; background: transparent;")
        c_layout.addWidget(d)
        c_layout.addStretch(1)

        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.mousePressEvent = lambda event: action()
        parent_layout.addWidget(card)

    def _build_profiles(self, layout) -> None:
        self._add_section(layout, "Profiles", "Create and manage Minecraft instances.")

        # ── Create profile form ───────────────────────────────────
        form = EndPanel(raised=True)
        f_layout = QGridLayout(form)
        f_layout.setContentsMargins(24, 20, 24, 20)
        f_layout.setHorizontalSpacing(12)
        f_layout.setVerticalSpacing(10)

        ft = EndLabel("Create New Profile", kind="text")
        ft.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        f_layout.addWidget(ft, 0, 0, 1, 2)
        f_layout.setRowMinimumHeight(1, 2)

        self.profile_name_input = QLineEdit()
        self.profile_name_input.setPlaceholderText("Profile name (e.g. My Survival)")
        self.profile_name_input.setFixedHeight(42)
        self.profile_name_input.setStyleSheet(
            f"QLineEdit {{ background-color: {END_PANEL_RAISED}; border: 1px solid {END_BORDER}; "
            f"border-radius: 8px; padding: 8px 14px; color: {END_TEXT}; font-size: 14px; }}"
        )
        f_layout.addWidget(self.profile_name_input, 1, 0, 1, 2)

        row2 = QFrame()
        row2.setStyleSheet("background: transparent;")
        r2_layout = QHBoxLayout(row2)
        r2_layout.setContentsMargins(0, 0, 0, 0)
        r2_layout.setSpacing(10)

        self.remote_version_menu = EndButton("Loading versions…", variant="secondary")
        self.remote_version_menu.setFixedHeight(42)
        self.remote_version_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; "
            f"text-align: left; padding-left: 14px; }}"
        )
        self.remote_version_menu.clicked.connect(self._open_version_menu)
        r2_layout.addWidget(self.remote_version_menu, stretch=1)

        self.version_type_menu = EndButton("Release", variant="secondary")
        self.version_type_menu.setFixedSize(90, 42)
        self.version_type_menu.clicked.connect(self._open_version_type_menu)
        r2_layout.addWidget(self.version_type_menu)

        self.loader_menu = EndButton(self.config_data["loader"], variant="secondary")
        self.loader_menu.setFixedHeight(42)
        self.loader_menu.clicked.connect(self._open_loader_menu)
        r2_layout.addWidget(self.loader_menu)

        f_layout.addWidget(row2, 2, 0, 1, 2)

        self.install_profile_button = EndButton("Download & Install", variant="primary")
        self.install_profile_button.setFixedHeight(44)
        self.install_profile_button.clicked.connect(self._install_profile)
        f_layout.addWidget(self.install_profile_button, 3, 0, 1, 2)

        self.install_progress = QProgressBar()
        self.install_progress.setFixedHeight(4)
        self.install_progress.setTextVisible(False)
        self.install_progress.setStyleSheet(
            f"QProgressBar {{ background-color: {END_PANEL_RAISED}; border-radius: 2px; height: 4px; }} "
            f"QProgressBar::chunk {{ background: {END_PORTAL}; border-radius: 2px; }}"
        )
        self.install_progress.setValue(0)
        f_layout.addWidget(self.install_progress, 4, 0, 1, 2)

        note = EndLabel(
            "Modified profiles have their own mods, saves, logs, and settings folders.",
            kind="muted",
        )
        note.setStyleSheet("font-size: 12px; background: transparent;")
        note.setWordWrap(True)
        f_layout.addWidget(note, 5, 0, 1, 2)

        f_layout.setColumnStretch(0, 1)
        f_layout.setColumnStretch(1, 1)
        layout.addWidget(form)
        layout.addSpacing(16)

        # ── Installed instances list ──────────────────────────────
        self._add_section(layout, "Your Instances", "Isolated game profiles with their own mods and worlds.")

        self.profile_list = QFrame()
        self.profile_list.setStyleSheet("background: transparent;")
        pl_layout = QVBoxLayout(self.profile_list)
        pl_layout.setContentsMargins(0, 0, 0, 0)
        pl_layout.setSpacing(10)

        refresh_row = QFrame()
        refresh_row.setStyleSheet("background: transparent;")
        rr_layout = QHBoxLayout(refresh_row)
        rr_layout.setContentsMargins(0, 0, 0, 0)
        rr_layout.setSpacing(0)

        refresh_btn = EndButton("Refresh", variant="secondary")
        refresh_btn.setFixedSize(100, 32)
        refresh_btn.clicked.connect(self._refresh_launcher_data)
        rr_layout.addWidget(refresh_btn)
        rr_layout.addStretch(1)
        pl_layout.addWidget(refresh_row)

        layout.addWidget(self.profile_list)
        layout.addStretch(1)

    def _build_mods(self, layout) -> None:
        self._add_section(layout, "Mods", "Modrinth catalog. Install mods only into compatible instances.")

        # ── Controls ──────────────────────────────────────────────
        controls = EndPanel(raised=True)
        c_layout = QHBoxLayout(controls)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(10)

        self.mod_query = QLineEdit()
        self.mod_query.setPlaceholderText("Search mods (e.g. Sodium, Iris, minimap)")
        self.mod_query.setFixedHeight(42)
        self.mod_query.setStyleSheet(
            f"QLineEdit {{ background-color: {END_PANEL_RAISED}; border: 1px solid {END_BORDER}; "
            f"border-radius: 8px; padding: 8px 14px; color: {END_TEXT}; font-size: 14px; }}"
        )
        c_layout.addWidget(self.mod_query, stretch=1)

        self.mod_version_menu = EndButton("1.21.1", variant="secondary")
        self.mod_version_menu.setFixedSize(110, 42)
        self.mod_version_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; "
            f"text-align: left; padding-left: 14px; }}"
        )
        self.mod_version_menu.clicked.connect(self._open_mod_version_menu)
        c_layout.addWidget(self.mod_version_menu)

        self.mod_loader_menu = EndButton("Fabric", variant="secondary")
        self.mod_loader_menu.setFixedSize(100, 42)
        self.mod_loader_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; "
            f"text-align: left; padding-left: 14px; }}"
        )
        self.mod_loader_menu.clicked.connect(self._open_mod_loader_menu)
        c_layout.addWidget(self.mod_loader_menu)

        self.search_mod_button = EndButton("Search", variant="primary")
        self.search_mod_button.setFixedSize(100, 42)
        self.search_mod_button.clicked.connect(self._search_mods)
        c_layout.addWidget(self.search_mod_button)
        layout.addWidget(controls)
        layout.addSpacing(16)

        # ── Search results ────────────────────────────────────────
        self._add_section(layout, "Search Results", "Mods filtered by selected version and loader.")

        self.mod_results = QFrame()
        self.mod_results.setStyleSheet("background: transparent;")
        mr_layout = QVBoxLayout(self.mod_results)
        mr_layout.setContentsMargins(0, 0, 0, 0)
        mr_layout.setSpacing(12)
        layout.addWidget(self.mod_results)
        layout.addSpacing(24)

        # ── Installed mods ────────────────────────────────────────
        self._add_section(layout, "Installed in Selected Instance", "Toggle or delete mods for the active profile.")

        self.installed_mods = QFrame()
        self.installed_mods.setStyleSheet("background: transparent;")
        im_layout = QVBoxLayout(self.installed_mods)
        im_layout.setContentsMargins(0, 0, 0, 0)
        im_layout.setSpacing(8)
        layout.addWidget(self.installed_mods)
        layout.addStretch(1)

    def _build_packs(self, layout) -> None:
        self._add_section(layout, "Modpacks", "Install ready-made .mrpack instances with mods and settings.")

        controls = EndPanel(raised=True)
        c_layout = QHBoxLayout(controls)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(10)

        self.pack_query = QLineEdit()
        self.pack_query.setPlaceholderText("Pack name or genre")
        self.pack_query.setFixedHeight(42)
        self.pack_query.setStyleSheet(
            f"QLineEdit {{ background-color: {END_PANEL_RAISED}; border: 1px solid {END_BORDER}; "
            f"border-radius: 8px; padding: 8px 14px; color: {END_TEXT}; font-size: 14px; }}"
        )
        c_layout.addWidget(self.pack_query, stretch=1)

        self.search_pack_button = EndButton("Find Packs", variant="primary")
        self.search_pack_button.setFixedSize(110, 42)
        self.search_pack_button.clicked.connect(self._search_packs)
        c_layout.addWidget(self.search_pack_button)

        import_btn = EndButton("Import .mrpack", variant="secondary")
        import_btn.setFixedSize(120, 42)
        import_btn.clicked.connect(self._import_local_pack)
        c_layout.addWidget(import_btn)
        layout.addWidget(controls)
        layout.addSpacing(16)

        note = EndPanel(raised=True)
        n_layout = QVBoxLayout(note)
        n_layout.setContentsMargins(18, 14, 18, 14)

        ns1 = EndLabel("Pack Security", kind="portal")
        ns1.setStyleSheet("font-size: 10px; font-weight: bold; letter-spacing: 1px; background: transparent;")
        n_layout.addWidget(ns1)
        n_layout.addSpacing(4)

        ns2 = EndLabel(
            "Files verified via SHA-1/SHA-512; ZIP paths checked before extraction. "
            "Mods are executable code.",
            kind="muted",
        )
        ns2.setStyleSheet("font-size: 12px; background: transparent;")
        ns2.setWordWrap(True)
        n_layout.addWidget(ns2)
        layout.addWidget(note)
        layout.addSpacing(12)

        self._add_section(layout, "Modpack Catalog", "Ready-made collections of mods for Minecraft.")

        self.pack_results = QFrame()
        self.pack_results.setStyleSheet("background: transparent;")
        pr_layout = QVBoxLayout(self.pack_results)
        pr_layout.setContentsMargins(0, 0, 0, 0)
        pr_layout.setSpacing(12)
        layout.addWidget(self.pack_results)
        layout.addSpacing(24)

        self._add_section(layout, "Installed Modpacks", "Your installed modpack instances.")

        self.installed_packs = QFrame()
        self.installed_packs.setStyleSheet("background: transparent;")
        ip_layout = QVBoxLayout(self.installed_packs)
        ip_layout.setContentsMargins(0, 0, 0, 0)
        ip_layout.setSpacing(8)
        layout.addWidget(self.installed_packs)
        layout.addStretch(1)

    def _build_java(self, layout) -> None:
        self._add_section(layout, "Java Manager", "Automatic Java download and updates for Minecraft.")

        info = EndPanel(raised=True)
        i_layout = QVBoxLayout(info)
        i_layout.setContentsMargins(20, 16, 20, 16)
        i_layout.setSpacing(10)

        java_label = EndLabel("Java Runtime", kind="text")
        java_label.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        i_layout.addWidget(java_label)

        self.java_status = EndLabel("Detecting Java…", kind="muted")
        self.java_status.setStyleSheet("font-size: 13px; background: transparent;")
        i_layout.addWidget(self.java_status)
        i_layout.addSpacing(8)

        java_btns = QFrame()
        java_btns.setStyleSheet("background: transparent;")
        jb_layout = QHBoxLayout(java_btns)
        jb_layout.setContentsMargins(0, 0, 0, 0)
        jb_layout.setSpacing(10)

        for label, version, api_url in JAVA_VERSIONS:
            btn = EndButton(f"Install Java {label}", variant="secondary")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, v=version: self._install_java(v))
            jb_layout.addWidget(btn)

        jb_layout.addStretch(1)
        i_layout.addWidget(java_btns)
        layout.addWidget(info)
        layout.addSpacing(16)

        custom = EndPanel(raised=True)
        c_layout = QVBoxLayout(custom)
        c_layout.setContentsMargins(20, 16, 20, 16)
        c_layout.setSpacing(10)

        custom_label = EndLabel("Custom Java Path", kind="text")
        custom_label.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        c_layout.addWidget(custom_label)

        self.java_path_input = QLineEdit(str(self.config_data.get("java_path", "")))
        self.java_path_input.setPlaceholderText("Path to java.exe or javaw.exe")
        self.java_path_input.setFixedHeight(42)
        self.java_path_input.setStyleSheet(
            f"QLineEdit {{ background-color: {END_PANEL_RAISED}; border: 1px solid {END_BORDER}; "
            f"border-radius: 8px; padding: 8px 14px; color: {END_TEXT}; font-size: 14px; }}"
        )
        c_layout.addWidget(self.java_path_input)

        browse_row = QFrame()
        browse_row.setStyleSheet("background: transparent;")
        br_layout = QHBoxLayout(browse_row)
        br_layout.setContentsMargins(0, 0, 0, 0)
        br_layout.setSpacing(10)

        browse_btn = EndButton("Browse", variant="secondary")
        browse_btn.setFixedSize(100, 42)
        browse_btn.clicked.connect(self._browse_java)
        br_layout.addWidget(browse_btn)

        save_java_btn = EndButton("Save Java Path", variant="primary")
        save_java_btn.setFixedHeight(42)
        save_java_btn.clicked.connect(self._save_java_path)
        br_layout.addWidget(save_java_btn)

        br_layout.addStretch(1)
        c_layout.addWidget(browse_row)
        layout.addWidget(custom)
        layout.addStretch(1)

    def _build_updates(self, layout) -> None:
        self._add_section(layout, "Updates", "Check for NeoLauncher updates on GitHub.")

        info = EndPanel(raised=True)
        i_layout = QVBoxLayout(info)
        i_layout.setContentsMargins(20, 16, 20, 16)
        i_layout.setSpacing(10)

        self.update_status = EndLabel("Checking for updates…", kind="muted")
        self.update_status.setStyleSheet("font-size: 14px; background: transparent;")
        i_layout.addWidget(self.update_status)

        self.update_info = EndLabel("", kind="muted")
        self.update_info.setStyleSheet("font-size: 12px; background: transparent;")
        self.update_info.setWordWrap(True)
        i_layout.addWidget(self.update_info)
        i_layout.addSpacing(8)

        btns = QFrame()
        btns.setStyleSheet("background: transparent;")
        b_layout = QHBoxLayout(btns)
        b_layout.setContentsMargins(0, 0, 0, 0)
        b_layout.setSpacing(10)

        self.check_update_btn = EndButton("Check for Updates", variant="primary")
        self.check_update_btn.setFixedHeight(42)
        self.check_update_btn.clicked.connect(self._check_for_updates)
        b_layout.addWidget(self.check_update_btn)

        self.download_update_btn = EndButton("Download Update", variant="secondary")
        self.download_update_btn.setFixedSize(150, 42)
        self.download_update_btn.setEnabled(False)
        self.download_update_btn.clicked.connect(self._download_update)
        b_layout.addWidget(self.download_update_btn)

        b_layout.addStretch(1)
        i_layout.addWidget(btns)
        layout.addWidget(info)
        layout.addSpacing(16)

        changelog = EndPanel(raised=True)
        c_layout = QVBoxLayout(changelog)
        c_layout.setContentsMargins(20, 16, 20, 16)
        c_layout.setSpacing(10)

        cl_label = EndLabel("Latest Changelog", kind="text")
        cl_label.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        c_layout.addWidget(cl_label)

        self.changelog_text = QLabel("Loading changelog…")
        self.changelog_text.setStyleSheet(
            f"color: {END_MUTED}; font-size: 12px; font-family: 'Consolas', monospace; "
            f"background: #040407; border: 1px solid {END_BORDER}; border-radius: 6px; padding: 8px;"
        )
        self.changelog_text.setWordWrap(True)
        self.changelog_text.setMinimumHeight(200)
        c_layout.addWidget(self.changelog_text)
        layout.addWidget(changelog)
        layout.addStretch(1)

    def _show_page(self, page: str) -> None:
        if page not in self.pages:
            return
        self.current_page = page
        
        for key, buttons in self.nav_buttons.items():
            active = key == page
            for button in buttons:
                if active:
                    button.setStyleSheet(
                        f"QPushButton {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {END_PORTAL}, stop:1 {END_CHORUS}); "
                        f"border-radius: 8px; text-align: left; font-weight: bold; font-size: 14px; padding-left: 16px; color: #ffffff; }}"
                    )
                    if button.graphicsEffect() is not None:
                        button.setGraphicsEffect(None)
                else:
                    button.setStyleSheet(
                        f"QPushButton {{ background-color: transparent; border-radius: 8px; "
                        f"text-align: left; font-weight: bold; font-size: 14px; padding-left: 16px; color: {END_MUTED}; }}"
                    )
                    if button.graphicsEffect() is not None:
                        button.setGraphicsEffect(None)
                    
        widget = self.pages[page]
        self.page_stack.setCurrentWidget(widget)

        if page == "mods":
            self._refresh_installed_mods()
        elif page == "packs":
            self._render_installed_packs()
        elif page == "java":
            self._detect_java()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)

    def _toggle_console(self) -> None:
        self.console_open = not self.console_open
        if self.console_open:
            self.log_box.show()
            anim = QPropertyAnimation(self.console_frame, b"maximumHeight")
            anim.setDuration(250)
            anim.setStartValue(0)
            anim.setEndValue(220)
            anim.setEasingCurve(QEasingCurve.Type.OutBack)
            anim.finished.connect(lambda: self.console_frame.setMaximumHeight(16777215))
            self.console_frame.setMaximumHeight(0)
            anim.start()
            self.console_toggle.setText("Hide")
        else:
            anim = QPropertyAnimation(self.console_frame, b"maximumHeight")
            anim.setDuration(250)
            anim.setStartValue(220)
            anim.setEndValue(0)
            anim.setEasingCurve(QEasingCurve.Type.InBack)
            anim.finished.connect(self.log_box.hide)
            self.console_toggle.setText("Show")
            anim.start()

    def _log(self, message: str) -> None:
        current = self.log_box.text()
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        new_text = (current + "\n" + line) if current else line
        
        # Optimize: keep only last 500 lines to prevent memory leaks
        lines = new_text.split("\n")
        if len(lines) > 500:
            lines = lines[-500:]
            new_text = "\n".join(lines)
            
        self.log_box.setText(new_text)

    def _status(self, text: str, good: bool = True) -> None:
        color = END_PORTAL if good else "#ff6a6a"
        border = END_PORTAL if good else "#6a2a2a"
        self.status_pill.setText(f"●  {text.upper()}")
        self.status_pill.setStyleSheet(
            f"color: {color}; background-color: {END_PANEL_RAISED}; border-radius: 12px; "
            f"padding: 6px 16px; font-size: 11px; font-weight: bold; border: 1px solid {border};"
        )

    def _start_task(self, label: str, operation) -> None:
        if self._current_thread is not None and self._current_thread.isRunning():
            self._log("Wait for the current operation to complete.")
            return
        if self._current_thread is not None and not self._current_thread.isRunning():
            self._current_thread = None
        self._status(label)
        self.global_progress.setValue(3)

        thread = QThread(self)
        worker = TaskWorker(operation)
        worker.moveToThread(thread)
        worker.signals.log.connect(self._log)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.busy.connect(self._on_busy)
        worker.signals.task_result.connect(self._handle_result)
        worker.signals.task_error.connect(self._on_task_error)
        thread.started.connect(worker.run)
        worker.signals.task_result.connect(thread.quit)
        worker.signals.task_error.connect(thread.quit)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(lambda: self._thread_done(thread))
        self._current_thread = thread
        self._current_worker = worker
        thread.start()

        # Watchdog: abort tasks that hang longer than 60 seconds
        watchdog = QTimer(self)
        watchdog.setSingleShot(True)
        watchdog.timeout.connect(lambda: self._on_task_hung(thread, watchdog, label))
        self._task_watchdog = watchdog
        watchdog.start(60000)

    def _thread_done(self, thread: QThread) -> None:
        if self._current_thread is thread:
            self._current_thread = None
            self._current_worker = None
        if self._task_watchdog is not None:
            self._task_watchdog.stop()
            self._task_watchdog = None

    def _on_task_hung(self, thread: QThread, watchdog: QTimer, label: str) -> None:
        logger.error("Task hung: %s — no result after 60 seconds", label)
        self._log(f"ERROR: Task '{label}' timed out (no response from server). Check your internet connection.")
        self._status("Error", good=False)
        self.global_progress.setValue(0)
        self.install_progress.setValue(0)
        watchdog.stop()
        self._task_watchdog = None
        if self._current_thread is thread:
            thread.quit()
            thread.wait(5000)
            self._current_thread = None
            self._current_worker = None

    @pyqtSlot(str, int, int)
    def _on_progress(self, status: str, current: int, total: int) -> None:
        self._status(status)
        if total > 0:
            value = int(min(100, max(0, current / total * 100)))
            self.install_progress.setValue(value)
            self.global_progress.setValue(value)
        else:
            self.global_progress.setValue(max(3, self.global_progress.value()))

    @pyqtSlot(bool)
    def _on_busy(self, busy: bool) -> None:
        if not busy:
            self.install_progress.setValue(0)
            self.global_progress.setValue(0)
            self._status("Ready")

    @pyqtSlot(str)
    def _on_task_error(self, message: str) -> None:
        logger.error("Task error: %s", message, exc_info=True)
        self._status("Error", good=False)
        self._log(f"ERROR: {message}")
        QMessageBox.critical(self, "NeoLauncher", message)

    def _refresh_launcher_data(self) -> None:
        game_dir = self._game_dir()
        try:
            profiles = instance_manager.list_profiles(game_dir)
        except Exception as exc:
            logger.error("Failed to list profiles: %s", exc, exc_info=True)
            profiles = []
        try:
            versions = launcher_core.available_versions(version_type=self.version_type)
            logger.info("Fetched %d Minecraft versions", len(versions))
            warning = ""
        except Exception as exc:
            logger.error("Failed to fetch release list: %s", exc, exc_info=True)
            versions = []
            warning = f"Failed to fetch release list: {exc}"
        self.profiles = profiles
        self.remote_versions = versions
        self._set_profiles(self.profiles)
        self.remote_version_menu.setText(
            self.remote_versions[0] if self.remote_versions else "Versions unavailable"
        )
        self.mod_version_menu.setText(
            self.remote_versions[0] if self.remote_versions else "1.21.1"
        )
        if warning:
            self._log(warning)
        else:
            self._log(
                f"Refreshed: {len(self.profiles)} instances, {len(self.remote_versions)} releases available."
            )

    def _game_dir(self) -> Path:
        return Path(str(self.config_data.get("game_dir") or launcher_core.default_game_directory())).expanduser()

    def _set_profiles(self, profiles: list[dict], preferred_id: str = "") -> None:
        self.profiles = profiles
        self.profile_by_label = {}
        for profile in profiles:
            label = f"{profile['name']}   ·   {profile['loader']} / {profile['game_version']}"
            if label in self.profile_by_label:
                label += f"  [{profile['id']}]"
            self.profile_by_label[label] = profile
            
        labels = list(self.profile_by_label)
        if not labels:
            labels = ["No instances installed"]
            
        wanted = (
            preferred_id
            or self.selected_profile_id
            or str(self.config_data.get("selected_profile", ""))
            or str(self.config_data.get("version", ""))
        )
        chosen = next((label for label, profile in self.profile_by_label.items() if profile["id"] == wanted), labels[0])
        self.home_profile_btn.setText(chosen)
        self.selected_profile_id = self.profile_by_label[chosen]["id"] if chosen in self.profile_by_label else ""
        
        if self.selected_profile_id:
            self.config_data["selected_profile"] = self.selected_profile_id
            selected = self._active_profile()
            if selected:
                self.config_data["version"] = selected["version"]
                
        self._update_home_profile()
        self._render_profile_list()
        self._refresh_installed_mods()
        self._render_installed_packs()
        
        if self._active_profile():
            self._sync_mod_filters(self._active_profile())
        else:
            self.config_data["selected_profile"] = ""
            self.config_data["version"] = ""
        self._save_config()

    def _open_profile_menu(self) -> None:
        self._show_page("profiles")

    def _open_version_menu(self) -> None:
        if not self.remote_versions:
            self._refresh_launcher_data()
            if not self.remote_versions:
                QMessageBox.information(self, "Versions", "No versions available. Check your internet connection.")
                return

        window = QDialog(self)
        window.setWindowTitle("Minecraft Versions · NeoLauncher")
        window.resize(500, 600)
        window.setMinimumSize(400, 400)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        page = QFrame()
        page.setStyleSheet("background: transparent;")
        p_layout = QVBoxLayout(page)
        p_layout.setContentsMargins(0, 0, 0, 0)
        p_layout.setSpacing(0)

        title = EndLabel("Available Versions", kind="text")
        title.setStyleSheet("font-size: 24px; font-weight: bold; background: transparent;")
        p_layout.addWidget(title)
        p_layout.addSpacing(2)
        sub = EndLabel(f"Type: {self.version_type}", kind="muted")
        sub.setStyleSheet("background: transparent;")
        p_layout.addWidget(sub)
        p_layout.addSpacing(16)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        scroll.setWidget(page)

        content = QFrame()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(4)

        for ver in self.remote_versions:
            btn = EndButton(ver, variant="ghost")
            btn.setFixedHeight(36)
            btn.clicked.connect(lambda checked, v=ver: self._select_version_from_menu(v, window))
            c_layout.addWidget(btn)

        p_layout.addWidget(content)
        w_layout.addWidget(scroll)
        p_layout.addStretch(1)
        window.exec()

    def _select_version_from_menu(self, version: str, window: QDialog) -> None:
        self.remote_version_menu.setText(version)
        self.mod_version_menu.setText(version)
        window.accept()

    def _open_version_type_menu(self) -> None:
        types = [("Release", "release"), ("Snapshot", "snapshot"), ("Old Alpha", "old_alpha"), ("Old Beta", "old_beta"), ("All", "all")]

        window = QDialog(self)
        window.setWindowTitle("Version Type · NeoLauncher")
        window.resize(350, 400)
        window.setMinimumSize(300, 300)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        page = QFrame()
        page.setStyleSheet("background: transparent;")
        p_layout = QVBoxLayout(page)
        p_layout.setContentsMargins(0, 0, 0, 0)
        p_layout.setSpacing(0)

        title = EndLabel("Version Type", kind="text")
        title.setStyleSheet("font-size: 24px; font-weight: bold; background: transparent;")
        p_layout.addWidget(title)
        p_layout.addSpacing(2)
        sub = EndLabel("Choose which Minecraft versions to show.", kind="muted")
        sub.setStyleSheet("background: transparent;")
        p_layout.addWidget(sub)
        p_layout.addSpacing(16)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        scroll.setWidget(page)

        content = QFrame()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(4)

        for label, vtype in types:
            active = vtype == self.version_type
            btn = EndButton(f"{'● ' if active else ''}{label}", variant="primary" if active else "ghost")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, t=vtype, l=label: self._set_version_type(t, l, window))
            c_layout.addWidget(btn)

        p_layout.addWidget(content)
        w_layout.addWidget(scroll)
        p_layout.addStretch(1)
        window.exec()

    def _set_version_type(self, vtype: str, label: str, window: QDialog) -> None:
        self.version_type = vtype
        self.version_type_menu.setText(label)
        self.remote_version_menu.setText("Loading versions…")
        self._refresh_launcher_data()
        window.accept()

    def _open_loader_menu(self) -> None:
        loaders = ["Vanilla", "Fabric", "Forge", "NeoForge", "Quilt"]

        window = QDialog(self)
        window.setWindowTitle("Loader · NeoLauncher")
        window.resize(300, 350)
        window.setMinimumSize(250, 250)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        page = QFrame()
        page.setStyleSheet("background: transparent;")
        p_layout = QVBoxLayout(page)
        p_layout.setContentsMargins(0, 0, 0, 0)
        p_layout.setSpacing(0)

        title = EndLabel("Mod Loader", kind="text")
        title.setStyleSheet("font-size: 24px; font-weight: bold; background: transparent;")
        p_layout.addWidget(title)
        p_layout.addSpacing(2)
        sub = EndLabel("Choose the mod loader for new profiles.", kind="muted")
        sub.setStyleSheet("background: transparent;")
        p_layout.addWidget(sub)
        p_layout.addSpacing(16)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        scroll.setWidget(page)

        content = QFrame()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(4)

        for loader in loaders:
            active = loader == self.config_data.get("loader", "Fabric")
            btn = EndButton(f"{'● ' if active else ''}{loader}", variant="primary" if active else "ghost")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, l=loader: self._set_loader_from_menu(l, window))
            c_layout.addWidget(btn)

        p_layout.addWidget(content)
        w_layout.addWidget(scroll)
        p_layout.addStretch(1)
        window.exec()

    def _set_loader_from_menu(self, loader: str, window: QDialog) -> None:
        self.config_data["loader"] = loader
        self.loader_menu.setText(loader)
        self._save_config()
        window.accept()

    def _sync_mod_filters(self, profile: dict) -> None:
        version = profile["game_version"]
        self.mod_version_menu.setText(version)
        if profile["loader"] in MOD_LOADERS:
            self.mod_loader_menu.setText(profile["loader"])

    def _update_home_profile(self) -> None:
        profile = self._active_profile()
        self.play_button.setEnabled(bool(profile) and not profile.get("runtime_missing", False))
        username = str(self.config_data.get("username", "Player"))
        self.sidebar_user.setText(username)
        self.sidebar_ram.setText(f"{self.config_data.get('ram_gb', 4)} GB RAM")
        if hasattr(self, "skin_head_label"):
            self.skin_head_label.set_placeholder("" if self.skin_head_image else (username[:1].upper() or "N"))

    def _active_profile(self) -> dict | None:
        return next((profile for profile in self.profiles if profile["id"] == self.selected_profile_id), None)

    def _profile_dir(self, profile: dict | None = None) -> Path:
        selected = profile or self._active_profile()
        if not selected:
            raise ValueError("First install or select an instance.")
        return instance_manager.profile_directory(self._game_dir(), selected)

    def _install_profile(self) -> None:
        game_version = self.remote_version_menu.text()
        loader = self.loader_menu.text()
        profile_name = self.profile_name_input.text().strip() or f"Minecraft {game_version}"
        
        if game_version in {"", "Loading versions…", "Versions unavailable"}:
            QMessageBox.critical(self, "NeoLauncher", "Release list unavailable. Check your connection and refresh the page.")
            return
            
        self.config_data["loader"] = loader
        self._save_config()
        root = self._game_dir()

        def operation():
            profile_id = launcher_core.install_profile(game_version, loader, root, self._progress_callback)
            rec = {
                "id": profile_id,
                "name": profile_name,
                "version": profile_id,
                "game_version": game_version,
                "loader": loader,
                "instance_key": profile_id,
            }
            records = instance_manager._read_registry(root)
            records.append(rec)
            instance_manager._write_registry(root, records)
            return {"kind": "version_installed", "profile_id": profile_id, "name": profile_name}

        self._start_task(f"Installing {game_version}", operation)

    def _launch_game(self) -> None:
        profile = self._active_profile()
        if not profile or profile.get("runtime_missing"):
            QMessageBox.information(self, "NeoLauncher", "First install or select a Minecraft profile.")
            self._show_page("profiles")
            return
            
        username = str(self.config_data.get("username", "")).strip()
        if not USERNAME_PATTERN.fullmatch(username):
            QMessageBox.critical(self, "Username", "Username must be 3–16 characters: A–Z, digits, or _. Set it in Settings.")
            self.open_settings()
            return
            
        root = self._game_dir()
        ram = int(self.config_data.get("ram_gb", 4))
        java_path = str(self.config_data.get("java_path", "")).strip() or None

        def operation():
            return_code = launcher_core.launch_game(
                profile["version"], root, username, ram,
                lambda line: self._log(line),
                instance_id=profile["instance_key"], java_path=java_path,
            )
            return {"kind": "game_exit", "return_code": return_code}

        self._start_task("Game launched", operation)

    def _select_skin(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(self, "Choose PNG player texture", "", "PNG skin (*.png)")
        if not selected:
            return
        try:
            size = skin_manager.validate_skin(selected)
            self.config_data["skin_path"] = selected
            self.config_data["skin_size"] = f"{size[0]}×{size[1]}"
            self._save_config()
            self._update_skin_preview()
        except (ValueError, OSError) as exc:
            QMessageBox.critical(self, "Invalid Skin", str(exc))

    def _update_skin_preview(self) -> None:
        if not hasattr(self, "skin_texture_label"):
            return
        source = str(self.config_data.get("skin_path", ""))
        if not source or not Path(source).is_file():
            self.skin_texture_label.set_placeholder("PNG\n64 × 64")
            self.skin_head_label.set_placeholder("N")
            self.skin_caption.setText("Choose a local skin")
            self.skin_caption.setStyleSheet(f"color: {END_MUTED}; font-size: 13px; font-weight: bold; background: transparent;")
            return
            
        try:
            texture = skin_manager.make_texture_preview(source)
            pixmap = self._pil_to_pixmap(texture)
            self.skin_texture_image = pixmap
            self.skin_texture_label.setPixmap(
                pixmap.scaled(116, 116, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.skin_texture_label.setText("")
            self.skin_caption.setText(Path(source).name)
            self.skin_caption.setStyleSheet(f"color: {END_TEXT}; font-size: 13px; font-weight: bold; background: transparent;")
            
            head = skin_manager.make_preview(source, 38)
            head_pix = self._pil_to_pixmap(head)
            self.skin_head_image = head_pix
            self.skin_head_label.setPixmap(
                head_pix.scaled(38, 38, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.skin_head_label.setText("")
        except (ValueError, OSError) as exc:
            self.skin_caption.setText(f"Skin unavailable: {exc}")
            self.skin_caption.setStyleSheet(f"color: #ffaaaa; font-size: 13px; font-weight: bold; background: transparent;")

    @staticmethod
    def _pil_to_pixmap(image: Image.Image) -> QPixmap:
        image = image.convert("RGBA")
        data = image.tobytes("raw", "RGBA")
        qimage = QImage(data, image.width, image.height, QImage.Format.Format_RGBA8888)
        return QPixmap.fromImage(qimage)

    def _skin_model_toggle(self) -> None:
        current = self.config_data.get("skin_model", "Classic")
        new_value = "Slim" if current == "Classic" else "Classic"
        self.config_data["skin_model"] = new_value
        self.skin_model_btn.setText(new_value)
        self._save_config()

    def _configure_skin(self) -> None:
        source = str(self.config_data.get("skin_path", ""))
        profile = self._active_profile()
        if not profile:
            QMessageBox.critical(self, "Skin", "First install and select a Fabric or Forge profile.")
            return
        if profile["loader"] not in {"Fabric", "Forge"}:
            QMessageBox.critical(self, "Skin", "CustomSkinLoader is compatible with Fabric or Forge profiles only.")
            return
        if not source or not Path(source).is_file():
            QMessageBox.critical(self, "Skin", "Choose a PNG skin file.")
            return
            
        root = self._profile_dir(profile)
        username = str(self.config_data.get("username", "Player"))
        model = str(self.config_data.get("skin_model", "Classic"))

        def operation():
            output = skin_manager.configure_skin(source, username, model, root, profile["game_version"], profile["loader"])
            return {"kind": "skin_configured", "path": str(output)}

        self._start_task("Configuring skin", operation)

    def _refresh_installed_mods(self) -> None:
        if not hasattr(self, "installed_mods"):
            return
        layout = self.installed_mods.layout()
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
                
        profile = self._active_profile()
        if not profile:
            self._empty_state(self.installed_mods, "Select an instance to view its mods.")
            return
            
        try:
            installed = mod_manager.list_mods(self._profile_dir(profile))
        except (OSError, ValueError):
            installed = []
            
        if not installed:
            self._empty_state(self.installed_mods, "This instance has no mods yet.")
            return
            
        for path in installed:
            self._render_installed_mod(path)

    def _render_installed_mod(self, path: Path) -> None:
        layout = self.installed_mods.layout()
        row = EndPanel(raised=True)
        row.setFixedHeight(56)
        r_layout = QHBoxLayout(row)
        r_layout.setContentsMargins(16, 10, 16, 10)
        r_layout.setSpacing(12)

        enabled = path.suffix.lower() == ".jar"
        name_lbl = EndLabel(path.name, kind="text")
        name_lbl.setStyleSheet("font-size: 13px; font-weight: bold; background: transparent;")
        r_layout.addWidget(name_lbl, stretch=1)

        toggle_btn = EndButton("Disable" if enabled else "Enable", variant="secondary")
        toggle_btn.setFixedSize(90, 30)
        toggle_btn.setStyleSheet(f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 6px; font-size: 11px; }}")
        toggle_btn.clicked.connect(lambda _: self._change_mod(path, False))
        r_layout.addWidget(toggle_btn)

        del_btn = EndButton("Delete", variant="danger")
        del_btn.setFixedSize(80, 30)
        del_btn.setStyleSheet(f"QPushButton {{ background-color: #3a1a1a; border-radius: 6px; font-size: 11px; }} QPushButton:hover {{ background-color: #5a2a2a; }}")
        del_btn.clicked.connect(lambda _: self._change_mod(path, True))
        r_layout.addWidget(del_btn)

        layout.addWidget(row)

    def _change_mod(self, path: Path, delete: bool) -> None:
        try:
            active_dir = self._profile_dir()
        except ValueError as exc:
            QMessageBox.critical(self, "NeoLauncher", str(exc))
            return
            
        if delete and not QMessageBox.question(
            self, "Delete Mod?", f"File {path.name} will be permanently deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            return

        def operation():
            if delete:
                mod_manager.delete_mod(path, active_dir)
                return {"kind": "mod_changed", "message": f"Deleted {path.name}."}
            changed = mod_manager.toggle_mod(path, active_dir)
            return {"kind": "mod_changed", "message": f"Mod status changed: {changed.name}."}

        self._start_task("Updating mods", operation)

    def _search_mods(self) -> None:
        query = self.mod_query.text().strip()
        version = self.mod_version_menu.text()
        loader = self.mod_loader_menu.text()

        def operation():
            hits = mod_manager.search_mods(query, version, loader, limit=12)
            return {"kind": "mods_found", "hits": hits, "version": version, "loader": loader}

        self._start_task("Searching Modrinth", operation)

    def _install_mod(self, hit: dict, version: str, loader: str) -> None:
        profile = self._active_profile()
        if not profile:
            QMessageBox.critical(self, "Profile Required", "First install or select a compatible instance.")
            self._show_page("profiles")
            return
        if profile["loader"] != loader or profile["game_version"] != version:
            QMessageBox.critical(self, "Incompatible Profile", f"This mod is compatible with {loader} / Minecraft {version}. Switch to the matching instance.")
            return
        if not QMessageBox.question(
            self, "Install Mod?", f"{hit.get('title', 'This mod')} will be added to the active instance. Mods are third-party executable code. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            return
            
        target = self._profile_dir(profile)
        project_id = str(hit.get("project_id", ""))

        def operation():
            def progress_adapter(current: int, total: int) -> None:
                status_text = f"Downloading {hit.get('title', 'mod')}"
                self._progress_callback(status_text, current, total)
            installed = mod_manager.install_mod(project_id, version, loader, target, progress_adapter)
            return {"kind": "mod_installed", "title": hit.get("title", project_id), "path": str(installed)}

        self._start_task(f"Downloading {hit.get('title', 'mod')}", operation)

    def _search_packs(self) -> None:
        query = self.pack_query.text().strip()

        def operation():
            hits = modpack_manager.search_modpacks(query, limit=12)
            return {"kind": "packs_found", "hits": hits}

        self._start_task("Searching modpacks", operation)

    def _install_pack(self, hit: dict) -> None:
        name = str(hit.get("title", hit.get("slug", "modpack")))
        if not QMessageBox.question(
            self, "Install Modpack?", f"NeoLauncher will download and extract «{name}» into an isolated instance. Modpack mods are executable code. Install only packs you trust.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            return
            
        project_id = str(hit.get("project_id", ""))
        root = self._game_dir()

        def operation():
            pack = modpack_manager.install_modpack(project_id, root, self._progress_callback)
            return {"kind": "pack_installed", "profile": pack}

        self._start_task(f"Installing modpack {name}", operation)

    def _progress_callback(self, status: str, current: int, total: int) -> None:
        self.signals_progress.emit(status, current, total)

    signals_progress = pyqtSignal(str, int, int)

    def _refresh_profiles(self, preferred_id: str = "") -> None:
        self._refresh_launcher_data()
        if preferred_id:
            self.selected_profile_id = preferred_id

    def _render_profile_list(self) -> None:
        if not hasattr(self, "profile_list"):
            return
        layout = self.profile_list.layout()
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
                
        if not self.profiles:
            self._empty_state(self.profile_list, "No instances yet. Choose a version above or install a Modrinth modpack.")
            return
            
        for profile in self.profiles:
            self._profile_card(self.profile_list, profile)

    def _profile_card(self, parent, profile: dict) -> None:
        layout = parent.layout()
        card = EndPanel(raised=True)
        card.setFixedHeight(96)
        c_layout = QGridLayout(card)
        c_layout.setContentsMargins(18, 12, 18, 12)
        c_layout.setHorizontalSpacing(14)
        c_layout.setVerticalSpacing(4)

        badge = "MODPACK" if profile["kind"] == "modpack" else "VERSION"
        b = EndLabel(badge, kind="portal" if profile["kind"] == "modpack" else "chorus")
        b.setStyleSheet(f"font-size: 9px; font-weight: bold; background-color: {END_PANEL_RAISED}; border-radius: 6px; padding: 4px 10px;")
        c_layout.addWidget(b, 0, 0)

        name_lbl = EndLabel(profile["name"], kind="text")
        name_lbl.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        c_layout.addWidget(name_lbl, 1, 0)

        meta_lbl = EndLabel(f"Minecraft {profile['game_version']}   ·   {profile['loader']}   ·   runtime {profile['version']}", kind="muted")
        meta_lbl.setStyleSheet("font-size: 11px; background: transparent;")
        c_layout.addWidget(meta_lbl, 2, 0)

        if profile.get("runtime_missing"):
            miss = EndLabel("Runtime not installed. Delete the instance or restore the version.", kind="danger")
            miss.setStyleSheet("font-size: 10px; color: #ffaaaa; background: transparent;")
            c_layout.addWidget(miss, 3, 0)

        actions = QFrame()
        actions.setStyleSheet("background: transparent;")
        a_layout = QHBoxLayout(actions)
        a_layout.setContentsMargins(0, 0, 0, 0)
        a_layout.setSpacing(8)

        choose_btn = EndButton("Select", variant="secondary")
        choose_btn.setFixedSize(80, 28)
        choose_btn.clicked.connect(lambda _: self._choose_profile(profile))
        a_layout.addWidget(choose_btn)

        mods_btn = EndButton("Mods", variant="secondary")
        mods_btn.setFixedSize(70, 28)
        mods_btn.clicked.connect(lambda _: self._manage_mods_for_profile(profile))
        a_layout.addWidget(mods_btn)

        clean_btn = EndButton("Clean", variant="secondary")
        clean_btn.setFixedSize(70, 28)
        clean_btn.clicked.connect(lambda _: self._clean_profile(profile))
        a_layout.addWidget(clean_btn)

        del_btn = EndButton("Delete", variant="danger")
        del_btn.setFixedSize(70, 28)
        del_btn.clicked.connect(lambda _: self._remove_profile(profile))
        a_layout.addWidget(del_btn)

        c_layout.addWidget(actions, 0, 1, 4, 1)
        layout.addWidget(card)

    def _choose_profile(self, profile: dict) -> None:
        self.selected_profile_id = profile["id"]
        self.config_data["selected_profile"] = profile["id"]
        self._save_config()
        self._update_home_profile()
        self._sync_mod_filters(profile)
        self._refresh_installed_mods()
        self._show_page("home")

    def _manage_mods_for_profile(self, profile: dict) -> None:
        self.selected_profile_id = profile["id"]
        self.config_data["selected_profile"] = profile["id"]
        self._save_config()
        self._sync_mod_filters(profile)
        self._refresh_installed_mods()
        self._show_page("mods")

    def _clean_profile(self, profile: dict) -> None:
        if not QMessageBox.question(
            self, "Clean Temporary Data?", f"For «{profile['name']}» only logs, crash-reports, and screenshots will be deleted. Saves and mods remain.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            return

        def operation():
            size = instance_manager.clean_instance_data(self._game_dir(), profile)
            return {"kind": "cleaned", "size": size}

        self._start_task("Cleaning instance", operation)

    def _remove_profile(self, profile: dict) -> None:
        if not QMessageBox.question(
            self, "Delete Instance?", f"Instance «{profile['name']}», its mods, saves, and settings will be deleted. Shared Minecraft libraries are not deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            return
        root = self._game_dir()

        def operation():
            size = instance_manager.remove_profile(root, profile["id"])
            return {"kind": "profile_removed", "profile_id": profile["id"], "size": size}

        self._start_task("Deleting instance", operation)

    def _render_project_cards(self, target, hits: list[dict], kind: str, version: str = "", loader: str = "") -> None:
        layout = target.layout()
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        self.image_widgets = {key: value for key, value in self.image_widgets.items() if key[0] != kind}
        self.image_refs = {key: value for key, value in self.image_refs.items() if key[0] != kind}

        if not hits:
            self._empty_state(target, "Nothing found. Try a different query.")
            return

        profile = self._active_profile()
        profile_version = profile.get("game_version", "") if profile else ""
        profile_loader = profile.get("loader", "") if profile else ""

        for hit in hits:
            project_id = str(hit.get("project_id", hit.get("slug", "")))

            if kind == "mod":
                mod_version = version or profile_version
                mod_loader = loader or profile_loader
                compatible = self._check_mod_compat(hit, mod_version, mod_loader)
                installed = self._is_mod_installed(project_id)
                card = self._mod_card(hit, mod_version, mod_loader, installed=installed,
                                      compatible=compatible,
                                      on_install=lambda item: self._install_mod(item, mod_version, mod_loader))
            else:
                card = EndPanel(raised=True)
                c_layout = QVBoxLayout(card)
                c_layout.setContentsMargins(16, 14, 16, 14)
                c_layout.setSpacing(8)

                title = EndLabel(hit.get("title", hit.get("slug", "Unknown Pack")), kind="text")
                title.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
                c_layout.addWidget(title)

                desc = EndLabel(hit.get("description", "")[:160], kind="muted")
                desc.setStyleSheet("font-size: 12px; background: transparent;")
                desc.setWordWrap(True)
                c_layout.addWidget(desc)
                c_layout.addSpacing(6)

                btn = EndButton("Install Pack", variant="primary")
                btn.setFixedHeight(32)
                btn.clicked.connect(lambda checked, item=hit: self._install_pack(item))
                c_layout.addWidget(btn)

            layout.addWidget(card)

    def _check_mod_compat(self, hit: dict, version: str, loader: str) -> bool:
        if not version or not loader:
            return True
        game_versions = hit.get("game_versions", [])
        loaders = hit.get("loaders", [])
        return version in game_versions and loader in loaders

    def _is_mod_installed(self, project_id: str) -> bool:
        profile = self._active_profile()
        if not profile:
            return False
        instance_dir = instance_manager.profile_directory(
            Path(self._game_dir()), profile
        )
        mods_dir = instance_dir / "mods"
        if not mods_dir.is_dir():
            return False
        for item in mods_dir.iterdir():
            if item.is_file() and item.suffix.lower() == ".jar":
                name = item.stem
                if project_id.lower() in name.lower():
                    return True
        return False

    def _open_mod_version_menu(self) -> None:
        types = [("Release", "release"), ("Snapshot", "snapshot"), ("Old Alpha", "old_alpha"),
                 ("Old Beta", "old_beta"), ("All", "all")]

        window = QDialog(self)
        window.setWindowTitle("Version Type · NeoLauncher")
        window.resize(350, 400)
        window.setMinimumSize(300, 300)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        page = QFrame()
        page.setStyleSheet("background: transparent;")
        p_layout = QVBoxLayout(page)
        p_layout.setContentsMargins(0, 0, 0, 0)
        p_layout.setSpacing(0)

        title = EndLabel("Version Type", kind="text")
        title.setStyleSheet("font-size: 24px; font-weight: bold; background: transparent;")
        p_layout.addWidget(title)
        p_layout.addSpacing(2)
        sub = EndLabel("Choose which Minecraft versions to show for mods.", kind="muted")
        sub.setStyleSheet("background: transparent;")
        p_layout.addWidget(sub)
        p_layout.addSpacing(16)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        scroll.setWidget(page)

        content = QFrame()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(4)

        for label, vtype in types:
            active = vtype == self.version_type
            btn = EndButton(f"{label}", variant="primary" if active else "ghost")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, t=vtype, l=label: self._set_mod_version_type(t, l, window))
            c_layout.addWidget(btn)

        p_layout.addWidget(content)
        w_layout.addWidget(scroll)
        p_layout.addStretch(1)
        window.exec()

    def _set_mod_version_type(self, vtype: str, label: str, window: QDialog) -> None:
        self.version_type = vtype
        self.version_type_menu.setText(label)
        window.accept()

    def _open_mod_loader_menu(self) -> None:
        loaders = ["Vanilla", "Fabric", "Forge", "NeoForge", "Quilt"]

        window = QDialog(self)
        window.setWindowTitle("Loader · NeoLauncher")
        window.resize(300, 350)
        window.setMinimumSize(250, 250)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        page = QFrame()
        page.setStyleSheet("background: transparent;")
        p_layout = QVBoxLayout(page)
        p_layout.setContentsMargins(0, 0, 0, 0)
        p_layout.setSpacing(0)

        title = EndLabel("Mod Loader", kind="text")
        title.setStyleSheet("font-size: 24px; font-weight: bold; background: transparent;")
        p_layout.addWidget(title)
        p_layout.addSpacing(2)
        sub = EndLabel("Choose the mod loader for mod compatibility.", kind="muted")
        sub.setStyleSheet("background: transparent;")
        p_layout.addWidget(sub)
        p_layout.addSpacing(16)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        scroll.setWidget(page)

        content = QFrame()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(4)

        for loader in loaders:
            active = loader == self.mod_loader_menu.text()
            btn = EndButton(f"{loader}", variant="primary" if active else "ghost")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, l=loader: self._set_mod_loader(l, window))
            c_layout.addWidget(btn)

        p_layout.addWidget(content)
        w_layout.addWidget(scroll)
        p_layout.addStretch(1)
        window.exec()

    def _set_mod_loader(self, loader: str, window: QDialog) -> None:
        self.mod_loader_menu.setText(loader)
        window.accept()

    def _queue_icon(self, kind: str, project_id: str, url: str) -> None:
        future = self.image_pool.submit(mod_manager.fetch_project_icon, url)

        def completed(job) -> None:
            try:
                self.signals_icon.emit(kind, project_id, job.result())
            except Exception:
                return

        future.add_done_callback(completed)

    signals_icon = pyqtSignal(str, str, object)

    @pyqtSlot(str, str, object)
    def _apply_icon(self, kind: str, project_id: str, data: bytes) -> None:
        key = (kind, project_id)
        label = self.image_widgets.get(key)
        if not label:
            return
        try:
            with Image.open(io.BytesIO(data)) as source:
                image = source.convert("RGBA")
            pixmap = self._pil_to_pixmap(image)
            label.set_image(pixmap)
            self.image_refs[key] = pixmap
        except (OSError, ValueError):
            return

    def _render_installed_packs(self) -> None:
        if not hasattr(self, "installed_packs"):
            return
        layout = self.installed_packs.layout()
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
                
        packs = [profile for profile in self.profiles if profile["kind"] == "modpack"]
        if not packs:
            self._empty_state(self.installed_packs, "No modpacks installed yet.")
            return
            
        for profile in packs:
            self._profile_card(self.installed_packs, profile)

    def _empty_state(self, parent, text: str) -> None:
        layout = parent.layout()
        lbl = EndLabel(text, kind="muted")
        lbl.setStyleSheet("font-size: 12px; background: transparent;")
        layout.addWidget(lbl)

    def open_settings(self) -> None:
        if self.settings_window is not None and self.settings_window.isVisible():
            self.settings_window.raise_()
            self.settings_window.activateWindow()
            return
            
        window = QDialog(self)
        self.settings_window = window
        window.setWindowTitle("Settings · NeoLauncher")
        window.resize(700, 760)
        window.setMinimumSize(600, 680)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")
        
        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        page = QFrame()
        page.setStyleSheet("background: transparent;")
        p_layout = QVBoxLayout(page)
        p_layout.setContentsMargins(0, 0, 0, 0)
        p_layout.setSpacing(0)
        
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        scroll.setWidget(page)
        w_layout.addWidget(scroll)

        st = EndLabel("Settings", kind="text")
        st.setStyleSheet("font-size: 28px; font-weight: bold; background: transparent;")
        p_layout.addWidget(st)
        p_layout.addSpacing(2)
        
        ss = EndLabel("Profile, memory, and paths are stored locally.", kind="muted")
        ss.setStyleSheet("background: transparent;")
        p_layout.addWidget(ss)
        p_layout.addSpacing(20)

        un_lbl = EndLabel("Offline Profile Username", kind="muted")
        un_lbl.setStyleSheet("font-size: 12px; font-weight: bold; background: transparent;")
        p_layout.addWidget(un_lbl)
        p_layout.addSpacing(4)
        
        self.settings_username = QLineEdit(str(self.config_data.get("username", "Player")))
        self.settings_username.setFixedHeight(42)
        self.settings_username.setStyleSheet(
            f"QLineEdit {{ background-color: {END_PANEL_RAISED}; border: 1px solid {END_BORDER}; "
            f"border-radius: 8px; padding: 8px 14px; color: {END_TEXT}; font-size: 14px; }}"
        )
        p_layout.addWidget(self.settings_username)
        p_layout.addSpacing(10)
        
        un_h = EndLabel("3–16 characters: Latin letters, digits, underscore.", kind="muted")
        un_h.setStyleSheet("font-size: 11px; color: #6a6a7a; background: transparent;")
        p_layout.addWidget(un_h)
        p_layout.addSpacing(16)

        ram_title = QFrame()
        ram_title.setStyleSheet("background: transparent;")
        rt_layout = QHBoxLayout(ram_title)
        rt_layout.setContentsMargins(0, 0, 0, 0)
        
        rt_lbl = EndLabel("JVM RAM", kind="muted")
        rt_lbl.setStyleSheet("font-size: 12px; font-weight: bold; background: transparent;")
        rt_layout.addWidget(rt_lbl)
        rt_layout.addStretch(1)
        
        self.settings_ram_value = EndLabel(f"{self.config_data['ram_gb']} GB", kind="portal")
        self.settings_ram_value.setStyleSheet("font-size: 12px; font-weight: bold; background: transparent;")
        rt_layout.addWidget(self.settings_ram_value)
        p_layout.addWidget(ram_title)
        p_layout.addSpacing(4)

        self.settings_ram_slider = QSlider(Qt.Orientation.Horizontal)
        self.settings_ram_slider.setRange(2, 32)
        self.settings_ram_slider.setValue(self.config_data["ram_gb"])
        self.settings_ram_slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ background: {END_BORDER}; height: 4px; border-radius: 2px; }} "
            f"QSlider::handle:horizontal {{ background: {END_PORTAL}; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }}"
        )
        self.settings_ram_slider.valueChanged.connect(self._settings_ram_changed)
        p_layout.addWidget(self.settings_ram_slider)
        p_layout.addSpacing(16)

        self.settings_game_dir = self._settings_path_row(p_layout, "Game Directory (shared assets and versions)",
                                                         str(self.config_data.get("game_dir", "")),
                                                         self._browse_settings_game_dir)
        p_layout.addSpacing(12)
        self.settings_java_path = self._settings_path_row(p_layout, "Java executable (empty = Java from PATH)",
                                                          str(self.config_data.get("java_path", "")),
                                                          self._browse_java)

        p_layout.addSpacing(24)

        storage = EndPanel(raised=True)
        st_layout = QVBoxLayout(storage)
        st_layout.setContentsMargins(18, 14, 18, 14)
        st_layout.setSpacing(8)
        
        st_lbl = EndLabel("Storage & Cleanup", kind="text")
        st_lbl.setStyleSheet("font-size: 13px; font-weight: bold; background: transparent;")
        st_layout.addWidget(st_lbl)
        
        self.storage_info = EndLabel("Calculating…", kind="muted")
        self.storage_info.setStyleSheet("font-size: 11px; color: #6a6a7a; background: transparent;")
        st_layout.addWidget(self.storage_info)
        
        st_row = QFrame()
        st_row.setStyleSheet("background: transparent;")
        sbr = QHBoxLayout(st_row)
        sbr.setContentsMargins(0, 0, 0, 0)
        sbr.setSpacing(8)
        
        st_btn = EndButton("Clear Cache", variant="danger")
        st_btn.setFixedSize(110, 32)
        st_btn.clicked.connect(self._clean_cache)
        sbr.addWidget(st_btn)
        
        st_btn2 = EndButton("Clean Temp Files", variant="danger")
        st_btn2.setFixedSize(120, 32)
        st_btn2.clicked.connect(self._clean_all_temp)
        sbr.addWidget(st_btn2)
        
        sbr.addStretch(1)
        st_layout.addWidget(st_row)
        p_layout.addWidget(storage)
        p_layout.addStretch(1)

        actions = QFrame()
        actions.setStyleSheet(f"background-color: {END_PANEL}; border-top: 1px solid {END_BORDER};")
        a_layout = QHBoxLayout(actions)
        a_layout.setContentsMargins(0, 0, 0, 0)
        
        cancel_btn = EndButton("Cancel", variant="ghost")
        cancel_btn.clicked.connect(window.reject)
        a_layout.addStretch(1)
        a_layout.addWidget(cancel_btn)
        
        save_btn = EndButton("Save", variant="primary")
        save_btn.clicked.connect(self._save_settings)
        a_layout.addWidget(save_btn)
        w_layout.addWidget(actions)

        self._refresh_storage_info()
        window.exec()

    def _settings_path_row(self, layout, title: str, initial: str, browse_command) -> QLineEdit:
        t_lbl = EndLabel(title, kind="muted")
        t_lbl.setStyleSheet("font-size: 12px; font-weight: bold; background: transparent;")
        layout.addWidget(t_lbl)
        layout.addSpacing(4)
        
        holder = QFrame()
        holder.setStyleSheet("background: transparent;")
        h_layout = QHBoxLayout(holder)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(0)
        
        entry = QLineEdit(initial)
        entry.setFixedHeight(42)
        entry.setStyleSheet(
            f"QLineEdit {{ background-color: {END_PANEL_RAISED}; border: 1px solid {END_BORDER}; "
            f"border-radius: 8px; padding: 8px 14px; color: {END_TEXT}; font-size: 14px; }}"
        )
        h_layout.addWidget(entry, stretch=1)
        
        browse_btn = EndButton("Browse", variant="secondary")
        browse_btn.setFixedSize(90, 42)
        browse_btn.clicked.connect(browse_command)
        h_layout.addWidget(browse_btn)
        layout.addWidget(holder)
        return entry

    def _settings_ram_changed(self, value: int) -> None:
        if hasattr(self, "settings_ram_value"):
            self.settings_ram_value.setText(f"{value} GB")

    def _browse_settings_game_dir(self) -> None:
        current = self.settings_game_dir.text() or str(launcher_core.default_game_directory())
        path = QFileDialog.getExistingDirectory(self, "Choose game directory", current)
        if path:
            self.settings_game_dir.setText(path)

    def _browse_java(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose javaw.exe or java.exe", "", "Java executable (*.exe);;All files (*.*)")
        if path:
            self.settings_java_path.setText(path)

    def _import_local_pack(self) -> None:
        archive, _ = QFileDialog.getOpenFileName(self, "Import Modrinth Modpack", "", "Modrinth pack (*.mrpack)")
        if not archive:
            return
        if not QMessageBox.question(
            self, "Import Modpack?", "NeoLauncher will verify the .mrpack, download required files, and create an isolated instance. Mods are executable code.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            return
            
        root = self._game_dir()

        def operation():
            profile = modpack_manager.install_local_modpack(archive, root, self._progress_callback)
            return {"kind": "pack_installed", "profile": profile}

        self._start_task("Importing Modrinth modpack", operation)

    def _save_settings(self) -> None:
        username = self.settings_username.text().strip()
        if not USERNAME_PATTERN.fullmatch(username):
            QMessageBox.critical(self, "Invalid Username", "Use 3–16 characters: Latin letters, digits, or _.")
            return
            
        game_dir_value = self.settings_game_dir.text().strip()
        if not game_dir_value:
            QMessageBox.critical(self, "Game Directory", "Specify a game directory.")
            return
            
        game_dir = Path(game_dir_value).expanduser()
        java_path = self.settings_java_path.text().strip()
        if java_path and not Path(java_path).expanduser().is_file():
            QMessageBox.critical(self, "Java", "The selected Java file does not exist.")
            return
            
        self.config_data.update({
            "username": username,
            "ram_gb": self.settings_ram_slider.value(),
            "game_dir": str(game_dir),
            "java_path": str(Path(java_path).expanduser()) if java_path else "",
        })
        self._save_config()
        self.sidebar_user.setText(username)
        self.sidebar_ram.setText(f"{self.config_data['ram_gb']} GB RAM")
        self._status("Settings saved")
        self.settings_window.accept()
        self.settings_window = None
        self._refresh_launcher_data()

    def _clean_cache(self) -> None:
        if not QMessageBox.question(
            self, "Clear Cache?", "Only temporary NeoLauncher downloads will be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            return

        def operation():
            size = instance_manager.clean_download_cache(self._game_dir())
            return {"kind": "cache_cleaned", "size": size}

        self._start_task("Clearing cache", operation)

    def _refresh_storage_info(self) -> None:
        info = instance_manager.get_storage_info(self._game_dir())
        import shutil
        try:
            free = shutil.disk_usage(info["game_dir"]).free
        except OSError:
            free = 0
        gb = lambda b: f"{b / (1024 ** 3):.1f} GB"
        self.storage_info.setText(
            f"Game dir: {gb(info['game_dir_size'])} | Cache: {gb(info['cache_size'])} | "
            f"Profiles: {info['profiles_count']} ({info['modpacks_count']} modpacks) | Free: {gb(free)}"
        )

    def _clean_all_temp(self) -> None:
        if not QMessageBox.question(
            self, "Clean Temp Files?",
            "Deletes logs, crash-reports, screenshots, and download cache from all instances.\n"
            "Your mods, saves, and assets will NOT be touched.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes:
            return

        def operation():
            size = instance_manager.clean_all_instance_temp(self._game_dir())
            return {"kind": "temp_cleaned", "size": size}

        self._start_task("Cleaning temp files", operation)

    def _detect_java(self) -> None:
        java_path = str(self.config_data.get("java_path", "")).strip()
        if java_path and Path(java_path).expanduser().is_file():
            self.java_status.setText(f"Custom Java: {java_path}")
            self.java_status.setStyleSheet(f"color: {END_STONE}; font-size: 13px; background: transparent;")
            return
            
        import shutil
        java = shutil.which("java")
        if java:
            self.java_status.setText(f"System Java: {java}")
            self.java_status.setStyleSheet(f"color: {END_STONE}; font-size: 13px; background: transparent;")
        else:
            self.java_status.setText("Java not detected")
            self.java_status.setStyleSheet(f"color: #ffaaaa; font-size: 13px; background: transparent;")

    def _install_java(self, version: str) -> None:
        api_url = next((u for lbl, v, u in JAVA_VERSIONS if v == version), None)
        if not api_url:
            return

        def operation():
            response = requests.get(
                api_url,
                params={"architecture": "x64", "image_type": "jdk", "os": "windows"},
                headers={"User-Agent": "NeoLauncher/2.0"},
                timeout=30,
            )
            response.raise_for_status()
            assets = response.json()
            if not assets:
                raise RuntimeError(f"No Adoptium assets found for Java {version}")
            asset = assets[0]
            binary = asset.get("binary", {})
            download_url = binary.get("package", {}).get("link")
            if not download_url:
                raise RuntimeError("No download link in Adoptium response")
                
            java_dir = self._game_dir() / "java"
            java_dir.mkdir(parents=True, exist_ok=True)
            msi_path = java_dir / f"openjdk-{version}-windows-x64.msi"

            def java_progress(current: int, total: int) -> None:
                self._progress_callback(f"Downloading Java {version}", current, total)

            mod_manager.download_file(
                download_url, msi_path, max_bytes=512 * 1024 * 1024, progress=java_progress,
            )
            self.config_data["java_path"] = str(msi_path)
            self._save_config()
            return {"kind": "java_installed", "version": version, "path": str(msi_path)}

        self._start_task(f"Downloading Java {version}", operation)

    def _save_java_path(self) -> None:
        path = self.java_path_input.text().strip()
        if path and not Path(path).expanduser().is_file():
            QMessageBox.critical(self, "Java", "The specified Java file does not exist.")
            return
            
        self.config_data["java_path"] = str(Path(path).expanduser()) if path else ""
        self._save_config()
        self._status("Java path saved")
        QMessageBox.information(self, "NeoLauncher", "Java path saved successfully.")

    def _check_for_updates_silent(self, force: bool = False) -> None:
        if not force:
            elapsed = time.time() - self._last_update_check
            if elapsed < UPDATE_CHECK_INTERVAL:
                self._log(f"Update check skipped (last check {int(elapsed)}s ago).")
                return
        self._last_update_check = time.time()

        def operation():
            try:
                response = requests.get(
                    f"{GITHUB_API}/releases/latest",
                    headers={"User-Agent": "NeoLauncher/2.0"},
                    timeout=15,
                )
                if response.status_code == 200:
                    data = response.json()
                    tag = data.get("tag_name", "").lstrip("v")
                    if tag and self._compare_versions(tag, CURRENT_VERSION) > 0:
                        return {
                            "kind": "update_available",
                            "version": tag,
                            "url": data.get("html_url", ""),
                            "body": data.get("body", ""),
                            "assets": data.get("assets", []),
                        }
                return {"kind": "update_none", "current": CURRENT_VERSION}
            except Exception as exc:
                return {"kind": "update_error", "error": str(exc)}

        self._start_task("Checking updates", operation)

    def _check_for_updates(self) -> None:
        self.check_update_btn.setEnabled(False)
        self.check_update_btn.setText("Checking…")
        self._check_for_updates_silent(force=True)

    def _compare_versions(self, a: str, b: str) -> int:
        def parts(v):
            return [int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", v)]
        pa, pb = parts(a), parts(b)
        for x, y in zip(pa, pb):
            if x < y:
                return -1
            if x > y:
                return 1
        if len(pa) < len(pb):
            return -1
        if len(pa) > len(pb):
            return 1
        return 0

    @pyqtSlot(dict)
    def _handle_result(self, result: dict) -> None:
        kind = result.get("kind")
        if kind == "launcher_data":
            self.profiles = result["profiles"]
            self.remote_versions = result["versions"]
            self._set_profiles(self.profiles)
            self.remote_version_menu.setText(self.remote_versions[0] if self.remote_versions else "Versions unavailable")
            self.mod_version_menu.setText(self.remote_versions[0] if self.remote_versions else "1.21.1")
            if result.get("warning"):
                self._log(result["warning"])
            else:
                self._log(f"Refreshed: {len(self.profiles)} instances, {len(self.remote_versions)} releases available.")
        elif kind == "version_installed":
            self.selected_profile_id = result["profile_id"]
            self.config_data["selected_profile"] = result["profile_id"]
            self.profile_name_input.clear()
            self._refresh_launcher_data()
            self._log(f"Profile {result['profile_id']} installed.")
        elif kind == "mods_found":
            self._render_project_cards(self.mod_results, result["hits"], "mod", result["version"], result["loader"])
            self._log(f"Modrinth: found {len(result['hits'])} mods.")
        elif kind == "packs_found":
            self._render_project_cards(self.pack_results, result["hits"], "pack")
            self._log(f"Modrinth: found {len(result['hits'])} modpacks.")
        elif kind == "pack_installed":
            profile = result["profile"]
            self.selected_profile_id = profile["id"]
            self.config_data["selected_profile"] = profile["id"]
            self._save_config()
            self._refresh_launcher_data()
            self._show_page("home")
            self._log(f"Modpack «{profile['name']}» installed as a separate instance.")
        elif kind == "mod_installed":
            self._log(f"Mod {result['title']} installed in active instance.")
            self._refresh_installed_mods()
        elif kind == "mod_changed":
            self._log(result["message"])
            self._refresh_installed_mods()
        elif kind == "skin_configured":
            self._log(f"Local skin configured: {result['path']}")
            self._refresh_installed_mods()
        elif kind == "game_exit":
            self._log(f"Minecraft exited (code {result['return_code']}).")
        elif kind in {"cleaned", "cache_cleaned"}:
            self._log(f"Cleanup complete. Freed {result['size'] / (1024 * 1024):.1f} MB.")
            if kind == "cleaned":
                self._refresh_launcher_data()
        elif kind == "profile_removed":
            self._log(f"Instance deleted. Freed {result['size'] / (1024 * 1024):.1f} MB.")
            if result["profile_id"] == self.selected_profile_id:
                self.selected_profile_id = ""
                self.config_data["selected_profile"] = ""
            self._refresh_launcher_data()
        elif kind == "java_installed":
            self._log(f"Java {result['version']} downloaded to {result['path']}")
            self._status("Java installed")
            self._detect_java()
        elif kind == "update_available":
            self.update_status.setText(f"Update available: v{result['version']}")
            self.update_status.setStyleSheet(f"color: {END_STONE}; font-size: 14px; font-weight: bold; background: transparent;")
            self.update_info.setText(result.get("body", "")[:500])
            self.download_update_btn.setEnabled(True)
            self.check_update_btn.setEnabled(True)
            self.check_update_btn.setText("Check for Updates")
            self.changelog_text.setText(result.get("body", "No changelog available."))
        elif kind == "update_none":
            self.update_status.setText(f"You're on the latest version (v{CURRENT_VERSION})")
            self.update_status.setStyleSheet(f"color: {END_STONE}; font-size: 14px; background: transparent;")
            self.update_info.setText("No updates available.")
            self.download_update_btn.setEnabled(False)
            self.check_update_btn.setEnabled(True)
            self.check_update_btn.setText("Check for Updates")
            self.changelog_text.setText("You're up to date.")
        elif kind == "update_error":
            self.update_status.setText("Update check failed")
            self.update_status.setStyleSheet(f"color: #ffaaaa; font-size: 14px; background: transparent;")
            self.update_info.setText(result.get("error", "Unknown error"))
            self.check_update_btn.setEnabled(True)
            self.check_update_btn.setText("Check for Updates")

    def _download_update(self) -> None:
        QMessageBox.information(
            self, "Update", f"Please visit https://github.com/{GITHUB_REPO}/releases to download the latest NeoLauncher version."
        )

    def closeEvent(self, event) -> None:
        self.image_pool.shutdown(wait=False, cancel_futures=True)
        event.accept()


NeoLauncherApp = MinecraftLauncherApp


if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = NeoLauncherApp()
    window.show()
    sys.exit(app.exec())
