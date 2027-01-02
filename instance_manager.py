"""Registry and safe cleanup for named Minecraft instances."""

from __future__ import annotations

import json
import logging
import re
import shutil
from contextlib import contextmanager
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


_SETTING_FIELDS = ("ram_gb", "skin_path", "java_path", "jvm_args", "window_width", "window_height")


def _is_instance_record(record: dict) -> bool:
    """A record that owns its own folder (not just settings for a version)."""
    rid = record.get("id")
    if not isinstance(rid, str) or record.get("override_for"):
        return False
    return (
        record.get("kind") in ("instance", "modpack")
        or bool(record.get("project_id"))
        or rid.startswith("copy-")  # duplicates made by older releases
    )


def _count_mods(root: Path, instance_id: str) -> int:
    try:
        mods = launcher_core.profile_directory(root, instance_id) / "mods"
        return sum(1 for item in mods.glob("*.jar")) if mods.is_dir() else 0
    except (OSError, ValueError, RuntimeError):
        return 0


def _has_content(root: Path, instance_id: str) -> bool:
    try:
        directory = launcher_core.profile_directory(root, instance_id)
        return directory.is_dir() and any(directory.iterdir())
    except (OSError, ValueError, RuntimeError):
        return False


def list_profiles(game_dir: str | Path) -> list[dict]:
    root = Path(game_dir).expanduser().resolve()
    installed = launcher_core.installed_versions(root)
    registry = _read_registry(root)
    overrides = {
        record["override_for"]: str(record.get("name", ""))
        for record in registry
        if isinstance(record.get("override_for"), str)
    }
    settings: dict[str, dict] = {}
    legacy_names: dict[str, str] = {}
    for record in registry:
        rid = record.get("id")
        if not isinstance(rid, str) or record.get("override_for"):
            continue
        merged = settings.setdefault(rid, {})
        for name in _SETTING_FIELDS:
            if record.get(name) not in (None, ""):
                merged[name] = record[name]
        if record.get("name"):
            legacy_names[rid] = str(record["name"])
    instances = [record for record in registry if _is_instance_record(record)]
    details = {version: launcher_core.profile_details(root, version) for version in installed}

    def build(instance_id, name, version, game_version, loader, kind, record):
        profile = {
            "id": instance_id,
            "name": name,
            "version": version,
            "instance_key": instance_id,
            "game_version": game_version,
            "loader": loader,
            "kind": kind,
            "runtime_missing": version not in details,
            "project_id": str(record.get("project_id", "")),
            "pack_version": str(record.get("pack_version", "")),
            "mods_count": _count_mods(root, instance_id),
        }
        for name_ in _SETTING_FIELDS:
            profile[name_] = settings.get(instance_id, {}).get(name_)
        profile["skin_path"] = profile["skin_path"] or ""
        return profile

    profiles = []
    used = {str(record.get("version", "")) for record in instances}
    # Versions that only exist as the base of a loader version (e.g. vanilla under Fabric).
    parents = {game for version, (game, _loader) in details.items() if game != version}
    for version, (game_version, loader) in details.items():
        if (version in used or version in parents) and not _has_content(root, version):
            continue
        name = overrides.get(version) or legacy_names.get(version) or version
        profiles.append(build(version, name, version, game_version, loader, "version", {}))
    for record in instances:
        version = record.get("version", "")
        if not isinstance(version, str) or not version:
            continue
        game_version, loader = details.get(version) or launcher_core.profile_details(root, version)
        kind = "modpack" if record.get("kind") == "modpack" or record.get("project_id") else "instance"
        profiles.append(build(
            record["id"], str(record.get("name", record["id"])), version,
            str(record.get("game_version") or game_version),
            str(record.get("loader") or loader), kind, record,
        ))
    return sorted(profiles, key=lambda profile: (profile["kind"] != "modpack", profile["name"].lower()))


def create_instance(game_dir: str | Path, name: str, version: str, game_version: str, loader: str) -> dict:
    """Register a new isolated instance on top of a shared installed version."""
    root = Path(game_dir).expanduser().resolve()
    record = {
        "id": f"inst-{uuid.uuid4().hex[:10]}",
        "kind": "instance",
        "name": str(name).strip()[:120] or f"Minecraft {game_version}",
        "version": version,
        "game_version": game_version,
        "loader": loader,
    }
    launcher_core.profile_directory(root, record["id"]).mkdir(parents=True, exist_ok=True)
    records = _read_registry(root)
    records.append(record)
    _write_registry(root, records)
    return record


def reset_instance(game_dir: str | Path, profile: dict) -> int:
    """Delete an instance's files but keep its entry and settings."""
    root = Path(game_dir).expanduser().resolve()
    directory = profile_directory(root, profile)
    freed = _remove_owned_directory(root, directory, root / "profiles")
    directory.mkdir(parents=True, exist_ok=True)
    return freed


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
            _write_registry(root, [r for r in records if r.get("override_for") != profile_id])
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


@contextmanager
def set_aside(game_dir: str | Path, profile: dict):
    """Move an instance out of the way while it is rebuilt; put it back on failure."""
    root = Path(game_dir).expanduser().resolve()
    directory = profile_directory(root, profile)
    parked = directory.with_name(f".reinstall-{uuid.uuid4().hex[:8]}")
    before = _read_registry(root)
    mine = [record for record in before if record.get("id") == profile["id"]]
    directory.mkdir(parents=True, exist_ok=True)
    directory.rename(parked)
    try:
        _write_registry(root, [r for r in before if r.get("id") != profile["id"]])
        yield
    except BaseException:
        if directory.exists():
            _remove_owned_directory(root, directory, root / "profiles")
        parked.rename(directory)
        records = [r for r in _read_registry(root) if r.get("id") != profile["id"]]
        _write_registry(root, records + mine)
        raise
    # Keep the user's name and settings on the fresh copy.
    keep = {k: v for record in mine for k, v in record.items() if k in _SETTING_FIELDS or k == "name"}
    if keep:
        update_settings(root, profile["id"], **keep)
    _remove_owned_directory(root, parked, root / "profiles")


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
    profiles_root = root / "profiles"
    freed = _remove_owned_directory(root, profile_directory(root, profile), profiles_root)

    if profile["kind"] != "version":
        _write_registry(root, [record for record in records if record.get("id") != profile_id])
        return freed

    version = profile["version"]
    _write_registry(root, [
        record for record in records
        if record.get("override_for") != profile_id
        and not (record.get("id") == profile_id and not _is_instance_record(record))
    ])
    shared = any(_is_instance_record(r) and r.get("version") == version for r in records) or any(
        other != version and launcher_core.profile_details(root, other)[0] == version
        for other in launcher_core.installed_versions(root)
    )
    if not shared:
        version_root = root / "versions"
        freed += _remove_owned_directory(root, version_root / _slug(version), version_root)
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
    source_dir.mkdir(parents=True, exist_ok=True)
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
        "kind": "modpack" if profile.get("kind") == "modpack" else "instance",
    }
    record.update({key: profile[key] for key in _SETTING_FIELDS if profile.get(key)})
    records = _read_registry(root)
    records.append(record)
    _write_registry(root, records)
    logger.info("Duplicated profile %s -> %s", profile.get("id"), new_id)
    return record


def _write_zip(archive: Path, members: list[tuple[Path, str]]) -> None:
    """A half-written archive (disk full, crash) must never look like a backup."""
    partial = archive.with_name(archive.name + ".part")
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as zf:
            for item, name in members:
                zf.write(item, arcname=name)
        partial.replace(archive)
    finally:
        partial.unlink(missing_ok=True)


def backup_saves(game_dir: str | Path, profile: dict, backups_dir: str | Path | None = None) -> Path | None:
    """Zip the instance saves folder before launch. Returns the archive, or None without worlds."""
    root = Path(game_dir).expanduser().resolve()
    instance_dir = profile_directory(root, profile)
    saves = instance_dir / "saves"
    target_dir = Path(backups_dir) if backups_dir else root / "backups"
    junction_check = getattr(target_dir, "is_junction", None)
    if target_dir.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError("Backup directory cannot be a symlink or junction.")
    if target_dir.exists() and not target_dir.is_dir():
        raise RuntimeError("Backup directory path is not a directory.")
    files = [p for p in saves.rglob("*") if p.is_file() and not p.is_symlink()] if saves.is_dir() else []
    if not files:
        return None  # an empty archive would push a good one out of the rotation
    target_dir.mkdir(parents=True, exist_ok=True)
    previous = sorted(target_dir.glob(f"{profile['id']}-saves-*.zip"))
    if previous and max(p.stat().st_mtime for p in files) <= previous[-1].stat().st_mtime:
        return previous[-1]
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    archive = target_dir / f"{profile['id']}-saves-{timestamp}.zip"
    _write_zip(archive, [(item, str(item.relative_to(saves))) for item in files])
    count = len(files)
    for old in sorted(target_dir.glob(f"{profile['id']}-saves-*.zip"))[:-5]:
        if old.is_file() and not old.is_symlink():
            old.unlink(missing_ok=True)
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


def update_settings(game_dir: str | Path, profile_id: str, **fields) -> None:
    """Persist per-instance settings (RAM, Java, window size, skin)."""
    root = Path(game_dir).expanduser().resolve()
    records = _read_registry(root)
    for record in records:
        if record.get("id") == profile_id and not record.get("override_for"):
            record.update(fields)
            break
    else:
        records.append({"id": profile_id, **fields})
    _write_registry(root, records)


def remove_launcher_data(game_dir: str | Path) -> None:
    """Delete only what NeoLauncher created.

    The game folder can be anything the user picked, so generic folder names
    (backups, java, profiles) are never removed wholesale.
    """
    root = Path(game_dir).expanduser().resolve()
    owned_ids = {str(record.get("id")) for record in _read_registry(root) if record.get("id")}
    owned_ids |= {profile["id"] for profile in list_profiles(root)}
    owned: list[Path] = []
    for profile_id in owned_ids:
        owned.append(launcher_core.profile_directory(root, profile_id))
    profiles_root = root / "profiles"
    if profiles_root.is_dir() and not _is_link_or_junction(profiles_root):
        owned += [p for p in profiles_root.iterdir() if p.name.startswith((".staging-", ".reinstall-"))]
    java_root = root / "java"
    if java_root.is_dir() and not _is_link_or_junction(java_root):
        owned += list(java_root.glob("openjdk-*-windows-x64"))
    owned.append(root / "cache" / "neolauncher")
    for directory in owned:
        if directory.is_dir() and not _is_link_or_junction(directory):
            shutil.rmtree(directory, ignore_errors=True)
    backups = root / "backups"
    if backups.is_dir() and not _is_link_or_junction(backups):
        pattern = re.compile(r"^(.+?)-(saves|world-.+)-\d{8}-\d{6}\.zip(\.part)?$")
        for archive in backups.iterdir():
            match = pattern.match(archive.name)
            if match and match.group(1) in owned_ids and archive.is_file():
                archive.unlink(missing_ok=True)
    for directory in (profiles_root, java_root, backups, root / "cache"):
        try:
            directory.rmdir()  # only succeeds when nothing of the user's is left
        except OSError:
            pass
    registry_path(root).unlink(missing_ok=True)


def list_worlds(game_dir: str | Path, profile: dict) -> list[Path]:
    saves = profile_directory(game_dir, profile) / "saves"
    if not saves.is_dir() or _is_link_or_junction(saves):
        return []
    return sorted(
        (p for p in saves.iterdir() if p.is_dir() and not _is_link_or_junction(p)),
        key=lambda p: p.stat().st_mtime, reverse=True,
    )


def backup_world(game_dir: str | Path, profile: dict, world: Path) -> Path:
    root = Path(game_dir).expanduser().resolve()
    target_dir = root / "backups"
    if _is_link_or_junction(target_dir):
        raise RuntimeError("Backup directory cannot be a symlink or junction.")
    target_dir.mkdir(parents=True, exist_ok=True)
    archive = target_dir / f"{profile['id']}-world-{_slug(world.name)}-{datetime.now():%Y%m%d-%H%M%S}.zip"
    _write_zip(archive, [
        (item, f"{world.name}/{item.relative_to(world)}")
        for item in world.rglob("*") if item.is_file() and not item.is_symlink()
    ])
    return archive


def delete_world(game_dir: str | Path, profile: dict, world: Path) -> None:
    root = Path(game_dir).expanduser().resolve()
    saves = profile_directory(root, profile) / "saves"
    _remove_owned_directory(root, world, saves)
