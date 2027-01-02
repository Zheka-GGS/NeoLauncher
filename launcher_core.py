"""Minecraft installation and process management using minecraft-launcher-lib."""

from __future__ import annotations

import json
import logging
import subprocess
import os
import re
import shlex
import shutil
import threading
from pathlib import Path
from typing import Callable


logger = logging.getLogger("launcher_core")

ProgressCallback = Callable[[str, int, int], None]
LogCallback = Callable[[str], None]

_INSTALL_LOCK = threading.RLock()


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


def _version_json(versions_root: Path, version_id: str) -> dict | None:
    """Metadata of one installed version, or None when it is absent or unreadable."""
    if not version_id or version_id in (".", "..") or Path(version_id).name != version_id:
        return None
    directory = versions_root / version_id
    junction_check = getattr(directory, "is_junction", None)
    if directory.is_symlink() or (callable(junction_check) and junction_check()):
        return None
    path = directory / f"{version_id}.json"
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 5 * 1024 * 1024:
            return None
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _loader_from_metadata(data: dict) -> tuple[str, str]:
    """(loader, build) from the libraries, so custom version names are recognised too."""
    names = [str(lib.get("name", "")) for lib in data.get("libraries", []) if isinstance(lib, dict)]
    arguments = data.get("arguments") if isinstance(data.get("arguments"), dict) else {}
    game = [value for value in arguments.get("game", []) if isinstance(value, str)]
    for flag, loader in (("--fml.neoForgeVersion", "NeoForge"), ("--fml.forgeVersion", "Forge")):
        if flag in game[:-1]:
            return loader, game[game.index(flag) + 1]
    for prefix, loader in (("net.fabricmc:fabric-loader:", "Fabric"), ("org.quiltmc:quilt-loader:", "Quilt"),
                           ("net.neoforged:neoforge:", "NeoForge"), ("net.minecraftforge:forge:", "Forge"),
                           ("net.minecraftforge:fmlloader:", "Forge")):
        for name in names:
            if name.startswith(prefix):
                build = name[len(prefix):].split(":")[0]
                return loader, build.split("-", 1)[1] if loader == "Forge" and "-" in build else build
    return "", ""


def describe_version(versions_root: Path, version_id: str) -> tuple[str, str, str]:
    """(Minecraft version, loader, loader build) of an installed version in any .minecraft."""
    loader, build, current = "", "", version_id
    seen = set()
    while current not in seen:
        seen.add(current)
        data = _version_json(versions_root, current)
        if data is None:
            break
        if not loader:
            loader, build = _loader_from_metadata(data)
        parent = data.get("inheritsFrom") or data.get("jar")
        if not isinstance(parent, str) or not parent:
            break
        current = parent
    lowered = version_id.lower()
    if not loader:
        loader = ("Fabric" if "fabric" in lowered else "Quilt" if "quilt" in lowered else
                  "NeoForge" if "neoforge" in lowered else "Forge" if "forge" in lowered else "Vanilla")
    game = current
    if loader != "Vanilla" and (game == version_id or "forge" in game.lower()):
        # No parent recorded: take the Minecraft number out of the name.
        found = (re.fullmatch(r"(?:fabric|quilt)-loader-.+-(.+)", version_id)
                 or re.search(r"(?<![\d.])(1\.\d+(?:\.\d+)?|2\d\.\d+(?:\.\d+)?)(?!\d)", version_id))
        game = found.group(1) if found else version_id
    return game, loader, build


def profile_details(game_dir: str | Path, profile_id: str) -> tuple[str, str]:
    """Return (Minecraft version, loader) using the installed version metadata."""
    root = Path(game_dir).expanduser().resolve()
    game, loader, _build = describe_version(_validate_game_subdirectory(root, "versions"), profile_id)
    return game, loader


def loader_versions(loader: str, game_version: str) -> list[str]:
    """Published builds of a mod loader for one Minecraft version, newest first."""
    if loader == "Vanilla":
        return []
    mod_loader = _library().mod_loader.get_mod_loader(loader.lower())
    return list(mod_loader.get_loader_versions(game_version, False))


def installed_versions(game_dir: str | Path) -> list[str]:
    """Versions with readable metadata. One broken file must not hide the rest."""
    root = Path(game_dir).expanduser().resolve()
    versions_root = _validate_game_subdirectory(root, "versions")
    if not versions_root.is_dir():
        return []
    return sorted(
        (entry.name for entry in versions_root.iterdir()
         if entry.is_dir() and _version_json(versions_root, entry.name) is not None),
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


def _installer_java(lib, root: Path, game_version: str, callback: dict) -> str:
    """The Mojang runtime for this version (downloaded if needed), else a system Java."""
    component = _java_component(root, game_version) or "jre-legacy"
    path = lib.runtime.get_executable_path(component, str(root))
    if not path:
        lib.runtime.install_jvm_runtime(component, str(root), callback=callback)
        path = lib.runtime.get_executable_path(component, str(root))
    path = path or shutil.which("java")
    if not path:
        raise RuntimeError("Could not download Java. Install it in Settings › Java and try again.")
    return str(path)


def _remove_partial_versions(root: Path, keep: set[str]) -> None:
    """A failed installer leaves a version that looks installed but cannot start."""
    versions_root = _validate_game_subdirectory(root, "versions")
    for version in set(installed_versions(root)) - keep:
        shutil.rmtree(versions_root / version, ignore_errors=True)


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
            # Loader installers are Java programs, and the PC may have no Java at all.
            lib.install.install_minecraft_version(game_version, str(root), callback=callback)
            java = _installer_java(lib, root, game_version, callback)
            existing = set(installed_versions(root))
            try:
                profile_id = mod_loader.install(
                    game_version,
                    str(root),
                    loader_version=loader_version,
                    callback=callback,
                    java=java,
                )
            except Exception as exc:
                _remove_partial_versions(root, existing | {game_version})
                if isinstance(exc, subprocess.CalledProcessError):
                    output = (exc.stderr or b"").decode("utf-8", "replace").strip()[-800:]
                    raise RuntimeError(f"The {loader} installer failed.\n{output}") from exc
                raise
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


def is_version_id(value) -> bool:
    """Mojang ids may contain spaces ("1.14 Pre-Release 1"); path tricks are refused."""
    text = str(value)
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,159}", text)) and ".." not in text


def loader_build(version_id: str, game_version: str, loader: str) -> str | None:
    """The loader version inside an installed profile id, e.g. fabric-loader-0.15.0-1.21.1."""
    patterns = {
        "Fabric": rf"fabric-loader-(.+)-{re.escape(game_version)}",
        "Quilt": rf"quilt-loader-(.+)-{re.escape(game_version)}",
        "Forge": rf"{re.escape(game_version)}-forge-(.+)",
        "NeoForge": r"neoforge-(.+)",
    }
    match = re.fullmatch(patterns[loader], version_id) if loader in patterns else None
    return match.group(1) if match else None


def install_profile(
    game_version: str,
    loader: str,
    game_dir: str | Path,
    progress: ProgressCallback | None = None,
    loader_version: str | None = None,
) -> str:
    # Old alpha/beta ids look like "a1.0.4" or "b1.7.3"; anything path-like is refused.
    if not is_version_id(game_version):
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
    if major >= 26:
        return "25"
    if major == 1 and minor >= 20:
        patch = int(match.group(3) or 0)
        if minor > 20 or patch >= 5:
            return "21"
        return "17"
    if major == 1 and minor >= 17:
        return "17"
    return "8"


def _java_component(root: Path, version: str) -> str:
    """Mojang runtime name required by a version, following inheritsFrom."""
    current = version
    for _ in range(8):
        try:
            data = json.loads((root / "versions" / current / f"{current}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        component = (data.get("javaVersion") or {}).get("component")
        if component:
            return str(component)
        current = str(data.get("inheritsFrom") or "")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,160}", current):
            break
    return ""


def resolve_java(
    game_dir: str | Path,
    version: str,
    instance_java: str = "",
    fallback_java: str = "",
    progress: ProgressCallback | None = None,
) -> str:
    """Instance override, else the Mojang runtime for this version, else fallback/system Java."""
    if instance_java:
        return java_executable(instance_java)
    root = _managed_root(game_dir)
    component = _java_component(root, version)
    runtime = getattr(_library(), "runtime", None) if component else None
    if runtime is not None:
        try:
            path = runtime.get_executable_path(component, str(root))
            if not path:
                with _INSTALL_LOCK:
                    runtime.install_jvm_runtime(component, str(root), callback=_callbacks(progress))
                path = runtime.get_executable_path(component, str(root))
            if path:
                return str(path)
        except Exception:
            logger.exception("Could not get Mojang runtime %s, falling back", component)
    return java_executable(fallback_java)


def verify_profile(game_dir: str | Path, version: str) -> tuple[bool, str]:
    try:
        root = _managed_root(game_dir)
        if not is_version_id(version):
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
    log_callback: LogCallback | None = None,
    instance_id: str = "",
    java_path: str = "",
    width: int = 0,
    height: int = 0,
    jvm_args: str = "",
) -> list[str]:
    lib = _library()
    root = _managed_root(game_dir)
    if not is_version_id(version):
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
        result[0] = options["executablePath"]
    if width_value and height_value:
        result += ["--width", str(width_value), "--height", str(height_value)]
    return result


