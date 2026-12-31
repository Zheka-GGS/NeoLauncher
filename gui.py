"""NeoLauncher desktop interface — Minecraft End theme (PyQt6)."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import time
import uuid
import zipfile
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests
from PIL import Image
from PyQt6.QtCore import (
    QObject,
    Qt,
    QThread,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)
from PyQt6.QtGui import QColor, QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import achievements as achievements_module
import audio_manager
import crash_analyzer
import instance_manager
import launcher_core
import mod_detail
import mod_manager
import modpack_manager
import paths
import skin_manager

APP_DIR = paths.app_dir()
CONFIG_FILE = paths.writable_dir() / "config.json"
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,16}$")
LOADERS = ("Vanilla", "Fabric", "Forge", "NeoForge", "Quilt")
MOD_LOADERS = ("Fabric", "Forge", "NeoForge", "Quilt")

END_BG = "#0a0a0a"
END_PANEL = "#161616"
END_PANEL_RAISED = "#111111"
END_BORDER = "#2a2a2a"
END_TEXT = "#d6d6d6"
END_MUTED = "#7a7a7a"
END_PORTAL = "#b30000"
END_PORTAL_GLOW = "#ff2a2a"
END_STONE = "#ffb000"
END_STONE_DIM = "#d89400"
END_CHORUS = "#00d4aa"
END_DANGER = "#ff2a2a"
END_DANGER_BG = "#240000"
END_DANGER_BG_HOVER = "#3d0000"
END_CONSOLE_BG = "#050505"
END_DISABLED_BG = "#111111"
END_DISABLED_FG = "#606060"
GITHUB_REPO = "Zheka-GGS/NeoLauncher"
GITHUB_API = f"https://api.github.com/repos/{GITHUB_REPO}"
CURRENT_VERSION = "2.0.0"
UPDATE_CHECK_INTERVAL = 600  # seconds between automatic update checks (10 minutes)

logger = logging.getLogger("gui")

JAVA_VERSIONS = [
    ("Java 8 (Legacy)", "8", "https://api.adoptium.net/v3/assets/latest/8/hotspot"),
    ("Java 17 (LTS)", "17", "https://api.adoptium.net/v3/assets/latest/17/hotspot"),
    ("Java 21 (LTS)", "21", "https://api.adoptium.net/v3/assets/latest/21/hotspot"),
]

JVM_PRESETS = {
    "Default": "",
    "Balanced": (
        "-XX:+UseG1GC -XX:MaxGCPauseMillis=150 -XX:G1NewSizePercent=25 "
        "-XX:G1MaxNewSizePercent=35 -XX:+PerfDisableSharedMem"
    ),
    "Aikar's Flags": (
        "-XX:+UseG1GC -XX:+ParallelRefProcEnabled -XX:MaxGCPauseMillis=200 "
        "-XX:+UnlockExperimentalVMOptions -XX:+DisableExplicitGC -XX:G1NewSizePercent=30 "
        "-XX:G1MaxNewSizePercent=40 -XX:G1HeapRegionSize=8M -XX:G1ReservePercent=20 "
        "-XX:G1HeapWastePercent=5 -XX:G1MixedGCCountTarget=4 -XX:InitiatingHeapOccupancyPercent=15 "
        "-XX:G1MixedGCLiveThresholdPercent=90 -XX:G1RSetUpdatingPauseTimePercent=5 "
        "-XX:SurvivorRatio=32 -XX:+PerfDisableSharedMem -XX:MaxTenuringThreshold=1"
    ),
    "Low-End PC": (
        "-XX:+UseG1GC -XX:MaxGCPauseMillis=100 -XX:G1NewSizePercent=15 "
        "-XX:G1MaxNewSizePercent=25 -XX:InitiatingHeapOccupancyPercent=10 "
        "-XX:+PerfDisableSharedMem -XX:MaxTenuringThreshold=1"
    ),
    "Generational ZGC": (
        "-XX:+UseZGC -XX:+ZGenerational -XX:+UnlockExperimentalVMOptions "
        "-XX:ZAllocationSpikeTolerance=2 -XX:SoftMaxHeapSize=2G"
    ),
}


ACHIEVEMENTS = achievements_module.ACHIEVEMENTS
TIER_COLORS = achievements_module.TIER_COLORS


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
            self._base_color = END_DANGER_BG
            self._hover_color = END_DANGER_BG_HOVER
            self._text_color = END_DANGER
        elif self.variant == "ghost":
            self._base_color = "transparent"
            self._hover_color = END_PANEL_RAISED
            self._text_color = END_TEXT
        elif self.variant == "stone":
            self._base_color = END_STONE
            self._hover_color = END_STONE_DIM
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
                background-color: {END_DISABLED_BG};
                color: {END_DISABLED_FG};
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
                border-radius: 2px;
            }}
            """
        )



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
            "danger": END_DANGER,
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
            f"background: transparent; color: {END_PORTAL}; border: none; font-size: 20px; font-weight: bold;"
        )

    def set_image(self, pixmap: QPixmap) -> None:
        self.setPixmap(
            pixmap.scaled(60, 60, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        )
        self.setText("")


class MinecraftLauncherApp(QMainWindow):
    signals_log = pyqtSignal(str)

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
            key: [] for key in ("home", "profiles", "skin", "mods", "packs", "java", "updates", "achievements", "settings")
        }
        self._current_thread = None
        self._current_worker = None
        self._task_watchdog = None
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
        self.achievements_engine = achievements_module.AchievementEngine(self.config_data, self._save_config)
        self.audio = audio_manager.AudioManager()
        self.audio.music_enabled = bool(self.config_data.get("background_music", True))
        self.audio.sfx_enabled = bool(self.config_data.get("easter_egg_sound", True))
        self._versions_fetch_pending = False
        self._mods_loaded = False
        self._packs_loaded = False
        self.pack_search_limit = 12
        self.pack_offset = 0
        self.pack_has_more = True
        self.pack_search_params = None
        self._pack_append_next = False
        self._mod_loading = False
        self._pack_loading = False
        self._mod_scroll_timer = None
        self._pack_scroll_timer = None
        self._mod_search_timer = None
        self._pack_search_timer = None
        self.mod_project_type = "mod"
        self.mod_source = "modrinth"
        self._icon_mem_cache = {}
        self._icon_inflight = set()
        self._storage_cache = {"value": None, "at": 0.0}
        self._installed_mods_profile = ""
        self._achievements_dirty = True
        self._last_page_switch = 0.0
        self._log_lines = deque(maxlen=500)
        self._versions_cache = {}
        self._build_shell()
        self._build_pages()
        self._show_page("home")
        self._update_skin_preview()
        # Stats: launches + daily activity (unlocks only via conditions)
        self._track("launches")
        self._track("touch_day")
        # Defer background data fetch until event loop is running so signals deliver properly
        QTimer.singleShot(0, self._refresh_launcher_data)
        QTimer.singleShot(100, self._check_for_updates_silent)
        QTimer.singleShot(600, self.audio.start_background)

        # Wire progress callback from worker threads to UI
        self.signals_log.connect(self._log)
        self.signals_progress.connect(self._on_progress)
        self.signals_versions.connect(self._apply_versions)
        self.signals_icon.connect(self._apply_icon)
        self.signals_storage.connect(self._apply_storage)
        self.signals_crash.connect(self._show_crash_hint)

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
        """Clean red-black neon surface with a restrained scanline texture."""
        self._bg_primary = QLabel(self)
        self._bg_primary.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._bg_primary.setScaledContents(False)
        self._bg_primary.setStyleSheet(
            f"QLabel {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1,"
            f" stop:0 #080808, stop:0.52 #0a0a0a, stop:1 #140000); border: none; }}"
        )
        self._bg_primary.lower()
        self._bg_primary.show()
        self._scale_primary_bg()

        # Minimal accent instead of a busy image overlay.
        self._bg_secondary = QLabel(self)
        self._bg_secondary.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._bg_secondary.setFixedSize(220, 2)
        self._bg_secondary.setStyleSheet(
            f"QLabel {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0,"
            f" stop:0 {END_PORTAL}, stop:0.75 {END_STONE}, stop:1 transparent); border: none; }}"
        )
        self._bg_secondary.lower()
        self._bg_secondary.show()
        self._position_secondary_bg()

    def _scale_primary_bg(self) -> None:
        if not hasattr(self, "_bg_primary"):
            return
        if getattr(self, "_bg_last_size", None) == self.size():
            return
        self._bg_last_size = self.size()
        self._bg_primary.resize(self.size())

    def _position_secondary_bg(self) -> None:
        if not hasattr(self, "_bg_secondary"):
            return
        if getattr(self, "_bg_last_size", None) != self.size():
            return
        margin = 30
        x = max(0, self.width() - self._bg_secondary.width() - margin)
        y = max(0, self.height() - margin)
        self._bg_secondary.move(x, y)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if getattr(self, "_bg_last_size", None) == self.size():
            return
        self._scale_primary_bg()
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
        if not isinstance(accounts, list):
            accounts = []
            self.config_data["accounts"] = accounts
        accounts = [account for account in accounts if isinstance(account, dict)]
        self.config_data["accounts"] = accounts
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
        java_path = str(self.config_data.get("java_path", "")).strip()
        if java_path and Path(java_path).suffix.lower() in {".msi", ".zip"}:
            self.config_data["java_path"] = ""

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

    def _track(self, key: str, amount: int = 1) -> None:
        """Update a stat and unlock any achievements whose conditions are now met."""
        if key == "touch_day":
            newly = self.achievements_engine.touch_day()
        else:
            newly = self.achievements_engine.track(key, amount)
        self._announce_unlocks(newly)

    def _track_max(self, key: str, value: int) -> None:
        newly = self.achievements_engine.set_max(key, value)
        self._announce_unlocks(newly)

    def _track_distinct(self, key: str, seen_key: str, value: str) -> None:
        newly = self.achievements_engine.track_distinct(key, seen_key, value)
        self._announce_unlocks(newly)

    def _announce_unlocks(self, newly: list[dict]) -> None:
        for ach in newly:
            self._log(f"Achievement unlocked: {ach['title']}")
        if newly:
            self._achievements_dirty = True
            if hasattr(self, "achievements_grid"):
                self._render_achievements()

    def _save_config(self) -> None:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = CONFIG_FILE.with_name(f".{CONFIG_FILE.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(self.config_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(CONFIG_FILE)
        except OSError as exc:
            self._log(f"Failed to save settings: {exc}")
            temporary.unlink(missing_ok=True)

    def _build_shell(self) -> None:
        central = QWidget()
        central.setStyleSheet("background: transparent;")
        central.setAutoFillBackground(False)
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Left sidebar (website-style navigation) ────────────────
        self.sidebar = QFrame()
        self.sidebar.setFixedWidth(220)
        self.sidebar.setStyleSheet(
            f"QFrame {{ background-color: #080808; border-right: 1px solid {END_BORDER}; }}"
        )
        side_layout = QVBoxLayout(self.sidebar)
        side_layout.setContentsMargins(12, 18, 12, 14)
        side_layout.setSpacing(6)

        logo_row = QFrame()
        logo_row.setStyleSheet("background: transparent;")
        lr_layout = QHBoxLayout(logo_row)
        lr_layout.setContentsMargins(4, 0, 4, 0)
        lr_layout.setSpacing(12)

        mark = QLabel("N")
        mark.setFixedSize(40, 40)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(
            f"color: {END_PORTAL_GLOW}; background-color: #1a0000; "
            f"border: 1px solid {END_PORTAL}; border-radius: 8px; "
            f"font-family: 'Oswald', 'Arial Narrow'; font-size: 24px; font-weight: 900;"
        )

        lr_layout.addWidget(mark)

        brand_col = QFrame()
        brand_col.show()
        brand_col.setStyleSheet("background: transparent;")
        bc_layout = QVBoxLayout(brand_col)
        bc_layout.setContentsMargins(0, 0, 0, 0)
        bc_layout.setSpacing(1)

        lb1 = QLabel("NeoLauncher")
        lb1.setStyleSheet(f"color: {END_TEXT}; font-size: 16px; font-weight: 800; background: transparent;")
        lb2 = QLabel("MINECRAFT LAUNCHER")
        lb2.setStyleSheet(f"color: {END_PORTAL}; font-size: 8px; font-weight: bold; letter-spacing: 2px; background: transparent;")

        bc_layout.addWidget(lb1)
        bc_layout.addWidget(lb2)
        lr_layout.addWidget(brand_col, stretch=1)
        side_layout.addWidget(logo_row)
        side_layout.addSpacing(18)

        nav_title = EndLabel("MENU", kind="muted")
        nav_title.show()
        nav_title.setStyleSheet("font-size: 9px; font-weight: 800; letter-spacing: 1.6px; background: transparent;")
        side_layout.addWidget(nav_title)
        side_layout.addSpacing(4)

        self.side_nav_buttons = QFrame()
        self.side_nav_buttons.setStyleSheet("background: transparent;")
        self.side_nav_buttons_layout = QVBoxLayout(self.side_nav_buttons)
        self.side_nav_buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.side_nav_buttons_layout.setSpacing(6)
        side_layout.addWidget(self.side_nav_buttons)

        side_layout.addStretch(1)

        # ── Account card at the bottom of the sidebar ──────────────
        self.sidebar_account = EndPanel(raised=False)
        acc_layout = QVBoxLayout(self.sidebar_account)
        acc_layout.setContentsMargins(6, 6, 6, 6)
        acc_layout.setSpacing(4)

        acc_head_row = QFrame()
        acc_head_row.setStyleSheet("background: transparent;")
        ah_layout = QHBoxLayout(acc_head_row)
        ah_layout.setContentsMargins(0, 0, 0, 0)
        ah_layout.setSpacing(10)

        self.sidebar_head = SkinImageLabel("N")
        self.sidebar_head.setFixedSize(40, 40)
        self.sidebar_head.setStyleSheet("background: transparent; border: none;")
        ah_layout.addWidget(self.sidebar_head)

        acc_name_col = QFrame()
        acc_name_col.show()
        acc_name_col.setStyleSheet("background: transparent;")
        an_layout = QVBoxLayout(acc_name_col)
        an_layout.setContentsMargins(0, 0, 0, 0)
        an_layout.setSpacing(1)

        self.sidebar_user = EndLabel(str(self.config_data.get("username", "Player")), kind="text")
        self.sidebar_user.setStyleSheet("font-size: 13px; font-weight: 800; background: transparent;")
        an_layout.addWidget(self.sidebar_user)
        acc_role = EndLabel("Offline account", kind="muted")
        acc_role.setStyleSheet("font-size: 10px; background: transparent;")
        an_layout.addWidget(acc_role)
        ah_layout.addWidget(acc_name_col, stretch=1)
        acc_layout.addWidget(acc_head_row)
        side_layout.addWidget(self.sidebar_account)

        root.addWidget(self.sidebar)

        # ── Main column ────────────────────────────────────────────
        main_col = QFrame()
        main_col.setStyleSheet(f"background-color: {END_BG};")
        main_layout = QVBoxLayout(main_col)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ── Top header bar (breadcrumb + status) ───────────────────
        self.header = QFrame()
        self.header.setFixedHeight(64)
        self.header.setStyleSheet(
            f"QFrame {{ background-color: #000000; border-bottom: 2px solid {END_PORTAL}; }}"
        )
        hlayout = QHBoxLayout(self.header)
        hlayout.setContentsMargins(28, 0, 28, 0)
        hlayout.setSpacing(12)

        crumb = EndLabel("NeoLauncher", kind="muted")
        crumb.setStyleSheet("font-size: 12px; background: transparent;")
        hlayout.addWidget(crumb)
        slash = EndLabel("/", kind="muted")
        slash.setStyleSheet("font-size: 12px; background: transparent;")
        hlayout.addWidget(slash)
        self.page_title = EndLabel("Home", kind="text")
        self.page_title.setStyleSheet("font-size: 16px; font-weight: 800; background: transparent;")
        hlayout.addWidget(self.page_title)
        hlayout.addStretch(1)

        self.status_pill = QLabel("●  CONNECTING…")
        self.status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_pill.setStyleSheet(
            f"color: {END_PORTAL}; background-color: {END_PANEL_RAISED}; border-radius: 8px; "
            f"padding: 6px 16px; font-size: 11px; font-weight: bold; border: 1px solid {END_PORTAL};"
        )
        hlayout.addWidget(self.status_pill, alignment=Qt.AlignmentFlag.AlignVCenter)
        main_layout.addWidget(self.header)

        self.global_progress = QProgressBar()
        self.global_progress.setFixedHeight(4)
        self.global_progress.setTextVisible(False)
        self.global_progress.setStyleSheet(
            f"QProgressBar {{ background-color: {END_PANEL_RAISED}; border-radius: 2px; height: 4px; }} "
            f"QProgressBar::chunk {{ background: {END_PORTAL}; border-radius: 2px; }}"
        )
        self.global_progress.setValue(0)
        main_layout.addWidget(self.global_progress)

        self.view_container = QFrame()
        self.view_container.setStyleSheet(f"background-color: {END_BG};")
        view_layout = QVBoxLayout(self.view_container)
        view_layout.setContentsMargins(0, 0, 0, 0)
        view_layout.setSpacing(0)

        self.page_stack = QStackedWidget()
        self.page_stack.setStyleSheet(f"background-color: {END_BG};")
        view_layout.addWidget(self.page_stack)
        main_layout.addWidget(self.view_container, stretch=1)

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
            f"background-color: {END_CONSOLE_BG}; color: {END_MUTED}; border-radius: 6px; padding: 10px; "
            f"font-size: 11px; font-family: 'Consolas', 'Monospace'; border: 1px solid {END_BORDER};"
        )
        self.log_box.setWordWrap(True)
        self.log_box.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.log_box.setMinimumHeight(100)
        self.console_open = False
        self.log_box.hide()
        console_layout.addWidget(self.log_box)
        main_layout.addWidget(self.console_frame)

        root.addWidget(main_col, stretch=1)

        self._create_nav()

    def _create_nav(self) -> None:
        items = [
            ("home", "Home", "home"),
            ("profiles", "Character & Profiles", "profiles"),
            ("mods", "Mods", "mods"),
            ("packs", "Modpacks", "packs"),
            ("java", "Java", "java"),
            ("updates", "Updates", "updates"),
            ("achievements", "Achievements", "Book"),
            ("settings", "Settings", "Command_Block_Minecart"),
        ]
        for key, title, icon_name in items:
            btn_widget = QFrame()
            btn_widget.setFixedHeight(44)
            btn_widget.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_widget.setProperty("navKey", key)
            btn_widget.mousePressEvent = lambda event, page=key: self._show_page(page)
            btn_widget.setStyleSheet(
                "QFrame { background-color: transparent; border: none;"
                " border-left: 3px solid transparent; border-radius: 2px; }"
            )

            b_layout = QHBoxLayout(btn_widget)
            b_layout.setContentsMargins(12, 6, 12, 6)
            b_layout.setSpacing(12)

            ico = QLabel()
            ico.setPixmap(self._load_icon(icon_name, 20))
            ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ico.setFixedSize(20, 20)
            b_layout.addWidget(ico)

            lbl = EndLabel(title, kind="muted")
            lbl.show()
            lbl.setStyleSheet("font-size: 13px; font-weight: bold; background: transparent;")
            b_layout.addWidget(lbl)
            b_layout.addStretch(1)

            self.side_nav_buttons_layout.addWidget(btn_widget)
            self.nav_buttons[key].append(btn_widget)
        self.side_nav_buttons_layout.addStretch(1)

    def _build_pages(self) -> None:
        self.pages = {}
        for key in ("home", "profiles", "skin", "mods", "packs", "java", "updates", "achievements", "settings"):
            page = QWidget()
            page.setStyleSheet(f"background-color: {END_BG};")
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(0)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.viewport().setStyleSheet("background: transparent;")
            scroll.setStyleSheet(
                f"QScrollArea {{ border: none; background: transparent; }} "
                f"QScrollBar:vertical {{ background: {END_PANEL}; width: 12px; border-radius: 6px; }} "
                f"QScrollBar::handle:vertical {{ background: {END_PANEL_RAISED}; border-radius: 6px; min-height: 44px; }} "
                f"QScrollBar::handle:vertical:hover {{ background: {END_PORTAL}; }} "
                f"QScrollBar:horizontal {{ background: {END_PANEL}; height: 12px; border-radius: 6px; }} "
                f"QScrollBar::handle:horizontal {{ background: {END_PANEL_RAISED}; border-radius: 6px; min-width: 44px; }} "
                f"QScrollBar::handle:horizontal:hover {{ background: {END_PORTAL}; }} "
                f"QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }} "
                f"QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}"
            )

            content = QWidget()
            content.setStyleSheet(f"background-color: {END_BG};")
            content_layout = QVBoxLayout(content)
            content_layout.setContentsMargins(36, 30, 36, 30)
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
        self._build_skin(self._skin_content_layout)
        self._build_mods(self._mods_content_layout)
        self._build_packs(self._packs_content_layout)
        self._build_java(self._java_content_layout)
        self._build_updates(self._updates_content_layout)
        self._build_achievements(self._achievements_content_layout)
        self._build_settings(self._settings_content_layout)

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
        s_layout.setSpacing(6)

        if title:
            title_row = QFrame()
            title_row.setStyleSheet("background: transparent;")
            tr = QHBoxLayout(title_row)
            tr.setContentsMargins(0, 0, 0, 0)
            tr.setSpacing(10)

            accent = QFrame()
            accent.setFixedSize(4, 18)
            accent.setStyleSheet(
                f"background-color: {END_PORTAL};"
                f" border-radius: 2px;"
            )
            tr.addWidget(accent)

            lt = EndLabel(title, kind="text")
            lt.setStyleSheet("font-size: 18px; font-weight: 800; background: transparent;")
            tr.addWidget(lt)
            tr.addStretch(1)
            s_layout.addWidget(title_row)
        if subtitle:
            ls = EndLabel(subtitle, kind="muted")
            ls.setStyleSheet("font-size: 12px; background: transparent;")
            ls.setWordWrap(True)
            s_layout.addWidget(ls)

        layout.addWidget(section)
        layout.addSpacing(14)
        return section

    def _depth_card(self, widget: QFrame) -> QFrame:
        wrapper = QFrame()
        wrapper.setStyleSheet(
            f"""
            QFrame {{
                background-color: {END_PANEL};
                border: 1px solid {END_BORDER};
                border-radius: 8px;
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
        card.setStyleSheet(
            f"QFrame {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER}; "
            f"border-top: 2px solid {END_STONE}; border-radius: 2px; }}"
        )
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
        card.setFixedHeight(216)
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.setStyleSheet(
            f"""
            QFrame {{
                background-color: {END_PANEL_RAISED};
                border-radius: 8px;
                border: 1px solid {END_BORDER};
            }}
            QFrame:hover {{
                border: 1px solid {END_PORTAL};
                background-color: {END_PANEL_RAISED};
            }}
            """
        )
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(8)

        project_id = str(hit.get("project_id", hit.get("slug", "")))
        title_text = str(hit.get("title", "Unknown Mod"))
        icon_url = hit.get("icon_url", "")

        # ── Header: icon + title + author ──────────────────────────
        head = QFrame()
        head.setStyleSheet("background: transparent;")
        h_layout = QHBoxLayout(head)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(12)

        icon_label = QLabel()
        icon_label.setFixedSize(56, 56)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setStyleSheet(
            f"QLabel {{ background-color: {END_PANEL}; border-radius: 8px; border: 1px solid {END_BORDER}; }}"
        )
        if icon_url:
            self._queue_icon("mod", project_id, icon_url)
            self.image_widgets[("mod", project_id)] = icon_label
        else:
            icon_label.setText(title_text[:1].upper() or "?")
            icon_label.setStyleSheet(
                f"QLabel {{ background-color: {END_PANEL}; color: {END_PORTAL}; border-radius: 8px;"
                f" border: 1px solid {END_BORDER}; font-size: 24px; font-weight: 800; }}"
            )
        h_layout.addWidget(icon_label)

        head_col = QFrame()
        head_col.setStyleSheet("background: transparent;")
        hc = QVBoxLayout(head_col)
        hc.setContentsMargins(0, 0, 0, 0)
        hc.setSpacing(2)
        title = EndLabel(title_text, kind="text")
        title.setStyleSheet("font-size: 14px; font-weight: 800; background: transparent;")
        title.setWordWrap(True)
        hc.addWidget(title)
        author = EndLabel(str(hit.get("author", "Unknown")), kind="muted")
        author.setStyleSheet("font-size: 10px; background: transparent;")
        hc.addWidget(author)
        hc.addStretch(1)
        h_layout.addWidget(head_col, stretch=1)
        c_layout.addWidget(head)

        # ── Description ────────────────────────────────────────────
        desc_text = str(hit.get("description", ""))
        desc = EndLabel(desc_text[:120] + ("…" if len(desc_text) > 120 else ""), kind="muted")
        desc.setStyleSheet("font-size: 11px; background: transparent;")
        desc.setWordWrap(True)
        c_layout.addWidget(desc)

        c_layout.addStretch(1)

        # ── Footer: downloads + install ────────────────────────────
        footer = QFrame()
        footer.setStyleSheet("background: transparent;")
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(0, 0, 0, 0)
        f_layout.setSpacing(8)

        downloads = EndLabel(f"⬇ {int(hit.get('downloads', 0)):,}", kind="muted")
        downloads.setStyleSheet("font-size: 10px; background: transparent;")
        f_layout.addWidget(downloads)
        f_layout.addStretch(1)

        if installed:
            action_btn = EndButton("Installed", variant="ghost")
            action_btn.setEnabled(False)
        elif compatible:
            action_btn = EndButton("Install", variant="primary")
            if on_install:
                action_btn.clicked.connect(lambda checked=False: on_install(hit))
        else:
            action_btn = EndButton("N/A", variant="ghost")
            action_btn.setEnabled(False)
        action_btn.setFixedHeight(30)
        f_layout.addWidget(action_btn)
        c_layout.addWidget(footer)

        card.mousePressEvent = lambda event: self._open_mod_detail(hit, version, loader)
        return card

    def _pack_card(self, hit: dict, on_install=None) -> QFrame:
        card = EndPanel(raised=True)
        card.setFixedHeight(216)
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.setStyleSheet(
            f"""
            QFrame {{
                background-color: {END_PANEL_RAISED};
                border-radius: 8px;
                border: 1px solid {END_BORDER};
            }}
            QFrame:hover {{
                border: 1px solid {END_PORTAL};
                background-color: {END_PANEL_RAISED};
            }}
            """
        )
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(8)

        project_id = str(hit.get("project_id", hit.get("slug", "")))
        title_text = str(hit.get("title", hit.get("slug", "Unknown Pack")))
        icon_url = hit.get("icon_url", "")

        # ── Header: icon + title + author ──────────────────────────
        head = QFrame()
        head.setStyleSheet("background: transparent;")
        h_layout = QHBoxLayout(head)
        h_layout.setContentsMargins(0, 0, 0, 0)
        h_layout.setSpacing(12)

        icon_label = QLabel()
        icon_label.setFixedSize(56, 56)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setStyleSheet(
            f"QLabel {{ background-color: {END_PANEL}; border-radius: 8px; border: 1px solid {END_BORDER}; }}"
        )
        if icon_url:
            self._queue_icon("pack", project_id, icon_url)
            self.image_widgets[("pack", project_id)] = icon_label
        else:
            icon_label.setText(title_text[:1].upper() or "?")
            icon_label.setStyleSheet(
                f"QLabel {{ background-color: {END_PANEL}; color: {END_PORTAL}; border-radius: 8px;"
                f" border: 1px solid {END_BORDER}; font-size: 24px; font-weight: 800; }}"
            )
        h_layout.addWidget(icon_label)

        head_col = QFrame()
        head_col.setStyleSheet("background: transparent;")
        hc = QVBoxLayout(head_col)
        hc.setContentsMargins(0, 0, 0, 0)
        hc.setSpacing(2)
        title = EndLabel(title_text, kind="text")
        title.setStyleSheet("font-size: 14px; font-weight: 800; background: transparent;")
        title.setWordWrap(True)
        hc.addWidget(title)
        author = EndLabel(str(hit.get("author", "Unknown")), kind="muted")
        author.setStyleSheet("font-size: 10px; background: transparent;")
        hc.addWidget(author)
        hc.addStretch(1)
        h_layout.addWidget(head_col, stretch=1)
        c_layout.addWidget(head)

        # ── Description ────────────────────────────────────────────
        desc_text = str(hit.get("description", ""))
        desc = EndLabel(desc_text[:120] + ("…" if len(desc_text) > 120 else ""), kind="muted")
        desc.setStyleSheet("font-size: 11px; background: transparent;")
        desc.setWordWrap(True)
        c_layout.addWidget(desc)

        c_layout.addStretch(1)

        # ── Footer: downloads + install ────────────────────────────
        footer = QFrame()
        footer.setStyleSheet("background: transparent;")
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(0, 0, 0, 0)
        f_layout.setSpacing(8)

        downloads = EndLabel(f"⬇ {int(hit.get('downloads', 0)):,}", kind="muted")
        downloads.setStyleSheet("font-size: 10px; background: transparent;")
        f_layout.addWidget(downloads)
        f_layout.addStretch(1)

        action_btn = EndButton("Install Pack", variant="primary")
        if on_install:
            action_btn.clicked.connect(lambda checked=False: on_install(hit))
        action_btn.setFixedHeight(30)
        f_layout.addWidget(action_btn)
        c_layout.addWidget(footer)

        card.mousePressEvent = lambda event: self._open_pack_detail(hit)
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

    def _quick_action_card(self, parent_layout, title: str, desc: str, icon_name: str, page: str) -> None:
        card = EndPanel(raised=False)
        card.setFixedHeight(96)
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.setStyleSheet(
            f"""
            QFrame {{
                background-color: {END_PANEL};
                border: 1px solid {END_BORDER};
                border-radius: 8px;
            }}
            QFrame:hover {{
                border: 1px solid {END_PORTAL};
                background-color: {END_PANEL_RAISED};
            }}
            """
        )
        c_layout = QHBoxLayout(card)
        c_layout.setContentsMargins(16, 12, 16, 12)
        c_layout.setSpacing(12)

        ico = QLabel()
        ico.setPixmap(self._load_icon(icon_name, 28))
        ico.setFixedSize(28, 28)
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_layout.addWidget(ico)

        col = QFrame()
        col.setStyleSheet("background: transparent;")
        col_l = QVBoxLayout(col)
        col_l.setContentsMargins(0, 0, 0, 0)
        col_l.setSpacing(2)
        t = EndLabel(title, kind="text")
        t.setStyleSheet("font-size: 14px; font-weight: 800; background: transparent;")
        col_l.addWidget(t)
        d = EndLabel(desc, kind="muted")
        d.setStyleSheet("font-size: 11px; background: transparent;")
        d.setWordWrap(True)
        col_l.addWidget(d)
        c_layout.addWidget(col, stretch=1)

        card.mousePressEvent = lambda event, p=page: self._show_page(p)
        parent_layout.addWidget(card)

    def _build_home(self, layout) -> None:
        # ── Hero section ──────────────────────────────────────────
        hero = QFrame()
        hero.setStyleSheet(
            f"""
            QFrame {{
                background-color: {END_PANEL_RAISED};
                border: 1px solid {END_BORDER};
                border-top: 3px solid {END_PORTAL};
                border-radius: 2px;
            }}
            """
        )
        hero.setFixedHeight(280)
        h_layout = QVBoxLayout(hero)
        h_layout.setContentsMargins(40, 30, 40, 30)
        h_layout.setSpacing(12)

        # Eyebrow
        eyebrow = EndLabel("NeoLauncher · Minecraft Launcher", kind="portal")
        eyebrow.show()
        eyebrow.setStyleSheet(
            f"font-family: 'Share Tech Mono', 'Courier New'; font-size: 10px; "
            f"color: {END_STONE}; font-weight: bold; letter-spacing: 3px; background: transparent;"
        )
        h_layout.addWidget(eyebrow)

        # Headline
        headline = EndLabel("Your World. Your Rules.", kind="text")
        headline.setStyleSheet(
            f"font-family: 'Oswald', 'Arial Narrow'; font-size: 38px; "
            f"font-weight: 900; letter-spacing: 2px; background: transparent; color: #ffffff;"
        )
        headline.setWordWrap(True)
        h_layout.addWidget(headline)

        # Subheadline
        sub = EndLabel(
            "MINECRAFT // INSTANCES // MODS // MODPACKS",
            kind="text",
        )
        sub.show()
        sub.setStyleSheet(
            f"font-family: 'Share Tech Mono', 'Courier New'; font-size: 12px; "
            f"letter-spacing: 2px; background: transparent; color: {END_MUTED};"
        )
        sub.setWordWrap(True)
        h_layout.addWidget(sub)
        h_layout.addSpacing(16)

        # CTA buttons
        cta_row = QFrame()
        cta_row.setStyleSheet("background: transparent;")
        cta_layout = QHBoxLayout(cta_row)
        cta_layout.setContentsMargins(0, 0, 0, 0)
        cta_layout.setSpacing(12)

        self.home_profile_btn = EndButton("Select Instance", variant="secondary")
        self.home_profile_btn.setFixedHeight(56)
        self.home_profile_btn.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER}; border-radius: 2px; "
            f"color: {END_TEXT}; font-size: 14px; font-weight: bold; text-align: left; padding-left: 18px; }}"
            f"QPushButton:hover {{ border-color: {END_STONE}; background-color: {END_PANEL_RAISED}; }}"
        )
        self.home_profile_btn.clicked.connect(self._open_profile_menu)
        cta_layout.addWidget(self.home_profile_btn)

        self.play_button = EndButton("▶  PLAY", variant="primary")
        self.play_button.setFixedSize(260, 56)
        self.play_button.setStyleSheet(
            f"QPushButton {{ background-color: {END_PORTAL}; color: #ffffff; border: 1px solid {END_PORTAL_GLOW}; "
            f"border-radius: 2px; font-family: 'Oswald', 'Arial Narrow'; font-size: 18px; "
            f"letter-spacing: 3px; font-weight: 900; }}"
            f"QPushButton:hover {{ background-color: {END_PORTAL_GLOW}; }}"
        )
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
        card.setStyleSheet(
            f"QFrame {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER}; "
            f"border-top: 2px solid {END_PORTAL}; border-radius: 2px; }}"
        )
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
            f"QLabel {{ background-color: #1a0000; border-radius: 2px; "
            f"border: 1px solid {END_BORDER}; }}"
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
        card.setStyleSheet(
            f"QFrame {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER}; "
            f"border-left: 2px solid {END_STONE}; border-radius: 2px; }}"
        )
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
            f"QLabel {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; border: none; }}"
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
        self._add_heading(
            layout,
            "Character & Profiles",
            "Configure your player identity and manage isolated Minecraft instances.",
        )

        character_card = EndPanel(raised=True)
        character_layout = QHBoxLayout(character_card)
        character_layout.setContentsMargins(24, 20, 24, 20)
        character_layout.setSpacing(24)

        identity = QFrame()
        identity.setStyleSheet("background: transparent;")
        identity_layout = QVBoxLayout(identity)
        identity_layout.setContentsMargins(0, 0, 0, 0)
        identity_layout.setSpacing(10)

        identity_title = EndLabel("Offline Character", kind="text")
        identity_title.setStyleSheet("font-size: 18px; font-weight: 800; background: transparent;")
        identity_layout.addWidget(identity_title)

        username_label = EndLabel("Player name", kind="muted")
        username_label.setStyleSheet("font-size: 11px; font-weight: 700; background: transparent;")
        identity_layout.addWidget(username_label)

        self.profile_username_input = QLineEdit(str(self.config_data.get("username", "Player")))
        self.profile_username_input.setFixedHeight(44)
        self.profile_username_input.setMaxLength(16)
        self.profile_username_input.setStyleSheet(
            f"QLineEdit {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER};"
            f" border-radius: 8px; padding: 8px 12px; color: {END_TEXT}; font-size: 14px; }}"
        )
        identity_layout.addWidget(self.profile_username_input)

        identity_actions = QFrame()
        identity_actions.setStyleSheet("background: transparent;")
        ia_layout = QHBoxLayout(identity_actions)
        ia_layout.setContentsMargins(0, 0, 0, 0)
        ia_layout.setSpacing(8)

        save_username = EndButton("Save Name", variant="secondary")
        save_username.setFixedHeight(36)
        save_username.clicked.connect(self._save_profile_username)
        ia_layout.addWidget(save_username)

        model_btn = EndButton(str(self.config_data.get("skin_model", "Classic")), variant="ghost")
        model_btn.setFixedHeight(36)
        model_btn.clicked.connect(self._skin_model_toggle)
        self.profile_skin_model_btn = model_btn
        ia_layout.addWidget(model_btn)
        ia_layout.addStretch(1)
        identity_layout.addWidget(identity_actions)

        hint = EndLabel(
            "3–16 Latin letters, digits or _. Skin settings are stored for this local profile.",
            kind="muted",
        )
        hint.setWordWrap(True)
        identity_layout.addWidget(hint)

        character_layout.addWidget(identity, stretch=2)

        character_preview = QFrame()
        character_preview.setStyleSheet("background: transparent;")
        cp_layout = QVBoxLayout(character_preview)
        cp_layout.setContentsMargins(0, 0, 0, 0)
        cp_layout.setSpacing(8)

        self.profile_skin_head = SkinImageLabel("N")
        self.profile_skin_head.setFixedSize(112, 112)
        self.profile_skin_head.setStyleSheet("background: transparent; border: none;")
        cp_layout.addWidget(self.profile_skin_head, alignment=Qt.AlignmentFlag.AlignCenter)

        skin_actions = QFrame()
        skin_actions.setStyleSheet("background: transparent;")
        sa_layout = QHBoxLayout(skin_actions)
        sa_layout.setContentsMargins(0, 0, 0, 0)
        sa_layout.setSpacing(8)
        choose = EndButton("Choose PNG", variant="secondary")
        choose.setFixedHeight(36)
        choose.clicked.connect(self._select_skin)
        sa_layout.addWidget(choose)
        apply = EndButton("Apply Skin", variant="primary")
        apply.setFixedHeight(36)
        apply.clicked.connect(self._configure_skin)
        sa_layout.addWidget(apply)
        cp_layout.addWidget(skin_actions)

        character_layout.addWidget(character_preview, stretch=3)
        layout.addWidget(character_card)
        layout.addSpacing(20)

        self._add_section(layout, "Profiles & Instances", "Create, select and maintain isolated game profiles.")


        # ── Create Instance Card ─────────────────────────────────────
        create_card = EndPanel(raised=True)
        create_card.setStyleSheet(
            f"""
            QFrame {{
                background-color: {END_PANEL_RAISED};
                border-radius: 8px;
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
            f"QLabel {{ background-color: {END_PANEL}; border-radius: 8px; border: none; }}"
        )
        cf_h_layout.addWidget(cf_icon)

        cf_title_col = QFrame()
        cf_title_col.setStyleSheet("background: transparent;")
        cf_t_layout = QVBoxLayout(cf_title_col)
        cf_t_layout.setContentsMargins(0, 0, 0, 0)
        cf_t_layout.setSpacing(4)

        cf_title = EndLabel("Create New Instance", kind="text")
        cf_title.setStyleSheet(f"font-size: 20px; font-weight: 800; background: transparent; color: {END_TEXT};")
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
            f"border-radius: 8px; padding: 12px 20px; color: {END_TEXT}; font-size: 15px; }}"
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
            f"QPushButton {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER}; border-radius: 8px; "
            f"text-align: left; padding-left: 18px; font-size: 14px; font-weight: bold; }}"
            f"QPushButton:hover {{ border-color: {END_PORTAL}; background-color: {END_PANEL_RAISED}; }}"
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

        self.version_type_menu = EndButton("Release", variant="primary")
        self.version_type_menu.setFixedSize(160, 52)
        self.version_type_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PORTAL}; border: 1px solid {END_PORTAL_GLOW}; border-radius: 8px; "
            f"color: {END_TEXT}; text-align: center; font-size: 15px; font-weight: bold; }}"
            f"QPushButton:hover {{ background-color: {END_PORTAL_GLOW}; }}"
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
            f"QPushButton {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER}; border-radius: 8px; "
            f"text-align: left; padding-left: 18px; font-size: 14px; font-weight: bold; }}"
            f"QPushButton:hover {{ border-color: {END_PORTAL}; background-color: {END_PANEL_RAISED}; }}"
        )
        self.loader_menu.clicked.connect(self._open_loader_menu)
        l_lay.addWidget(self.loader_menu)

        r2_layout.addWidget(l_col, stretch=1)

        cf_layout.addWidget(row2)
        cf_layout.addSpacing(14)

        self.optimize_checkbox = QCheckBox("Add optimization (Sodium + Lithium / OptiFine)")
        self.optimize_checkbox.setStyleSheet(
            f"QCheckBox {{ color: {END_TEXT}; font-size: 13px; background: transparent; }}"
        )
        cf_layout.addWidget(self.optimize_checkbox)
        cf_layout.addSpacing(12)

        self.install_profile_button = EndButton("Download & Install Instance", variant="primary")
        self.install_profile_button.setFixedHeight(56)
        self.install_profile_button.clicked.connect(self._install_profile)
        cf_layout.addWidget(self.install_profile_button)

        self.install_progress = QProgressBar()
        self.install_progress.setFixedHeight(8)
        self.install_progress.setTextVisible(False)
        self.install_progress.setStyleSheet(
            f"QProgressBar {{ background-color: {END_PANEL}; border-radius: 4px; height: 8px; }} "
            f"QProgressBar::chunk {{ background: {END_PORTAL}; border-radius: 4px; }}"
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

        filter_row = QFrame()
        filter_row.setStyleSheet("background: transparent;")
        fl_layout = QHBoxLayout(filter_row)
        fl_layout.setContentsMargins(0, 0, 0, 0)
        fl_layout.setSpacing(8)

        fl_label = EndLabel("Filter", kind="muted")
        fl_label.setStyleSheet("font-size: 11px; font-weight: bold; background: transparent;")
        fl_layout.addWidget(fl_label)
        fl_layout.addSpacing(8)

        self.profile_filters = {}
        for f_name in ["All", "Vanilla", "Fabric", "Forge", "NeoForge", "Quilt", "Modpacks"]:
            chip = EndButton(f_name, variant="secondary" if f_name == "All" else "ghost")
            chip.setFixedHeight(30)
            chip.clicked.connect(lambda checked, f=f_name: self._set_profile_filter(f))
            fl_layout.addWidget(chip)
            self.profile_filters[f_name] = chip
        fl_layout.addStretch(1)
        pl_layout.addWidget(filter_row)

        self.profiles_grid = QFrame()
        self.profiles_grid.setStyleSheet("background: transparent;")
        self.profiles_grid_layout = QGridLayout(self.profiles_grid)
        self.profiles_grid_layout.setContentsMargins(0, 0, 0, 0)
        self.profiles_grid_layout.setHorizontalSpacing(20)
        self.profiles_grid_layout.setVerticalSpacing(20)
        for i in range(3):
            self.profiles_grid_layout.setColumnStretch(i, 1)
        pl_layout.addWidget(self.profiles_grid)
        self._profiles_grid_parent_layout = pl_layout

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

        # ── Quick actions (website-style shortcuts) ────────────────
        self._add_section(layout, "Quick Actions", "Jump to any section in one click.")
        quick_row = QFrame()
        quick_row.setStyleSheet("background: transparent;")
        q_layout = QHBoxLayout(quick_row)
        q_layout.setContentsMargins(0, 0, 0, 0)
        q_layout.setSpacing(14)

        self._quick_action_card(q_layout, "Mods", "Search and install mods", "mods", "mods")
        self._quick_action_card(q_layout, "Modpacks", "Ready-made .mrpack packs", "packs", "packs")
        self._quick_action_card(q_layout, "Java", "Runtime download", "java", "java")
        self._quick_action_card(q_layout, "Achievements", "Your progress and rewards", "Book", "achievements")
        layout.addWidget(quick_row)
        layout.addSpacing(24)

        layout.addWidget(self.profile_list)
        layout.addStretch(1)

    def _build_skin(self, layout) -> None:
        self._add_section(layout, "Skin", "Choose and apply a player skin with 3D preview.")
        self._build_skin_panel(layout)

        # ── 3D skin preview ─────────────────────────────────────────
        self._add_section(layout, "3D Preview", "Isometric preview of the selected skin.")
        preview_panel = EndPanel(raised=True)
        pp = QVBoxLayout(preview_panel)
        pp.setContentsMargins(24, 20, 24, 20)
        pp.setSpacing(12)
        self.skin_3d_label = SkinImageLabel("No skin")
        self.skin_3d_label.setFixedSize(256, 256)
        self.skin_3d_label.setStyleSheet("background: transparent; border: none;")
        pp.addWidget(self.skin_3d_label, alignment=Qt.AlignmentFlag.AlignCenter)
        self.skin_3d_caption = EndLabel("Select a skin to see the 3D preview.", kind="muted")
        self.skin_3d_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pp.addWidget(self.skin_3d_caption)
        layout.addWidget(preview_panel)
        layout.addStretch(1)

    def _build_skin_panel(self, layout) -> None:
        panel = EndPanel(raised=True)
        p_layout = QVBoxLayout(panel)
        p_layout.setContentsMargins(24, 20, 24, 20)
        p_layout.setSpacing(14)

        title = EndLabel("Player Skin", kind="text")
        title.setStyleSheet("font-size: 18px; font-weight: 800; background: transparent;")
        p_layout.addWidget(title)

        # ── Skin preview row: head + texture + caption ──────────────
        skin_row = QFrame()
        skin_row.setStyleSheet("background: transparent;")
        sr_layout = QHBoxLayout(skin_row)
        sr_layout.setContentsMargins(0, 0, 0, 0)
        sr_layout.setSpacing(18)

        self.skin_head_label = SkinImageLabel("N")
        self.skin_head_label.setFixedSize(72, 72)
        self.skin_head_label.setStyleSheet("background: transparent; border: none;")
        sr_layout.addWidget(self.skin_head_label)

        self.skin_texture_label = SkinImageLabel("PNG\n64 × 64")
        self.skin_texture_label.setFixedSize(116, 116)
        self.skin_texture_label.setStyleSheet("background: transparent; border: none;")
        sr_layout.addWidget(self.skin_texture_label)

        info_col = QFrame()
        info_col.setStyleSheet("background: transparent;")
        ic_layout = QVBoxLayout(info_col)
        ic_layout.setContentsMargins(0, 0, 0, 0)
        ic_layout.setSpacing(6)

        self.skin_caption = EndLabel("Choose a local skin", kind="muted")
        self.skin_caption.setStyleSheet("font-size: 13px; font-weight: bold; background: transparent;")
        self.skin_caption.setWordWrap(True)
        ic_layout.addWidget(self.skin_caption)

        model_row = QFrame()
        model_row.setStyleSheet("background: transparent;")
        mr_layout = QHBoxLayout(model_row)
        mr_layout.setContentsMargins(0, 0, 0, 0)
        mr_layout.setSpacing(8)
        mr_lbl = EndLabel("Model", kind="muted")
        mr_lbl.setStyleSheet("font-size: 11px; background: transparent;")
        mr_layout.addWidget(mr_lbl)
        self.skin_model_btn = EndButton(str(self.config_data.get("skin_model", "Classic")), variant="secondary")
        self.skin_model_btn.setFixedHeight(30)
        self.skin_model_btn.clicked.connect(self._skin_model_toggle)
        mr_layout.addWidget(self.skin_model_btn)
        mr_layout.addStretch(1)
        ic_layout.addWidget(model_row)

        skin_btns = QFrame()
        skin_btns.setStyleSheet("background: transparent;")
        sb_layout = QHBoxLayout(skin_btns)
        sb_layout.setContentsMargins(0, 0, 0, 0)
        sb_layout.setSpacing(8)
        choose_skin_btn = EndButton("Choose PNG", variant="secondary")
        choose_skin_btn.setFixedHeight(34)
        choose_skin_btn.clicked.connect(self._select_skin)
        sb_layout.addWidget(choose_skin_btn)
        apply_skin_btn = EndButton("Apply Skin", variant="primary")
        apply_skin_btn.setFixedHeight(34)
        apply_skin_btn.clicked.connect(self._configure_skin)
        sb_layout.addWidget(apply_skin_btn)
        ic_layout.addWidget(skin_btns)
        ic_layout.addStretch(1)

        sr_layout.addWidget(info_col, stretch=1)
        p_layout.addWidget(skin_row)

        status_row = QFrame()
        status_row.setStyleSheet("background: transparent;")
        st_layout = QHBoxLayout(status_row)
        st_layout.setContentsMargins(0, 0, 0, 0)
        st_layout.setSpacing(10)
        self.skin_account_hint = EndLabel("", kind="muted")
        self.skin_account_hint.setStyleSheet("font-size: 12px; background: transparent;")
        st_layout.addWidget(self.skin_account_hint, stretch=1)
        open_settings_btn = EndButton("Open Settings", variant="ghost")
        open_settings_btn.setFixedHeight(30)
        open_settings_btn.clicked.connect(lambda: self._show_page("settings"))
        st_layout.addWidget(open_settings_btn)
        p_layout.addWidget(status_row)

        layout.addWidget(panel)

    def _profile_ram(self, profile: dict | None) -> int:
        if profile and profile.get("ram_gb"):
            try:
                return min(32, max(2, int(profile["ram_gb"])))
            except (TypeError, ValueError):
                pass
        try:
            return min(32, max(2, int(self.config_data.get("ram_gb", 4))))
        except (TypeError, ValueError):
            return 4

    def _on_ram_slider(self, value: int) -> None:
        if hasattr(self, "ram_value"):
            self.ram_value.setText(f"{value} GB")
        profile = self._active_profile()
        if not profile:
            return
        self._persist_profile_field(profile["id"], ram_gb=int(value))
        profile["ram_gb"] = int(value)
        if hasattr(self, "skin_account_hint"):
            self.skin_account_hint.setText(
                f"Player: {self.config_data.get('username', 'Player')} · RAM: {int(value)} GB — username, RAM, window and JVM are edited in Settings."
            )

    def _jvm_preset_args(self) -> str:
        return JVM_PRESETS.get(str(self.config_data.get("jvm_preset", "Default")), "")

    def _save_launch_settings(self) -> None:
        try:
            width = min(7680, max(640, int(self.width_input.text().strip())))
            height = min(4320, max(480, int(self.height_input.text().strip())))
        except (TypeError, ValueError):
            QMessageBox.critical(self, "Window", "Window dimensions must be integers.")
            return
        self.config_data["window_width"] = width
        self.config_data["window_height"] = height
        self._save_config()
        self._log(f"Launch settings saved: {width}×{height}, JVM {self.config_data.get('jvm_preset', 'Default')}")

    def _open_jvm_preset_menu(self) -> None:
        window = QDialog(self)
        window.setWindowTitle("JVM Preset · NeoLauncher")
        window.resize(340, 320)
        window.setMinimumSize(300, 240)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        title = EndLabel("JVM Preset", kind="text")
        title.setStyleSheet("font-size: 22px; font-weight: bold; background: transparent;")
        w_layout.addWidget(title)
        w_layout.addSpacing(2)
        sub = EndLabel("Aikar's Flags / ZGC for higher FPS", kind="muted")
        sub.setStyleSheet("background: transparent;")
        w_layout.addWidget(sub)
        w_layout.addSpacing(12)

        current = str(self.config_data.get("jvm_preset", "Default"))
        for name in JVM_PRESETS:
            active = name == current
            btn = EndButton(f"{'● ' if active else ''}{name}", variant="primary" if active else "ghost")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, n=name: self._set_jvm_preset(n, window))
            w_layout.addWidget(btn)
        w_layout.addStretch(1)
        window.exec()

    def _set_jvm_preset(self, name: str, window: QDialog) -> None:
        self.config_data["jvm_preset"] = name
        self.jvm_preset_menu.setText(name)
        self._save_config()
        window.accept()

    def _export_mods(self) -> None:
        profile = self._active_profile()
        if not profile:
            QMessageBox.critical(self, "Export Mods", "Create or select an instance.")
            return
        default_name = f"{profile['name']}-mods.zip"
        path, _ = QFileDialog.getSaveFileName(self, "Export Mods", default_name, "Zip archive (*.zip)")
        if not path:
            return
        root = self._game_dir()

        def operation():
            count = instance_manager.export_profile(root, profile, path)
            return {"kind": "mods_exported", "count": count, "path": path}

        self._start_task("Exporting mods", operation)

    def _import_mods(self) -> None:
        profile = self._active_profile()
        if not profile:
            QMessageBox.critical(self, "Import Mods", "Create or select an instance.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import Mods", "", "Zip archive (*.zip)")
        if not path:
            return
        root = self._game_dir()

        def operation():
            count = instance_manager.import_profile(root, profile, path)
            return {"kind": "mods_imported", "count": count}

        self._start_task("Importing mods", operation)

    def _filtered_profiles(self) -> list[dict]:
        current = getattr(self, "profile_filter", "All")
        if current == "All":
            return list(self.profiles)
        if current == "Modpacks":
            return [p for p in self.profiles if p.get("kind") == "modpack"]
        return [p for p in self.profiles if p.get("kind") != "modpack" and p.get("loader") == current]

    def _set_profile_filter(self, filter_name: str) -> None:
        self.profile_filter = filter_name
        for name, chip in getattr(self, "profile_filters", {}).items():
            active = name == filter_name
            chip.setStyleSheet(
                f"QPushButton {{ background-color: {END_PANEL_RAISED if active else 'transparent'}; "
                f"border-radius: 6px; font-size: 11px; font-weight: bold; "
                f"color: {END_TEXT if active else END_MUTED}; }}"
            )
        self._render_profiles_grid()

    def _rename_profile(self, profile_id: str) -> None:
        profile = next((p for p in self.profiles if p["id"] == profile_id), None)
        if not profile:
            return
        new_name, ok = QInputDialog.getText(
            self, "Rename Profile", "New name:", QLineEdit.EchoMode.Normal, profile["name"]
        )
        if not ok or not new_name.strip():
            return
        root = self._game_dir()

        def operation():
            name = instance_manager.rename_profile(root, profile_id, new_name)
            return {"kind": "profile_renamed", "profile_id": profile_id, "name": name}

        self._start_task("Renaming instance", operation)

    def _refresh_skin_panel(self) -> None:
        if hasattr(self, "profile_username_input"):
            self.profile_username_input.setText(str(self.config_data.get("username", "Player")))
        if hasattr(self, "profile_skin_model_btn"):
            self.profile_skin_model_btn.setText(str(self.config_data.get("skin_model", "Classic")))
        if hasattr(self, "username_input"):
            self.username_input.setText(str(self.config_data.get("username", "Player")))
        if hasattr(self, "skin_model_btn"):
            self.skin_model_btn.setText(str(self.config_data.get("skin_model", "Classic")))
        if hasattr(self, "sidebar_user"):
            self.sidebar_user.setText(str(self.config_data.get("username", "Player")))
        if hasattr(self, "skin_account_hint"):
            hint_ram = self._profile_ram(self._active_profile())
            self.skin_account_hint.setText(
                f"Player: {self.config_data.get('username', 'Player')} · RAM: {hint_ram} GB — username, RAM, window and JVM are edited in Settings."
            )
        if hasattr(self, "ram_slider"):
            ram = self._profile_ram(self._active_profile())
            self.ram_slider.setValue(ram)
            self.ram_value.setText(f"{ram} GB")
        self._update_skin_preview()
        self._refresh_storage_info()

    def _save_username(self) -> None:
        username = self.username_input.text().strip()
        if not USERNAME_PATTERN.fullmatch(username):
            QMessageBox.critical(self, "Username", "Username must be 3–16 characters: A–Z, digits or _.")
            return
        self.config_data["username"] = username
        account_id = str(self.config_data.get("selected_account_id", ""))
        accounts = self.config_data.get("accounts", [])
        for account in accounts:
            if isinstance(account, dict) and account.get("id") == account_id:
                account["username"] = username
                break
        self._save_config()
        self._update_home_profile()
        self._refresh_skin_panel()
        self._log(f"Username saved: {username}")

    def _save_profile_username(self) -> None:
        if not hasattr(self, "profile_username_input"):
            return
        username = self.profile_username_input.text().strip()
        if not USERNAME_PATTERN.fullmatch(username):
            QMessageBox.critical(self, "Username", "Username must be 3–16 characters: A–Z, digits or _.")
            return
        self.config_data["username"] = username
        account_id = str(self.config_data.get("selected_account_id", ""))
        accounts = self.config_data.get("accounts", [])
        if isinstance(accounts, list):
            for account in accounts:
                if isinstance(account, dict) and account.get("id") == account_id:
                    account["username"] = username
                    break
        self._save_config()
        if hasattr(self, "sidebar_user"):
            self.sidebar_user.setText(username)
        if hasattr(self, "cfg_username"):
            self.cfg_username.setText(username)
        self._update_home_profile()
        self._log(f"Character name saved: {username}")

    def _duplicate_profile(self, profile: dict) -> None:
        new_name, ok = QInputDialog.getText(
            self, "Duplicate Profile", "New profile name:", QLineEdit.EchoMode.Normal,
            f"{profile['name']} copy",
        )
        if not ok or not new_name.strip():
            return
        root = self._game_dir()

        def operation():
            record = instance_manager.duplicate_profile(root, profile, new_name)
            return {"kind": "profile_duplicated", "profile": record}

        self._start_task("Duplicating profile", operation)

    def _clean_install_profile(self, profile: dict) -> None:
        kind_label = "modpack" if profile.get("kind") == "modpack" else "instance"
        if QMessageBox.question(
            self, "Clean Install",
            f"{kind_label.capitalize()} '{profile['name']}' will be deleted and reinstalled.\n"
            "Mods, worlds and settings of this instance will be LOST.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        root = self._game_dir()
        profile_id = profile["id"]
        version = profile["version"]
        loader = profile["loader"]
        game_version = profile["game_version"]
        name = profile["name"]
        kind = profile.get("kind", "version")
        project_id = str(profile.get("project_id", ""))

        def operation():
            instance_manager.remove_profile(root, profile_id)
            if kind == "modpack":
                if not project_id:
                    raise RuntimeError("Unknown modpack ID for clean install.")
                return {"kind": "pack_installed",
                        "profile": modpack_manager.install_modpack(project_id, root, self._progress_callback)}
            new_id = launcher_core.install_profile(game_version, loader, root, self._progress_callback)
            rec = {
                "id": new_id,
                "name": name,
                "version": new_id,
                "game_version": game_version,
                "loader": loader,
                "instance_key": new_id,
            }
            records = instance_manager._read_registry(root)
            records.append(rec)
            instance_manager._write_registry(root, records)
            return {"kind": "version_installed", "profile_id": new_id, "name": name}

        self._start_task("Clean Install", operation)

    def _open_cleanup_dialog(self) -> None:
        root = self._game_dir()
        info = instance_manager.junk_size(root)
        mb = lambda b: f"{b / (1024 * 1024):.1f} MB"
        text = (
            f"Junk: {mb(info['total'])}\n"
            f"• Logs/crashes/screenshots: {mb(info['logs'])}\n"
            f"• Download cache: {mb(info['cache'])}\n"
            f"• Temp files: {mb(info['temp'])}\n\n"
            "Mods, worlds and saves will NOT be deleted."
        )
        if QMessageBox.question(
            self, "Clean Junk", text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return

        def operation():
            size = instance_manager.clean_all_instance_temp(root)
            return {"kind": "temp_cleaned", "size": size}

        self._start_task("Clean Junk", operation)

    def _render_profiles_grid(self) -> None:
        grid = getattr(self, "profiles_grid", None)
        layout = None
        if grid is not None:
            try:
                layout = grid.layout()
            except RuntimeError:
                layout = None
        if layout is None:
            parent = getattr(self, "_profiles_grid_parent_layout", None)
            if parent is None:
                return
            grid = QFrame()
            grid.setStyleSheet("background: transparent;")
            layout = QGridLayout(grid)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setHorizontalSpacing(20)
            layout.setVerticalSpacing(20)
            for i in range(3):
                layout.setColumnStretch(i, 1)
            self.profiles_grid = grid
            self.profiles_grid_layout = layout
            try:
                parent.addWidget(grid)
            except RuntimeError:
                return
        try:
            while layout.count():
                child = layout.takeAt(0)
                if child.widget():
                    child.widget().deleteLater()
        except RuntimeError:
            return

        profiles = self._filtered_profiles()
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
                border-radius: 8px;
                border: 1px solid {END_BORDER};
            }}
            QFrame:hover {{
                border: 1px solid {END_PORTAL};
                background-color: {END_PANEL_RAISED};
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
        p_name.setStyleSheet(f"font-size: 16px; font-weight: 800; background: transparent; color: {END_TEXT};")
        p_name.setWordWrap(True)
        h_layout.addWidget(p_name, stretch=1)

        p_version = EndLabel(profile.get("game_version", "?"), kind="portal")
        p_version.setStyleSheet(f"font-size: 11px; font-weight: bold; background-color: {END_PANEL}; border-radius: 8px; padding: 4px 10px; color: {END_TEXT};")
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

        # Footer: primary launch action + grouped profile maintenance menu
        footer = QFrame()
        footer.setStyleSheet("background: transparent;")
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(0, 0, 0, 0)
        f_layout.setSpacing(12)

        is_active = profile.get("id") == self.selected_profile_id

        select_btn = EndButton("Active" if is_active else "Select", variant="ghost" if is_active else "secondary")
        select_btn.setFixedHeight(40)
        select_btn.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL if is_active else END_PANEL}; border-radius: 8px; "
            f"font-size: 12px; font-weight: bold; color: {END_TEXT if is_active else END_MUTED}; }}"
        )
        select_btn.setEnabled(not is_active)
        select_btn.clicked.connect(lambda checked, pid=profile["id"]: self._select_profile(pid))
        f_layout.addWidget(select_btn)

        manage_btn = EndButton("Manage", variant="ghost")
        manage_btn.setFixedHeight(40)
        menu = QMenu(manage_btn)
        menu.setStyleSheet(
            f"QMenu {{ background-color: {END_PANEL_RAISED}; color: {END_TEXT}; "
            f"border: 1px solid {END_BORDER}; padding: 6px; }}"
            f"QMenu::item {{ padding: 8px 18px; border-radius: 4px; }}"
            f"QMenu::item:selected {{ background-color: {END_PORTAL}; color: {END_BG}; }}"
        )
        menu.addAction("Rename").triggered.connect(lambda: self._rename_profile(profile["id"]))
        menu.addAction("Manage mods").triggered.connect(lambda: self._manage_mods_for_profile(profile))
        menu.addAction("Duplicate").triggered.connect(lambda: self._duplicate_profile(profile))
        menu.addAction("Reinstall").triggered.connect(lambda: self._clean_install_profile(profile))
        menu.addAction("Clean instance data").triggered.connect(lambda: self._clean_profile(profile))
        menu.addSeparator()
        menu.addAction("Delete").triggered.connect(lambda: self._remove_profile(profile))
        manage_btn.clicked.connect(
            lambda: menu.exec(manage_btn.mapToGlobal(manage_btn.rect().bottomLeft()))
        )
        f_layout.addWidget(manage_btn)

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
            f"QPushButton {{ background-color: {END_PANEL_RAISED}; border: 1px solid {END_BORDER}; border-radius: 8px; "
            f"text-align: left; padding-left: 14px; font-size: 13px; font-weight: bold; }}"
            f"QPushButton:hover {{ border-color: {END_PORTAL}; background-color: {END_PANEL}; }}"
        )
        self.mod_loader_menu.clicked.connect(self._open_mod_loader_menu)
        c_layout.addWidget(self.mod_loader_menu)

        self.mod_sort_menu = EndButton("Popular", variant="secondary")
        self.mod_sort_menu.setFixedSize(110, 42)
        self.mod_sort_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; "
            f"text-align: left; padding-left: 14px; }}"
        )
        self.mod_sort_menu.clicked.connect(self._open_mod_sort_menu)
        c_layout.addWidget(self.mod_sort_menu)

        self.mod_type_menu = EndButton("Mods", variant="secondary")
        self.mod_type_menu.setFixedSize(120, 42)
        self.mod_type_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; "
            f"text-align: left; padding-left: 14px; }}"
        )
        self.mod_type_menu.clicked.connect(self._open_mod_type_menu)
        c_layout.addWidget(self.mod_type_menu)

        self.mod_source_menu = EndButton("Modrinth", variant="secondary")
        self.mod_source_menu.setFixedSize(110, 42)
        self.mod_source_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; "
            f"text-align: left; padding-left: 14px; }}"
        )
        self.mod_source_menu.clicked.connect(self._open_mod_source_menu)
        c_layout.addWidget(self.mod_source_menu)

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
                f"color: {END_TEXT if cat == 'All' else END_MUTED}; }}"
            )
            cat_btn.clicked.connect(lambda checked, c=cat: self._set_mod_category(c))
            cat_layout.addWidget(cat_btn)
            self.mod_cat_buttons[cat] = cat_btn

        cat_layout.addStretch(1)
        layout.addWidget(cat_row)
        layout.addSpacing(16)

        # ── Search results (grid) ─────────────────────────────────
        self._add_section(layout, "Search Results", "Compatible mods appear first, incompatible below.")

        self.mod_count_label = EndLabel("", kind="muted")
        self.mod_count_label.setStyleSheet("font-size: 11px; background: transparent;")
        layout.addWidget(self.mod_count_label)

        self.mod_results = QFrame()
        self.mod_results.setStyleSheet("background: transparent;")
        self.mod_results.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.mod_results_layout = QGridLayout(self.mod_results)
        self.mod_results_layout.setContentsMargins(0, 0, 0, 0)
        self.mod_results_layout.setHorizontalSpacing(16)
        self.mod_results_layout.setVerticalSpacing(16)
        for i in range(3):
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
        layout.addSpacing(16)

        # ── Mod config editor ─────────────────────────────────────
        self._add_section(layout, "Mod Config Editor", "Edit mod configuration files for the selected instance.")
        editor_row = QFrame()
        editor_row.setStyleSheet("background: transparent;")
        er = QHBoxLayout(editor_row)
        er.setContentsMargins(0, 0, 0, 0)
        er.setSpacing(12)
        edit_btn = EndButton("Open Config Editor", variant="secondary")
        edit_btn.setFixedHeight(40)
        edit_btn.clicked.connect(self._open_mod_editor)
        er.addWidget(edit_btn)
        er.addStretch(1)
        layout.addWidget(editor_row)
        layout.addStretch(1)

        # ── Infinite scroll: auto-load more mods at scroll bottom ─────
        scroll = self._mods_scroll
        bar = scroll.verticalScrollBar()
        bar.valueChanged.connect(self._on_mod_scroll)
        self._mod_scroll_timer = QTimer(self)
        self._mod_scroll_timer.setSingleShot(True)
        self._mod_scroll_timer.setInterval(250)
        self._mod_scroll_timer.timeout.connect(self._load_more_mods)
        self._mod_search_timer = QTimer(self)
        self._mod_search_timer.setSingleShot(True)
        self._mod_search_timer.setInterval(600)
        self._mod_search_timer.timeout.connect(self._search_mods)
        self.mod_query.textChanged.connect(lambda _text: self._mod_search_timer.start())

    def _build_packs(self, layout) -> None:
        self._add_section(layout, "Modpacks", "Install ready-made .mrpack instances with mods and settings.")

        controls = EndPanel(raised=True)
        c_layout = QHBoxLayout(controls)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(10)

        self.pack_query = QLineEdit()
        self.pack_query.setPlaceholderText("Search modpacks (e.g. RLCraft, Better MC)")
        self.pack_query.setFixedHeight(42)
        self.pack_query.setStyleSheet(
            f"QLineEdit {{ background-color: {END_PANEL_RAISED}; border: 1px solid {END_BORDER}; "
            f"border-radius: 8px; padding: 8px 14px; color: {END_TEXT}; font-size: 14px; }}"
        )
        c_layout.addWidget(self.pack_query, stretch=1)

        self.pack_sort_menu = EndButton("Popular", variant="secondary")
        self.pack_sort_menu.setFixedSize(110, 42)
        self.pack_sort_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; "
            f"text-align: left; padding-left: 14px; }}"
        )
        self.pack_sort_menu.clicked.connect(self._open_pack_sort_menu)
        c_layout.addWidget(self.pack_sort_menu)

        self.search_pack_button = EndButton("Search", variant="primary")
        self.search_pack_button.setFixedSize(100, 42)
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

        self.pack_count_label = EndLabel("", kind="muted")
        self.pack_count_label.setStyleSheet("font-size: 11px; background: transparent;")
        layout.addWidget(self.pack_count_label)

        self.pack_results = QFrame()
        self.pack_results.setStyleSheet("background: transparent;")
        self.pack_results_layout = QGridLayout(self.pack_results)
        self.pack_results_layout.setContentsMargins(0, 0, 0, 0)
        self.pack_results_layout.setHorizontalSpacing(16)
        self.pack_results_layout.setVerticalSpacing(16)
        for i in range(3):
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

        # Infinite scroll for modpacks
        bar = self._packs_scroll.verticalScrollBar()
        bar.valueChanged.connect(self._on_pack_scroll)
        self._pack_scroll_timer = QTimer(self)
        self._pack_scroll_timer.setSingleShot(True)
        self._pack_scroll_timer.setInterval(250)
        self._pack_scroll_timer.timeout.connect(self._load_more_packs)
        self._pack_search_timer = QTimer(self)
        self._pack_search_timer.setSingleShot(True)
        self._pack_search_timer.setInterval(600)
        self._pack_search_timer.timeout.connect(self._search_packs)
        self.pack_query.textChanged.connect(lambda _text: self._pack_search_timer.start())

    def _build_settings(self, layout) -> None:
        self._add_section(layout, "Settings", "Edit launcher configuration, clean your PC and manage installation.")

        general = EndPanel(raised=True)
        g_layout = QVBoxLayout(general)
        g_layout.setContentsMargins(24, 18, 24, 18)
        g_layout.setSpacing(10)

        g_title = EndLabel("General", kind="text")
        g_title.setStyleSheet("font-size: 16px; font-weight: 800; background: transparent;")
        g_layout.addWidget(g_title)

        self.cfg_username = QLineEdit(str(self.config_data.get("username", "Player")))
        self.cfg_gamedir = QLineEdit(str(self.config_data.get("game_dir", "")))
        self.cfg_ram = QLineEdit(str(self.config_data.get("ram_gb", 4)))
        self.cfg_java = QLineEdit(str(self.config_data.get("java_path", "")))
        self.cfg_cf_key = QLineEdit(str(self.config_data.get("curseforge_api_key", "")))
        self.cfg_cf_key.setEchoMode(QLineEdit.EchoMode.Password)
        for field in (self.cfg_username, self.cfg_gamedir, self.cfg_ram, self.cfg_java, self.cfg_cf_key):
            field.setFixedHeight(38)
            field.setStyleSheet(
                f"QLineEdit {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER};"
                f" border-radius: 8px; padding: 6px 12px; color: {END_TEXT}; font-size: 13px; }}"
            )
        for label, field in (
            ("Username", self.cfg_username),
            ("Game directory", self.cfg_gamedir),
            ("RAM (GB)", self.cfg_ram),
            ("Java path", self.cfg_java),
            ("CurseForge API key", self.cfg_cf_key),
        ):
            row = QFrame()
            row.setStyleSheet("background: transparent;")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(10)
            lbl = EndLabel(label, kind="muted")
            lbl.setFixedWidth(150)
            lbl.setStyleSheet("font-size: 12px; font-weight: 700; background: transparent;")
            rl.addWidget(lbl)
            rl.addWidget(field, stretch=1)
            g_layout.addWidget(row)

        self.username_input = self.cfg_username
        self.cfg_music = QCheckBox("Background music")
        self.cfg_music.setChecked(bool(self.config_data.get("background_music", True)))
        self.cfg_sfx = QCheckBox("Easter egg sound (teleport)")
        self.cfg_sfx.setChecked(bool(self.config_data.get("easter_egg_sound", True)))
        self.cfg_autobackup = QCheckBox("Auto-backup saves before launch")
        self.cfg_autobackup.setChecked(bool(self.config_data.get("auto_backup_saves", True)))
        for box in (self.cfg_music, self.cfg_sfx, self.cfg_autobackup):
            box.setStyleSheet(f"QCheckBox {{ color: {END_TEXT}; font-size: 13px; background: transparent; }}")
            g_layout.addWidget(box)

        save_btn = EndButton("Save Settings", variant="primary")
        save_btn.setFixedHeight(40)
        save_btn.clicked.connect(self._save_settings)
        g_layout.addWidget(save_btn)
        layout.addWidget(general)
        layout.addSpacing(18)
        launch = EndPanel(raised=True)
        l_layout = QVBoxLayout(launch)
        l_layout.setContentsMargins(24, 18, 24, 18)
        l_layout.setSpacing(12)

        l_title = EndLabel("Launch & Storage", kind="text")
        l_title.setStyleSheet("font-size: 16px; font-weight: 800; background: transparent;")
        l_layout.addWidget(l_title)

        ram_row = QFrame()
        ram_row.setStyleSheet("background: transparent;")
        rr = QHBoxLayout(ram_row)
        rr.setContentsMargins(0, 0, 0, 0)
        rr.setSpacing(12)
        ram_lbl = EndLabel("RAM (per instance)", kind="muted")
        ram_lbl.setStyleSheet("font-size: 11px; font-weight: 700; background: transparent;")
        rr.addWidget(ram_lbl)
        self.ram_slider = QSlider(Qt.Orientation.Horizontal)
        self.ram_slider.setRange(2, 16)
        self.ram_slider.setSingleStep(1)
        self.ram_slider.setFixedHeight(18)
        self.ram_slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ background: {END_PANEL}; height: 6px; border-radius: 3px; }}"
            f"QSlider::handle:horizontal {{ background: {END_PORTAL}; width: 16px; margin: -6px 0;"
            f" border-radius: 8px; }}"
            f"QSlider::sub-page:horizontal {{ background: {END_CHORUS}; border-radius: 3px; }}"
        )
        self.ram_slider.valueChanged.connect(self._on_ram_slider)
        rr.addWidget(self.ram_slider, stretch=1)
        self.ram_value = EndLabel("4 GB", kind="text")
        self.ram_value.setStyleSheet("font-size: 12px; font-weight: bold; background: transparent;")
        rr.addWidget(self.ram_value)
        l_layout.addWidget(ram_row)

        launch_row = QFrame()
        launch_row.setStyleSheet("background: transparent;")
        lr = QHBoxLayout(launch_row)
        lr.setContentsMargins(0, 0, 0, 0)
        lr.setSpacing(10)
        res_lbl = EndLabel("Window", kind="muted")
        res_lbl.setStyleSheet("font-size: 11px; font-weight: 700; background: transparent;")
        lr.addWidget(res_lbl)
        self.width_input = QLineEdit(str(self.config_data.get("window_width", 1280)))
        self.width_input.setFixedSize(70, 34)
        self.height_input = QLineEdit(str(self.config_data.get("window_height", 720)))
        self.height_input.setFixedSize(70, 34)
        for field in (self.width_input, self.height_input):
            field.setStyleSheet(
                f"QLineEdit {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER};"
                f" border-radius: 8px; padding: 4px 8px; color: {END_TEXT}; font-size: 12px; }}"
            )
            lr.addWidget(field)
        lr.addSpacing(8)
        jvm_lbl = EndLabel("JVM", kind="muted")
        jvm_lbl.setStyleSheet("font-size: 11px; font-weight: 700; background: transparent;")
        lr.addWidget(jvm_lbl)
        self.jvm_preset_menu = EndButton(str(self.config_data.get("jvm_preset", "Default")), variant="secondary")
        self.jvm_preset_menu.setFixedSize(150, 34)
        self.jvm_preset_menu.setStyleSheet(
            f"QPushButton {{ background-color: {END_PANEL}; border-radius: 8px; text-align: left;"
            f" padding-left: 12px; font-size: 12px; }}"
        )
        self.jvm_preset_menu.clicked.connect(self._open_jvm_preset_menu)
        lr.addWidget(self.jvm_preset_menu)
        lr.addStretch(1)
        save_launch_btn = EndButton("Save", variant="secondary")
        save_launch_btn.setFixedSize(80, 34)
        save_launch_btn.clicked.connect(self._save_launch_settings)
        lr.addWidget(save_launch_btn)
        l_layout.addWidget(launch_row)

        self.storage_info = EndLabel("", kind="muted")
        self.storage_info.setStyleSheet("font-size: 11px; background: transparent;")
        self.storage_info.setWordWrap(True)
        l_layout.addWidget(self.storage_info)

        storage_btns = QFrame()
        storage_btns.setStyleSheet("background: transparent;")
        stb_layout = QHBoxLayout(storage_btns)
        stb_layout.setContentsMargins(0, 0, 0, 0)
        stb_layout.setSpacing(8)
        clean_cache_btn = EndButton("Clean Junk", variant="ghost")
        clean_cache_btn.setFixedHeight(30)
        clean_cache_btn.clicked.connect(self._open_cleanup_dialog)
        stb_layout.addWidget(clean_cache_btn)
        stb_layout.addStretch(1)
        l_layout.addWidget(storage_btns)

        backup_row = QFrame()
        backup_row.setStyleSheet("background: transparent;")
        br = QHBoxLayout(backup_row)
        br.setContentsMargins(0, 0, 0, 0)
        br.setSpacing(8)
        export_btn = EndButton("Export Mods", variant="ghost")
        export_btn.setFixedHeight(30)
        export_btn.clicked.connect(self._export_mods)
        br.addWidget(export_btn)
        import_mods_btn = EndButton("Import Mods", variant="ghost")
        import_mods_btn.setFixedHeight(30)
        import_mods_btn.clicked.connect(self._import_mods)
        br.addWidget(import_mods_btn)
        br.addStretch(1)
        l_layout.addWidget(backup_row)
        layout.addWidget(launch)
        layout.addSpacing(18)


        # ── Maintenance ────────────────────────────────────────────
        maint = EndPanel(raised=True)
        m_layout = QVBoxLayout(maint)
        m_layout.setContentsMargins(24, 18, 24, 18)
        m_layout.setSpacing(10)

        m_title = EndLabel("Maintenance", kind="text")
        m_title.setStyleSheet("font-size: 16px; font-weight: 800; background: transparent;")
        m_layout.addWidget(m_title)

        m_sub = EndLabel("Quick junk cleanup and full launcher uninstall.", kind="muted")
        m_sub.setStyleSheet("font-size: 12px; background: transparent;")
        m_layout.addWidget(m_sub)
        m_layout.addSpacing(6)

        m_row = QFrame()
        m_row.setStyleSheet("background: transparent;")
        mr = QHBoxLayout(m_row)
        mr.setContentsMargins(0, 0, 0, 0)
        mr.setSpacing(10)

        clean_btn = EndButton("Clean Junk Now", variant="secondary")
        clean_btn.setFixedHeight(40)
        clean_btn.clicked.connect(self._quick_clean_junk)
        mr.addWidget(clean_btn)

        uninstall_btn = EndButton("Uninstall NeoLauncher", variant="danger")
        uninstall_btn.setFixedHeight(40)
        uninstall_btn.clicked.connect(self._uninstall_launcher)
        mr.addWidget(uninstall_btn)
        mr.addStretch(1)
        m_layout.addWidget(m_row)
        layout.addWidget(maint)
        layout.addStretch(1)

    def _save_settings(self) -> None:
        username = self.cfg_username.text().strip()
        if not USERNAME_PATTERN.fullmatch(username):
            QMessageBox.critical(self, "Username", "Username must be 3-16 characters: A-Z, digits or _.")
            return
        try:
            ram = min(32, max(2, int(self.cfg_ram.text().strip())))
        except (TypeError, ValueError):
            QMessageBox.critical(self, "RAM", "RAM must be a number (2-32).")
            return
        self.config_data["username"] = username
        self.config_data["game_dir"] = self.cfg_gamedir.text().strip() or self.config_data.get("game_dir", "")
        self.config_data["ram_gb"] = ram
        self.config_data["java_path"] = self.cfg_java.text().strip()
        self.config_data["curseforge_api_key"] = self.cfg_cf_key.text().strip()
        self.config_data["background_music"] = self.cfg_music.isChecked()
        self.config_data["easter_egg_sound"] = self.cfg_sfx.isChecked()
        self.config_data["auto_backup_saves"] = self.cfg_autobackup.isChecked()
        self.audio.music_enabled = self.cfg_music.isChecked()
        self.audio.sfx_enabled = self.cfg_sfx.isChecked()
        if self.audio.music_enabled:
            self.audio.resume_music()
        else:
            self.audio.pause_music()
        self._save_config()
        self._update_home_profile()
        self._refresh_skin_panel()
        self._log("Settings saved.")

    def _quick_clean_junk(self) -> None:
        root = self._game_dir()
        info = instance_manager.junk_size(root)
        mb = lambda b: f"{b / (1024 * 1024):.1f} MB"
        if QMessageBox.question(
            self, "Clean Junk",
            f"Junk: {mb(info['total'])}\n"
            f"• Logs/crashes/screenshots: {mb(info['logs'])}\n"
            f"• Cache: {mb(info['cache'])}\n"
            f"• Temp: {mb(info['temp'])}\n\n"
            "Mods, worlds and saves will NOT be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return

        def operation():
            size = instance_manager.clean_all_instance_temp(root)
            return {"kind": "temp_cleaned", "size": size}

        self._start_task("Cleaning junk", operation)

    def _uninstall_launcher(self) -> None:
        if QMessageBox.question(
            self, "Uninstall NeoLauncher",
            "WARNING: ALL mods, instances, Minecraft and the launcher itself will be deleted.\n"
            "Mods and game are cleaned first, then the launcher is removed. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        root = self._game_dir()

        def operation():
            removed = 0
            try:
                for profile in instance_manager.list_profiles(root):
                    instance_manager.remove_profile(root, profile["id"])
                    removed += 1
            except OSError:
                pass
            try:
                import shutil as _shutil
                if root.is_dir():
                    _shutil.rmtree(root, ignore_errors=True)
            except OSError:
                pass
            for name in ("config.json", "neolauncher.log"):
                try:
                    (paths.writable_dir() / name).unlink(missing_ok=True)
                except OSError:
                    pass
            return {"kind": "uninstalling", "removed": removed}

        self._start_task("Uninstalling", operation)

    def _build_java(self, layout) -> None:
        self._add_section(layout, "Java", "Manage the runtime — automatic download or your own path.")

        # ── Status card ────────────────────────────────────────────
        info = EndPanel(raised=True)
        i_layout = QVBoxLayout(info)
        i_layout.setContentsMargins(24, 20, 24, 20)
        i_layout.setSpacing(12)

        head_row = QFrame()
        head_row.setStyleSheet("background: transparent;")
        hd = QHBoxLayout(head_row)
        hd.setContentsMargins(0, 0, 0, 0)
        hd.setSpacing(14)

        j_icon = QLabel("☕")
        j_icon.setFixedSize(52, 52)
        j_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        j_icon.setStyleSheet(
            f"QLabel {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; border: 1px solid {END_BORDER};"
            f" font-size: 26px; }}"
        )
        hd.addWidget(j_icon)

        jt_col = QFrame()
        jt_col.setStyleSheet("background: transparent;")
        jtc = QVBoxLayout(jt_col)
        jtc.setContentsMargins(0, 0, 0, 0)
        jtc.setSpacing(2)
        java_label = EndLabel("Java Runtime", kind="text")
        java_label.setStyleSheet("font-size: 17px; font-weight: 800; background: transparent;")
        jtc.addWidget(java_label)
        self.java_status = EndLabel("Detecting Java…", kind="muted")
        self.java_status.setStyleSheet("font-size: 13px; background: transparent;")
        self.java_status.setWordWrap(True)
        jtc.addWidget(self.java_status)
        hd.addWidget(jt_col, stretch=1)
        i_layout.addWidget(head_row)

        # ── Install cards ──────────────────────────────────────────
        grid = QFrame()
        grid.setStyleSheet("background: transparent;")
        g_layout = QGridLayout(grid)
        g_layout.setContentsMargins(0, 0, 0, 0)
        g_layout.setHorizontalSpacing(14)
        g_layout.setVerticalSpacing(14)

        for idx, (label, version, api_url) in enumerate(JAVA_VERSIONS):
            card = EndPanel(raised=False)
            card.setStyleSheet(
                f"QFrame {{ background-color: {END_PANEL}; border: 1px solid {END_BORDER}; border-radius: 8px; }}"
            )
            c_l = QVBoxLayout(card)
            c_l.setContentsMargins(16, 14, 16, 14)
            c_l.setSpacing(6)

            v_title = EndLabel(label, kind="text")
            v_title.setStyleSheet("font-size: 14px; font-weight: 800; background: transparent;")
            c_l.addWidget(v_title)
            v_sub = EndLabel("Adoptium · Windows x64 · JDK", kind="muted")
            v_sub.setStyleSheet("font-size: 10px; background: transparent;")
            c_l.addWidget(v_sub)
            v_sub2 = EndLabel(f"Version {version}", kind="portal")
            v_sub2.setStyleSheet("font-size: 10px; font-weight: bold; background: transparent;")
            c_l.addWidget(v_sub2)
            c_l.addSpacing(6)

            btn = EndButton("Install", variant="primary")
            btn.setFixedHeight(34)
            btn.clicked.connect(lambda checked, v=version: self._install_java(v))
            c_l.addWidget(btn)

            g_layout.addWidget(card, idx // 2, idx % 2)
        i_layout.addWidget(grid)
        layout.addWidget(info)
        layout.addSpacing(18)

        self._add_section(layout, "Your Java", "Have your own Java installed? The path to java.exe will be saved automatically.")
        hint = EndLabel(
            "The path is stored in config.json (java_path). If empty — system Java or the downloaded JDK is used.",
            kind="muted",
        )
        hint.setStyleSheet("font-size: 12px; background: transparent;")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)

    def _build_updates(self, layout) -> None:
        self._add_section(layout, "Updates", "Check for new NeoLauncher versions on GitHub.")

        info = EndPanel(raised=True)
        i_layout = QVBoxLayout(info)
        i_layout.setContentsMargins(24, 20, 24, 20)
        i_layout.setSpacing(14)

        head_row = QFrame()
        head_row.setStyleSheet("background: transparent;")
        hd = QHBoxLayout(head_row)
        hd.setContentsMargins(0, 0, 0, 0)
        hd.setSpacing(14)

        u_icon = QLabel("⬆")
        u_icon.setFixedSize(52, 52)
        u_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        u_icon.setStyleSheet(
            f"QLabel {{ background-color: {END_PANEL_RAISED}; border-radius: 8px; border: 1px solid {END_BORDER};"
            f" font-size: 26px; }}"
        )
        hd.addWidget(u_icon)

        ut_col = QFrame()
        ut_col.setStyleSheet("background: transparent;")
        utc = QVBoxLayout(ut_col)
        utc.setContentsMargins(0, 0, 0, 0)
        utc.setSpacing(2)
        cur_ver = EndLabel(f"Current version: {CURRENT_VERSION}", kind="text")
        cur_ver.setStyleSheet("font-size: 15px; font-weight: 800; background: transparent;")
        utc.addWidget(cur_ver)
        self.update_status = EndLabel("Checking for updates…", kind="muted")
        self.update_status.setStyleSheet("font-size: 13px; background: transparent;")
        utc.addWidget(self.update_status)
        hd.addWidget(ut_col, stretch=1)
        i_layout.addWidget(head_row)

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

        self.download_update_btn = EndButton("Download", variant="secondary")
        self.download_update_btn.setFixedSize(150, 42)
        self.download_update_btn.setEnabled(False)
        self.download_update_btn.clicked.connect(self._download_update)
        b_layout.addWidget(self.download_update_btn)

        b_layout.addStretch(1)
        i_layout.addWidget(btns)
        layout.addWidget(info)
        layout.addSpacing(18)

        changelog = EndPanel(raised=True)
        c_layout = QVBoxLayout(changelog)
        c_layout.setContentsMargins(24, 18, 24, 18)
        c_layout.setSpacing(10)

        cl_label = EndLabel("What's New", kind="text")
        cl_label.setStyleSheet("font-size: 16px; font-weight: 800; background: transparent;")
        c_layout.addWidget(cl_label)

        self.changelog_text = QLabel("Loading changelog…")
        self.changelog_text.setStyleSheet(
            f"color: {END_MUTED}; font-size: 12px; font-family: 'Consolas', monospace; "
            f"background: #040407; border: 1px solid {END_BORDER}; border-radius: 8px; padding: 14px;"
        )
        self.changelog_text.setWordWrap(True)
        self.changelog_text.setMinimumHeight(220)
        self.changelog_text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        c_layout.addWidget(self.changelog_text)
        layout.addWidget(changelog)
        layout.addStretch(1)

    def _build_achievements(self, layout) -> None:
        unlocked_count = len(self.achievements_engine.unlocked_ids())
        self._add_section(
            layout,
            f"Achievements · {unlocked_count}/{len(ACHIEVEMENTS)}",
            "Every achievement has a condition — it cannot be obtained for free, only through real progress.",
        )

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
            "Achievements unlock automatically as you use the launcher.",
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

        engine = self.achievements_engine
        total_unlocked = len(engine.unlocked_ids())

        col = 0
        row = 0
        for ach in ACHIEVEMENTS:
            current, target, is_unlocked, date = engine.progress(ach)
            tier = ach.get("tier", "bronze")
            tier_color = TIER_COLORS.get(tier, TIER_COLORS["bronze"])

            card = EndPanel(raised=True)
            card.setFixedSize(320, 250)
            card.setStyleSheet(
                f"""
                QFrame {{
                    background-color: {END_PANEL_RAISED};
                    border-radius: 16px;
                    border: 1px solid {tier_color if is_unlocked else END_BORDER};
                }}
                """
            )
            c_layout = QVBoxLayout(card)
            c_layout.setContentsMargins(20, 16, 20, 16)
            c_layout.setSpacing(10)

            # ── Header row: icon + tier badge ───────────────────────
            head = QFrame()
            head.setStyleSheet("background: transparent;")
            hd_layout = QHBoxLayout(head)
            hd_layout.setContentsMargins(0, 0, 0, 0)
            hd_layout.setSpacing(10)

            ico = QLabel()
            ico.setFixedSize(56, 56)
            ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pix = self._load_progress_icon(ach["icon"], 56)
            ico.setPixmap(pix)
            ico.setStyleSheet(
                f"QLabel {{ background-color: {END_PANEL}; border-radius: 8px; border: none; "
                f"{'opacity: 1;' if is_unlocked else 'opacity: 0.30;'} }}"
            )
            hd_layout.addWidget(ico)

            tier_badge = EndLabel(tier.upper(), kind="muted")
            tier_badge.setStyleSheet(
                f"font-size: 9px; font-weight: 800; letter-spacing: 1px; background-color: {tier_color}; "
                f"color: #14142b; border-radius: 6px; padding: 3px 8px;"
            )
            hd_layout.addWidget(tier_badge)
            hd_layout.addStretch(1)

            cat = EndLabel(ach.get("category", ""), kind="muted")
            cat.setStyleSheet("font-size: 10px; background: transparent;")
            hd_layout.addWidget(cat)
            c_layout.addWidget(head)

            # ── Title ───────────────────────────────────────────────
            title = EndLabel(ach["title"], kind="text")
            title.setStyleSheet(
                f"font-size: 15px; font-weight: 800; background: transparent; "
                f"color: {END_TEXT if is_unlocked else END_MUTED};"
            )
            title.setWordWrap(True)
            c_layout.addWidget(title)

            # ── Desc ────────────────────────────────────────────────
            desc = EndLabel(ach["desc"], kind="muted")
            desc.setStyleSheet("font-size: 11px; background: transparent;")
            desc.setWordWrap(True)
            c_layout.addWidget(desc)

            # ── Progress bar (real condition tracking) ──────────────
            shown = min(current, target)
            bar = QProgressBar()
            bar.setFixedHeight(6)
            bar.setTextVisible(False)
            bar.setMaximum(target if target > 0 else 1)
            bar.setValue(shown)
            bar.setStyleSheet(
                f"QProgressBar {{ background-color: {END_PANEL}; border-radius: 3px; height: 6px; }} "
                f"QProgressBar::chunk {{ background-color: {tier_color}; border-radius: 3px; }}"
            )
            c_layout.addWidget(bar)

            # ── Status line ─────────────────────────────────────────
            if is_unlocked:
                status_txt = f"Unlocked · {date}"
                status_color = tier_color
            elif ach["stat"] == "play_time_seconds":
                status_txt = f"{achievements_module.format_play_time(shown)} / {achievements_module.format_play_time(target)}"
                status_color = END_MUTED
            else:
                status_txt = f"{shown} / {target}"
                status_color = END_MUTED
            status = EndLabel(status_txt, kind="muted")
            status.setStyleSheet(
                f"font-size: 10px; font-weight: bold; background: transparent; color: {status_color};"
            )
            c_layout.addWidget(status)

            c_layout.addStretch(1)

            layout.addWidget(card, row, col)
            col += 1
            if col >= 3:
                col = 0
                row += 1
        self._achievements_dirty = False

    def _show_page(self, page: str) -> None:
        if page not in self.pages:
            return
        now = time.time()
        if getattr(self, "current_page", None) == page and now - self._last_page_switch < 0.15:
            return
        if getattr(self, "current_page", None) != page:
            self.audio.play_teleport()
        self._last_page_switch = now
        self.current_page = page

        for key, widgets in self.nav_buttons.items():
            active = key == page
            for widget in widgets:
                if active:
                    widget.setStyleSheet(
                        f"QFrame {{ background-color: {END_PANEL_RAISED}; border: none;"
                        f" border-left: 3px solid {END_PORTAL}; border-radius: 2px; }}"
                    )
                    for child in widget.findChildren(EndLabel):
                        child.setStyleSheet(f"font-size: 13px; font-weight: 800; background: transparent; color: {END_TEXT};")
                else:
                    widget.setStyleSheet(
                        "QFrame { background-color: transparent; border: none;"
                        " border-left: 3px solid transparent; border-radius: 8px; }"
                    )
                    for child in widget.findChildren(EndLabel):
                        child.setStyleSheet(f"font-size: 13px; font-weight: bold; background: transparent; color: {END_MUTED};")

        titles = {
            "home": "Home",
            "profiles": "Profiles",
            "mods": "Mods",
            "packs": "Modpacks",
            "java": "Java",
            "updates": "Updates",
            "achievements": "Achievements",
            "settings": "Settings",
        }
        if hasattr(self, "page_title"):
            self.page_title.setText(titles.get(page, page))

        widget = self.pages[page]
        self.page_stack.setCurrentWidget(widget)

        if page == "mods":
            self._refresh_installed_mods()
            if not getattr(self, "_mods_loaded", False):
                self._mods_loaded = True
                self._search_mods()
        elif page == "packs":
            self._render_installed_packs()
            if not getattr(self, "_packs_loaded", False):
                self._packs_loaded = True
                self._search_packs()
        elif page == "java":
            self._detect_java()
        elif page == "achievements":
            if getattr(self, "_achievements_dirty", True):
                self._render_achievements()
        elif page == "profiles":
            self._refresh_skin_panel()
        elif page == "settings":
            self._refresh_settings()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)

    def _toggle_console(self) -> None:
        self.console_open = not self.console_open
        if self.console_open:
            self.log_box.show()
            self.log_box.setText("\n".join(self._log_lines))
            self.console_frame.setFixedHeight(220)
            self.console_toggle.setText("Hide")
        else:
            self.log_box.hide()
            self.console_frame.setFixedHeight(0)
            self.console_toggle.setText("Show")

    @pyqtSlot(str)
    def _log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self._log_lines.append(f"[{ts}] {message}")
        if getattr(self, "console_open", False):
            self.log_box.setText("\n".join(self._log_lines))

    def _status(self, text: str, good: bool = True) -> None:
        color = END_PORTAL if good else "#ff6a6a"
        border = END_PORTAL if good else "#6a2a2a"
        self.status_pill.setText(f"●  {text.upper()}")
        self.status_pill.setStyleSheet(
            f"color: {color}; background-color: {END_PANEL_RAISED}; border-radius: 6px; "
            f"padding: 6px 16px; font-size: 11px; font-weight: bold; border: 1px solid {border};"
        )

    def _start_task(self, label: str, operation) -> None:
        if self._current_thread is not None and self._current_thread.isRunning():
            self._log("Wait for the current operation to complete.")
            return False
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
        watchdog = QTimer(self)
        watchdog.setSingleShot(True)
        watchdog.timeout.connect(lambda: self._on_task_hung(thread, watchdog, label))
        self._task_watchdog = watchdog
        watchdog.start(60000)
        return True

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
        logger.error("Task error: %s", message)
        self.audio.resume_music()
        self._mod_loading = False
        self._pack_loading = False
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
        signature = [(p.get("id"), p.get("name"), p.get("skin_path"), p.get("ram_gb")) for p in profiles]
        changed = signature != getattr(self, "_profiles_signature", None)
        self._profiles_signature = signature
        self.profiles = profiles
        if changed:
            self._set_profiles(self.profiles)
            self._render_profiles_grid()
            self._render_installed_packs()
        # Async versions fetch — never block the UI thread on network (cached per type)
        if not self._versions_fetch_pending and not self._versions_cache.get(self.version_type):
            self._versions_fetch_pending = True
            future = self.image_pool.submit(self._fetch_versions_task, self.version_type)
            future.add_done_callback(self._on_versions_job_done)

    def _fetch_versions_task(self, version_type: str):
        try:
            return launcher_core.available_versions(version_type=version_type)
        except Exception as exc:
            return exc

    def _on_versions_job_done(self, job) -> None:
        try:
            result = job.result()
        except Exception as exc:
            result = exc
        self.signals_versions.emit(result)

    signals_versions = pyqtSignal(object)

    @pyqtSlot(object)
    def _apply_versions(self, result) -> None:
        self._versions_fetch_pending = False
        if isinstance(result, Exception) or not result:
            self.remote_versions = []
            self.remote_version_menu.setText("Versions unavailable")
            self.mod_version_menu.setText("1.21.1")
            self._log(f"Failed to fetch release list: {result}")
            return
        self.remote_versions = result
        self._versions_cache[self.version_type] = result
        logger.info("Fetched %d Minecraft versions", len(result))
        self.remote_version_menu.setText(result[0] if result else "Versions unavailable")
        self.mod_version_menu.setText(result[0] if result else "1.21.1")
        self._log(f"Refreshed: {len(self.profiles)} instances, {len(result)} releases available.")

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
        if hasattr(self, "profile_username_input"):
            profile_name = self.profile_username_input.text().strip()
            if USERNAME_PATTERN.fullmatch(profile_name):
                username = profile_name
        if hasattr(self, "skin_head_label"):
            self.skin_head_label.set_placeholder("" if self.skin_head_image else (username[:1].upper() or "N"))
        if hasattr(self, "sidebar_head"):
            self.sidebar_head.set_placeholder("" if self.skin_head_image else (username[:1].upper() or "N"))
        if hasattr(self, "sidebar_user"):
            self.sidebar_user.setText(username)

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
                "kind": "version",
            }
            records = instance_manager._read_registry(root)
            records.append(rec)
            instance_manager._write_registry(root, records)
            if hasattr(self, "optimize_checkbox") and self.optimize_checkbox.isChecked():
                target = instance_manager.profile_directory(root, rec)
                try:
                    if loader in ("Fabric", "Quilt"):
                        mod_manager.install_mod("sodium", game_version, loader, target, project_type="mod")
                        mod_manager.install_mod("lithium", game_version, loader, target, project_type="mod")
                    elif loader in ("Forge", "NeoForge"):
                        mod_manager.install_mod("embeddium", game_version, loader, target, project_type="mod")
                except (OSError, ValueError, RuntimeError) as exc:
                    logger.warning("Optimization install failed: %s", exc)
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
        ram = self._profile_ram(profile)
        java_path = str(self.config_data.get("java_path", ""))
        try:
            width = min(7680, max(320, int(self.config_data.get("window_width", 1280))))
            height = min(4320, max(240, int(self.config_data.get("window_height", 720))))
        except (TypeError, ValueError):
            width, height = 1280, 720
        jvm_args = self._jvm_preset_args()
        auto_backup = bool(self.config_data.get("auto_backup_saves", True))
        self.audio.pause_music()

        def operation():
            if auto_backup:
                try:
                    instance_manager.backup_saves(root, profile)
                except OSError as exc:
                    logger.warning("Auto backup failed: %s", exc)
            started = time.time()
            return_code = launcher_core.launch_game(
                profile["version"], root, username, ram,
                lambda line: self.signals_log.emit(line),
                instance_id=profile["instance_key"], java_path=java_path,
                width=width, height=height, jvm_args=jvm_args,
            )
            return {"kind": "game_exit", "return_code": return_code, "duration": int(time.time() - started)}

        self._start_task("Game launched", operation)

    def _persist_profile_field(self, profile_id: str, **fields) -> None:
        root = self._game_dir()
        records = instance_manager._read_registry(root)
        for record in records:
            if record.get("id") == profile_id and not record.get("override_for"):
                record.update(fields)
                break
        else:
            record = {"id": profile_id}
            record.update(fields)
            records.append(record)
        instance_manager._write_registry(root, records)

    def _select_skin(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(self, "Choose PNG player texture", "", "PNG skin (*.png)")
        if not selected:
            return
        try:
            size = skin_manager.validate_skin(selected)
            self.config_data["skin_path"] = selected
            self.config_data["skin_size"] = f"{size[0]}×{size[1]}"
            profile = self._active_profile()
            if profile:
                profile["skin_path"] = selected
                self._persist_profile_field(profile["id"], skin_path=selected)
            self._save_config()
            self._update_skin_preview()
        except (ValueError, OSError) as exc:
            QMessageBox.critical(self, "Invalid Skin", str(exc))

    def _update_skin_preview(self) -> None:
        if not hasattr(self, "skin_texture_label"):
            return
        profile = self._active_profile()
        source = str((profile or {}).get("skin_path") or self.config_data.get("skin_path", ""))
        if not source or not Path(source).is_file():
            self.skin_texture_label.set_placeholder("PNG\n64 × 64")
            self.skin_head_label.set_placeholder("N")
            if hasattr(self, "profile_skin_head"):
                self.profile_skin_head.set_placeholder("N")
            if hasattr(self, "skin_3d_label"):
                self.skin_3d_label.set_placeholder("No skin")
            if hasattr(self, "skin_3d_caption"):
                self.skin_3d_caption.setText("Select a skin to see the 3D preview.")
            self.skin_caption.setText("Choose a local skin")
            self.skin_caption.setStyleSheet(f"color: {END_MUTED}; font-size: 13px; font-weight: bold; background: transparent;")
            self._skin_cache_key = None
            return

        cache_key = (source, Path(source).stat().st_mtime)
        if getattr(self, "_skin_cache_key", None) == cache_key:
            return
        self._skin_cache_key = cache_key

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
            
            head = skin_manager.make_preview(source, 72)
            head_pix = self._pil_to_pixmap(head)
            self.skin_head_image = head_pix
            self.skin_head_label.setPixmap(
                head_pix.scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.skin_head_label.setText("")
            if hasattr(self, "profile_skin_head"):
                self.profile_skin_head.setPixmap(
                    head_pix.scaled(112, 112, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                )
                self.profile_skin_head.setText("")

            # 3D preview
            if hasattr(self, "skin_3d_label"):
                try:
                    img3d = skin_manager.make_3d_preview(source, 256)
                    pix3d = self._pil_to_pixmap(img3d)
                    self.skin_3d_label.setPixmap(pix3d.scaled(256, 256, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                    self.skin_3d_label.setText("")
                    if hasattr(self, "skin_3d_caption"):
                        self.skin_3d_caption.setText(Path(source).name)
                except (ValueError, OSError) as exc:
                    if hasattr(self, "skin_3d_caption"):
                        self.skin_3d_caption.setText(f"3D preview unavailable: {exc}")
        except (ValueError, OSError) as exc:
            self.skin_caption.setText(f"Skin unavailable: {exc}")
            self.skin_caption.setStyleSheet(
                f"color: {END_DANGER}; font-size: 13px; font-weight: bold; background: transparent;"
            )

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
        if hasattr(self, "skin_model_btn"):
            self.skin_model_btn.setText(new_value)
        if hasattr(self, "profile_skin_model_btn"):
            self.profile_skin_model_btn.setText(new_value)
        self._save_config()

    def _configure_skin(self) -> None:
        profile = self._active_profile()
        if not profile:
            QMessageBox.critical(self, "Skin", "First create and select an instance (Fabric, Forge, NeoForge or Quilt recommended).")
            return
        source = str(profile.get("skin_path") or self.config_data.get("skin_path", ""))
        if not source or not Path(source).is_file():
            QMessageBox.critical(self, "Skin", "Choose a PNG skin file first (Choose PNG), then press Apply Skin.")
            return
        try:
            game_version, loader = launcher_core.profile_details(
                self._game_dir(), str(profile.get("version") or profile.get("id", ""))
            )
        except Exception:
            game_version = str(profile.get("game_version") or "")
            loader = str(profile.get("loader") or "")
        if not game_version:
            game_version = str(profile.get("game_version") or "")
        if not loader or loader == "Vanilla":
            loader = str(profile.get("loader") or loader)
        if loader == "Vanilla":
            QMessageBox.critical(
                self, "Skin",
                "Local skins need a modded instance. Create a Fabric, Forge, NeoForge or Quilt "
                "instance, select it, then press Apply Skin again. Your chosen skin file is already saved.",
            )
            return
        root = self._profile_dir(profile)
        username = str(self.config_data.get("username", "Player"))
        model = str(self.config_data.get("skin_model", "Classic"))

        def operation():
            output = skin_manager.configure_skin(source, username, model, root, game_version, loader)
            self._persist_profile_field(profile["id"], skin_path=source)
            profile["skin_path"] = source
            return {"kind": "skin_configured", "path": str(output)}

        self._start_task("Configuring skin", operation)

    def _toggle_mod_enabled(self, path: Path, enabled: bool) -> None:
        current = path.suffix.lower() == ".jar"
        if current == enabled:
            self._installed_mods_profile = ""
            self._refresh_installed_mods()
            return
        try:
            active_dir = self._profile_dir()
        except ValueError as exc:
            QMessageBox.critical(self, "NeoLauncher", str(exc))
            self._installed_mods_profile = ""
            self._refresh_installed_mods()
            return
        try:
            mod_manager.toggle_mod(path, active_dir)
        except (OSError, ValueError) as exc:
            logger.warning("Mod toggle failed: %s", exc)
        finally:
            self._installed_mods_profile = ""
            self._refresh_installed_mods()

    def _open_mod_editor(self) -> None:
        try:
            root = self._profile_dir()
        except ValueError as exc:
            QMessageBox.critical(self, "NeoLauncher", str(exc))
            return
        config_dir = root / "config"
        if not config_dir.is_dir():
            QMessageBox.information(self, "Mod Editor", "No config folder found for this instance.")
            return
        files = sorted(
            (p for p in config_dir.rglob("*") if p.is_file() and p.suffix.lower() in {".json", ".toml", ".cfg", ".properties", ".txt", ".yaml", ".yml"}),
            key=lambda p: str(p.relative_to(config_dir)).lower(),
        )
        if not files:
            QMessageBox.information(self, "Mod Editor", "No editable config files found.")
            return

        from PyQt6.QtWidgets import QListWidget, QSplitter
        dialog = QDialog(self)
        dialog.setWindowTitle("Mod Config Editor")
        dialog.resize(720, 520)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        list_widget = QListWidget()
        for f in files:
            list_widget.addItem(str(f.relative_to(config_dir)))
        editor = QTextEdit()
        editor.setStyleSheet(
            "QTextEdit { background-color: %s; color: %s; border: 1px solid %s; border-radius: 8px; font-family: 'Consolas', monospace; font-size: 12px; }" % (END_PANEL, END_TEXT, END_BORDER)
        )
        splitter.addWidget(list_widget)
        splitter.addWidget(editor)
        splitter.setSizes([220, 500])
        layout.addWidget(splitter, stretch=1)

        current = {"path": None}

        def load_item(item):
            rel = item.text()
            path = config_dir / rel
            current["path"] = path
            try:
                editor.setPlainText(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError) as exc:
                editor.setPlainText("Failed to read file: %s" % exc)

        list_widget.currentItemChanged.connect(lambda cur, prev: load_item(cur) if cur else None)

        btn_row = QHBoxLayout()
        save_btn = EndButton("Save", variant="primary")
        save_btn.setFixedHeight(36)
        def save():
            path = current["path"]
            if path is None:
                return
            try:
                path.write_text(editor.toPlainText(), encoding="utf-8")
                QMessageBox.information(dialog, "Saved", "Saved %s." % path.name)
            except OSError as exc:
                QMessageBox.critical(dialog, "Save Failed", str(exc))
        save_btn.clicked.connect(save)
        btn_row.addWidget(save_btn)
        btn_row.addStretch(1)
        close_btn = EndButton("Close", variant="secondary")
        close_btn.setFixedHeight(36)
        close_btn.clicked.connect(dialog.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        if list_widget.count() > 0:
            list_widget.setCurrentRow(0)
        dialog.exec()

    def _refresh_installed_mods(self) -> None:
        if not hasattr(self, "installed_mods"):
            return
        profile = self._active_profile()
        pid = profile["id"] if profile else ""
        if pid == self._installed_mods_profile:
            return
        self._installed_mods_profile = pid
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

        status_badge = EndLabel("Enabled" if enabled else "Disabled", kind="muted")
        status_badge.setStyleSheet(
            f"font-size: 10px; font-weight: bold; color: #0d0d16; border-radius: 6px; padding: 3px 8px;"
            f" background-color: {END_STONE if enabled else END_DISABLED_BG};"
        )
        r_layout.addWidget(status_badge)

        enable_box = QCheckBox("Enabled")
        enable_box.setChecked(enabled)
        enable_box.setStyleSheet(
            f"QCheckBox {{ color: {END_TEXT}; font-size: 12px; background: transparent; }}"
        )
        enable_box.toggled.connect(lambda checked, p=path: self._toggle_mod_enabled(p, checked))
        r_layout.addWidget(enable_box)

        del_btn = EndButton("Delete", variant="danger")
        del_btn.setFixedSize(80, 30)
        del_btn.setStyleSheet(
            f"QPushButton {{ background-color: {END_DANGER_BG}; border-radius: 2px; "
            f"font-size: 11px; }} "
            f"QPushButton:hover {{ background-color: {END_DANGER_BG_HOVER}; }}"
        )
        del_btn.clicked.connect(lambda _: self._change_mod(path, True))
        r_layout.addWidget(del_btn)

        layout.addWidget(row)

    def _change_mod(self, path: Path, delete: bool) -> None:
        try:
            active_dir = self._profile_dir()
        except ValueError as exc:
            QMessageBox.critical(self, "NeoLauncher", str(exc))
            return
            
        if delete and QMessageBox.question(self, "Delete Mod?", f"File {path.name} will be permanently deleted.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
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
        if self._current_thread is not None and self._current_thread.isRunning():
            QTimer.singleShot(500, self._search_mods)
            return
        query = self.mod_query.text().strip()
        version = self.mod_version_menu.text()
        loader = self.mod_loader_menu.text()
        category = getattr(self, "mod_category", "All")
        index = getattr(self, "mod_sort", "relevance")
        project_type = getattr(self, "mod_project_type", "mod")
        source = getattr(self, "mod_source", "modrinth")

        self.mod_offset = 0
        self.mod_has_more = True
        offset0 = 0
        self.mod_search_params = {
            "query": query, "version": version, "loader": loader,
            "category": category, "index": index, "project_type": project_type,
            "source": source,
        }
        self._mod_append_next = False
        self._mod_loading = True

        def operation():
            if source == "curseforge":
                hits = mod_manager.search_curseforge(
                    query, version, loader,
                    str(self.config_data.get("curseforge_api_key", "")),
                    limit=self.mod_search_limit, offset=offset0,
                )
            else:
                hits = mod_manager.search_mods(
                    query, version, loader,
                    limit=self.mod_search_limit, offset=offset0,
                    category=category, index=index, project_type=project_type,
                )
            return {"kind": "mods_found", "hits": hits, "version": version, "loader": loader, "offset": offset0}

        if not self._start_task("Searching Modrinth", operation):
            self._mod_loading = False

    def _install_mod(self, hit: dict, version: str, loader: str) -> None:
        profile = self._active_profile()
        if not profile or profile.get("loader") != loader or profile.get("game_version") != version:
            match = next(
                (p for p in self.profiles
                 if p.get("kind") != "modpack" and p.get("loader") == loader and p.get("game_version") == version),
                None,
            )
            if match:
                profile = match
                self.selected_profile_id = match["id"]
                self.config_data["selected_profile"] = match["id"]
                self._save_config()
                self._update_home_profile()
            else:
                QMessageBox.critical(
                    self, "No Matching Instance",
                    f"This mod requires {loader} / Minecraft {version}.\nCreate a matching instance first.",
                )
                self._show_page("profiles")
                return
        if QMessageBox.question(self, "Install Mod?", f"{hit.get('title', 'This mod')} will be added to «{profile['name']}». Mods are third-party executable code. Continue?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
            
        target = self._profile_dir(profile)
        project_id = str(hit.get("project_id", ""))
        project_type = getattr(self, "mod_project_type", "mod")
        source = hit.get("source") or getattr(self, "mod_source", "modrinth")

        def operation():
            def progress_adapter(current: int, total: int) -> None:
                status_text = f"Downloading {hit.get('title', 'mod')}"
                self._progress_callback(status_text, current, total)
            if source == "curseforge":
                installed = mod_manager.install_curseforge_mod(
                    project_id, version, loader, target,
                    str(self.config_data.get("curseforge_api_key", "")), progress_adapter,
                )
            else:
                installed = mod_manager.install_mod(project_id, version, loader, target, progress_adapter,
                                                    project_type=project_type)
            return {"kind": "mod_installed", "title": hit.get("title", project_id), "path": str(installed)}

        self._start_task(f"Downloading {hit.get('title', 'mod')}", operation)

    def _search_packs(self) -> None:
        if self._current_thread is not None and self._current_thread.isRunning():
            QTimer.singleShot(500, self._search_packs)
            return
        query = self.pack_query.text().strip()
        index = getattr(self, "pack_sort", "relevance")

        self.pack_offset = 0
        self.pack_has_more = True
        offset0 = 0
        self.pack_search_params = {"query": query, "index": index}
        self._pack_append_next = False
        self._pack_loading = True

        def operation():
            hits = modpack_manager.search_modpacks(
                query, limit=self.pack_search_limit, offset=offset0, index=index,
            )
            return {"kind": "packs_found", "hits": hits, "offset": offset0}

        if not self._start_task("Searching modpacks", operation):
            self._pack_loading = False

    def _load_more_packs(self) -> None:
        if not getattr(self, "pack_has_more", False):
            return
        if getattr(self, "_pack_loading", False):
            return
        if self._current_thread is not None and self._current_thread.isRunning():
            QTimer.singleShot(700, self._load_more_packs)
            return
        params = getattr(self, "pack_search_params", None)
        if not params:
            return
        offset0 = self.pack_offset
        self._pack_append_next = True
        self._pack_loading = True

        def operation():
            hits = modpack_manager.search_modpacks(
                params["query"], limit=self.pack_search_limit,
                offset=offset0, index=params.get("index", "relevance"),
            )
            return {"kind": "packs_found", "hits": hits, "offset": offset0}

        if not self._start_task("Loading more modpacks", operation):
            self._pack_loading = False
            self._pack_append_next = False

    def _on_pack_scroll(self, value: int) -> None:
        if not getattr(self, "pack_has_more", False):
            return
        if getattr(self, "_pack_loading", False):
            return
        bar = self.sender()
        if bar is None:
            return
        if value >= bar.maximum() - 15:
            timer = getattr(self, "_pack_scroll_timer", None)
            if timer is not None:
                timer.start()
            else:
                self._load_more_packs()

    def _open_pack_sort_menu(self) -> None:
        options = [
            ("relevance", "Popular"),
            ("downloads", "Downloads"),
            ("follows", "Followers"),
            ("newest", "Newest"),
            ("updated", "Updated"),
        ]
        window = QDialog(self)
        window.setWindowTitle("Sort · NeoLauncher")
        window.resize(320, 380)
        window.setMinimumSize(280, 280)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        title = EndLabel("Sort", kind="text")
        title.setStyleSheet("font-size: 22px; font-weight: bold; background: transparent;")
        w_layout.addWidget(title)
        w_layout.addSpacing(12)

        current = getattr(self, "pack_sort", "relevance")
        for key, label in options:
            active = key == current
            btn = EndButton(f"{'● ' if active else ''}{label}", variant="primary" if active else "ghost")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, k=key, l=label: self._set_pack_sort(k, l, window))
            w_layout.addWidget(btn)
        w_layout.addStretch(1)
        window.exec()

    def _set_pack_sort(self, key: str, label: str, window: QDialog) -> None:
        self.pack_sort = key
        self.pack_sort_menu.setText(label)
        window.accept()
        self._search_packs()

    def _install_pack(self, hit: dict) -> None:
        name = str(hit.get("title", hit.get("slug", "modpack")))
        if QMessageBox.question(self, "Install Modpack?", f"NeoLauncher will download and extract «{name}» into an isolated instance. Modpack mods are executable code. Install only packs you trust.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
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
            self._profile_list_card(self.profile_list, profile)

    def _profile_list_card(self, parent, profile: dict) -> QFrame:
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
            miss.setStyleSheet(f"font-size: 10px; color: {END_DANGER}; background: transparent;")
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

        rename_btn = EndButton("Rename", variant="ghost")
        rename_btn.setFixedSize(80, 28)
        rename_btn.clicked.connect(lambda _: self._rename_profile(profile["id"]))
        a_layout.addWidget(rename_btn)

        reinstall_btn = EndButton("Reinstall", variant="ghost")
        reinstall_btn.setFixedSize(90, 28)
        reinstall_btn.clicked.connect(lambda _: self._clean_install_profile(profile))
        a_layout.addWidget(reinstall_btn)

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
        if QMessageBox.question(self, "Clean Temporary Data?", f"For «{profile['name']}» only logs, crash-reports, and screenshots will be deleted. Saves and mods remain.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return

        def operation():
            size = instance_manager.clean_instance_data(self._game_dir(), profile)
            return {"kind": "cleaned", "size": size}

        self._start_task("Cleaning instance", operation)

    def _remove_profile(self, profile: dict) -> None:
        if QMessageBox.question(self, "Delete Instance?", f"Instance «{profile['name']}», its mods, saves, and settings will be deleted. Shared Minecraft libraries are not deleted.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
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
        else:
            self.image_widgets = {key: value for key, value in self.image_widgets.items() if key[0] != "pack"}
            self.image_refs = {key: value for key, value in self.image_refs.items() if key[0] != "pack"}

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
        max_cols = 3
        stems = self._installed_stems() if kind == "mod" else set()

        for hit in hits:
            project_id = str(hit.get("project_id", hit.get("slug", "")))

            if kind == "mod":
                compatible = self._check_mod_compat(hit, mod_version, mod_loader)
                installed = self._is_mod_installed(project_id, stems)
                card = self._mod_card(hit, mod_version, mod_loader, installed=installed,
                                      compatible=compatible,
                                      on_install=lambda item: self._install_mod(item, mod_version, mod_loader))
            else:
                card = self._pack_card(hit, on_install=self._install_pack)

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
        stems = self._installed_stems()

        col = 0
        row = 0
        while layout.itemAtPosition(row, col) is not None:
            col += 1
            if col >= 3:
                col = 0
                row += 1

        for hit in hits:
            project_id = str(hit.get("project_id", hit.get("slug", "")))
            compatible = self._check_mod_compat(hit, mod_version, mod_loader)
            installed = self._is_mod_installed(project_id, stems)
            card = self._mod_card(hit, mod_version, mod_loader, installed=installed,
                                  compatible=compatible,
                                  on_install=lambda item: self._install_mod(item, mod_version, mod_loader))
            layout.addWidget(card, row, col)
            col += 1
            if col >= 3:
                col = 0
                row += 1

    def _append_pack_cards(self, hits: list[dict]) -> None:
        layout = self.pack_results.layout()
        col = 0
        row = 0
        while layout.itemAtPosition(row, col) is not None:
            col += 1
            if col >= 3:
                col = 0
                row += 1

        for hit in hits:
            card = self._pack_card(hit, on_install=self._install_pack)
            layout.addWidget(card, row, col)
            col += 1
            if col >= 3:
                col = 0
                row += 1

    def _load_more_mods(self) -> None:
        if not self.mod_has_more:
            return
        if getattr(self, "_mod_loading", False):
            return
        if not self.mod_search_params:
            return
        if self._current_thread is not None and self._current_thread.isRunning():
            QTimer.singleShot(700, self._load_more_mods)
            return
        p = self.mod_search_params
        offset0 = self.mod_offset
        self._mod_append_next = True
        self._mod_loading = True

        def operation():
            if p.get("source") == "curseforge":
                hits = mod_manager.search_curseforge(
                    p["query"], p["version"], p["loader"],
                    str(self.config_data.get("curseforge_api_key", "")),
                    limit=self.mod_search_limit, offset=offset0,
                )
            else:
                hits = mod_manager.search_mods(
                    p["query"], p["version"], p["loader"],
                    limit=self.mod_search_limit, offset=offset0,
                    category=p.get("category", "All"), index=p.get("index", "relevance"),
                    project_type=p.get("project_type", "mod"),
                )
            return {"kind": "mods_found", "hits": hits, "version": p["version"], "loader": p["loader"],
                    "offset": offset0}

        if not self._start_task("Loading more mods", operation):
            self._mod_loading = False
            self._mod_append_next = False

    def _on_mod_scroll(self, value: int) -> None:
        if not self.mod_has_more:
            return
        if getattr(self, "_mod_loading", False):
            return
        bar = self.sender()
        if bar is None:
            return
        if value >= bar.maximum() - 15:
            timer = getattr(self, "_mod_scroll_timer", None)
            if timer is not None:
                timer.start()
            else:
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

    def _installed_stems(self) -> set[str]:
        profile = self._active_profile()
        if not profile:
            return set()
        instance_dir = instance_manager.profile_directory(Path(self._game_dir()), profile)
        stems = set()
        for sub in mod_manager.PROJECT_DIRS.values():
            directory = instance_dir / sub
            if not directory.is_dir():
                continue
            for item in directory.iterdir():
                if item.is_file() and item.suffix.lower() in {".jar", ".zip"}:
                    stems.add(item.stem.lower())
        return stems

    def _is_mod_installed(self, project_id: str, stems: set[str] | None = None) -> bool:
        if stems is None:
            stems = self._installed_stems()
        needle = project_id.lower()
        return any(needle in stem for stem in stems)

    def _open_mod_version_menu(self) -> None:
        if not self.remote_versions:
            self._refresh_launcher_data()
        versions = list(self.remote_versions)
        if not versions:
            QMessageBox.information(self, "Version", "Version list unavailable. Check your internet connection.")
            return

        window = QDialog(self)
        window.setWindowTitle("Minecraft Version · NeoLauncher")
        window.resize(420, 560)
        window.setMinimumSize(360, 360)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        title = EndLabel("Version to search mods for", kind="text")
        title.setStyleSheet("font-size: 22px; font-weight: bold; background: transparent;")
        w_layout.addWidget(title)
        w_layout.addSpacing(2)
        sub = EndLabel(f"Available versions: {len(versions)}", kind="muted")
        sub.setStyleSheet("background: transparent;")
        w_layout.addWidget(sub)
        w_layout.addSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        content = QFrame()
        content.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(content)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(4)
        for ver in versions:
            btn = EndButton(ver, variant="ghost")
            btn.setFixedHeight(34)
            btn.clicked.connect(lambda checked, v=ver: self._select_mod_version(v, window))
            c_layout.addWidget(btn)
        scroll.setWidget(content)
        w_layout.addWidget(scroll, stretch=1)
        window.exec()

    def _select_mod_version(self, version: str, window: QDialog) -> None:
        self.mod_version_menu.setText(version)
        window.accept()
        self._search_mods()

    def _open_mod_sort_menu(self) -> None:
        options = [
            ("relevance", "Popular"),
            ("downloads", "Downloads"),
            ("follows", "Followers"),
            ("newest", "Newest"),
            ("updated", "Updated"),
        ]
        window = QDialog(self)
        window.setWindowTitle("Sort · NeoLauncher")
        window.resize(320, 380)
        window.setMinimumSize(280, 280)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        title = EndLabel("Sort", kind="text")
        title.setStyleSheet("font-size: 22px; font-weight: bold; background: transparent;")
        w_layout.addWidget(title)
        w_layout.addSpacing(12)

        current = getattr(self, "mod_sort", "relevance")
        for key, label in options:
            active = key == current
            btn = EndButton(f"{'● ' if active else ''}{label}", variant="primary" if active else "ghost")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, k=key, l=label: self._set_mod_sort(k, l, window))
            w_layout.addWidget(btn)
        w_layout.addStretch(1)
        window.exec()

    def _set_mod_sort(self, key: str, label: str, window: QDialog) -> None:
        self.mod_sort = key
        self.mod_sort_menu.setText(label)
        window.accept()
        self._search_mods()

    def _open_mod_type_menu(self) -> None:
        options = [
            ("mod", "Mods"),
            ("shader", "Shaders"),
            ("resourcepack", "Resource Packs"),
            ("datapack", "Data Packs"),
        ]
        window = QDialog(self)
        window.setWindowTitle("Project Type · NeoLauncher")
        window.resize(320, 360)
        window.setMinimumSize(280, 260)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        title = EndLabel("Project Type", kind="text")
        title.setStyleSheet("font-size: 22px; font-weight: bold; background: transparent;")
        w_layout.addWidget(title)
        w_layout.addSpacing(12)

        current = getattr(self, "mod_project_type", "mod")
        for key, label in options:
            active = key == current
            btn = EndButton(f"{'● ' if active else ''}{label}", variant="primary" if active else "ghost")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, k=key, l=label: self._set_mod_type(k, l, window))
            w_layout.addWidget(btn)
        w_layout.addStretch(1)
        window.exec()

    def _set_mod_type(self, key: str, label: str, window: QDialog) -> None:
        self.mod_project_type = key
        self.mod_type_menu.setText(label)
        window.accept()
        self._search_mods()

    def _open_mod_source_menu(self) -> None:
        window = QDialog(self)
        window.setWindowTitle("Source · NeoLauncher")
        window.resize(320, 300)
        window.setMinimumSize(280, 220)
        window.setStyleSheet(f"QDialog {{ background-color: {END_BG}; }}")

        w_layout = QVBoxLayout(window)
        w_layout.setContentsMargins(20, 16, 20, 16)
        w_layout.setSpacing(0)

        title = EndLabel("Source", kind="text")
        title.setStyleSheet("font-size: 22px; font-weight: bold; background: transparent;")
        w_layout.addWidget(title)
        w_layout.addSpacing(2)
        sub = EndLabel("CurseForge needs an API key in config.json", kind="muted")
        sub.setStyleSheet("background: transparent;")
        w_layout.addWidget(sub)
        w_layout.addSpacing(12)

        current = getattr(self, "mod_source", "modrinth")
        for key, label in (("modrinth", "Modrinth"), ("curseforge", "CurseForge")):
            active = key == current
            btn = EndButton(f"{'● ' if active else ''}{label}", variant="primary" if active else "ghost")
            btn.setFixedHeight(40)
            btn.clicked.connect(lambda checked, k=key, l=label: self._set_mod_source(k, l, window))
            w_layout.addWidget(btn)
        w_layout.addStretch(1)
        window.exec()

    def _set_mod_source(self, key: str, label: str, window: QDialog) -> None:
        if key == "curseforge" and not str(self.config_data.get("curseforge_api_key", "")).strip():
            QMessageBox.critical(
                self, "CurseForge",
                "Add curseforge_api_key to config.json to use the CurseForge API.",
            )
            return
        self.mod_source = key
        self.mod_source_menu.setText(label)
        window.accept()
        self._search_mods()

    def _open_mod_detail(self, hit: dict, version: str, loader: str) -> None:
        dialog = mod_detail.ModDetailDialog(
            hit, "mod", self,
            on_install=lambda item: self._install_mod(item, version, loader),
            version=version, loader=loader,
        )
        dialog.exec()

    def _open_pack_detail(self, hit: dict) -> None:
        dialog = mod_detail.ModDetailDialog(
            hit, "pack", self,
            on_install=self._install_pack,
        )
        dialog.exec()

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
        self._search_mods()

    def _queue_icon(self, kind: str, project_id: str, url: str) -> None:
        cached = self._icon_mem_cache.get(project_id)
        if cached is not None:
            self.signals_icon.emit(kind, project_id, cached)
            return
        key = (kind, project_id)
        if key in self._icon_inflight:
            return
        self._icon_inflight.add(key)
        future = self.image_pool.submit(mod_manager.fetch_project_icon, url)

        def completed(job, key=key, kind=kind, project_id=project_id) -> None:
            self._icon_inflight.discard(key)
            try:
                data = job.result()
            except Exception:
                return
            self._icon_mem_cache[project_id] = data
            while len(self._icon_mem_cache) > 300:
                self._icon_mem_cache.pop(next(iter(self._icon_mem_cache)), None)
            self.signals_icon.emit(kind, project_id, data)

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
            if hasattr(label, "set_image"):
                label.set_image(pixmap)
            else:
                target = label.size()
                if target.width() <= 0 or target.height() <= 0:
                    target = label.sizeHint()
                label.setPixmap(
                    pixmap.scaled(target, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
                )
                label.setText("")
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
            self._profile_list_card(self.installed_packs, profile)

    def _empty_state(self, parent, text: str) -> None:
        layout = parent.layout()
        lbl = EndLabel(text, kind="muted")
        lbl.setStyleSheet("font-size: 12px; background: transparent;")
        layout.addWidget(lbl)

    def _import_local_pack(self) -> None:
        archive, _ = QFileDialog.getOpenFileName(self, "Import Modrinth Modpack", "", "Modrinth pack (*.mrpack)")
        if not archive:
            return
        if QMessageBox.question(self, "Import Modpack?", "NeoLauncher will verify the .mrpack, download required files, and create an isolated instance. Mods are executable code.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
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
        if QMessageBox.question(self, "Clear Cache?", "Only temporary NeoLauncher downloads will be deleted.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return

        def operation():
            size = instance_manager.clean_download_cache(self._game_dir())
            return {"kind": "cache_cleaned", "size": size}

        self._start_task("Clearing cache", operation)

    def _refresh_storage_info(self) -> None:
        now = time.time()
        cached = self._storage_cache.get("value")
        if cached is not None and now - self._storage_cache.get("at", 0.0) < 3.0:
            self._apply_storage(cached)
            return
        root = self._game_dir()
        future = self.image_pool.submit(self._compute_storage, root)
        future.add_done_callback(self._deliver_storage)

    def _compute_storage(self, root: Path):
        import shutil
        info = instance_manager.get_storage_info(root)
        try:
            free = shutil.disk_usage(info["game_dir"]).free
        except OSError:
            free = 0
        return info, free

    def _deliver_storage(self, job) -> None:
        try:
            payload = job.result()
        except Exception:
            return
        self._storage_cache = {"value": payload, "at": time.time()}
        self.signals_storage.emit(payload)

    signals_storage = pyqtSignal(object)

    @pyqtSlot(object)
    def _apply_storage(self, payload) -> None:
        if not hasattr(self, "storage_info"):
            return
        info, free = payload
        gb = lambda b: f"{b / (1024 ** 3):.1f} GB"
        self.storage_info.setText(
            f"Game dir: {gb(info['game_dir_size'])} | Cache: {gb(info['cache_size'])} | "
            f"Profiles: {info['profiles_count']} ({info['modpacks_count']} modpacks) | Free: {gb(free)}"
        )

    def _clean_all_temp(self) -> None:
        if QMessageBox.question(self, "Clean Temp Files?", "Deletes logs, crash-reports, screenshots, and download cache from all instances.\n" "Your mods, saves, and assets will NOT be touched.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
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
            self.java_status.setStyleSheet("color: {END_DANGER}; font-size: 13px; background: transparent;")

    def _install_java(self, version: str) -> None:
        api_url = next((u for lbl, v, u in JAVA_VERSIONS if v == version), None)
        if not api_url:
            return

        def operation():
            response = requests.get(
                api_url,
                params={"architecture": "x64", "image_type": "jdk", "os": "windows", "archive_type": "zip"},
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
            archive_path = java_dir / f"openjdk-{version}-windows-x64.zip"

            def java_progress(current: int, total: int) -> None:
                self._progress_callback(f"Downloading Java {version}", current, total)

            mod_manager.download_file(
                download_url, archive_path, max_bytes=512 * 1024 * 1024, progress=java_progress,
            )
            extract_dir = java_dir / f"openjdk-{version}-windows-x64"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(archive_path) as archive:
                extract_root = extract_dir.resolve()
                for member in archive.infolist():
                    member_path = (extract_root / member.filename).resolve()
                    if extract_root not in member_path.parents:
                        raise RuntimeError("Refusing to extract Java archive outside the managed directory")
                archive.extractall(extract_dir)
            archive_path.unlink(missing_ok=True)

            java_candidates = list(extract_dir.rglob("bin/java.exe"))
            if not java_candidates:
                raise RuntimeError("Downloaded Java archive does not contain bin/java.exe")
            java_executable = java_candidates[0]
            self.config_data["java_path"] = str(java_executable)
            self._save_config()
            return {"kind": "java_installed", "version": version, "path": str(java_executable)}

        self._start_task(f"Downloading Java {version}", operation)

    def _check_for_updates_silent(self, force: bool = False) -> None:
        if not force:
            elapsed = time.time() - self._last_update_check
            if elapsed < UPDATE_CHECK_INTERVAL:
                self._log(f"Update check skipped (last check {int(elapsed)}s ago).")
                return
        self._last_update_check = time.time()
        self._track("update_checks")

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
            self._track("instances_created")
            profile = self._active_profile()
            if profile:
                self._track_distinct("loaders_used", "loaders_seen", profile["loader"])
            self._log(f"Profile {result['profile_id']} installed.")
        elif kind == "mods_found":
            self._mod_loading = False
            if getattr(self, "_mod_append_next", False):
                self._append_mod_cards(result["hits"], result["version"], result["loader"])
            else:
                self._render_project_cards(self.mod_results, result["hits"], "mod", result["version"], result["loader"])
            self.mod_offset = result.get("offset", 0) + len(result["hits"])
            self.mod_has_more = len(result["hits"]) >= self.mod_search_limit
            self._mod_append_next = False
            if hasattr(self, "mod_count_label"):
                self.mod_count_label.setText(f"{self.mod_offset} mods loaded")
            self._log(f"Modrinth: found {len(result['hits'])} mods.")
        elif kind == "packs_found":
            self._pack_loading = False
            if getattr(self, "_pack_append_next", False):
                self._append_pack_cards(result["hits"])
            else:
                self._render_project_cards(self.pack_results, result["hits"], "pack")
            self.pack_offset = result.get("offset", 0) + len(result["hits"])
            self.pack_has_more = len(result["hits"]) >= self.pack_search_limit
            self._pack_append_next = False
            if hasattr(self, "pack_count_label"):
                self.pack_count_label.setText(f"{self.pack_offset} modpacks loaded")
            self._log(f"Modrinth: found {len(result['hits'])} modpacks.")
        elif kind == "pack_installed":
            profile = result["profile"]
            self.selected_profile_id = profile["id"]
            self.config_data["selected_profile"] = profile["id"]
            self._save_config()
            self._refresh_launcher_data()
            self._track("modpacks_installed")
            self._show_page("home")
            self._log(f"Modpack «{profile['name']}» installed as a separate instance.")
        elif kind == "profile_renamed":
            self._refresh_launcher_data()
            self._log(f"Instance renamed: {result['name']}")
        elif kind == "profile_duplicated":
            self.selected_profile_id = result["profile"]["id"]
            self.config_data["selected_profile"] = result["profile"]["id"]
            self._save_config()
            self._refresh_launcher_data()
            self._log(f"Profile duplicated: {result['profile']['name']}")
        elif kind == "mod_installed":
            self._log(f"Mod {result['title']} installed in active instance.")
            self._installed_mods_profile = ""
            self._refresh_installed_mods()
            self._track("mods_installed")
            profile = self._active_profile()
            if profile:
                try:
                    installed = mod_manager.list_mods(self._profile_dir(profile))
                    enabled = [m for m in installed if m.suffix.lower() == ".jar"]
                    self._track_max("mods_enabled_max", len(enabled))
                except (OSError, ValueError):
                    pass
        elif kind == "mod_changed":
            self._log(result["message"])
            self._installed_mods_profile = ""
            self._refresh_installed_mods()
        elif kind == "skin_configured":
            self._log(f"Local skin configured: {result['path']}")
            self._refresh_installed_mods()
            self._track("skins_applied")
            self._refresh_skin_panel()
        elif kind == "game_exit":
            self._log(f"Minecraft exited (code {result['return_code']}).")
            self.audio.resume_music()
            self._track("game_launches")
            duration = int(result.get("duration", 0))
            if duration > 0:
                stats = self.config_data.setdefault("stats", {})
                stats["play_time_seconds"] = int(stats.get("play_time_seconds", 0)) + duration
                self._save_config()
                newly = self.achievements_engine.evaluate()
                self._announce_unlocks(newly)
            if int(result.get("return_code", 0)) != 0:
                self._track("game_crashes")
                profile = self._active_profile()
                if profile:
                    future = self.image_pool.submit(crash_analyzer.analyze, self._profile_dir(profile))
                    future.add_done_callback(self._deliver_crash)
        elif kind == "uninstalling":
            self._log(f"Uninstalling: removed {result['removed']} instances.")
            self._self_delete()
        elif kind == "mods_exported":
            self._log(f"Exported {result['count']} files to {result['path']}")
        elif kind == "mods_imported":
            self._log(f"Imported {result['count']} files.")
            self._installed_mods_profile = ""
            self._refresh_installed_mods()
        elif kind in {"cleaned", "cache_cleaned", "temp_cleaned"}:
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
            self._track_distinct("java_versions", "java_seen", str(result["version"]))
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
            self.update_status.setStyleSheet("color: {END_DANGER}; font-size: 14px; background: transparent;")
            self.update_info.setText(result.get("error", "Unknown error"))
            self.check_update_btn.setEnabled(True)
            self.check_update_btn.setText("Check for Updates")

    def _self_delete(self) -> None:
        import subprocess
        import sys
        exe = sys.executable
        try:
            if paths.is_frozen():
                subprocess.Popen(
                    f'timeout /t 3 >nul & del /f /q "{exe}"',
                    shell=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        except OSError:
            pass
        self.close()

    def _refresh_settings(self) -> None:
        if hasattr(self, "cfg_username"):
            self.cfg_username.setText(str(self.config_data.get("username", "Player")))
            self.cfg_gamedir.setText(str(self.config_data.get("game_dir", "")))
            self.cfg_ram.setText(str(self.config_data.get("ram_gb", 4)))
            self.cfg_java.setText(str(self.config_data.get("java_path", "")))
            self.cfg_cf_key.setText(str(self.config_data.get("curseforge_api_key", "")))
            self.cfg_music.setChecked(bool(self.config_data.get("background_music", True)))
            self.cfg_sfx.setChecked(bool(self.config_data.get("easter_egg_sound", True)))
            self.cfg_autobackup.setChecked(bool(self.config_data.get("auto_backup_saves", True)))

    def _deliver_crash(self, job) -> None:
        try:
            payload = job.result()
        except Exception:
            return
        self.signals_crash.emit(payload)

    signals_crash = pyqtSignal(object)

    @pyqtSlot(object)
    def _show_crash_hint(self, payload) -> None:
        title = payload.get("title", "Game Crashed")
        hint = payload.get("hint", "")
        mod = payload.get("mod")
        if mod:
            hint = hint + f"\n\nSuspected mod: {mod}"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(hint)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        if mod:
            disable_btn = box.addButton("Disable suspected mod", QMessageBox.ButtonRole.ActionRole)
        open_btn = box.addButton("Open instance folder", QMessageBox.ButtonRole.ActionRole)
        box.exec()
        clicked = box.clickedButton()
        if mod and clicked is disable_btn:
            try:
                profile = self._active_profile()
                if profile:
                    for pth in mod_manager.list_mods(self._profile_dir(profile)):
                        if mod.lower() in pth.name.lower():
                            mod_manager.toggle_mod(pth, self._profile_dir(profile))
                            self._log(f"Disabled mod: {pth.name}")
                    self._installed_mods_profile = ""
                    self._refresh_installed_mods()
            except (OSError, ValueError) as exc:
                QMessageBox.critical(self, "NeoLauncher", str(exc))
        if clicked is open_btn:
            try:
                import os
                os.startfile(str(self._profile_dir()))
            except (OSError, AttributeError):
                pass

    def _download_update(self) -> None:
        QMessageBox.information(
            self, "Update", f"Please visit https://github.com/{GITHUB_REPO}/releases to download the latest NeoLauncher version."
        )

    def closeEvent(self, event) -> None:
        self.audio.stop()
        if self._current_thread is not None:
            self._current_thread.quit()
            self._current_thread.wait(1000)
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
