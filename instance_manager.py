"""Registry and safe cleanup for named Minecraft instances."""

from __future__ import annotations

import json
import logging
import re
import shutil
from datetime import datetime
import uuid
import zipfile
from pathlib import Path

import launcher_core


logger = logging.getLogger("instance_manager")


def _slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-_")[:70]
    if not slug:
        raise ValueError("Instance name contains no valid characters.")
    return slug


def pack_instance_id(project_id: str, pack_version: str) -> str:
    return f"pack-{_slug(project_id)}-{_slug(pack_version)}"


def registry_path(game_dir: str | Path) -> Path:
    return Path(game_dir).expanduser().resolve() / "neolauncher-instances.json"


def _read_registry(game_dir: str | Path) -> list[dict]:
    path = registry_path(game_dir)
    junction_check = getattr(path, "is_junction", None)
    if path.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError("NeoLauncher instance registry file cannot be a symlink.")
    if not path.exists():
        return []
    if path.stat().st_size > 4 * 1024 * 1024:
        raise RuntimeError("NeoLauncher instance registry exceeds safe 4 MB limit.")
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Failed to read NeoLauncher instance registry: {exc}") from exc
    if not isinstance(records, list):
        raise RuntimeError("NeoLauncher registry has unexpected format.")
    if len(records) > 5000:
        raise RuntimeError("Too many NeoLauncher profiles in registry.")
    return [
        record for record in records
        if isinstance(record, dict)
        and (
            (isinstance(record.get("id"), str) and len(record["id"]) <= 160)
            or isinstance(record.get("override_for"), str)
        )
    ]


def _write_registry(game_dir: str | Path, records: list[dict]) -> None:
    target = registry_path(game_dir)
    junction_check = getattr(target, "is_junction", None)
    if target.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError("NeoLauncher instance registry cannot be a symlink.")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)


def list_profiles(game_dir: str | Path) -> list[dict]:
    root = Path(game_dir).expanduser().resolve()
    installed = launcher_core.installed_versions(root)
    registry = _read_registry(root)
    overrides = {
        record["override_for"]: str(record.get("name", ""))
        for record in registry
        if isinstance(record.get("override_for"), str)
    }
    extras: dict[str, dict] = {}
    for record in registry:
        rid = record.get("id")
        if isinstance(rid, str) and not record.get("override_for"):
            merged = extras.setdefault(rid, {})
            for field in ("ram_gb", "skin_path"):
                if record.get(field) not in (None, ""):
                    merged[field] = record[field]
    profiles = []
    for version in installed:
        game_version, loader = launcher_core.profile_details(root, version)
        profiles.append({
            "id": version,
            "name": overrides.get(version) or version,
            "version": version,
            "instance_key": version,
            "game_version": game_version,
            "loader": loader,
            "kind": "version",
            "ram_gb": extras.get(version, {}).get("ram_gb"),
            "skin_path": extras.get(version, {}).get("skin_path", ""),
        })
    for record in registry:
        instance_id = record["id"]
        if record.get("kind") != "modpack" and not record.get("project_id"):
            continue
        version = record.get("version", "")
        if not isinstance(version, str) or not version:
            continue
        detected_game, detected_loader = launcher_core.profile_details(root, version)
        runtime_missing = version not in installed
        profiles.append({
            "id": instance_id,
            "name": str(record.get("name", instance_id)),
            "version": version,
            "instance_key": instance_id,
            "game_version": str(record.get("game_version") or detected_game),
            "loader": str(record.get("loader") or detected_loader),
            "kind": "modpack",
            "runtime_missing": runtime_missing,
            "project_id": str(record.get("project_id", "")),
            "pack_version": str(record.get("pack_version", "")),
            "ram_gb": record.get("ram_gb", extras.get(instance_id, {}).get("ram_gb")),
            "skin_path": str(record.get("skin_path") or extras.get(instance_id, {}).get("skin_path", "")),
        })
    return sorted(profiles, key=lambda profile: (profile["kind"] != "modpack", profile["name"].lower()))


def register_pack(
    game_dir: str | Path,
    name: str,
    version: str,
    game_version: str,
    loader: str,
    project_id: str,
    pack_version: str,
) -> dict:
    instance_id = pack_instance_id(project_id, pack_version)
    records = _read_registry(game_dir)
    if any(record.get("id") == instance_id for record in records):
        raise FileExistsError(f"Modpack {name} of this version is already installed.")
    profile = {
        "id": instance_id,
        "name": str(name)[:120],
        "version": version,
        "game_version": game_version,
        "loader": loader,
        "kind": "modpack",
        "project_id": project_id,
        "pack_version": pack_version,
    }
    records.append(profile)
    _write_registry(game_dir, records)
    return profile


def ensure_pack_id_available(game_dir: str | Path, instance_id: str) -> None:
    if any(record.get("id") == instance_id for record in _read_registry(game_dir)):
        raise FileExistsError("This modpack is already in the registry. First delete the corrupted instance.")


def rename_profile(game_dir: str | Path, profile_id: str, new_name: str) -> str:
    """Rename a modpack instance or set a display-name override for a version."""
    logger.info("Renaming profile: game_dir=%s profile_id=%s name=%s", game_dir, profile_id, new_name)
    name = str(new_name).strip()[:120]
    if not name:
        raise ValueError("Profile name cannot be empty.")
    root = Path(game_dir).expanduser().resolve()
    records = _read_registry(root)
    for record in records:
        if record.get("id") == profile_id and record.get("kind") != "override":
            record["name"] = name
            _write_registry(root, records)
            return name
    records = [r for r in records if r.get("override_for") != profile_id]
    records.append({"override_for": profile_id, "name": name})
    _write_registry(root, records)
    return name


def discard_unregistered_instance(game_dir: str | Path, instance_id: str) -> int:
    root = Path(game_dir).expanduser().resolve()
    ensure_pack_id_available(root, instance_id)
    target = launcher_core.profile_directory(root, instance_id)
    return _remove_owned_directory(root, target, root / "profiles")


def profile_directory(game_dir: str | Path, profile: dict) -> Path:
    return launcher_core.profile_directory(game_dir, str(profile["instance_key"]))


def _is_link_or_junction(path: Path) -> bool:
    junction_check = getattr(path, "is_junction", None)
    return path.is_symlink() or (callable(junction_check) and junction_check())


def _safe_directory_size(directory: Path) -> int:
    total = 0
    for path in directory.rglob("*"):
        if _is_link_or_junction(path):
            raise RuntimeError("Cleanup stopped: profile contains a symlink or junction.")
        if path.is_file():
            try:
                total += path.stat().st_size
            except OSError:
                continue
    return total


def _remove_owned_directory(root: Path, directory: Path, expected_parent: Path) -> int:
    root = root.resolve()
    expected_parent = expected_parent.resolve()
    candidate = directory.absolute()
    if expected_parent != root and root not in expected_parent.parents:
        raise ValueError("Refusing to work outside Minecraft root.")
    if candidate.parent.resolve() != expected_parent or candidate == root:
        raise ValueError("Refusing to delete a path outside the managed profile directory.")
    if _is_link_or_junction(candidate):
        raise RuntimeError("Refusing to delete a symlink or junction.")
    if not candidate.exists():
        return 0
    size = _safe_directory_size(candidate)
    shutil.rmtree(candidate)
    return size


def remove_profile(game_dir: str | Path, profile_id: str) -> int:
    logger.info("Removing profile: game_dir=%s profile_id=%s", game_dir, profile_id)
    root = Path(game_dir).expanduser().resolve()
    matches = [profile for profile in list_profiles(root) if profile["id"] == profile_id]
    if not matches:
        raise ValueError("Profile is no longer installed or does not belong to NeoLauncher.")
    profile = matches[0]
    records = _read_registry(root)
    modpack_records = [
        record for record in records
        if record.get("kind") == "modpack" or record.get("project_id")
    ]
    if profile["kind"] == "version" and any(record.get("version") == profile["version"] for record in modpack_records):
        raise ValueError("This version is needed by an installed modpack. First delete the modpack using it.")
    if profile["kind"] == "version":
        dependents = [
            other for other in launcher_core.installed_versions(root)
            if other != profile["version"] and launcher_core.profile_details(root, other)[0] == profile["version"]
        ]
        if dependents:
            raise ValueError(f"Version is used by another profile: {', '.join(dependents)}. Its files were not deleted.")
    profiles_root = root / "profiles"
    instance_dir = profile_directory(root, profile)
    freed = _remove_owned_directory(root, instance_dir, profiles_root)

    if profile["kind"] == "modpack":
        remaining = [record for record in records if record.get("id") != profile_id]
        _write_registry(root, remaining)
    else:
        remaining = [record for record in records if record.get("override_for") != profile_id]
        if len(remaining) != len(records):
            _write_registry(root, remaining)
        version_root = root / "versions"
        version_dir = version_root / _slug(profile["version"])
        freed += _remove_owned_directory(root, version_dir, version_root)
    return freed


def clean_download_cache(game_dir: str | Path) -> int:
    root = Path(game_dir).expanduser().resolve()
    return _remove_owned_directory(root, root / "cache" / "neolauncher", root / "cache")


def clean_instance_data(game_dir: str | Path, profile: dict) -> int:
    root = Path(game_dir).expanduser().resolve()
    instance_dir = profile_directory(root, profile)
    if instance_dir.parent.resolve() != (root / "profiles").resolve() or not instance_dir.is_dir():
        return 0
    total = 0
    for name in ("logs", "crash-reports", "screenshots"):
        target = instance_dir / name
        if target.is_dir():
            total += _remove_owned_directory(root, target, instance_dir)
    return total


def get_directory_size(path: Path) -> int:
    total = 0
    if path.is_dir():
        for item in path.rglob("*"):
            if item.is_file() and not item.is_symlink():
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
    return total


def get_storage_info(game_dir: str | Path) -> dict:
    root = Path(game_dir).expanduser().resolve()
    info = {
        "game_dir": str(root),
        "game_dir_size": 0,
        "cache_size": 0,
        "profiles_count": 0,
        "modpacks_count": 0,
    }
    try:
        info["game_dir_size"] = get_directory_size(root)
    except OSError:
        pass
    try:
        cache_dir = root / "cache" / "neolauncher"
        info["cache_size"] = get_directory_size(cache_dir)
    except OSError:
        pass
    try:
        profiles = list_profiles(root)
        info["profiles_count"] = len(profiles)
        info["modpacks_count"] = sum(1 for p in profiles if p.get("kind") == "modpack")
    except OSError:
        pass
    return info


def _remove_staging_and_temp_files(root: Path) -> int:
    """Remove leftover .staging-* dirs, .part and .tmp files under managed roots."""
    freed = 0
    profiles_root = root / "profiles"
    if profiles_root.is_dir():
        for entry in profiles_root.iterdir():
            if _is_link_or_junction(entry):
                continue
            if entry.is_dir() and entry.name.startswith(".staging-"):
                freed += _remove_owned_directory(root, entry, profiles_root)
    for base in (root / "cache", profiles_root):
        if not base.is_dir():
            continue
        for entry in base.rglob("*"):
            if _is_link_or_junction(entry) or not entry.is_file():
                continue
            if entry.name.endswith(".part") or entry.name.endswith(".tmp"):
                try:
                    size = entry.stat().st_size
                    entry.unlink()
                    freed += size
                except OSError:
                    continue
    return freed


def clean_all_instance_temp(game_dir: str | Path) -> int:
    root = Path(game_dir).expanduser().resolve()
    total = 0
    try:
        profiles = list_profiles(root)
    except OSError:
        return 0
    for profile in profiles:
        total += clean_instance_data(root, profile)
    total += clean_download_cache(root)
    total += _remove_staging_and_temp_files(root)
    return total


def junk_size(game_dir: str | Path) -> dict:
    """Estimate reclaimable junk: logs, crash-reports, screenshots, cache, temp files."""
    root = Path(game_dir).expanduser().resolve()
    info = {"logs": 0, "cache": 0, "temp": 0, "total": 0}
    try:
        profiles = list_profiles(root)
    except OSError:
        profiles = []
    for profile in profiles:
        try:
            instance_dir = profile_directory(root, profile)
        except (ValueError, RuntimeError):
            continue
        if not instance_dir.is_dir():
            continue
        for name in ("logs", "crash-reports", "screenshots"):
            target = instance_dir / name
            if target.is_dir():
                info["logs"] += get_directory_size(target)
    try:
        info["cache"] = get_directory_size(root / "cache" / "neolauncher")
    except OSError:
        pass
    profiles_root = root / "profiles"
    if profiles_root.is_dir():
        for entry in profiles_root.iterdir():
            if _is_link_or_junction(entry):
                continue
            if entry.is_dir() and entry.name.startswith(".staging-"):
                info["temp"] += get_directory_size(entry)
    for base in (root / "cache", profiles_root):
        if not base.is_dir():
            continue
        for entry in base.rglob("*"):
            if _is_link_or_junction(entry) or not entry.is_file():
                continue
            if entry.name.endswith(".part") or entry.name.endswith(".tmp"):
                try:
                    info["temp"] += entry.stat().st_size
                except OSError:
                    continue
    info["total"] = info["logs"] + info["cache"] + info["temp"]
    return info


BACKUP_DIRS = ("mods", "shaderpacks", "resourcepacks")


def duplicate_profile(game_dir: str | Path, profile: dict, new_name: str) -> dict:
    """Copy an instance (mods/configs/saves) into a new isolated profile."""
    root = Path(game_dir).expanduser().resolve()
    name = str(new_name).strip()[:120] or f"{profile['name']} copy"
    source_dir = profile_directory(root, profile)
    if not source_dir.is_dir():
        raise FileNotFoundError("Source instance directory does not exist.")
    for item in source_dir.rglob("*"):
        if _is_link_or_junction(item):
            raise RuntimeError("Cannot duplicate a profile containing symlinks or junctions.")
    new_id = f"copy-{uuid.uuid4().hex[:8]}"
    target_dir = root / "profiles" / new_id
    if target_dir.exists():
        raise FileExistsError("Copy directory already exists; try again.")
    shutil.copytree(source_dir, target_dir, symlinks=False)
    record = {
        "id": new_id,
        "name": name,
        "version": profile["version"],
        "game_version": profile["game_version"],
        "loader": profile["loader"],
        "instance_key": new_id,
        "kind": profile.get("kind", "version"),
    }
    if profile.get("ram_gb"):
        record["ram_gb"] = profile["ram_gb"]
    if profile.get("skin_path"):
        record["skin_path"] = profile["skin_path"]
    records = _read_registry(root)
    records.append(record)
    _write_registry(root, records)
    logger.info("Duplicated profile %s -> %s", profile.get("id"), new_id)
    return record


def backup_saves(game_dir: str | Path, profile: dict, backups_dir: str | Path | None = None) -> Path:
    """Zip the instance saves folder before launch. Returns the archive path."""
    root = Path(game_dir).expanduser().resolve()
    instance_dir = profile_directory(root, profile)
    saves = instance_dir / "saves"
    target_dir = Path(backups_dir) if backups_dir else root / "backups"
    junction_check = getattr(target_dir, "is_junction", None)
    if target_dir.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError("Backup directory cannot be a symlink or junction.")
    if target_dir.exists() and not target_dir.is_dir():
        raise RuntimeError("Backup directory path is not a directory.")
    target_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive = target_dir / f"{profile['id']}-saves-{timestamp}.zip"
    count = 0
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        if saves.is_dir():
            for item in saves.rglob("*"):
                if item.is_symlink() or not item.is_file():
                    continue
                zf.write(item, arcname=str(item.relative_to(saves)))
                count += 1
    logger.info("Backed up %d save files for %s", count, profile.get("id"))
    return archive


def export_profile(game_dir: str | Path, profile: dict, output_zip: str | Path) -> int:
    """Export an instance's mods/shaders/resourcepacks into a .zip backup."""
    root = Path(game_dir).expanduser().resolve()
    instance_dir = profile_directory(root, profile)
    count = 0
    with zipfile.ZipFile(output_zip, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in BACKUP_DIRS:
            directory = instance_dir / name
            if not directory.is_dir():
                continue
            for item in directory.iterdir():
                if item.is_symlink() or not item.is_file():
                    continue
                archive.write(item, arcname=f"{name}/{item.name}")
                count += 1
    logger.info("Exported %d files from profile %s", count, profile.get("id"))
    return count


def import_profile(game_dir: str | Path, profile: dict, zip_path: str | Path) -> int:
    """Import mods/shaders/resourcepacks from a .zip backup into an instance."""
    root = Path(game_dir).expanduser().resolve()
    instance_dir = profile_directory(root, profile)
    count = 0
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.namelist():
            normalized = member.replace("\\", "/")
            parts = normalized.split("/")
            if len(parts) != 2 or parts[0] not in BACKUP_DIRS:
                continue
            name = Path(parts[1]).name
            if not name or name.startswith("."):
                continue
            target_dir = instance_dir / parts[0]
            junction_check = getattr(target_dir, "is_junction", None)
            if target_dir.is_symlink() or (callable(junction_check) and junction_check()):
                raise RuntimeError("Refusing to extract into a symlink directory.")
            target_dir.mkdir(parents=True, exist_ok=True)
            destination = target_dir / name
            if destination.resolve().parent != target_dir.resolve():
                raise RuntimeError("Unsafe archive member path.")
            with archive.open(member) as source, open(destination, "wb") as output:
                shutil.copyfileobj(source, output)
            count += 1
    logger.info("Imported %d files into profile %s", count, profile.get("id"))
    return count
