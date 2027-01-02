"""Dependency check: read mod metadata from the jars and report what is missing.

Only presence is checked, not version ranges.
"""

from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import requests

import content
import mod_manager

try:
    import tomllib
except ImportError:  # Python 3.10
    tomllib = None

logger = logging.getLogger("mod_check")

# Provided by the game or the loader itself.
BUILTIN = {"minecraft", "java", "fabricloader", "fabric-loader", "quilt_loader", "quilt_base",
           "forge", "neoforge", "javafml", "lowcodefml", "mixinextras"}
# Mod ids whose Modrinth slug differs from the id.
ALIASES = {
    "fabric": "fabric-api", "cloth-config2": "cloth-config", "cloth_config": "cloth-config",
    "architectury": "architectury-api", "yet_another_config_lib_v3": "yacl", "yet_another_config_lib": "yacl",
    "kotlinforforge": "kotlin-for-forge", "forgeconfigapiport": "forge-config-api-port",
    "puzzleslib": "puzzles-lib", "geckolib3": "geckolib",
}
_MAX_META = 1024 * 1024
_MAX_NESTED = 64 * 1024 * 1024


@dataclass
class ModInfo:
    ids: set[str] = field(default_factory=set)
    requires: set[str] = field(default_factory=set)
    loaders: set[str] = field(default_factory=set)  # metadata formats present
    nested: set[str] = field(default_factory=set)  # ids bundled inside the jar


@dataclass
class Report:
    missing: dict[str, list[content.Item]] = field(default_factory=dict)
    disabled: dict[str, tuple[content.Item, list[content.Item]]] = field(default_factory=dict)
    duplicates: dict[str, list[content.Item]] = field(default_factory=dict)
    wrong_loader: list[content.Item] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not (self.missing or self.disabled or self.duplicates or self.wrong_loader)

    def describe(self) -> str:
        def names(items):
            return ", ".join(sorted({item.title for item in items}))

        lines = [f"Missing: {mod_id} (needed by {names(users)})" for mod_id, users in sorted(self.missing.items())]
        lines += [f"Disabled: {item.title} (needed by {names(users)})" for item, users in self.disabled.values()]
        lines += [f"Installed twice: {mod_id} ({', '.join(i.path.name for i in items)})"
                  for mod_id, items in sorted(self.duplicates.items())]
        lines += [f"Made for another loader: {item.title}" for item in self.wrong_loader]
        return "\n".join(lines)


def _read(archive: zipfile.ZipFile, name: str, limit: int = _MAX_META) -> bytes | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    return archive.read(info) if info.file_size <= limit else None


def _family(loader: str, names: set[str]) -> str:
    """Which metadata file this loader reads from a jar."""
    order = {
        "Fabric": ("fabric.mod.json",),
        "Quilt": ("quilt.mod.json", "fabric.mod.json"),
        "Forge": ("META-INF/mods.toml",),
        "NeoForge": ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"),
    }.get(loader, ())
    return next((name for name in order if name in names), "")


def _parse_fabric(data: dict, info: ModInfo) -> list[str]:
    info.ids.add(str(data.get("id", "")))
    info.ids.update(str(value) for value in data.get("provides", []))
    if data.get("environment") != "server":
        info.requires.update(data.get("depends", {}))
    return [str(entry.get("file", "")) for entry in data.get("jars", []) if isinstance(entry, dict)]


def _parse_quilt(data: dict, info: ModInfo) -> list[str]:
    root = data.get("quilt_loader", {})
    info.ids.add(str(root.get("id", "")))
    for entry in root.get("provides", []):
        info.ids.add(str(entry.get("id", "") if isinstance(entry, dict) else entry))
    for entry in root.get("depends", []):
        if isinstance(entry, str):
            info.requires.add(entry.split(":")[-1])
        elif isinstance(entry, dict) and not entry.get("optional"):
            info.requires.add(str(entry.get("id", "")).split(":")[-1])
    return [str(value) for value in root.get("jars", [])]


def _parse_toml(data: dict, info: ModInfo) -> None:
    info.ids.update(str(mod.get("modId", "")) for mod in data.get("mods", []))
    for entries in data.get("dependencies", {}).values():
        for entry in entries if isinstance(entries, list) else []:
            kind = str(entry.get("type", "")).lower()
            required = kind == "required" if kind else bool(entry.get("mandatory", True))
            if required and str(entry.get("side", "BOTH")).upper() != "SERVER":
                info.requires.add(str(entry.get("modId", "")))


def read_jar(source, loader: str, depth: int = 0) -> ModInfo:
    info = ModInfo()
    with zipfile.ZipFile(source) as archive:
        names = set(archive.namelist())
        info.loaders = {name for name in (
            "fabric.mod.json", "quilt.mod.json", "META-INF/mods.toml", "META-INF/neoforge.mods.toml")
            if name in names}
        chosen = _family(loader, names)
        raw = _read(archive, chosen) if chosen else None
        nested: list[str] = []
        if raw is not None:
            text = raw.decode("utf-8-sig", "replace")
            if chosen.endswith(".json"):
                data = json.loads(text, strict=False)
                nested = (_parse_quilt if chosen.startswith("quilt") else _parse_fabric)(data, info)
            elif tomllib is not None:
                _parse_toml(tomllib.loads(text), info)
        nested += [n for n in names if n.startswith("META-INF/jarjar/") and n.endswith(".jar")]
        if depth < 3:
            for name in nested:
                data = _read(archive, name, _MAX_NESTED)
                if data is None:
                    continue
                try:
                    child = read_jar(io.BytesIO(data), loader, depth + 1)
                except (OSError, ValueError, zipfile.BadZipFile, AttributeError, TypeError):
                    continue
                info.nested |= child.ids | child.nested
    info.ids.discard("")
    info.requires.discard("")
    return info


def analyze(instance_dir: str | Path, loader: str) -> Report:
    report = Report()
    if loader == "Vanilla":
        return report
    mods: list[tuple[content.Item, ModInfo]] = []
    for item in content.list_items(instance_dir, "mod"):
        try:
            mods.append((item, read_jar(item.path, loader)))
        except (OSError, ValueError, zipfile.BadZipFile, AttributeError, TypeError, RuntimeError) as exc:
            logger.warning("Cannot read %s: %s", item.path.name, exc)
    provided = set(BUILTIN)
    owners: dict[str, list[content.Item]] = {}
    disabled: dict[str, content.Item] = {}
    for item, info in mods:
        if item.enabled:
            provided |= info.ids | info.nested
            for mod_id in info.ids:
                owners.setdefault(mod_id, []).append(item)
        else:
            for mod_id in info.ids:
                disabled[mod_id] = item
    for item, info in mods:
        if not item.enabled:
            continue
        if info.loaders and not _family(loader, info.loaders):
            report.wrong_loader.append(item)
            continue
        for mod_id in info.requires - provided - info.ids:
            if mod_id in disabled:
                report.disabled.setdefault(mod_id, (disabled[mod_id], []))[1].append(item)
            else:
                report.missing.setdefault(mod_id, []).append(item)
    report.duplicates = {mod_id: items for mod_id, items in owners.items() if len(items) > 1}
    return report


def _project(slug: str) -> dict | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", slug):
        return None
    try:
        data = mod_manager.fetch_project(slug)
    except mod_manager.HTTP_ERRORS as exc:
        if getattr(getattr(exc, "response", None), "status_code", None) == 404:
            return None
        raise  # offline is not the same as "no such mod"
    return data if data.get("project_type") == "mod" else None


def _declared_dependencies(items: list[content.Item]) -> list[str]:
    """Required project ids that Modrinth lists for these exact files."""
    hashes = [content.sha1(item.path) for item in items]
    versions = content.lookup_hashes(hashes)
    return [
        str(dependency["project_id"])
        for version in versions.values()
        for dependency in version.get("dependencies", [])
        if dependency.get("dependency_type") == "required" and dependency.get("project_id")
    ]


def resolve(instance_dir: str | Path, report: Report) -> tuple[list[dict], list[str]]:
    """Find Modrinth projects for the missing ids: (projects, unresolved ids)."""
    installed = content.installed_projects(instance_dir)
    found: dict[str, dict] = {}
    unresolved = []
    for mod_id, users in sorted(report.missing.items()):
        candidates = [ALIASES[mod_id]] if mod_id in ALIASES else [mod_id, mod_id.replace("_", "-")]
        project = next(filter(None, map(_project, dict.fromkeys(candidates))), None)
        if project is None:
            extra = [p for p in _declared_dependencies(users) if p not in installed and p not in found]
            for project_id in extra:
                data = _project(project_id)
                if data:
                    found[str(data["id"])] = data
            if not extra:
                unresolved.append(mod_id)
        else:
            found[str(project["id"])] = project
    projects = [{"id": key, "title": str(value.get("title", key))} for key, value in found.items()]
    return projects, unresolved


def install(instance_dir: str | Path, projects: list[dict], game_version: str, loader: str,
            progress=None) -> list[str]:
    """Install the found projects; returns the failures."""
    failures: list[str] = []
    for project in projects:
        try:
            mod_manager.install_mod(
                project["id"], game_version, loader, instance_dir, progress, "mod",
                title=project["title"], failed=failures)
        except (*mod_manager.HTTP_ERRORS, OSError, ValueError, RuntimeError) as exc:
            failures.append(f"{project['title']}: {exc}")
    return failures
