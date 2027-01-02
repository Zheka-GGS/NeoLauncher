"""Build a Modrinth modpack (.mrpack) from an instance.

Files known to Modrinth are referenced by download link; everything else is
packed into ``overrides/``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import content
import launcher_core
import modpack_manager

logger = logging.getLogger("pack_export")

CONTENT_FOLDERS = ("mods", "resourcepacks", "shaderpacks")
EXTRA_CHOICES = ("config", "defaultconfigs", "kubejs", "scripts", "options.txt", "servers.dat", "saves")
DEFAULT_EXTRAS = ("config", "defaultconfigs", "kubejs", "scripts")
_LOADER_KEYS = {"Fabric": "fabric-loader", "Quilt": "quilt-loader", "Forge": "forge", "NeoForge": "neoforge"}
_SKIP_SUFFIXES = (".disabled", ".neobak", ".tmp", ".part")


def dependencies_for(profile: dict) -> dict:
    result = {"minecraft": profile["game_version"]}
    loader = profile["loader"]
    if loader != "Vanilla":
        build = launcher_core.loader_build(profile["version"], profile["game_version"], loader)
        if not build:
            raise RuntimeError(f"Cannot tell the {loader} version from “{profile['version']}”.")
        result[_LOADER_KEYS[loader]] = build
    return result


def _files(base: Path) -> list[Path]:
    if base.is_symlink():
        return []
    if base.is_file():
        return [base]
    return sorted(p for p in base.rglob("*") if p.is_file() and not p.is_symlink()) if base.is_dir() else []


def _download_url(version: dict, digest: str) -> str:
    for entry in version.get("files", []):
        url = str(entry.get("url", ""))
        if entry.get("hashes", {}).get("sha1") == digest and urlparse(url).hostname == "cdn.modrinth.com":
            return url
    return ""


def export_mrpack(instance_dir: str | Path, profile: dict, target: str | Path, name: str,
                  version: str = "1.0", summary: str = "", extras=DEFAULT_EXTRAS, progress=None) -> dict:
    """Write the pack and return {"linked": n, "bundled": n}."""
    root = Path(instance_dir).resolve()
    if not name.strip():
        raise ValueError("Give the modpack a name.")
    dependencies = dependencies_for(profile)
    content_files = [
        path for folder in CONTENT_FOLDERS for path in _files(root / folder)
        if not path.name.lower().endswith(_SKIP_SUFFIXES)
    ]
    if progress:
        progress("Looking up files on Modrinth", 0, 0)
    digests = {path: content.sha1(path) for path in content_files}
    known = content.lookup_hashes(list(digests.values()))
    index_files, bundled = [], []
    for path in content_files:
        url = _download_url(known.get(digests[path], {}), digests[path])
        relative = path.relative_to(root).as_posix()
        if url:
            data = path.read_bytes()
            index_files.append({
                "path": relative,
                "hashes": {"sha1": digests[path], "sha512": hashlib.sha512(data).hexdigest()},
                "env": {"client": "required", "server": "optional"},
                "downloads": [url],
                "fileSize": len(data),
            })
        else:
            bundled.append(path)
    for extra in extras:
        if extra in EXTRA_CHOICES:
            bundled += [p for p in _files(root / extra) if not p.name.lower().endswith(_SKIP_SUFFIXES)]
    manifest = {
        "formatVersion": 1, "game": "minecraft", "versionId": version.strip() or "1.0",
        "name": name.strip()[:120], "summary": summary.strip()[:500],
        "files": index_files, "dependencies": dependencies,
    }
    target = Path(target)
    partial = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("modrinth.index.json", json.dumps(manifest, indent=2))
            for number, path in enumerate(bundled, 1):
                member = f"overrides/{path.relative_to(root).as_posix()}"
                modpack_manager._safe_relative_path(member)  # must be importable again
                archive.write(path, member)
                if progress:
                    progress("Packing files", number, len(bundled))
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return {"linked": len(index_files), "bundled": len(bundled)}
