"""Finding, checking and safely writing the text configs of an instance."""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

SUFFIXES = {".json", ".json5", ".toml", ".cfg", ".properties", ".txt", ".yaml", ".yml"}
FOLDERS = ("config", "defaultconfigs", "kubejs", "scripts")
MAX_BYTES = 2 * 1024 * 1024
BACKUP_SUFFIX = ".neobak"


def list_configs(instance_dir: str | Path) -> list[str]:
    """Relative paths: game options first, then the mod config folders."""
    root = Path(instance_dir)
    found = [name for name in ("options.txt", "optionsof.txt", "servers.properties") if (root / name).is_file()]
    for folder in FOLDERS:
        base = root / folder
        if base.is_dir() and not base.is_symlink():
            found += sorted(
                p.relative_to(root).as_posix() for p in base.rglob("*")
                if p.is_file() and not p.is_symlink() and p.suffix.lower() in SUFFIXES | {".js", ".zs"})
    return found


def read(path: Path) -> tuple[str, str, str]:
    """Return (text, newline, encoding) so saving keeps the file's format."""
    if path.is_symlink():
        raise OSError("Symbolic links are not edited.")
    if path.stat().st_size > MAX_BYTES:
        raise OSError("The file is larger than 2 MB.")
    raw = path.read_bytes()
    encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
    text = raw.decode(encoding)
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), newline, encoding


def syntax_error(name: str, text: str) -> str:
    try:
        if name.lower().endswith(".json"):
            json.loads(text)
        elif name.lower().endswith(".toml") and tomllib is not None:
            tomllib.loads(text)
    except ValueError as exc:
        return str(exc)
    return ""


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + BACKUP_SUFFIX)


def write(path: Path, text: str, newline: str = "\n", encoding: str = "utf-8") -> None:
    """Atomic write; the original is copied aside before the first change."""
    backup = backup_path(path)
    if path.is_file() and not backup.exists():
        shutil.copy2(path, backup)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_bytes(text.replace("\n", newline).encode(encoding))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
