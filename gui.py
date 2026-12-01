"""NeoLauncher desktop interface — Minecraft End theme (PyQt6)."""

from __future__ import annotations

import io
import json
import logging
import hashlib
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
    QSize,
    Qt,
    QThread,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import QColor, QIcon, QImage, QPixmap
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


ACHIEVEMENTS = [
    {"id": "first_launch", "title": "Перший запуск", "desc": "Перший запуск NeoLauncher", "icon": "progress icon/Ender_Pearl_Hover.png.png"},
    {"id": "first_instance", "title": "Перший екземпляр", "desc": "Створити перший екземпляр Minecraft", "icon": "progress icon/Ambush.png"},
    {"id": "first_mod", "title": "Перший мод", "desc": "Встановити перший мод", "icon": "progress icon/Critical_Hit.png"},
    {"id": "first_modpack", "title": "Перший модпак", "desc": "Встановити перший модпак", "icon": "progress icon/Enchantment.png"},
    {"id": "game_crashed", "title": "Гра впала", "desc": "Minecraft закрився з помилкою", "icon": "progress icon/Reckless.png"},
    {"id": "mod_collector", "title": "Колекціонар", "desc": "Встановити 5+ модів", "icon": "progress icon/Looting.png"},
    {"id": "long_play", "title": "Довгоиграючий", "desc": "Грати 10+ годин", "icon": "progress icon/Food_Reserves.png"},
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
        self._text_color = END_TEXT
        self._apply_style()

    def _apply_style(self) -> None:
        if self.variant == "primary":
            self._base_color = END_PORTAL
            self._hover_color = END_PORTAL_GLOW
            self._text_color = END_TEXT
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
            self._text_color = END_TEXT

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
                border-radius: 10px;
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
        self.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "icons" / "program_icon" / "sga_n.png")))
        self.resize(1400, 900)
        self.setMinimumSize(1000, 700)
        self.setStyleSheet(f"QMainWindow {{ background-color: {END_BG}; }}")

        self.image_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="neo-image")
        self.image_widgets: dict[tuple[str, str], IconLabel] = {}
        self.image_refs: dict[tuple[str, str], QPixmap] = {}
        self.profiles: list[dict] = []
        self.remote_versions: list[str] = []
        self.selected_profile_id = ""
        self.current_page = "home"
        self.skin_texture_image = None
        self.skin_head_image = None
        self.nav_buttons: dict[str, list[EndButton]] = {
            key: [] for key in ("home", "profiles", "mods", "packs", "java", "updates", "achievements")
        }
        self._current_thread = None
        self._last_update_check = 0
        self.version_type = "release"
        self.mod_category = "All"

        # ── Infinite scroll state (Modrinth search) ─────────────────
        self.mod_offset = 0
        self.mod_has_more = True
        self.mod_search_limit = 24
        self.mod_search_params = {}

        # ── Icon system ─────────────────────────────────────────────
        self._icon_dir = Path(__file__).parent / "icons"
        self._icon_paths = {
            "home": "Ender_Dragon.png",
            "profiles": "Ender_Dragon_Portal.png",
            "mods": "Redstone.png",
            "packs": "Crafter.png",
            "java": "Experience_Bottle.png",
            "updates": "Clock.png",
            "settings": "Command_Block_Minecart.png",
            "versions": "Ender_Pearl.png",
            "skins": "Book.png",
            "play": "Ender_Dragon_Portal.png",
            "new_profile": "Book.png",
        }
        self._icon_cache: dict[str, QPixmap] = {}

        # ── Background images ───────────────────────────────────────
        self._set_background("Ender_Wilds.png", "Nether_Wastes.png")

        self._load_config()
        self._build_shell()
        self._build_pages()
        self._show_page("home")
        self._update_skin_preview()
        # First-launch achievement (needs UI built for _log)
        self._unlock_achievement("first_launch")
        # Defer background data fetch until event loop is running so signals deliver properly
        QTimer.singleShot(0, self._refresh_launcher_data)
        QTimer.singleShot(100, self._check_for_updates_silent)

        # Wire progress callback from worker threads to UI
        self.signals_progress.connect(self._on_progress)

    def _load_icon(self, name: str, size: int = 24) -> QPixmap:
        """Load and cache a PNG icon from the icons folder."""
        if name in self._icon_cache:
            return self._icon_cache[name]
        filename = self._icon_paths.get(name, name)
        path = self._icon_dir / filename
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            pixmap = QPixmap(size, size)
            pixmap.fill(QColor(END_PORTAL))
        else:
            pixmap = pixmap.scaled(
                size, size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        self._icon_cache[name] = pixmap
        return pixmap

    def _set_background(self, primary: str, secondary: str) -> None:
        """Apply End-dimension background images to the main window."""
        # ── Primary background: Ender_Wilds (full window cover) ─────
        self._bg_primary = QLabel(self)
        self._bg_primary.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._bg_primary.setScaledContents(True)
        self._bg_primary.setStyleSheet("QLabel { background: transparent; border: none; }")
        self._bg_primary.lower()
        self._bg_primary.show()
        self._scale_primary_bg()

        # ── Secondary overlay: Nether_Wastes (bottom-right corner) ──
        self._bg_secondary = QLabel(self)
        self._bg_secondary.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._bg_secondary.setScaledContents(False)
        self._bg_secondary.setStyleSheet("QLabel { background: transparent; border: none; }")
        self._bg_secondary.lower()
        self._bg_secondary.show()
        self._position_secondary_bg()

    def _scale_primary_bg(self) -> None:
        if not hasattr(self, "_bg_primary"):
            return
        pixmap = QPixmap(str(self._icon_dir / "Ender_Wilds.png"))
        if pixmap.isNull():
            return
        self._bg_primary.resize(self.size())
        self._bg_primary.setPixmap(
            pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _position_secondary_bg(self) -> None:
        if not hasattr(self, "_bg_secondary"):
            return
        sec_pixmap = QPixmap(str(self._icon_dir / "Nether_Wastes.png"))
        if sec_pixmap.isNull():
            return
        # Secondary image: ~30% of window width, keep aspect ratio
        target_w = int(self.width() * 0.30)
        target_h = int(target_w * sec_pixmap.height() / max(sec_pixmap.width(), 1))
        if target_h > int(self.height() * 0.40):
            target_h = int(self.height() * 0.40)
            target_w = int(target_h * sec_pixmap.width() / max(sec_pixmap.height(), 1))
        scaled = sec_pixmap.scaled(
            target_w, target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._bg_secondary.resize(scaled.size())
        self._bg_secondary.setPixmap(scaled)
        margin = 30
        x = max(0, self.width() - scaled.width() - margin)
        y = max(0, self.height() - scaled.height() - margin)
        self._bg_secondary.move(x, y)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._scale_primary_bg()
        self._position_secondary_bg()
        # Re-position secondary overlay
        if hasattr(self, "_bg_secondary") and self._bg_secondary.pixmap():
            self._position_secondary_bg()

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
            "accounts": [],
            "selected_account_id": "",
            "achievements": [],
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
        
        # ── Migrate legacy single-account to multi-account ──────────
        accounts = self.config_data.get("accounts", [])
        if not accounts and self.config_data.get("username"):
            legacy_uuid = str(hashlib.md5(("OfflinePlayer:" + str(self.config_data["username"])).encode()).hexdigest())
            accounts = [{
                "id": "account_0",
                "username": self.config_data["username"],
                "skin_path": self.config_data.get("skin_path", ""),
                "skin_model": self.config_data.get("skin_model", "Classic"),
                "uuid": legacy_uuid,
                "is_active": True,
            }]
            self.config_data["accounts"] = accounts
            self.config_data["selected_account_id"] = "account_0"
        
        # Ensure at least one active account
        if not any(a.get("is_active") for a in accounts) and accounts:
            accounts[0]["is_active"] = True
            self.config_data["selected_account_id"] = accounts[0]["id"]

        try:
            self.config_data["ram_gb"] = min(32, max(2, int(self.config_data["ram_gb"])))
        except (TypeError, ValueError):
            self.config_data["ram_gb"] = 4
            
        if self.config_data.get("loader") not in LOADERS:
            self.config_data["loader"] = "Fabric"
        if self.config_data.get("skin_model") not in {"Classic", "Slim"}:
            self.config_data["skin_model"] = "Classic"

    def _load_progress_icon(self, name: str, size: int = 48) -> QPixmap:
        """Load a progress/achievement icon from the icons/progress icon folder."""
        path = self._icon_dir / name
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            pixmap = QPixmap(size, size)
            pixmap.fill(QColor(END_PORTAL))
        else:
            pixmap = pixmap.scaled(
                size, size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        return pixmap

    def _unlock_achievement(self, ach_id: str) -> None:
        """Mark an achievement as unlocked and persist it."""
        achievements = self.config_data.setdefault("achievements", [])
        unlocked = {a.get("id") for a in achievements if isinstance(a, dict)}
        if ach_id in unlocked:
            return
        ach = next((a for a in ACHIEVEMENTS if a["id"] == ach_id), None)
        if not ach:
            return
        achievements.append({
            "id": ach_id,
            "title": ach["title"],
            "desc": ach["desc"],
            "icon": ach["icon"],
            "unlocked_at": datetime.now().isoformat(),
        })
        self._save_config()
        self._log(f"Досягнення розблокуєно: {ach['title']}")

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

        root.addWidget(self.header)

        self.body = QFrame()
        self.body.setStyleSheet("background: transparent;")
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # ── Top navigation bar ──────────────────────────────────────
        self.top_nav = EndPanel(raised=True)
        self.top_nav.setFixedHeight(70)
        self.top_nav.setStyleSheet(
            f"QFrame {{ background-color: {END_PANEL}; border: none; border-radius: 0px; }}"
        )
        tn_layout = QHBoxLayout(self.top_nav)
        tn_layout.setContentsMargins(20, 0, 20, 0)
        tn_layout.setSpacing(12)

        tn_label = EndLabel("NAVIGATION", kind="muted")
        tn_label.setStyleSheet("font-size: 10px; font-weight: bold; letter-spacing: 1.5px; background: transparent;")
        tn_layout.addWidget(tn_label)
        tn_layout.addSpacing(20)

        self.top_nav_buttons = QFrame()
        self.top_nav_buttons.setStyleSheet("background: transparent;")
        self.top_nav_buttons_layout = QHBoxLayout(self.top_nav_buttons)
        self.top_nav_buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.top_nav_buttons_layout.setSpacing(10)
        tn_layout.addWidget(self.top_nav_buttons)
        tn_layout.addStretch(1)

        body_layout.addWidget(self.top_nav)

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
            ("home", "Home", "home"),
            ("profiles", "Profiles", "profiles"),
            ("mods", "Mods", "mods"),
            ("packs", "Modpacks", "packs"),
            ("java", "Java", "java"),
            ("updates", "Updates", "updates"),
            ("achievements", "Achievements", "Book"),
        ]
        for key, title, icon_name in items:
            btn_widget = QFrame()
            btn_widget.setFixedHeight(44)
            btn_widget.setMinimumWidth(120)
            btn_widget.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_widget.setProperty("navKey", key)
            btn_widget.mousePressEvent = lambda event, page=key: self._show_page(page)

            b_layout = QHBoxLayout(btn_widget)
            b_layout.setContentsMargins(16, 8, 16, 8)
            b_layout.setSpacing(10)

            ico = QLabel()
            ico.setPixmap(self._load_icon(icon_name, 20))
            ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ico.setFixedSize(20, 20)
            b_layout.addWidget(ico)

            lbl = EndLabel(title, kind="muted")
            lbl.setStyleSheet("font-size: 13px; font-weight: bold; background: transparent;")
            b_layout.addWidget(lbl)

            self.top_nav_buttons_layout.addWidget(btn_widget)
            self.nav_buttons[key].append(btn_widget)
        self.top_nav_buttons_layout.addStretch(1)

    def _build_pages(self) -> None:
        self.pages = {}
        for key in ("home", "profiles", "mods", "packs", "java", "updates", "achievements"):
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
            setattr(self, f"_{key}_scroll", scroll)
            self.pages[key] = page
            self.page_stack.addWidget(page)

        self._build_home(self._home_content_layout)
        self._build_profiles(self._profiles_content_layout)
        self._build_mods(self._mods_content_layout)
        self._build_packs(self._packs_content_layout)
        self._build_java(self._java_content_layout)
        self._build_updates(self._updates_content_layout)
        self._build_achievements(self._achievements_content_layout)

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
        card.setFixedSize(290, 340)
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(12, 12, 12, 12)
        c_layout.setSpacing(8)

        # ── Project icon ──────────────────────────────────────────
        icon_label = QLabel()
        icon_label.setFixedSize(96, 96)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setStyleSheet(
            f"QLabel {{ background-color: {END_PANEL_RAISED}; border-radius: 14px; border: none; }}"
        )
        project_id = str(hit.get("project_id", hit.get("slug", "")))
        icon_url = hit.get("icon_url", "")
        if icon_url:
            self._queue_icon("mod", project_id, icon_url)
            self.image_widgets[("mod", project_id)] = icon_label
        c_layout.addWidget(icon_label, alignment=Qt.AlignmentFlag.AlignCenter)

        # ── Title ─────────────────────────────────────────────────
        title = EndLabel(hit.get("title", "Unknown Mod"), kind="text")
        title.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        title.setWordWrap(True)
        c_layout.addWidget(title)

        # ── Short description ─────────────────────────────────────
        desc_text = hit.get("description", "")
        desc = EndLabel(desc_text[:120] + ("…" if len(desc_text) > 120 else ""), kind="muted")
        desc.setStyleSheet("font-size: 11px; background: transparent;")
        desc.setWordWrap(True)
        c_layout.addWidget(desc)

        # ── Meta: author + downloads ──────────────────────────────
        meta = QFrame()
        meta.setStyleSheet("background: transparent;")
        m_layout = QHBoxLayout(meta)
        m_layout.setContentsMargins(0, 0, 0, 0)
        m_layout.setSpacing(8)
        author = EndLabel(hit.get("author", "Unknown"), kind="muted")
        author.setStyleSheet("font-size: 10px; background: transparent;")
        downloads = EndLabel(f"{hit.get('downloads', 0):,} downloads", kind="muted")
        downloads.setStyleSheet("font-size: 10px; background: transparent;")
        m_layout.addWidget(author)
        m_layout.addWidget(downloads)
        m_layout.addStretch(1)
        c_layout.addWidget(meta)

        # ── Compatibility badge ───────────────────────────────────
        compat_color = END_STONE if compatible else "#ffaaaa"
        compat_text = "Compatible" if compatible else "Incompatible"
        badge = EndLabel(f"{compat_text} · {version} · {loader}", kind="muted")
        badge.setStyleSheet(
            f"font-size: 10px; font-weight: bold; background-color: {compat_color}; "
            f"color: #1a1a12; border-radius: 4px; padding: 2px 8px;"
        )
        c_layout.addWidget(badge)

        # ── Action button ─────────────────────────────────────────
        if installed:
            action_btn = EndButton("Installed", variant="ghost")
            action_btn.setEnabled(False)
        elif compatible:
            action_btn = EndButton("Install", variant="primary")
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
            "font-size: 40px; font-weight: 900; background: transparent; color: {END_TEXT};"
        )
        headline.setWordWrap(True)
        h_layout.addWidget(headline)

        # Subheadline
        sub = EndLabel(
            "Install versions, manage mods, and run modpacks in one clean, modern launcher. "
            "No hassle, no complications.",
            kind="text",
        )
        sub.setStyleSheet("font-size: 16px; background: transparent; color: {END_TEXT};")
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
            ("versions", "Versions", "Vanilla, Fabric, Forge, NeoForge, Quilt — any release or snapshot.",
             lambda: self._show_page("profiles")),
            ("mods", "Mods", "Browse and install mods from Modrinth with one click.",
             lambda: self._show_page("mods")),
            ("packs", "Modpacks", "Import .mrpack modpacks into isolated instances.",
             lambda: self._show_page("packs")),
            ("java", "Java", "Automatic Java 17/21 download and management.",
             lambda: self._show_page("java")),
            ("skins", "Skins", "Custom skin support via CustomSkinLoader.",
             lambda: self._show_page("home")),
            ("updates", "Updates", "Automatic launcher update checks from GitHub.",
             lambda: self._show_page("updates")),
        ]

        for i, (icon, title, desc, action) in enumerate(feature_items):
            card = self._feature_card(icon, title, desc, action)
            r, c = divmod(i, 3)
            f_layout.addWidget(card, r, c)

        layout.addWidget(features)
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

    def _feature_card(self, icon_name: str, title: str, desc: str, action) -> QFrame:
        card = EndPanel(raised=True)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(20, 18, 20, 18)
        c_layout.setSpacing(12)

        top = QFrame()
        top.setStyleSheet("background: transparent;")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(0)

        ico = QLabel()
        ico.setPixmap(self._load_icon(icon_name, 48))
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ico.setFixedSize(64, 64)
        ico.setStyleSheet(
            f"QLabel {{ background-color: {END_PANEL_RAISED}; border-radius: 14px; border: none; }}"
        )
        top_layout.addStretch(1)
        top_layout.addWidget(ico, alignment=Qt.AlignmentFlag.AlignCenter)
        top_layout.addStretch(1)
        c_layout.addWidget(top)

        t = EndLabel(title, kind="text")
        t.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_layout.addWidget(t)

        d = EndLabel(desc, kind="muted")
        d.setStyleSheet("font-size: 11px; background: transparent;")
        d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        d.setWordWrap(True)
        c_layout.addWidget(d)
        c_layout.addStretch(1)

        card.setFixedHeight(160)
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.mousePressEvent = lambda event: action()
        return card

    def _quick_card(self, parent_layout, title: str, desc: str, icon_name: str, action) -> None:
        card = EndPanel(raised=True)
        card.setFixedWidth(200)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(10)

        top = QFrame()
        top.setStyleSheet("background: transparent;")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(0)

        ico = QLabel()
        ico.setPixmap(self._load_icon(icon_name, 40))
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ico.setFixedSize(56, 56)
        ico.setStyleSheet(
            f"QLabel {{ background-color: {END_PANEL_RAISED}; border-radius: 12px; border: none; }}"
        )
        top_layout.addStretch(1)
        top_layout.addWidget(ico, alignment=Qt.AlignmentFlag.AlignCenter)
        top_layout.addStretch(1)
        c_layout.addWidget(top)

        t = EndLabel(title, kind="text")
        t.setStyleSheet("font-size: 15px; font-weight: bold; background: transparent;")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_layout.addWidget(t)

        d = EndLabel(desc, kind="muted")
        d.setStyleSheet("font-size: 12px; background: transparent;")
        c_layout.addWidget(d)
        c_layout.addStretch(1)

        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.mousePressEvent = lambda event: action()
        parent_layout.addWidget(card)

    def _build_profiles(self, layout) -> None:
        self._add_section(layout, "Instances", "Create and manage isolated Minecraft game instances.")

        # ── Quick Stats ─────────────────────────────────────────────
        stats_row = QFrame()
        stats_row.setStyleSheet("background: transparent;")
        stats_layout = QHBoxLayout(stats_row)
        stats_layout.setContentsMargins(0, 0, 0, 0)
        stats_layout.setSpacing(16)

        total_profiles = len(self.profiles)
        active_profiles = sum(1 for p in self.profiles if p.get("id") == self.selected_profile_id)
        total_mods = sum(p.get("mods_count", 0) for p in self.profiles)

        self._stat_card(stats_layout, str(total_profiles), "Instances", "Isolated game profiles")
        self._stat_card(stats_layout, str(active_profiles), "Active", "Currently selected instance")
        self._stat_card(stats_layout, str(total_mods), "Mods", "Across all instances")
        self._stat_card(stats_layout, f"{self.config_data.get('ram_gb', 4)} GB", "RAM", "Allocated for JVM")

        layout.addWidget(stats_row)
        layout.addSpacing(24)

        # ── Create Instance Card ─────────────────────────────────────
        create_card = EndPanel(raised=True)
        create_card.setStyleSheet(
            f"""
            QFrame {{
                background-color: {END_PANEL_RAISED};
                border-radius: 20px;
                border: 1px solid {END_BORDER};
            }}
            """
        )
        cf_layout = QVBoxLayout(create_card)
        cf_layout.setContentsMargins(32, 32, 32, 32)
        cf_layout.setSpacing(20)

        cf_header = QFrame()
        cf_header.setStyleSheet("background: transparent;")
        cf_h_layout = QHBoxLayout(cf_header)
        cf_h_layout.setContentsMargins(0, 0, 0, 0)
        cf_h_layout.setSpacing(16)

        cf_icon = QLabel("🎮")
        cf_icon.setFixedSize(48, 48)
        cf_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cf_icon.setStyleSheet(
            f"QLabel {{ background-color: {END_PANEL}; border-radius: 12px; border: none; }}"
        )
        cf_h_layout.addWidget(cf_icon)

        cf_title_col = QFrame()
        cf_title_col.setStyleSheet("background: transparent;")
        cf_t_layout = QVBoxLayout(cf_title_col)
        cf_t_layout.setContentsMargins(0, 0, 0, 0)
        cf_t_layout.setSpacing(4)

        cf_title = EndLabel("Create New Instance", kind="text")
        cf_title.setStyleSheet("font-size: 20px; font-weight: 800; background: transparent; color: {END_TEXT};")
        cf_t_layout.addWidget(cf_title)

        cf_sub = EndLabel("Pick a version, loader, and name. Each instance is fully isolated.", kind="muted")
        cf_sub.setStyleSheet("font-size: 13px; background: transparent;")
        cf_t_layout.addWidget(cf_sub)

        cf_h_layout.addWidget(cf_title_col, stretch=1)
        cf_layout.addWidget(cf_header)

        # Name field
        name_lbl = EndLabel("Instance Name", kind="muted")
        name_lbl.setStyleSheet("font-size: 12px; font-weight: 700; background: transparent; letter-spacing: 0.5px;")
        cf_layout.addWidget(name_lbl)

        self.profile_name_input = QLineEdit()
        self.profile_name_input.setPlaceholderText("e.g. My Survival World")
        self.profile_name_input.setFixedHeight(52)
        self.profile_name_input.setStyleSheet(
            f"QLineEdit {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER}; "
            f"border-radius: 12px; padding: 12px 20px; color: {END_TEXT}; font-size: 15px; }}"
        )
        cf_layout.addWidget(self.profile_name_input)
        cf_layout.addSpacing(16)

        # Version / Type / Loader row
        row2 = QFrame()
        row2.setStyleSheet("background: transparent;")
        r2_layout = QHBoxLayout(row2)
        r2_layout.setContentsMargins(0, 0, 0, 0)
        r2_layout.setSpacing(12)

        v_col = QFrame()
        v_col.setStyleSheet("background: transparent;")
        v_lay = QVBoxLayout(v_col)
        v_lay.setContentsMargins(0, 0, 0, 0)
        v_lay.setSpacing(6)

        v_lbl = EndLabel("Version", kind="muted")
        v_lbl.setStyleSheet("font-size: 11px; font-weight: 700; background: transparent; letter-spacing: 0.5px;")
        v_lay.addWidget(v_lbl)

        self.remote_version_menu = EndButton("Loading versions…", variant="secondary")
        self.remote_version_menu.setFixedHeight(48)
        self.remote_version_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL}; border-radius: 12px; "
            f"text-align: left; padding-left: 18px; font-size: 14px; font-weight: bold; }}"
        )
        self.remote_version_menu.clicked.connect(self._open_version_menu)
        v_lay.addWidget(self.remote_version_menu)

        r2_layout.addWidget(v_col, stretch=2)

        t_col = QFrame()
        t_col.setStyleSheet("background: transparent;")
        t_lay = QVBoxLayout(t_col)
        t_lay.setContentsMargins(0, 0, 0, 0)
        t_lay.setSpacing(6)

        t_lbl = EndLabel("Release Type", kind="muted")
        t_lbl.setStyleSheet("font-size: 11px; font-weight: 700; background: transparent; letter-spacing: 0.5px;")
        t_lay.addWidget(t_lbl)

        self.version_type_menu = EndButton("Release", variant="secondary")
        self.version_type_menu.setFixedSize(130, 48)
        self.version_type_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL}; border-radius: 12px; "
            f"text-align: center; font-size: 14px; font-weight: bold; }}"
        )
        self.version_type_menu.clicked.connect(self._open_version_type_menu)
        t_lay.addWidget(self.version_type_menu)

        r2_layout.addWidget(t_col)

        l_col = QFrame()
        l_col.setStyleSheet("background: transparent;")
        l_lay = QVBoxLayout(l_col)
        l_lay.setContentsMargins(0, 0, 0, 0)
        l_lay.setSpacing(6)

        l_lbl = EndLabel("Loader", kind="muted")
        l_lbl.setStyleSheet("font-size: 11px; font-weight: 700; background: transparent; letter-spacing: 0.5px;")
        l_lay.addWidget(l_lbl)

        self.loader_menu = EndButton(self.config_data["loader"], variant="secondary")
        self.loader_menu.setFixedHeight(48)
        self.loader_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL}; border-radius: 12px; "
            f"text-align: left; padding-left: 18px; font-size: 14px; font-weight: bold; }}"
        )
        self.loader_menu.clicked.connect(self._open_loader_menu)
        l_lay.addWidget(self.loader_menu)

        r2_layout.addWidget(l_col, stretch=1)

        cf_layout.addWidget(row2)
        cf_layout.addSpacing(20)

        self.install_profile_button = EndButton("Download & Install Instance", variant="primary")
        self.install_profile_button.setFixedHeight(56)
        self.install_profile_button.clicked.connect(self._install_profile)
        cf_layout.addWidget(self.install_profile_button)

        self.install_progress = QProgressBar()
        self.install_progress.setFixedHeight(8)
        self.install_progress.setTextVisible(False)
        self.install_progress.setStyleSheet(
            f"QProgressBar {{ background-color: {END_PANEL}; border-radius: 4px; height: 8px; }} "
            f"QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {END_PORTAL}, stop:1 {END_CHORUS}); border-radius: 4px; }}"
        )
        self.install_progress.setValue(0)
        cf_layout.addWidget(self.install_progress)

        cf_note = EndLabel(
            "Modified profiles have their own mods, saves, logs, and settings folders.",
            kind="muted",
        )
        cf_note.setStyleSheet("font-size: 12px; background: transparent;")
        cf_note.setWordWrap(True)
        cf_layout.addSpacing(8)
        cf_layout.addWidget(cf_note)

        layout.addWidget(create_card)
        layout.addSpacing(28)

        # ── Installed Instances (Grid Cards - Modrinth Style) ────────
        self._add_section(layout, "Your Instances", "Isolated game profiles with their own mods and worlds.")

        self.profile_list = QFrame()
        self.profile_list.setStyleSheet("background: transparent;")
        pl_layout = QVBoxLayout(self.profile_list)
        pl_layout.setContentsMargins(0, 0, 0, 0)
        pl_layout.setSpacing(20)

        refresh_row = QFrame()
        refresh_row.setStyleSheet("background: transparent;")
        rr_layout = QHBoxLayout(refresh_row)
        rr_layout.setContentsMargins(0, 0, 0, 0)
        rr_layout.setSpacing(16)

        refresh_btn = EndButton("Refresh List", variant="secondary")
        refresh_btn.setFixedHeight(40)
        refresh_btn.clicked.connect(self._refresh_launcher_data)
        rr_layout.addWidget(refresh_btn)

        rr_layout.addStretch(1)
        pl_layout.addWidget(refresh_row)

        self.profiles_grid = QFrame()
        self.profiles_grid.setStyleSheet("background: transparent;")
        self.profiles_grid_layout = QGridLayout(self.profiles_grid)
        self.profiles_grid_layout.setContentsMargins(0, 0, 0, 0)
        self.profiles_grid_layout.setHorizontalSpacing(20)
        self.profiles_grid_layout.setVerticalSpacing(20)
        for i in range(3):
            self.profiles_grid_layout.setColumnStretch(i, 1)
        pl_layout.addWidget(self.profiles_grid)

        layout.addWidget(self.profile_list)
        layout.addStretch(1)

    def _render_profiles_grid(self) -> None:
        if not hasattr(self, "profiles_grid_layout"):
            return
        layout = self.profiles_grid_layout
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        profiles = self.profiles
        if not profiles:
            empty = EndPanel(raised=True)
            empty.setFixedHeight(320)
            e_layout = QVBoxLayout(empty)
            e_layout.setContentsMargins(0, 0, 0, 0)
            e_layout.setSpacing(16)

            e_icon = QLabel("🎮")
            e_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            e_icon.setStyleSheet("font-size: 64px; background: transparent;")
            e_layout.addWidget(e_icon)

            e_text = EndLabel("No instances yet", kind="text")
            e_text.setStyleSheet("font-size: 20px; font-weight: 800; background: transparent;")
            e_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
            e_layout.addWidget(e_text)

            e_sub = EndLabel("Create your first instance above to get started.", kind="muted")
            e_sub.setStyleSheet("font-size: 14px; background: transparent;")
            e_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
            e_layout.addWidget(e_sub)
            e_layout.addStretch(1)
            layout.addWidget(empty)
            return

        col = 0
        row = 0
        for profile in profiles:
            card = self._profile_card(profile)
            layout.addWidget(card, row, col)
            col += 1
            if col >= 3:
                col = 0
                row += 1

    def _profile_card(self, profile: dict) -> QFrame:
        card = EndPanel(raised=True)
        card.setFixedSize(360, 300)
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.setStyleSheet(
            f"""
            QFrame {{
                background-color: {END_PANEL_RAISED};
                border-radius: 20px;
                border: 1px solid {END_BORDER};
            }}
            QFrame:hover {{
                border: 1px solid {END_PORTAL};
                background-color: {END_CHORUS}1a;
            }}
            """
        )
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(24, 22, 24, 22)
        c_layout.setSpacing(16)

        # Header: name + version chip
        header = QFrame()
        header.setStyleSheet("background: transparent;")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(12)

        p_name = EndLabel(profile.get("name", "Instance"), kind="text")
        p_name.setStyleSheet("font-size: 16px; font-weight: 800; background: transparent; color: {END_TEXT};")
        p_name.setWordWrap(True)
        h_layout.addWidget(p_name, stretch=1)

        p_version = EndLabel(profile.get("game_version", "?"), kind="portal")
        p_version.setStyleSheet("font-size: 11px; font-weight: bold; background-color: {END_PANEL}; border-radius: 8px; padding: 4px 10px; color: {END_TEXT};")
        h_layout.addWidget(p_version)

        c_layout.addWidget(header)

        # Loader tag
        p_loader = EndLabel(profile.get("loader", "?"), kind="muted")
        p_loader.setStyleSheet(f"font-size: 10px; font-weight: bold; background-color: {END_PANEL}; border-radius: 6px; padding: 2px 10px; color: {END_MUTED};")
        c_layout.addWidget(p_loader)

        c_layout.addSpacing(8)

        # Divider
        div = QFrame()
        div.setFixedHeight(1)
        div.setStyleSheet(f"background-color: {END_BORDER};")
        c_layout.addWidget(div)

        c_layout.addSpacing(8)

        # Mods count row
        mods_count = profile.get("mods_count", 0)
        mods_row = QFrame()
        mods_row.setStyleSheet("background: transparent;")
        mods_layout = QHBoxLayout(mods_row)
        mods_layout.setContentsMargins(0, 0, 0, 0)
        mods_layout.setSpacing(10)

        mods_icon = QLabel("▦")
        mods_icon.setStyleSheet("font-size: 16px; background: transparent;")
        mods_layout.addWidget(mods_icon)

        mods_txt = EndLabel(f"{mods_count} mods installed", kind="muted")
        mods_txt.setStyleSheet("font-size: 13px; background: transparent;")
        mods_layout.addWidget(mods_txt)

        mods_layout.addStretch(1)
        c_layout.addWidget(mods_row)

        c_layout.addStretch(1)

        # Footer: Select + Play buttons
        footer = QFrame()
        footer.setStyleSheet("background: transparent;")
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(0, 0, 0, 0)
        f_layout.setSpacing(12)

        is_active = profile.get("id") == self.selected_profile_id

        select_btn = EndButton("Active" if is_active else "Select", variant="ghost" if is_active else "secondary")
        select_btn.setFixedHeight(40)
        select_btn.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL if is_active else END_PANEL}; border-radius: 10px; "
            f"font-size: 12px; font-weight: bold; color: {'{END_TEXT}' if is_active else END_MUTED}; }}"
        )
        select_btn.setEnabled(not is_active)
        select_btn.clicked.connect(lambda checked, pid=profile["id"]: self._select_profile(pid))
        f_layout.addWidget(select_btn)

        play_btn = EndButton("Play", variant="primary")
        play_btn.setFixedHeight(40)
        play_btn.clicked.connect(lambda checked, pid=profile["id"]: self._launch_game_for_profile(pid))
        f_layout.addWidget(play_btn)

        c_layout.addWidget(footer)

        return card

    def _select_profile(self, profile_id: str) -> None:
        self.selected_profile_id = profile_id
        self.config_data["selected_profile"] = profile_id
        self._save_config()
        self._refresh_launcher_data()
        self._render_profiles_grid()
        self._update_home_profile()
        self._log(f"Profile selected: {profile_id}")

    def _launch_game_for_profile(self, profile_id: str) -> None:
        self.selected_profile_id = profile_id
        self.config_data["selected_profile"] = profile_id
        self._save_config()
        self._launch_game()

    def _build_mods(self, layout) -> None:
        self._add_section(layout, "Mods", "Browse and install mods from Modrinth catalog.")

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
        layout.addSpacing(12)

        # ── Category filters ────────────────────────────────────────
        cat_row = QFrame()
        cat_row.setStyleSheet("background: transparent;")
        cat_layout = QHBoxLayout(cat_row)
        cat_layout.setContentsMargins(0, 0, 0, 0)
        cat_layout.setSpacing(8)

        cat_label = EndLabel("Categories", kind="muted")
        cat_label.setStyleSheet("font-size: 11px; font-weight: bold; background: transparent;")
        cat_layout.addWidget(cat_label)
        cat_layout.addSpacing(8)

        self.mod_cat_buttons = {}
        for cat in ["All", "Utility", "Gameplay", "World", "Library", "Food", "Cosmetic"]:
            cat_btn = EndButton(cat, variant="ghost" if cat != "All" else "secondary")
            cat_btn.setFixedHeight(32)
            cat_btn.setStyleSheet(
                f"QPushButton {{ background-color: {'END_PANEL_RAISED' if cat == 'All' else 'transparent'}; "
                f"border-radius: 6px; font-size: 11px; font-weight: bold; "
                f"color: {'{END_TEXT}' if cat == 'All' else END_MUTED}; }}"
            )
            cat_btn.clicked.connect(lambda checked, c=cat: self._set_mod_category(c))
            cat_layout.addWidget(cat_btn)
            self.mod_cat_buttons[cat] = cat_btn

        cat_layout.addStretch(1)
        layout.addWidget(cat_row)
        layout.addSpacing(16)

        # ── Search results (grid) ─────────────────────────────────
        self._add_section(layout, "Search Results", "Compatible mods appear first, incompatible below.")

        self.mod_results = QFrame()
        self.mod_results.setStyleSheet("background: transparent;")
        self.mod_results.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.mod_results_layout = QGridLayout(self.mod_results)
        self.mod_results_layout.setContentsMargins(0, 0, 0, 0)
        self.mod_results_layout.setHorizontalSpacing(16)
        self.mod_results_layout.setVerticalSpacing(16)
        for i in range(4):
            self.mod_results_layout.setColumnStretch(i, 1)
        layout.addWidget(self.mod_results)
        layout.addSpacing(24)

        # ── Installed mods ────────────────────────────────────────
        self._add_section(layout, "Installed in Selected Instance", "Toggle or delete mods for the active profile.")

        self.installed_mods = QFrame()
        self.installed_mods.setStyleSheet("background: transparent;")
        self.installed_mods_layout = QVBoxLayout(self.installed_mods)
        self.installed_mods_layout.setContentsMargins(0, 0, 0, 0)
        self.installed_mods_layout.setSpacing(8)
        layout.addWidget(self.installed_mods)
        layout.addStretch(1)

        # ── Infinite scroll: auto-load more mods at scroll bottom ─────
        scroll = self._mods_scroll
        bar = scroll.verticalScrollBar()
        bar.valueChanged.connect(self._on_mod_scroll)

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
        self.pack_results_layout = QGridLayout(self.pack_results)
        self.pack_results_layout.setContentsMargins(0, 0, 0, 0)
        self.pack_results_layout.setHorizontalSpacing(16)
        self.pack_results_layout.setVerticalSpacing(16)
        for i in range(4):
            self.pack_results_layout.setColumnStretch(i, 1)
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

    def _build_achievements(self, layout) -> None:
        self._add_section(layout, "Досягнення", "Зdobувайте досягнення, використовуючи лаунчер частіше.")

        self.achievements_grid = QFrame()
        self.achievements_grid.setStyleSheet("background: transparent;")
        ag_layout = QGridLayout(self.achievements_grid)
        ag_layout.setContentsMargins(0, 0, 0, 0)
        ag_layout.setHorizontalSpacing(20)
        ag_layout.setVerticalSpacing(20)
        for i in range(3):
            ag_layout.setColumnStretch(i, 1)
        layout.addWidget(self.achievements_grid)
        layout.addSpacing(24)

        hint = EndLabel(
            "Досягнення розблокуються автоматично під час використання лаунчера.",
            kind="muted",
        )
        hint.setStyleSheet("font-size: 12px; background: transparent;")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)

        self._render_achievements()

    def _render_achievements(self) -> None:
        if not hasattr(self, "achievements_grid"):
            return
        layout = self.achievements_grid.layout()
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        unlocked = {a.get("id") for a in self.config_data.get("achievements", []) if isinstance(a, dict)}

        col = 0
        row = 0
        for ach in ACHIEVEMENTS:
            card = EndPanel(raised=True)
            card.setFixedSize(320, 220)
            card.setStyleSheet(
                f"""
                QFrame {{
                    background-color: {END_PANEL_RAISED};
                    border-radius: 16px;
                    border: 1px solid {END_BORDER};
                }}
                """
            )
            c_layout = QVBoxLayout(card)
            c_layout.setContentsMargins(20, 16, 20, 16)
            c_layout.setSpacing(14)

            is_unlocked = ach["id"] in unlocked

            # Icon
            ico = QLabel()
            ico.setFixedSize(64, 64)
            ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pix = self._load_progress_icon(ach["icon"], 64)
            if not is_unlocked:
                pix = pix  # dimmed handled via opacity below
            ico.setPixmap(pix)
            ico.setStyleSheet(
                f"QLabel {{ background-color: {END_PANEL}; border-radius: 10px; border: none; "
                f"{'opacity: 1;' if is_unlocked else 'opacity: 0.35;'} }}"
            )
            c_layout.addWidget(ico, alignment=Qt.AlignmentFlag.AlignCenter)

            # Title
            title = EndLabel(ach["title"], kind="text")
            title.setStyleSheet(f"font-size: 15px; font-weight: 800; background: transparent; color: {'{END_TEXT}' if is_unlocked else END_MUTED};")
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title.setWordWrap(True)
            c_layout.addWidget(title)

            # Desc
            desc = EndLabel(ach["desc"], kind="muted")
            desc.setStyleSheet(f"font-size: 12px; background: transparent; color: {'{END_TEXT}' if is_unlocked else END_MUTED};")
            desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
            desc.setWordWrap(True)
            c_layout.addWidget(desc)

            # Status
            status_txt = "Розблоковано" if is_unlocked else "Заблоковано"
            status = EndLabel(status_txt, kind="portal" if is_unlocked else "muted")
            status.setStyleSheet(f"font-size: 11px; font-weight: bold; background: transparent; color: {'{END_PORTAL}' if is_unlocked else END_MUTED};")
            status.setAlignment(Qt.AlignmentFlag.AlignCenter)
            c_layout.addWidget(status)

            c_layout.addStretch(1)

            layout.addWidget(card, row, col)
            col += 1
            if col >= 3:
                col = 0
                row += 1

    def _show_page(self, page: str) -> None:
        if page not in self.pages:
            return
        self.current_page = page

        for key, widgets in self.nav_buttons.items():
            active = key == page
            for widget in widgets:
                if active:
                    widget.setStyleSheet(
                        f"QFrame {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {END_PORTAL}, stop:1 {END_CHORUS}); "
                        f"border: none; border-radius: 10px; }}"
                    )
                    # Update text color to white when active
                    for child in widget.findChildren(EndLabel):
                        child.setStyleSheet("font-size: 11px; font-weight: bold; background: transparent; color: {END_TEXT};")
                else:
                    widget.setStyleSheet(
                        f"QFrame {{ background-color: transparent; border: none; border-radius: 10px; }}"
                    )
                    for child in widget.findChildren(EndLabel):
                        child.setStyleSheet(f"font-size: 11px; font-weight: bold; background: transparent; color: {END_MUTED};")

        widget = self.pages[page]
        self.page_stack.setCurrentWidget(widget)

        if page == "mods":
            self._refresh_installed_mods()
        elif page == "packs":
            self._render_installed_packs()
        elif page == "java":
            self._detect_java()
        elif page == "achievements":
            self._render_achievements()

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

        self._render_profiles_grid()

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
            QMessageBox.critical(self, "Username", "Username must be 3–16 characters: A–Z, digits, or _. Set it in Profiles.")
            self._show_page("profiles")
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

    def _set_mod_category(self, category: str) -> None:
        self.mod_category = category
        # Update button styles
        for cat, btn in self.mod_cat_buttons.items():
            if cat == category:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 6px; "
                    f"font-size: 11px; font-weight: bold; color: {END_TEXT}; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: transparent; border-radius: 6px; "
                    f"font-size: 11px; font-weight: bold; color: {END_MUTED}; }}"
                )
        self._search_mods()

    def _search_mods(self) -> None:
        query = self.mod_query.text().strip()
        version = self.mod_version_menu.text()
        loader = self.mod_loader_menu.text()
        category = getattr(self, "mod_category", "All")

        # Reset pagination state for a new search
        self.mod_offset = 0
        self.mod_has_more = True
        self.mod_search_params = {"query": query, "version": version, "loader": loader, "category": category}
        self._mod_append_next = False

        def operation():
            hits = mod_manager.search_mods(query, version, loader, limit=self.mod_search_limit, offset=self.mod_offset)
            # Filter by category if not "All" - client-side filter on tags/categories
            if category != "All":
                hits = [h for h in hits if category.lower() in [t.lower() for t in h.get("categories", [])]]
            return {"kind": "mods_found", "hits": hits, "version": version, "loader": loader, "offset": self.mod_offset}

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

        if kind == "mod":
            self.image_widgets = {key: value for key, value in self.image_widgets.items() if key[0] != kind}
            self.image_refs = {key: value for key, value in self.image_refs.items() if key[0] != kind}

        if not hits:
            self._empty_state(target, "Nothing found. Try a different query.")
            return

        profile = self._active_profile()
        profile_version = profile.get("game_version", "") if profile else ""
        profile_loader = profile.get("loader", "") if profile else ""

        if kind == "mod":
            mod_version = version or profile_version
            mod_loader = loader or profile_loader

            # Sort: compatible mods first, then incompatible
            def _sort_key(hit: dict) -> tuple[int, str]:
                compatible = self._check_mod_compat(hit, mod_version, mod_loader)
                return (0 if compatible else 1, str(hit.get("title", hit.get("slug", ""))))

            hits = sorted(hits, key=_sort_key)

        col = 0
        row = 0
        max_cols = 4

        for hit in hits:
            project_id = str(hit.get("project_id", hit.get("slug", "")))

            if kind == "mod":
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

            layout.addWidget(card, row, col)
            col += 1
            if col >= max_cols:
                col = 0
                row += 1

    def _append_mod_cards(self, hits: list[dict], version: str, loader: str) -> None:
        layout = self.mod_results.layout()
        profile = self._active_profile()
        profile_version = profile.get("game_version", "") if profile else ""
        profile_loader = profile.get("loader", "") if profile else ""
        mod_version = version or profile_version
        mod_loader = loader or profile_loader

        col = 0
        row = 0
        while layout.itemAtPosition(row, col) is not None:
            col += 1
            if col >= 4:
                col = 0
                row += 1

        for hit in hits:
            project_id = str(hit.get("project_id", hit.get("slug", "")))
            compatible = self._check_mod_compat(hit, mod_version, mod_loader)
            installed = self._is_mod_installed(project_id)
            card = self._mod_card(hit, mod_version, mod_loader, installed=installed,
                                  compatible=compatible,
                                  on_install=lambda item: self._install_mod(item, mod_version, mod_loader))
            layout.addWidget(card, row, col)
            col += 1
            if col >= 4:
                col = 0
                row += 1

    def _load_more_mods(self) -> None:
        if not self.mod_has_more:
            return
        if not self.mod_search_params:
            return
        p = self.mod_search_params
        self._mod_append_next = True

        def operation():
            hits = mod_manager.search_mods(p["query"], p["version"], p["loader"],
                                           limit=self.mod_search_limit, offset=self.mod_offset)
            if p["category"] != "All":
                hits = [h for h in hits if p["category"].lower() in [t.lower() for t in h.get("categories", [])]]
            return {"kind": "mods_found", "hits": hits, "version": p["version"], "loader": p["loader"],
                    "offset": self.mod_offset}

        self._start_task("Loading more mods", operation)

    def _on_mod_scroll(self, value: int) -> None:
        if not self.mod_has_more:
            return
        bar = self.sender()
        if bar is None:
            return
        if value >= bar.maximum() - 15:
            self._load_more_mods()

    def _check_mod_compat(self, hit: dict, version: str, loader: str) -> bool:
        if not version or not loader:
            return True
        game_versions = hit.get("game_versions", [])
        loaders = [l.lower() for l in hit.get("loaders", [])]
        loader_l = loader.lower()
        # Exact version + loader match
        if version in game_versions and loader_l in loaders:
            return True
        # Partial match: mod supports a version with same major.minor (e.g. mod says 1.20.1, selected 1.20)
        base = version.rsplit(".", 1)[0] + "."
        for gv in game_versions:
            if gv.startswith(base) and loader_l in loaders:
                return True
        return False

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

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._scale_primary_bg()
        self._position_secondary_bg()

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
            if len(self.profiles) == 1:
                self._unlock_achievement("first_instance")
            self._log(f"Profile {result['profile_id']} installed.")
        elif kind == "mods_found":
            if getattr(self, "_mod_append_next", False):
                self._append_mod_cards(result["hits"], result["version"], result["loader"])
            else:
                self._render_project_cards(self.mod_results, result["hits"], "mod", result["version"], result["loader"])
            self.mod_offset = result.get("offset", 0) + len(result["hits"])
            self.mod_has_more = len(result["hits"]) >= self.mod_search_limit
            self._mod_append_next = False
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
            modpack_instances = [p for p in self.profiles if p.get("kind") == "modpack"]
            if len(modpack_instances) == 1:
                self._unlock_achievement("first_modpack")
            self._show_page("home")
            self._log(f"Modpack «{profile['name']}» installed as a separate instance.")
        elif kind == "mod_installed":
            self._log(f"Mod {result['title']} installed in active instance.")
            self._refresh_installed_mods()
            profile = self._active_profile()
            if profile:
                try:
                    installed = mod_manager.list_mods(self._profile_dir(profile))
                    enabled = [m for m in installed if m.suffix.lower() == ".jar"]
                    if len(enabled) == 1:
                        self._unlock_achievement("first_mod")
                    if len(enabled) >= 5:
                        self._unlock_achievement("mod_collector")
                except (OSError, ValueError):
                    pass
        elif kind == "mod_changed":
            self._log(result["message"])
            self._refresh_installed_mods()
        elif kind == "skin_configured":
            self._log(f"Local skin configured: {result['path']}")
            self._refresh_installed_mods()
        elif kind == "game_exit":
            self._log(f"Minecraft exited (code {result['return_code']}).")
            if int(result.get("return_code", 0)) != 0:
                self._unlock_achievement("game_crashed")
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
