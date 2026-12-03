"""Parse Minecraft crash reports / latest.log and produce a clear Ukrainian hint."""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger("crash_analyzer")


def _newest_crash(instance_dir: Path) -> Path | None:
    crash_dir = instance_dir / "crash-reports"
    if not crash_dir.is_dir():
        return None
    files = [p for p in crash_dir.iterdir() if p.is_file() and p.suffix.lower() == ".txt"]
    if not files:
        return None
    return max(files, key=lambda p: p.stat().st_mtime)


def _tail(path: Path, limit: int = 400) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return "".join(handle.readlines()[-limit:])
    except OSError:
        return ""


def analyze(instance_dir: str | Path) -> dict:
    """Return {'title': str, 'hint': str} with a human-readable Ukrainian explanation."""
    root = Path(instance_dir)
    crash = _newest_crash(root)
    log = root / "logs" / "latest.log"
    text = ""
    source = ""
    if crash is not None:
        text = _tail(crash, 500)
        source = crash.name
    if not text and log.is_file():
        text = _tail(log, 500)
        source = "latest.log"
    if not text:
        return {"title": "Гру завершено з помилкою", "hint": "Не вдалося знайти crash-report або latest.log."}

    lowered = text.lower()

    if "outofmemoryerror" in lowered or "java heap space" in lowered:
        return {
            "title": "Недостатньо оперативної пам'яті",
            "hint": "Гра витратила всю виділену RAM. Збільште повзунок RAM у профілі (4–8 ГБ) та приберіть важкі моди/шейдери.",
        }
    if "requires java" in lowered or "incompatible java" in lowered or "unsupported class" in lowered:
        match = re.search(r"requires java (\d+)", lowered) or re.search(r"java (\d+)", lowered)
        version = match.group(1) if match else "?"
        return {
            "title": "Несумісна версія Java",
            "hint": f"Мод або гра вимагає Java {version}. Встановіть відповідну версію на вкладці Java (8/17/21) та виберіть її.",
        }
    if "incompatible" in lowered and "mod" in lowered:
        match = re.search(r"incompatible mod:?\s*([^\n]+)", lowered)
        culprit = match.group(1).strip() if match else "невідомий мод"
        return {
            "title": "Несумісний мод",
            "hint": f"Виявлено несумісний мод: {culprit}. Вимкніть або видаліть його на вкладці Mods та перевірте версію гри.",
        }
    if "missing" in lowered and "dependency" in lowered:
        match = re.search(r"missing:?\s*([^\n]+)", lowered)
        dep = match.group(1).strip() if match else "залежність"
        return {
            "title": "Відсутня залежність",
            "hint": f"Не знайдено залежність: {dep}. Встановіть її (лаунчер підтягує required-залежності автоматично) або перевстановіть мод.",
        }
    if "fabric" in lowered and "loader" in lowered:
        return {
            "title": "Проблема із завантажувачем",
            "hint": "Схоже, мод не підтримує обраний завантажувач (Fabric/Forge). Виберіть інший loader у профілі або встановіть сумісний мод.",
        }
    match = re.search(r"modid:?\s*['\"]?([a-z0-9_-]+)", lowered)
    if match:
        return {
            "title": "Помилка мода",
            "hint": f"Найімовірніша причина — мод «{match.group(1)}». Оновіть його або вимкніть на вкладці Mods.",
        }
    return {
        "title": "Гра закрилася з помилкою",
        "hint": f"Джерело: {source}. Перевірте останні рядки логу та оновіть моди/версію гри.",
    }