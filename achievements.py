"""Achievement engine: persistent stats tracking + condition-based unlocks.

Every achievement is unlocked ONLY through its condition (stat >= target).
Stats are stored in config.json under "stats" and updated via track()/set_max()/
track_distinct()/touch_day(). Unlocked achievements are stored under
config["achievements"] with unlock timestamps.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("achievements")

TIER_COLORS = {
    "bronze": "#cd7f32",
    "silver": "#c0c0c0",
    "gold": "#ffd700",
    "diamond": "#4dd0e1",
}

DEFAULT_STATS = {
    "launches": 0,
    "days_active": 0,
    "instances_created": 0,
    "mods_installed": 0,
    "mods_enabled_max": 0,
    "modpacks_installed": 0,
    "game_launches": 0,
    "game_crashes": 0,
    "play_time_seconds": 0,
    "skins_applied": 0,
    "skins_distinct": 0,
    "java_versions": 0,
    "loaders_used": 0,
    "update_checks": 0,
}

ACHIEVEMENTS = [
    {"id": "first_launch", "title": "First Launch", "desc": "Launch NeoLauncher for the first time", "icon": "progress icon/Ender_Pearl_Hover.png.png", "tier": "bronze", "stat": "launches", "target": 1, "category": "Launcher"},
    {"id": "regular", "title": "Regular Player", "desc": "Visit on 7 different days", "icon": "progress icon/Food_Reserves.png", "tier": "silver", "stat": "days_active", "target": 7, "category": "Launcher"},
    {"id": "veteran", "title": "Veteran", "desc": "Visit on 30 different days", "icon": "progress icon/Reckless.png", "tier": "gold", "stat": "days_active", "target": 30, "category": "Launcher"},
    {"id": "first_instance", "title": "First Instance", "desc": "Create your first Minecraft instance", "icon": "progress icon/Ambush.png", "tier": "bronze", "stat": "instances_created", "target": 1, "category": "Instances"},
    {"id": "instance_manager", "title": "Instance Manager", "desc": "Create 5 instances", "icon": "progress icon/Looting.png", "tier": "silver", "stat": "instances_created", "target": 5, "category": "Instances"},
    {"id": "first_mod", "title": "First Mod", "desc": "Install your first mod", "icon": "progress icon/Chain_Reaction.png", "tier": "bronze", "stat": "mods_installed", "target": 1, "category": "Mods"},
    {"id": "mod_collector", "title": "Collector", "desc": "Enable 5+ mods in one instance", "icon": "progress icon/Looting.png", "tier": "silver", "stat": "mods_enabled_max", "target": 5, "category": "Mods"},
    {"id": "mod_hoarder", "title": "Stockpile", "desc": "Enable 15+ mods in one instance", "icon": "progress icon/Enchantment.png", "tier": "gold", "stat": "mods_enabled_max", "target": 15, "category": "Mods"},
    {"id": "mod_addict", "title": "Mod Addict", "desc": "Install 30 mods in total", "icon": "progress icon/Enchantment.png", "tier": "diamond", "stat": "mods_installed", "target": 30, "category": "Mods"},
    {"id": "first_modpack", "title": "First Modpack", "desc": "Install your first modpack", "icon": "progress icon/Enchantment.png", "tier": "bronze", "stat": "modpacks_installed", "target": 1, "category": "Modpacks"},
    {"id": "pack_rat", "title": "Pack Collector", "desc": "Install 3 modpacks", "icon": "progress icon/Looting.png", "tier": "silver", "stat": "modpacks_installed", "target": 3, "category": "Modpacks"},
    {"id": "first_game", "title": "In Game", "desc": "Launch Minecraft for the first time", "icon": "progress icon/Ender_Pearl_Hover.png.png", "tier": "bronze", "stat": "game_launches", "target": 1, "category": "Game"},
    {"id": "game_crashed", "title": "Game Crashed", "desc": "Minecraft closed with an error", "icon": "progress icon/Reckless.png", "tier": "bronze", "stat": "game_crashes", "target": 1, "category": "Game"},
    {"id": "survivor", "title": "Survivor", "desc": "Launch the game 10 times", "icon": "progress icon/Ambush.png", "tier": "silver", "stat": "game_launches", "target": 10, "category": "Game"},
    {"id": "long_play", "title": "Long Player", "desc": "Spend 10+ hours in game", "icon": "progress icon/Food_Reserves.png", "tier": "gold", "stat": "play_time_seconds", "target": 36000, "category": "Game"},
    {"id": "marathon", "title": "Marathoner", "desc": "Spend 50+ hours in game", "icon": "progress icon/Reckless.png", "tier": "diamond", "stat": "play_time_seconds", "target": 180000, "category": "Game"},
    {"id": "skin_stylist", "title": "Stylist", "desc": "Apply your custom skin for the first time", "icon": "progress icon/Chain_Reaction.png", "tier": "bronze", "stat": "skins_applied", "target": 1, "category": "Skins"},
    {"id": "skin_collector", "title": "Wardrobe", "desc": "Apply 5 different skins", "icon": "progress icon/Looting.png", "tier": "silver", "stat": "skins_distinct", "target": 5, "category": "Skins"},
    {"id": "java_baker", "title": "Java Baker", "desc": "Install Java via the launcher", "icon": "progress icon/Enchantment.png", "tier": "bronze", "stat": "java_versions", "target": 1, "category": "Java"},
    {"id": "java_master", "title": "Java Master", "desc": "Install 2 Java versions", "icon": "progress icon/Enchantment.png", "tier": "silver", "stat": "java_versions", "target": 2, "category": "Java"},
    {"id": "loader_explorer", "title": "Explorer", "desc": "Use 3 different mod loaders", "icon": "progress icon/Ambush.png", "tier": "silver", "stat": "loaders_used", "target": 3, "category": "Launcher"},
    {"id": "updater", "title": "Stay Connected", "desc": "Check for launcher updates", "icon": "progress icon/Food_Reserves.png", "tier": "bronze", "stat": "update_checks", "target": 1, "category": "Launcher"},
]

ACHIEVEMENTS_BY_ID = {a["id"]: a for a in ACHIEVEMENTS}


class AchievementEngine:
    """Tracks stats and unlocks achievements strictly by conditions."""

    def __init__(self, config: dict, save_callback) -> None:
        self.config = config
        self._save = save_callback
        stats = config.setdefault("stats", {})
        for key, value in DEFAULT_STATS.items():
            stats.setdefault(key, value)
        config.setdefault("achievements", [])
        self._last_day = str(config.get("stats", {}).get("_last_day", ""))

    def _persist(self) -> None:
        try:
            self._save()
        except Exception as exc:
            logger.error("Failed to persist achievements: %s", exc)

    def track(self, key: str, amount: int = 1) -> list[dict]:
        stats = self.config["stats"]
        if key not in DEFAULT_STATS:
            raise KeyError(f"Unknown achievement statistic: {key}")
        try:
            current = int(stats.get(key, 0))
            increment = int(amount)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid achievement statistic value: {key}") from exc
        if increment < 0:
            raise ValueError("Achievement statistic increments cannot be negative.")
        stats[key] = current + increment
        self._persist()
        return self.evaluate()

    def set_max(self, key: str, value: int) -> list[dict]:
        stats = self.config["stats"]
        if key not in DEFAULT_STATS:
            raise KeyError(f"Unknown achievement statistic: {key}")
        try:
            maximum = int(value)
            current = int(stats.get(key, 0))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid achievement statistic value: {key}") from exc
        if maximum < 0:
            raise ValueError("Achievement statistic values cannot be negative.")
        if maximum > current:
            stats[key] = maximum
            self._persist()
            return self.evaluate()
        return []

    def track_distinct(self, key: str, seen_key: str, value: str) -> list[dict]:
        stats = self.config["stats"]
        if key not in DEFAULT_STATS:
            raise KeyError(f"Unknown achievement statistic: {key}")
        seen = stats.setdefault(seen_key, [])
        if not isinstance(seen, list):
            seen = []
            stats[seen_key] = seen
        if value and value not in seen:
            seen.append(value)
            stats[key] = len(seen)
            self._persist()
            return self.evaluate()
        return []

    def touch_day(self) -> list[dict]:
        today = datetime.now().strftime("%Y-%m-%d")
        stats = self.config["stats"]
        if self._last_day != today:
            self._last_day = today
            stats["_last_day"] = today
            days = stats.setdefault("days_active_dates", [])
            if not isinstance(days, list):
                days = []
                stats["days_active_dates"] = days
            if today not in days:
                days.append(today)
            stats["days_active"] = len(days)
            self._persist()
            return self.evaluate()
        return []

    def unlocked_ids(self) -> set[str]:
        return {
            a.get("id")
            for a in self.config.get("achievements", [])
            if isinstance(a, dict)
        }

    def progress(self, ach: dict) -> tuple[int, int, bool, str]:
        stats = self.config["stats"]
        try:
            current = int(stats.get(ach["stat"], 0))
        except (TypeError, ValueError):
            current = 0
        target = int(ach["target"])
        unlocked = ach["id"] in self.unlocked_ids()
        date = ""
        if unlocked:
            for a in self.config.get("achievements", []):
                if isinstance(a, dict) and a.get("id") == ach["id"]:
                    date = str(a.get("unlocked_at", ""))[:10]
                    break
        return current, target, unlocked, date

    def evaluate(self) -> list[dict]:
        unlocked = self.unlocked_ids()
        stats = self.config["stats"]
        newly = []
        for ach in ACHIEVEMENTS:
            if ach["id"] in unlocked:
                continue
            try:
                current = int(stats.get(ach["stat"], 0))
            except (TypeError, ValueError):
                current = 0
            if current >= int(ach["target"]):
                record = {
                    "id": ach["id"],
                    "title": ach["title"],
                    "desc": ach["desc"],
                    "icon": ach["icon"],
                    "tier": ach["tier"],
                    "unlocked_at": datetime.now().isoformat(),
                }
                self.config.setdefault("achievements", []).append(record)
                newly.append(record)
        if newly:
            self._persist()
        return newly

    def snapshot(self) -> dict:
        return dict(self.config["stats"])


def format_play_time(seconds: int) -> str:
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def icon_path(icon_name: str) -> Path:
    import paths
    return paths.app_dir() / "icons" / icon_name