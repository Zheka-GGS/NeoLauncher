"""Minecraft installation and process management using minecraft-launcher-lib."""

from __future__ import annotations

import os
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable


ProgressCallback = Callable[[str, int, int], None]


def _library():
    try:
        import minecraft_launcher_lib
    except ImportError as exc:
        raise RuntimeError(
            "Не встановлено minecraft-launcher-lib. Виконайте pip install -r requirements.txt."
        ) from exc
    return minecraft_launcher_lib


def default_game_directory() -> Path:
    if os.name == "nt":
        roaming = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return roaming / ".minecraft"
    return Path.home() / ".minecraft"


def profile_directory(game_dir: str | Path, profile_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", profile_id).strip("._")
    if not safe_id:
        raise ValueError("Некоректний ідентифікатор профілю Minecraft.")
    root = Path(game_dir).expanduser().resolve()
    profiles_root = root / "profiles"
    junction_check = getattr(profiles_root, "is_junction", None)
    if profiles_root.is_symlink() or (callable(junction_check) and junction_check()):
        raise ValueError("Тека profiles є посиланням поза коренем Minecraft.")
    if profiles_root.exists() and profiles_root.resolve().parent != root:
        raise ValueError("Тека profiles є посиланням поза коренем Minecraft.")
    result = profiles_root / safe_id
    junction_check = getattr(result, "is_junction", None)
    if result.is_symlink() or (callable(junction_check) and junction_check()):
        raise ValueError("Тека інстансу є посиланням на зовнішній шлях.")
    if result.exists() and result.resolve().parent != profiles_root.resolve():
        raise ValueError("Тека інстансу є посиланням на зовнішній шлях.")
    return result


def profile_details(game_dir: str | Path, profile_id: str) -> tuple[str, str]:
    """Return (Minecraft version, loader) using the installed version metadata."""
    loader = "Vanilla"
    lowered = profile_id.lower()
    if lowered.startswith("fabric-loader-"):
        loader = "Fabric"
    elif lowered.startswith("quilt-loader-"):
        loader = "Quilt"
    elif "neoforge" in lowered:
        loader = "NeoForge"
    elif "-forge-" in lowered or lowered.startswith("forge-"):
        loader = "Forge"

    root = Path(game_dir).expanduser().resolve()
    versions_root = _validate_game_subdirectory(root, "versions")
    current_id = profile_id
    for _ in range(8):
        safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", current_id)
        version_dir = versions_root / safe_id
        junction_check = getattr(version_dir, "is_junction", None)
        if version_dir.is_symlink() or (callable(junction_check) and junction_check()):
            break
        if not version_dir.exists() or version_dir.resolve().parent != versions_root.resolve():
            break
        metadata_path = version_dir / f"{safe_id}.json"
        if metadata_path.is_symlink() or not metadata_path.is_file() or metadata_path.stat().st_size > 5 * 1024 * 1024:
            break
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            break
        inherits = metadata.get("inheritsFrom") if isinstance(metadata, dict) else None
        if not isinstance(inherits, str) or not inherits:
            break
        current_id = inherits
    if current_id == profile_id:
        if profile_id.startswith(("fabric-loader-", "quilt-loader-")):
            current_id = profile_id.rsplit("-", 1)[-1]
        elif "-forge-" in profile_id:
            current_id = profile_id.split("-forge-", 1)[0]
    return current_id, loader


def installed_versions(game_dir: str | Path) -> list[str]:
    lib = _library()
    root = Path(game_dir).expanduser().resolve()
    _validate_game_subdirectory(root, "versions")
    return sorted(
        (entry["id"] for entry in lib.utils.get_installed_versions(str(root))),
        reverse=True,
    )


def available_versions() -> list[str]:
    lib = _library()
    return [entry["id"] for entry in lib.utils.get_version_list() if entry.get("type") == "release"]


def _callbacks(progress: ProgressCallback | None) -> dict:
    if progress is None:
        return {}
    state = {"status": "Підготовка", "current": 0, "total": 0}

    def notify() -> None:
        progress(state["status"], state["current"], state["total"])

    return {
        "setStatus": lambda value: (state.update(status=str(value)), notify()),
        "setProgress": lambda value: (state.update(current=int(value)), notify()),
        "setMax": lambda value: (state.update(total=int(value)), notify()),
    }


def _ensure_game_subdirectories(root: Path) -> None:
    for name in ("versions", "assets", "libraries"):
        directory = root / name
        junction_check = getattr(directory, "is_junction", None)
        if directory.is_symlink() or (callable(junction_check) and junction_check()):
            raise RuntimeError(f"Відмовлено записувати в посилання Minecraft: {directory}")
        if directory.exists():
            if not directory.is_dir() or directory.resolve().parent != root:
                raise RuntimeError(f"Некоректна тека Minecraft: {directory}")
        else:
            directory.mkdir()


def _validate_game_subdirectory(root: Path, name: str) -> Path:
    directory = root / name
    junction_check = getattr(directory, "is_junction", None)
    if directory.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError(f"Тека {name} не може бути символічним посиланням.")
    if directory.exists() and (not directory.is_dir() or directory.resolve().parent != root):
        raise RuntimeError(f"Некоректна тека Minecraft: {directory}")
    return directory


def install_profile(
    game_version: str,
    loader: str,
    game_dir: str | Path,
    progress: ProgressCallback | None = None,
    loader_version: str | None = None,
) -> str:
    lib = _library()
    root = Path(game_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    _ensure_game_subdirectories(root)
    callback = _callbacks(progress)

    if loader == "Vanilla":
        lib.install.install_minecraft_version(game_version, str(root), callback=callback)
        return game_version

    supported_loaders = {"Fabric": "fabric", "Forge": "forge", "Quilt": "quilt", "NeoForge": "neoforge"}
    if loader in supported_loaders:
        loader_id = supported_loaders[loader]
        if hasattr(lib, "mod_loader"):
            try:
                mod_loader = lib.mod_loader.get_mod_loader(loader_id)
            except ValueError as exc:
                raise RuntimeError(f"minecraft-launcher-lib не підтримує {loader}.") from exc
            profile_id = mod_loader.install(
                game_version,
                str(root),
                loader_version=loader_version,
                callback=callback,
            )
            if profile_id not in installed_versions(root):
                raise RuntimeError(f"{loader} інсталятор не створив очікуваний профіль {profile_id}.")
            return profile_id

        if loader == "Fabric" and hasattr(lib, "fabric"):
            lib.install.install_minecraft_version(game_version, str(root), callback=callback)
            lib.fabric.install_fabric(game_version, str(root), loader_version=loader_version, callback=callback)
            matches = [
                version for version in installed_versions(root)
                if version.startswith("fabric-loader-") and version.endswith(f"-{game_version}")
            ]
            if matches:
                return matches[0]
        elif loader == "Forge" and hasattr(lib, "forge"):
            forge_versions = lib.forge.list_forge_versions()
            candidates = [value for value in forge_versions if value.startswith(f"{game_version}-")]
            requested_forge = f"{game_version}-{loader_version}" if loader_version else None
            forge_version = requested_forge if requested_forge in forge_versions else (candidates[0] if candidates else lib.forge.find_forge_version(game_version))
            if not forge_version:
                raise RuntimeError(f"Для Minecraft {game_version} не знайдено сумісної версії Forge.")
            lib.forge.install_forge_version(forge_version, str(root), callback=callback)
            matches = [
                version for version in installed_versions(root)
                if version.startswith(f"{game_version}-forge-") or version == forge_version
            ]
            if matches:
                return matches[0]
        raise RuntimeError(f"Встановлена версія minecraft-launcher-lib не підтримує {loader}.")

    raise ValueError(f"Невідомий завантажувач: {loader}")


def offline_uuid(username: str) -> str:
    import hashlib
    import uuid

    raw = hashlib.md5(("OfflinePlayer:" + username).encode("utf-8")).digest()
    return str(uuid.UUID(bytes=raw, version=3))


def java_executable(custom_path: str | Path | None = None) -> str:
    if custom_path:
        java = Path(custom_path).expanduser()
        if not java.is_file():
            raise RuntimeError(f"Вказаний файл Java не знайдено: {java}")
        return str(java.resolve())
    java = shutil.which("java")
    if not java:
        raise RuntimeError("Java не знайдено. Встановіть Java, сумісну з версією Minecraft, і додайте її до PATH.")
    return java


def build_command(
    version: str,
    game_dir: str | Path,
    username: str,
    ram_gb: int,
    instance_id: str | None = None,
    java_path: str | Path | None = None,
) -> list[str]:
    lib = _library()
    root = Path(game_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    instance_dir = profile_directory(root, instance_id or version)
    instance_dir.mkdir(parents=True, exist_ok=True)
    options = {
        "username": username,
        "uuid": offline_uuid(username),
        "token": "",
        "launcherName": "NeoLauncher",
        "launcherVersion": "1.0",
        "gameDirectory": str(instance_dir),
        "jvmArguments": [f"-Xmx{int(ram_gb)}G", "-Xms1G"],
        "executablePath": java_executable(java_path),
    }
    try:
        command = lib.command.get_minecraft_command(version, str(root), options)
    except Exception as exc:
        raise RuntimeError(f"Не вдалося сформувати команду запуску: {exc}") from exc
    if not command:
        raise RuntimeError("minecraft-launcher-lib повернула порожню команду запуску.")
    return [str(part) for part in command]


def launch_game(
    version: str,
    game_dir: str | Path,
    username: str,
    ram_gb: int,
    log: Callable[[str], None],
    instance_id: str | None = None,
    java_path: str | Path | None = None,
) -> int:
    command = build_command(version, game_dir, username, ram_gb, instance_id, java_path)
    instance_dir = profile_directory(game_dir, instance_id or version)
    log(f"Запуск профілю {version} для {username}...")
    process = subprocess.Popen(
        command,
        cwd=str(instance_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )
    if process.stdout is not None:
        for line in process.stdout:
            log(line.rstrip())
    return process.wait()
