"""Minecraft installation and process management using minecraft-launcher-lib."""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


logger = logging.getLogger("launcher_core")

ProgressCallback = Callable[[str, int, int], None]
LogCallback = Callable[[str], None]

_ASYNC_EXECUTOR = ThreadPoolExecutor(
    max_workers=min(4, max(2, os.cpu_count() or 2)),
    thread_name_prefix="neo-core",
)
_INSTALL_LOCK = threading.RLock()


@dataclass(frozen=True)
class LaunchPlan:
    command: tuple[str, ...]
    working_directory: str
    java: str
    profile_id: str
    minecraft_version: str


def _library():
    try:
        import minecraft_launcher_lib
    except ImportError as exc:
        raise RuntimeError(
            "minecraft-launcher-lib not installed. Run pip install -r requirements.txt."
        ) from exc
    return minecraft_launcher_lib


def default_game_directory() -> Path:
    if os.name == "nt":
        roaming = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return roaming / ".minecraft"
    return Path.home() / ".minecraft"


def _managed_root(game_dir: str | Path) -> Path:
    raw = str(game_dir).strip()
    if not raw:
        raise ValueError("Minecraft game directory is empty.")
    root = Path(raw).expanduser().resolve()
    junction_check = getattr(root, "is_junction", None)
    if root.is_symlink() or (callable(junction_check) and junction_check()):
        raise ValueError("Minecraft game directory cannot be a symbolic link.")
    root.mkdir(parents=True, exist_ok=True)
    return root


def profile_directory(game_dir: str | Path, profile_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(profile_id)).strip("._")
    if not safe_id:
        raise ValueError("Invalid Minecraft profile identifier.")
    root = _managed_root(game_dir)
    profiles_root = root / "profiles"
    junction_check = getattr(profiles_root, "is_junction", None)
    if profiles_root.is_symlink() or (callable(junction_check) and junction_check()):
        raise ValueError("profiles directory is a symlink outside Minecraft root.")
    if profiles_root.exists() and profiles_root.resolve().parent != root:
        raise ValueError("profiles directory is a symlink outside Minecraft root.")
    result = profiles_root / safe_id
    junction_check = getattr(result, "is_junction", None)
    if result.is_symlink() or (callable(junction_check) and junction_check()):
        raise ValueError("Instance directory is a symlink to an external path.")
    if result.exists() and result.resolve().parent != profiles_root.resolve():
        raise ValueError("Instance directory is a symlink to an external path.")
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


def available_versions(version_type: str = "release") -> list[str]:
    logger.info("Fetching available Minecraft versions from Mojang (type=%s)", version_type)
    lib = _library()
    if version_type == "all":
        versions = [entry["id"] for entry in lib.utils.get_version_list()]
    else:
        versions = [entry["id"] for entry in lib.utils.get_version_list() if entry.get("type") == version_type]
    logger.info("Fetched %d Minecraft versions", len(versions))
    return versions


def _callbacks(progress: ProgressCallback | None) -> dict:
    if progress is None:
        return {}
    state = {"status": "Preparing", "current": 0, "total": 0}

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
            raise RuntimeError(f"Denied writing to Minecraft symlink: {directory}")
        if directory.exists():
            if not directory.is_dir() or directory.resolve().parent != root:
                raise RuntimeError(f"Incorrect Minecraft directory: {directory}")
        else:
            directory.mkdir()


def _validate_game_subdirectory(root: Path, name: str) -> Path:
    directory = root / name
    junction_check = getattr(directory, "is_junction", None)
    if directory.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError(f"Directory {name} cannot be a symbolic link.")
    if directory.exists() and (not directory.is_dir() or directory.resolve().parent != root):
        raise RuntimeError(f"Incorrect Minecraft directory: {directory}")
    return directory


def _install_profile_impl(
    game_version: str,
    loader: str,
    game_dir: str | Path,
    progress: ProgressCallback | None = None,
    loader_version: str | None = None,
) -> str:
    logger.info("Installing profile: version=%s loader=%s game_dir=%s", game_version, loader, game_dir)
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
                raise RuntimeError(f"minecraft-launcher-lib does not support {loader}.") from exc
            profile_id = mod_loader.install(
                game_version,
                str(root),
                loader_version=loader_version,
                callback=callback,
            )
            if profile_id not in installed_versions(root):
                raise RuntimeError(f"{loader} installer did not create expected profile {profile_id}.")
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
                raise RuntimeError(f"No compatible Forge version found for Minecraft {game_version}.")
            lib.forge.install_forge_version(forge_version, str(root), callback=callback)
            matches = [
                version for version in installed_versions(root)
                if version.startswith(f"{game_version}-forge-") or version == forge_version
            ]
            if matches:
                return matches[0]
        raise RuntimeError(f"Installed minecraft-launcher-lib version does not support {loader}.")

    raise ValueError(f"Unknown loader: {loader}")


def install_profile(
    game_version: str,
    loader: str,
    game_dir: str | Path,
    progress: ProgressCallback | None = None,
    loader_version: str | None = None,
) -> str:
    if not re.fullmatch(r"(?:\d+\.\d+(?:\.\d+)?(?:[-A-Za-z0-9_.]+)?|\d{2}w\d{2}[a-z])", str(game_version)):
        raise ValueError("Invalid Minecraft version identifier.")
    if loader not in {"Vanilla", "Fabric", "Forge", "NeoForge", "Quilt"}:
        raise ValueError(f"Unknown loader: {loader}")
    with _INSTALL_LOCK:
        return _install_profile_impl(
            game_version,
            loader,
            game_dir,
            progress,
            loader_version,
        )


def offline_uuid(username: str) -> str:
    import hashlib
    import uuid

    raw = hashlib.md5(("OfflinePlayer:" + username).encode("utf-8")).digest()
    return str(uuid.UUID(bytes=raw, version=3))


def java_executable(custom_path: str | Path | None = None) -> str:
    if custom_path:
        java = Path(custom_path).expanduser()
        java = java.resolve()
        if java.is_dir():
            java = java / ("bin" if os.name == "nt" else "bin") / ("java.exe" if os.name == "nt" else "java")
        junction_check = getattr(java, "is_junction", None)
        if java.is_symlink() or (callable(junction_check) and junction_check()):
            raise RuntimeError("Specified Java executable cannot be a symbolic link.")
        if not java.is_file():
            raise RuntimeError(f"Specified Java file not found: {java}")
        return str(java)
    java = shutil.which("java")
    if not java:
        raise RuntimeError("Java not found. Install Java compatible with your Minecraft version and add it to PATH.")
    return java


def java_candidates() -> list[str]:
    candidates: list[Path] = []
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidates.append(Path(java_home).expanduser())

    for directory_name in ("java", "jdk", "jre"):
        candidates.append(Path(os.environ.get("ProgramFiles", "")) / "Microsoft" / directory_name)
        candidates.append(Path(os.environ.get("ProgramFiles", "")) / "Eclipse Adoptium")
        candidates.append(Path(os.environ.get("ProgramFiles", "")) / "Java")

    system_java = shutil.which("java")
    if system_java:
        candidates.append(Path(system_java))

    output: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if not candidate or str(candidate) == ".":
            continue
        executable = candidate
        if executable.is_dir():
            executable = executable / ("bin/java.exe" if os.name == "nt" else "bin/java")
        try:
            resolved = str(executable.expanduser().resolve())
        except (OSError, RuntimeError):
            continue
        if resolved not in seen and executable.is_file():
            seen.add(resolved)
            output.append(resolved)
    return output


def recommended_java_version(minecraft_version: str) -> str:
    match = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?", str(minecraft_version).strip())
    if not match:
        return "21"
    major, minor = int(match.group(1)), int(match.group(2))
    if major == 1 and minor >= 20:
        patch = int(match.group(3) or 0)
        if minor > 20 or patch >= 5:
            return "21"
        return "17"
    if major == 1 and minor >= 17:
        return "17"
    return "8"


def verify_profile(game_dir: str | Path, version: str) -> tuple[bool, str]:
    try:
        root = _managed_root(game_dir)
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,160}", str(version)):
            return False, "Invalid Minecraft version identifier."
        version_dir = _validate_game_subdirectory(root, "versions") / str(version)
        junction_check = getattr(version_dir, "is_junction", None)
        if version_dir.is_symlink() or (callable(junction_check) and junction_check()):
            return False, "Version directory cannot be a symbolic link."
        if not version_dir.is_dir():
            return False, f"Minecraft {version} is not installed."
        metadata = version_dir / f"{version}.json"
        jar = version_dir / f"{version}.jar"
        if not metadata.is_file():
            return False, f"Missing metadata for Minecraft {version}."
        if metadata.stat().st_size > 5 * 1024 * 1024:
            return False, f"Metadata for Minecraft {version} is too large."
        if not jar.is_file():
            try:
                metadata_data = json.loads(metadata.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                return False, f"Invalid metadata for Minecraft {version}: {exc}"
            if not isinstance(metadata_data, dict) or not metadata_data.get("inheritsFrom"):
                return False, f"Missing client JAR for Minecraft {version}."
        return True, "Profile is ready."
    except (OSError, RuntimeError, ValueError) as exc:
        return False, str(exc)


def build_command(
    version: str,
    game_dir: str | Path,
    username: str,
    ram_gb: int,
    log_callback: Callable[[str], None] | None = None,
    instance_id: str = "",
    java_path: str = "",
    width: int = 0,
    height: int = 0,
    jvm_args: str = "",
) -> list[str]:
    lib = _library()
    root = _managed_root(game_dir)
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,160}", str(version)):
        raise ValueError("Invalid Minecraft version identifier.")
    instance_dir = profile_directory(root, instance_id or version)
    instance_dir.mkdir(parents=True, exist_ok=True)
    if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", username):
        raise ValueError("Username must be 3-16 characters: A-Z, digits, or _.")
    try:
        ram_gb = min(32, max(2, int(ram_gb)))
    except (TypeError, ValueError):
        ram_gb = 4
    try:
        width_value = int(width)
        height_value = int(height)
    except (TypeError, ValueError) as exc:
        raise ValueError("Window width and height must be integers.") from exc
    if width_value or height_value:
        if not width_value or not height_value:
            raise ValueError("Window width and height must both be set.")
        if not (320 <= width_value <= 7680 and 240 <= height_value <= 4320):
            raise ValueError("Window size must be between 320x240 and 7680x4320.")
    parsed_jvm_args: list[str] = []
    if jvm_args and jvm_args.strip():
        try:
            parsed_jvm_args = shlex.split(jvm_args, posix=True)
        except ValueError as exc:
            raise ValueError(f"Invalid JVM arguments: {exc}") from exc
    ready, reason = verify_profile(root, version)
    if not ready:
        raise RuntimeError(reason)
    options = {
        "username": username,
        "uuid": offline_uuid(username),
        "token": "",
        "launcherName": "NeoLauncher",
        "launcherVersion": "1.0",
        "gameDirectory": str(instance_dir),
        "jvmArguments": [f"-Xmx{ram_gb}G", "-Xms1G"],
        "executablePath": java_executable(java_path),
    }
    options["jvmArguments"].extend(parsed_jvm_args)
    try:
        command = lib.command.get_minecraft_command(version, str(root), options)
    except Exception as exc:
        raise RuntimeError(f"Failed to form launch command: {exc}") from exc
    if not command:
        raise RuntimeError("minecraft-launcher-lib returned an empty launch command.")
    result = [str(part) for part in command]
    if java_path:
        result[0] = java_executable(java_path)
    if width_value and height_value:
        result += ["--width", str(width_value), "--height", str(height_value)]
    return result


def build_launch_plan(
    version: str,
    game_dir: str | Path,
    username: str,
    ram_gb: int,
    instance_id: str = "",
    java_path: str = "",
    width: int = 0,
    height: int = 0,
    jvm_args: str = "",
) -> LaunchPlan:
    root = _managed_root(game_dir)
    command = build_command(
        version,
        root,
        username,
        ram_gb,
        instance_id=instance_id,
        java_path=java_path,
        width=width,
        height=height,
        jvm_args=jvm_args,
    )
    instance_dir = profile_directory(root, instance_id or version)
    instance_dir.mkdir(parents=True, exist_ok=True)
    return LaunchPlan(
        command=tuple(command),
        working_directory=str(instance_dir),
        java=java_executable(java_path),
        profile_id=instance_id or version,
        minecraft_version=version,
    )


def launch_game(
    version: str,
    game_dir: str | Path,
    username: str,
    ram_gb: int,
    log: Callable[[str], None],
    instance_id: str | None = None,
    java_path: str | Path | None = None,
    width: int = 0,
    height: int = 0,
    jvm_args: str = "",
) -> int:
    logger.info("Launching game: version=%s username=%s ram=%s instance_id=%s java=%s",
                version, username, ram_gb, instance_id, java_path)
    command = build_command(
        version, game_dir, username, ram_gb, log,
        instance_id or "", java_path or "", width, height, jvm_args,
    )
    instance_dir = profile_directory(game_dir, instance_id or version)
    if not callable(log):
        log = lambda _line: None
    log(f"Launching profile {version} for {username}...")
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
        try:
            for line in process.stdout:
                message = line.rstrip()
                if message:
                    try:
                        log(message)
                    except Exception:
                        logger.exception("Minecraft log callback raised an exception.")
        finally:
            process.stdout.close()
    return process.wait()


def async_available_versions(version_type: str = "release") -> Future:
    return _ASYNC_EXECUTOR.submit(available_versions, version_type)


def async_install_profile(
    game_version: str,
    loader: str,
    game_dir: str | Path,
    progress: ProgressCallback | None = None,
    loader_version: str | None = None,
) -> Future:
    return _ASYNC_EXECUTOR.submit(
        install_profile,
        game_version,
        loader,
        game_dir,
        progress,
        loader_version,
    )


def async_launch_game(
    version: str,
    game_dir: str | Path,
    username: str,
    ram_gb: int,
    log: LogCallback | None = None,
    instance_id: str | None = None,
    java_path: str | Path | None = None,
    width: int = 0,
    height: int = 0,
    jvm_args: str = "",
) -> Future:
    return _ASYNC_EXECUTOR.submit(
        launch_game,
        version,
        game_dir,
        username,
        ram_gb,
        log or (lambda _line: None),
        instance_id,
        java_path,
        width,
        height,
        jvm_args,
    )
