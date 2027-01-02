"""Installed content of an instance: what is there, where it came from, updates.

Each instance keeps ``neolauncher-content.json`` mapping file names to Modrinth
project ids. Files added by hand are identified by their SHA-1.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path

import requests

import mod_manager

logger = logging.getLogger("content")

KINDS = {"mod": "mods", "resourcepack": "resourcepacks", "shader": "shaderpacks"}
_SUFFIX = {"mod": ".jar", "resourcepack": ".zip", "shader": ".zip"}
MANIFEST = "neolauncher-content.json"
_DISABLED = ".disabled"
_LOADERS = {"Fabric": ["fabric"], "Quilt": ["quilt", "fabric"], "Forge": ["forge"], "NeoForge": ["neoforge"]}


@dataclass(frozen=True)
class Item:
    path: Path
    enabled: bool
    project_id: str
    title: str
    size: int


@dataclass(frozen=True)
class Update:
    item: Item
    version_number: str
    url: str
    filename: str
    hashes: dict


def _base_name(name: str) -> str:
    return name[: -len(_DISABLED)] if name.lower().endswith(_DISABLED) else name


def read_manifest(instance_dir: str | Path) -> dict[str, dict]:
    path = Path(instance_dir) / MANIFEST
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def _write_manifest(instance_dir: str | Path, data: dict) -> None:
    path = Path(instance_dir) / MANIFEST
    if path.is_symlink():
        raise RuntimeError("Content manifest cannot be a symbolic link.")
    temporary = path.with_name(f".{MANIFEST}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def directory(instance_dir: str | Path, kind: str) -> Path:
    target = Path(instance_dir).expanduser().resolve() / KINDS[kind]
    if target.is_symlink():
        raise RuntimeError(f"{KINDS[kind]} folder cannot be a symbolic link.")
    return target


def list_items(instance_dir: str | Path, kind: str) -> list[Item]:
    folder = directory(instance_dir, kind)
    if not folder.is_dir():
        return []
    manifest = read_manifest(instance_dir)
    items = []
    for path in folder.iterdir():
        base = _base_name(path.name)
        if path.is_symlink() or not path.is_file() or not base.lower().endswith(_SUFFIX[kind]):
            continue
        record = manifest.get(base, {})
        items.append(Item(
            path=path,
            enabled=base == path.name,
            project_id=str(record.get("project_id", "")),
            title=str(record.get("title") or base),
            size=path.stat().st_size,
        ))
    return sorted(items, key=lambda item: item.title.lower())


def installed_projects(instance_dir: str | Path) -> set[str]:
    """Project ids present on disk (manifest entries for deleted files are ignored)."""
    return {
        item.project_id
        for kind in KINDS
        for item in list_items(instance_dir, kind)
        if item.project_id
    }


def record(instance_dir: str | Path, filename: str, project_id: str, title: str) -> None:
    data = read_manifest(instance_dir)
    data[filename] = {"project_id": project_id, "title": title}
    _write_manifest(instance_dir, data)


def set_enabled(item: Item, enabled: bool) -> Path:
    if item.enabled == enabled:
        return item.path
    name = _base_name(item.path.name)
    target = item.path.with_name(name if enabled else name + _DISABLED)
    if target.exists():
        raise FileExistsError(f"File already exists: {target.name}")
    item.path.rename(target)
    return target


def delete(instance_dir: str | Path, item: Item) -> None:
    if item.path.is_symlink() or item.path.resolve().parent.parent != Path(instance_dir).resolve():
        raise ValueError("The file does not belong to this instance.")
    item.path.unlink()
    data = read_manifest(instance_dir)
    if data.pop(_base_name(item.path.name), None) is not None:
        _write_manifest(instance_dir, data)


def remove_other_versions(instance_dir: str | Path, kind: str, project_id: str, keep: str) -> None:
    """Two versions of one mod crash the game, so drop the older files."""
    for item in list_items(instance_dir, kind):
        # also drops a disabled copy of the file that is being installed again
        if item.project_id == project_id and item.path.name != keep:
            delete(instance_dir, item)


def sha1(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _post(endpoint: str, body: dict) -> dict:
    response = requests.post(
        f"{mod_manager.API}/{endpoint}", json=body,
        headers={"User-Agent": mod_manager.USER_AGENT}, timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    return data if isinstance(data, dict) else {}


def lookup_hashes(hashes: list[str]) -> dict:
    """Modrinth version data for files identified by SHA-1."""
    return _post("version_files", {"hashes": hashes, "algorithm": "sha1"}) if hashes else {}


def find_updates(instance_dir: str | Path, kind: str, game_version: str, loader: str) -> list[Update]:
    """Ask Modrinth which installed files have a newer compatible version."""
    items = list_items(instance_dir, kind)
    if not items:
        return []
    by_hash = {sha1(item.path): item for item in items}
    body = {"hashes": list(by_hash), "algorithm": "sha1", "game_versions": [game_version]}
    if kind == "mod":
        body["loaders"] = _LOADERS.get(loader, [])
    updates = []
    for file_hash, version in _post("version_files/update", body).items():
        item = by_hash.get(file_hash)
        files = version.get("files", []) if isinstance(version, dict) else []
        chosen = next((f for f in files if f.get("primary")), files[0] if files else None)
        if item is None or not chosen:
            continue
        hashes = chosen.get("hashes", {})
        if hashes.get("sha1") == file_hash:
            continue
        updates.append(Update(item, str(version.get("version_number", "?")),
                              str(chosen["url"]), str(chosen["filename"]), hashes))
    return updates


def apply_update(instance_dir: str | Path, kind: str, update: Update, progress=None) -> Path:
    name = Path(update.filename).name
    if name != update.filename or not name.lower().endswith(_SUFFIX[kind]):
        raise ValueError(f"Unsafe file name from Modrinth: {update.filename!r}")
    old = update.item
    target = directory(instance_dir, kind) / (name if old.enabled else name + _DISABLED)
    mod_manager.download_file(update.url, target, update.hashes, progress=progress)
    if target != old.path:
        old.path.unlink(missing_ok=True)
    data = read_manifest(instance_dir)
    previous = data.pop(_base_name(old.path.name), None)
    if previous:
        data[name] = previous
    _write_manifest(instance_dir, data)
    return target
