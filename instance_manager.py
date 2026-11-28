"""Registry and safe cleanup for named Minecraft instances."""

from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path

import launcher_core


def _slug(value: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip(".-_")[:70]
    if not slug:
        raise ValueError("Назва інстансу не містить допустимих символів.")
    return slug


def pack_instance_id(project_id: str, pack_version: str) -> str:
    return f"pack-{_slug(project_id)}-{_slug(pack_version)}"


def registry_path(game_dir: str | Path) -> Path:
    return Path(game_dir).expanduser().resolve() / "neolauncher-instances.json"


def _read_registry(game_dir: str | Path) -> list[dict]:
    path = registry_path(game_dir)
    junction_check = getattr(path, "is_junction", None)
    if path.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError("Файл реєстру NeoLauncher не може бути посиланням.")
    if not path.exists():
        return []
    if path.stat().st_size > 4 * 1024 * 1024:
        raise RuntimeError("Реєстр інстансів NeoLauncher перевищує безпечний ліміт 4 МБ.")
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Не вдалося прочитати реєстр інстансів: {exc}") from exc
    if not isinstance(records, list):
        raise RuntimeError("Реєстр NeoLauncher має неочікуваний формат.")
    if len(records) > 5000:
        raise RuntimeError("У реєстрі забагато профілів NeoLauncher.")
    return [
        record for record in records
        if isinstance(record, dict)
        and isinstance(record.get("id"), str)
        and len(record["id"]) <= 160
    ]


def _write_registry(game_dir: str | Path, records: list[dict]) -> None:
    target = registry_path(game_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)


def list_profiles(game_dir: str | Path) -> list[dict]:
    root = Path(game_dir).expanduser().resolve()
    installed = launcher_core.installed_versions(root)
    registry = _read_registry(root)
    profiles = []
    for version in installed:
        game_version, loader = launcher_core.profile_details(root, version)
        profiles.append({
            "id": version,
            "name": version,
            "version": version,
            "instance_key": version,
            "game_version": game_version,
            "loader": loader,
            "kind": "version",
        })
    for record in registry:
        instance_id = record["id"]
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
        raise FileExistsError(f"Збірка {name} цієї версії вже встановлена.")
    profile = {
        "id": instance_id,
        "name": str(name)[:120],
        "version": version,
        "game_version": game_version,
        "loader": loader,
        "project_id": project_id,
        "pack_version": pack_version,
    }
    records.append(profile)
    _write_registry(game_dir, records)
    return profile


def ensure_pack_id_available(game_dir: str | Path, instance_id: str) -> None:
    if any(record.get("id") == instance_id for record in _read_registry(game_dir)):
        raise FileExistsError("Ця збірка вже є в реєстрі. Спершу видали пошкоджений інстанс.")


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
            raise RuntimeError("Очищення зупинено: профіль містить символічне посилання або junction.")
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
        raise ValueError("Відмовлено працювати з текою поза коренем Minecraft.")
    if candidate.parent.resolve() != expected_parent or candidate == root:
        raise ValueError("Відмовлено видаляти шлях поза текою керованого профілю.")
    if _is_link_or_junction(candidate):
        raise RuntimeError("Відмовлено видаляти символічне посилання або junction.")
    if not candidate.exists():
        return 0
    size = _safe_directory_size(candidate)
    shutil.rmtree(candidate)
    return size


def remove_profile(game_dir: str | Path, profile_id: str) -> int:
    root = Path(game_dir).expanduser().resolve()
    matches = [profile for profile in list_profiles(root) if profile["id"] == profile_id]
    if not matches:
        raise ValueError("Профіль більше не встановлений або не належить NeoLauncher.")
    profile = matches[0]
    records = _read_registry(root)
    if profile["kind"] == "version" and any(record.get("version") == profile["version"] for record in records):
        raise ValueError("Ця версія потрібна встановленій збірці. Спершу видаліть збірку, що її використовує.")
    if profile["kind"] == "version":
        dependents = [
            other for other in launcher_core.installed_versions(root)
            if other != profile["version"] and launcher_core.profile_details(root, other)[0] == profile["version"]
        ]
        if dependents:
            raise ValueError(f"Версію використовує інший профіль: {', '.join(dependents)}. Його файли не видалено.")
    profiles_root = root / "profiles"
    instance_dir = profile_directory(root, profile)
    freed = _remove_owned_directory(root, instance_dir, profiles_root)

    if profile["kind"] == "modpack":
        remaining = [record for record in records if record.get("id") != profile_id]
        _write_registry(root, remaining)
    else:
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
