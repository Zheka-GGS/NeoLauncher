"""Path helpers that work both in development and inside a PyInstaller onefile exe."""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    return getattr(sys, "frozen", False)


def app_dir() -> Path:
    """Read-only bundled resources directory (icons, music)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def writable_dir() -> Path:
    """Writable directory for config, logs and cache (next to the exe when frozen)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def cache_dir() -> Path:
    """Writable cache directory shared by downloads and catalog resources."""
    result = writable_dir() / "cache" / "neolauncher"
    result.mkdir(parents=True, exist_ok=True)
    return result