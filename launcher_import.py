"""Find Minecraft set up by other launchers and copy it into an instance.

Sources are only read: nothing in another launcher's folder is changed.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

import instance_manager
import launcher_core

logger = logging.getLogger("launcher_import")

DATA = ("mods", "config", "defaultconfigs", "kubejs", "scripts", "saves",
        "resourcepacks", "shaderpacks", "options.txt", "servers.dat")
_MMC_LOADERS = {"net.fabricmc.fabric-loader": "Fabric", "org.quiltmc.quilt-loader": "Quilt",
                "net.minecraftforge": "Forge", "net.neoforged": "NeoForge"}
_LOADER_NAMES = {"fabric": "Fabric", "quilt": "Quilt", "forge": "Forge", "neoforge": "NeoForge"}


@dataclass
class Found:
    name: str
    source: str
    data_dir: Path
    game_version: str = ""
    loader: str = "Vanilla"
    build: str = ""

    def summary(self) -> str:
        mods = self.data_dir / "mods"
        worlds = self.data_dir / "saves"
        counts = (len(list(mods.glob("*.jar"))) if mods.is_dir() else 0,
                  sum(1 for p in worlds.iterdir() if p.is_dir()) if worlds.is_dir() else 0)
        return (f"{self.name}  ·  {self.source}  ·  {self.game_version or '?'} {self.loader}"
                f"  ·  {counts[0]} mods, {counts[1]} worlds")


def _json(path: Path) -> dict:
    try:
        if path.is_file() and path.stat().st_size < 20 * 1024 * 1024:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        pass
    return {}


def _folders(base: Path) -> list[Path]:
    try:
        return sorted(p for p in base.iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return []


def scan_minecraft(root: Path, source: str = ".minecraft") -> list[Found]:
    """A classic .minecraft folder (official launcher, TLauncher and similar)."""
    versions = root / "versions"
    described = {
        folder.name: launcher_core.describe_version(versions, folder.name)
        for folder in _folders(versions)
        if (folder / f"{folder.name}.json").is_file()
    }
    # The plain version under Fabric or Forge is not a separate setup.
    parents = {game for name, (game, loader, _b) in described.items() if loader != "Vanilla" and game != name}
    found = []
    for name, (game, loader, build) in described.items():
        if name in parents:
            continue
        own = versions / name
        # TLauncher can keep a separate game folder inside the version.
        data = own if (own / "mods").is_dir() or (own / "saves").is_dir() else root
        found.append(Found(name, source, data, game, loader, build))
    return found


def scan_multimc(base: Path, source: str) -> list[Found]:
    found = []
    for folder in _folders(base / "instances"):
        components = _json(folder / "mmc-pack.json").get("components")
        if not isinstance(components, list):
            continue
        item = Found(folder.name, source, folder / ".minecraft")
        if not item.data_dir.is_dir():
            item.data_dir = folder / "minecraft"
        for component in components:
            uid, version = component.get("uid", ""), str(component.get("version", ""))
            if uid == "net.minecraft":
                item.game_version = version
            elif uid in _MMC_LOADERS:
                item.loader, item.build = _MMC_LOADERS[uid], version
        try:
            for line in (folder / "instance.cfg").read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("name="):
                    item.name = line[5:].strip() or item.name
        except OSError:
            pass
        found.append(item)
    return found


def scan_curseforge(base: Path) -> list[Found]:
    found = []
    for folder in _folders(base):
        data = _json(folder / "minecraftinstance.json")
        if not data:
            continue
        loader_name = str((data.get("baseModLoader") or {}).get("name", ""))
        match = re.match(r"(neoforge|forge|fabric|quilt)-([^-]+)", loader_name)
        found.append(Found(
            str(data.get("name") or folder.name), "CurseForge", folder, str(data.get("gameVersion", "")),
            _LOADER_NAMES[match.group(1)] if match else "Vanilla", match.group(2) if match else ""))
    return found


def scan_modrinth(base: Path) -> list[Found]:
    known: dict[str, tuple] = {}
    database = base / "app.db"
    if database.is_file():
        try:
            connection = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
            try:
                for row in connection.execute(
                        "SELECT path, name, game_version, mod_loader, mod_loader_version FROM profiles"):
                    known[str(row[0])] = row[1:]
            finally:
                connection.close()
        except sqlite3.Error as exc:
            logger.info("Cannot read Modrinth App database: %s", exc)
    found = []
    for folder in _folders(base / "profiles"):
        name, game, loader, build = known.get(folder.name, (folder.name, "", "", ""))
        found.append(Found(str(name or folder.name), "Modrinth App", folder, str(game or ""),
                           _LOADER_NAMES.get(str(loader or "").lower(), "Vanilla"), str(build or "")))
    return found


def scan(game_dir: str | Path | None = None) -> list[Found]:
    """Look in the usual places."""
    appdata = Path(os.environ.get("APPDATA") or Path.home() / ".local" / "share")
    results: list[Found] = []
    roots = [launcher_core.default_game_directory()]
    if game_dir and Path(game_dir).resolve() != roots[0].resolve():
        roots.append(Path(game_dir))
    steps = [lambda r=r: scan_minecraft(r) for r in roots]
    steps += [lambda n=n: scan_multimc(appdata / n, n) for n in ("PrismLauncher", "PolyMC", "MultiMC")]
    steps += [
        lambda: scan_curseforge(Path.home() / "curseforge" / "minecraft" / "Instances"),
        lambda: scan_modrinth(appdata / "ModrinthApp"),
        lambda: scan_modrinth(appdata / "com.modrinth.theseus"),
    ]
    for step in steps:
        try:
            results += step()
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("Skipped a launcher while scanning: %s", exc)
    return results


def scan_folder(folder: str | Path) -> list[Found]:
    """A folder the user picked: a .minecraft, a launcher folder or one game folder."""
    folder = Path(folder)
    if (folder / "versions").is_dir():
        return scan_minecraft(folder, "Chosen folder")
    if (folder / "instances").is_dir():
        return scan_multimc(folder, "Chosen folder")
    if any((folder / name).exists() for name in DATA):
        return [Found(folder.name, "Chosen folder", folder)]
    return []


def copy_data(source: Path, target: Path) -> int:
    """Copy game data, following no links. Returns the number of files."""
    source, target = source.resolve(), target.resolve()
    count = 0
    for name in DATA:
        start = source / name
        if start.is_symlink() or not start.exists():
            continue
        if target == start.resolve() or start.resolve() in target.parents:
            raise ValueError("The new instance is inside the folder being copied.")
        files = [start] if start.is_file() else [p for p in start.rglob("*") if p.is_file() and not p.is_symlink()]
        for path in files:
            if source not in path.resolve().parents:
                continue
            destination = target / path.relative_to(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            count += 1
    return count


def import_found(game_dir: str | Path, item: Found, game_version: str, loader: str, progress=None) -> dict:
    """Install the matching Minecraft and copy the data into a new instance."""
    build = item.build if loader == item.loader and game_version == item.game_version else ""
    try:
        version = launcher_core.install_profile(game_version, loader, game_dir, progress, build or None)
    except Exception:
        if not build:
            raise
        logger.warning("Loader build %s is not available, using the newest one", build, exc_info=True)
        version = launcher_core.install_profile(game_version, loader, game_dir, progress)
    record = instance_manager.create_instance(game_dir, item.name, version, game_version, loader)
    target = instance_manager.profile_directory(game_dir, {"instance_key": record["id"]})
    try:
        if progress:
            progress(f"Copying {item.name}", 0, 0)
        record["copied"] = copy_data(item.data_dir, target)
    except BaseException:
        instance_manager.remove_profile(game_dir, record["id"])
        raise
    return record
