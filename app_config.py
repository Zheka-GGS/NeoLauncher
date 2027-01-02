"""Launcher settings: loading, validation and atomic saving of config.json."""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

import launcher_core

logger = logging.getLogger("config")

LOADERS = ("Vanilla", "Fabric", "Forge", "NeoForge", "Quilt")

# -XX:+IgnoreUnrecognizedVMOptions lets one preset work on every Java version.
_IGNORE = "-XX:+IgnoreUnrecognizedVMOptions "
JVM_PRESETS = {
    "Default": "",
    "Balanced": _IGNORE + (
        "-XX:+UseG1GC -XX:MaxGCPauseMillis=150 -XX:+UnlockExperimentalVMOptions "
        "-XX:G1NewSizePercent=25 -XX:G1MaxNewSizePercent=35 -XX:+PerfDisableSharedMem"
    ),
    "Aikar's Flags": _IGNORE + (
        "-XX:+UseG1GC -XX:+ParallelRefProcEnabled -XX:MaxGCPauseMillis=200 "
        "-XX:+UnlockExperimentalVMOptions -XX:+DisableExplicitGC -XX:G1NewSizePercent=30 "
        "-XX:G1MaxNewSizePercent=40 -XX:G1HeapRegionSize=8M -XX:G1ReservePercent=20 "
        "-XX:G1HeapWastePercent=5 -XX:G1MixedGCCountTarget=4 -XX:InitiatingHeapOccupancyPercent=15 "
        "-XX:G1MixedGCLiveThresholdPercent=90 -XX:G1RSetUpdatingPauseTimePercent=5 "
        "-XX:SurvivorRatio=32 -XX:+PerfDisableSharedMem -XX:MaxTenuringThreshold=1"
    ),
    "Low-End PC": _IGNORE + (
        "-XX:+UseG1GC -XX:MaxGCPauseMillis=100 -XX:+UnlockExperimentalVMOptions "
        "-XX:G1NewSizePercent=15 -XX:G1MaxNewSizePercent=25 -XX:+PerfDisableSharedMem"
    ),
    "Generational ZGC (Java 21+)": _IGNORE + "-XX:+UseZGC -XX:+ZGenerational",
}


def _clamp(value, low: int, high: int, default: int) -> int:
    try:
        return min(high, max(low, int(value)))
    except (TypeError, ValueError):
        return default


class Config:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.warning = ""
        self.data: dict = {
            "username": "Player",
            "ram_gb": 4,
            "game_dir": str(launcher_core.default_game_directory()),
            "selected_profile": "",
            "skin_path": "",
            "skin_model": "Classic",
            "java_path": "",
            "jvm_preset": "Default",
            "window_width": 1280,
            "window_height": 720,
            "background_music": True,
            "easter_egg_sound": True,
            "auto_backup_saves": True,
            "check_mods_before_launch": True,
            "curseforge_api_key": "",
            "achievements": [],
        }
        self._load()

    def _load(self) -> None:
        try:
            if self.path.exists():
                if self.path.is_symlink() or self.path.stat().st_size > 1024 * 1024:
                    raise ValueError("config.json is a link or larger than 1 MB")
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(saved, dict):
                    raise ValueError("config.json is not an object")
                self.data.update(saved)
        except (OSError, ValueError) as exc:
            logger.warning("Could not load settings: %s", exc)
            self.warning = "config.json is damaged; default settings are used."
            try:
                if not self.path.is_symlink():
                    self.path.replace(self.path.with_name(self.path.name + ".bak"))
                    self.warning += " The old file was kept as config.json.bak."
            except OSError:
                pass
        self.data["ram_gb"] = _clamp(self.data.get("ram_gb"), 2, 32, 4)
        self.data["window_width"] = _clamp(self.data.get("window_width"), 320, 7680, 1280)
        self.data["window_height"] = _clamp(self.data.get("window_height"), 240, 4320, 720)
        if self.data.get("skin_model") not in ("Classic", "Slim"):
            self.data["skin_model"] = "Classic"
        if Path(str(self.data.get("java_path", ""))).suffix.lower() in (".msi", ".zip"):
            self.data["java_path"] = ""

    def __getitem__(self, key: str):
        return self.data[key]

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, **values) -> None:
        self.data.update(values)
        self.save()

    def save(self) -> None:
        temporary = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex}.tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(self.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(self.path)
        except OSError as exc:
            logger.error("Failed to save settings: %s", exc)
        finally:
            temporary.unlink(missing_ok=True)

    @property
    def game_dir(self) -> Path:
        return Path(str(self.data.get("game_dir") or launcher_core.default_game_directory())).expanduser()

    def jvm_args(self) -> str:
        return JVM_PRESETS.get(str(self.data.get("jvm_preset")), "")
