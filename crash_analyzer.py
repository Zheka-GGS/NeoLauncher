"""Parse Minecraft crash reports / latest.log and produce a clear hint."""

from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger("crash_analyzer")


def _newest_crash(instance_dir: Path, since: float = 0.0) -> Path | None:
    crash_dir = instance_dir / "crash-reports"
    if not crash_dir.is_dir():
        return None
    files = [p for p in crash_dir.iterdir()
             if p.is_file() and p.suffix.lower() == ".txt" and p.stat().st_mtime >= since]
    if not files:
        return None
    return max(files, key=lambda p: p.stat().st_mtime)


def _tail(path: Path, limit: int = 800) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()
            return "".join(lines[-limit:])
    except OSError:
        return ""


def _extract_mod(text: str) -> str | None:
    patterns = [
        r"modid:?\s*['\"]?([a-z0-9_-]+)",
        r"Mod \[([A-Za-z0-9 _-]+)\]",
        r"([A-Za-z0-9_-]+)\s+has failed to load",
        r"Failed to load mod[:\s]+([A-Za-z0-9_-]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return None


def analyze(instance_dir: str | Path, since: float = 0.0) -> dict:
    """Return {'title': str, 'hint': str, 'mod': str|None}."""
    root = Path(instance_dir)
    crash = _newest_crash(root, since)
    log = root / "logs" / "latest.log"
    if not log.is_file() or log.stat().st_mtime < since:
        log = root / "logs" / "neolauncher-game.log"
    text = ""
    source = ""
    if crash is not None:
        text = _tail(crash, 800)
        source = crash.name
    if not text and log.is_file():
        text = _tail(log, 800)
        source = "latest.log"
    if not text:
        return {"title": "Game exited with an error", "hint": "Could not find a crash-report or latest.log.", "mod": None}

    lowered = text.lower()
    mod = _extract_mod(text)

    if "outofmemoryerror" in lowered or "java heap space" in lowered:
        return {"title": "Not enough RAM",
                "hint": "The game used all allocated RAM. Increase RAM in the instance settings (4-8 GB) and remove heavy mods/shaders.",
                "mod": mod}
    if "requires java" in lowered or "incompatible java" in lowered or "unsupported class" in lowered:
        match = re.search(r"requires java (\d+)", lowered) or re.search(r"java (\d+)", lowered)
        version = match.group(1) if match else "?"
        return {"title": "Incompatible Java version",
                "hint": f"The mod or game requires Java {version}. Install the matching version on the Java tab (8/17/21/25) or leave Java on automatic.",
                "mod": mod}
    if "incompatible" in lowered and "mod" in lowered:
        match = re.search(r"incompatible mod:?\s*([^\n]+)", lowered)
        culprit = match.group(1).strip() if match else (mod or "unknown mod")
        return {"title": "Incompatible mod",
                "hint": f"Incompatible mod detected: {culprit}. Disable or remove it in the instance's Content tab and check the game version.",
                "mod": culprit}
    if "missing" in lowered and "dependency" in lowered:
        match = re.search(r"missing:?\s*([^\n]+)", lowered)
        dep = match.group(1).strip() if match else (mod or "dependency")
        return {"title": "Missing dependency",
                "hint": f"Dependency not found: {dep}. Install it (the launcher pulls required dependencies automatically) or reinstall the mod.",
                "mod": dep}
    if "fabric" in lowered and "loader" in lowered:
        return {"title": "Loader issue",
                "hint": "The mod does not support the selected loader (Fabric/Forge). Choose another loader in the profile or install a compatible mod.",
                "mod": mod}
    if "concurrentmodification" in lowered or "nullpointerexception" in lowered:
        return {"title": "Mod runtime error",
                "hint": f"A mod crashed at runtime{(' (' + mod + ')') if mod else ''}. Update or disable it on the Mods tab.",
                "mod": mod}
    match = re.search(r"modid:?\s*['\"]?([a-z0-9_-]+)", lowered)
    if match:
        culprit = match.group(1)
        return {"title": "Mod error",
                "hint": f"Most likely cause — mod '{culprit}'. Update it or disable it on the Mods tab.",
                "mod": culprit}
    # Generic: include tail snippet
    tail_snippet = text.strip().splitlines()[-5:]
    snippet = " | ".join(line.strip() for line in tail_snippet if line.strip())
    return {"title": "Game exited with an error",
            "hint": f"Source: {source}. Check the last lines of the log: {snippet}",
            "mod": mod}
