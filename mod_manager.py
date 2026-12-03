"""Modrinth search, download, and local mod file management."""

from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import requests
from PIL import Image, UnidentifiedImageError

import paths


logger = logging.getLogger("mod_manager")

API = "https://api.modrinth.com/v2"
USER_AGENT = "NeoLauncher/1.0 (Minecraft launcher)"


def _validate_https_url(url: str) -> None:
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not hostname:
        raise ValueError("Downloads are only allowed from HTTPS addresses.")
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith((".localhost", ".local")):
        raise ValueError("Downloading from local addresses is forbidden.")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return
    if not address.is_global:
        raise ValueError("Downloading from private or service IP addresses is forbidden.")


def mods_directory(game_dir: str | Path, create: bool = True) -> Path:
    root = Path(game_dir).expanduser().resolve()
    path = root / "mods"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    junction_check = getattr(path, "is_junction", None)
    if path.is_symlink() or (callable(junction_check) and junction_check()):
        raise ValueError("mods directory is a symlink outside the active instance.")
    if path.exists():
        if path.resolve().parent != root:
            raise ValueError("mods directory is a symlink outside the active instance.")
    return path


def download_file(
    url: str,
    destination: str | Path,
    expected_hashes: dict | None = None,
    max_bytes: int = 512 * 1024 * 1024,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    _validate_https_url(url)
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.part")
    expected_hashes = {str(name).lower(): value for name, value in (expected_hashes or {}).items()}
    digests = {
        name.lower(): hashlib.new(name.lower())
        for name in expected_hashes
        if name.lower() in hashlib.algorithms_available
    }
    total_bytes = 0
    try:
        with requests.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=(15, 90)) as response:
            response.raise_for_status()
            _validate_https_url(response.url)
            try:
                content_length = int(response.headers.get("Content-Length", "0"))
            except ValueError:
                content_length = 0
            if content_length > max_bytes:
                raise RuntimeError(f"File exceeds allowed size {max_bytes // (1024 * 1024)} MB.")
            if progress:
                progress(0, content_length)
            with temporary.open("wb") as output:
                for chunk in response.iter_content(1024 * 128):
                    if chunk:
                        total_bytes += len(chunk)
                        if total_bytes > max_bytes:
                            raise RuntimeError(f"File exceeds allowed size {max_bytes // (1024 * 1024)} MB.")
                        output.write(chunk)
                        for digest in digests.values():
                            digest.update(chunk)
                        if progress:
                            progress(total_bytes, content_length)
        for name, digest in digests.items():
            if digest.hexdigest().lower() != str(expected_hashes[name]).lower():
                raise RuntimeError(f"{name.upper()} checksum verification failed for {target.name}.")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def hashes_match(path: str | Path, expected_hashes: dict) -> bool:
    if not isinstance(expected_hashes, dict):
        return False
    supported = {
        str(name).lower(): str(value).lower()
        for name, value in expected_hashes.items()
        if str(name).lower() in {"sha1", "sha512"} and isinstance(value, str)
    }
    if not supported:
        return False
    digests = {name: hashlib.new(name) for name in supported}
    try:
        with Path(path).open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                for digest in digests.values():
                    digest.update(chunk)
    except OSError:
        return False
    return all(digests[name].hexdigest().lower() == checksum for name, checksum in supported.items())


def search_mods(query: str, game_version: str, loader: str, limit: int = 20, offset: int = 0,
                category: str | None = None, index: str = "relevance") -> list[dict]:
    logger.info("Searching mods: query=%s version=%s loader=%s limit=%s offset=%s category=%s index=%s",
                query, game_version, loader, limit, offset, category, index)
    loader_ids = {"Fabric": "fabric", "Forge": "forge", "Quilt": "quilt", "NeoForge": "neoforge"}
    if loader not in loader_ids:
        raise ValueError("Choose a supported mod loader.")
    facets = [[f"versions:{game_version}"], [f"categories:{loader.lower()}"]]
    if category and category != "All":
        facets.append([f"categories:{category.lower()}"])
    if index not in {"relevance", "downloads", "follows", "newest", "updated"}:
        index = "relevance"
    response = requests.get(
        f"{API}/search",
        params={
            "query": query.strip(),
            "facets": json.dumps(facets),
            "limit": limit,
            "offset": offset,
            "index": index,
        },
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    hits = response.json().get("hits", [])
    return [hit for hit in hits if isinstance(hit, dict) and int(hit.get("downloads", 0)) > 0]


def fetch_project(project_id: str) -> dict:
    """Fetch full project details (title, description, icon, downloads, categories)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", project_id):
        raise ValueError("Invalid Modrinth project identifier.")
    response = requests.get(
        f"{API}/project/{project_id}",
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("Unexpected Modrinth project response.")
    return data


def fetch_project_versions(project_id: str, game_version: str | None = None,
                           loader: str | None = None) -> list[dict]:
    """Fetch published versions of a project, optionally filtered by version/loader."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", project_id):
        raise ValueError("Invalid Modrinth project identifier.")
    params = {}
    if game_version:
        params["game_versions"] = json.dumps([game_version])
    if loader:
        loader_ids = {"Fabric": "fabric", "Forge": "forge", "Quilt": "quilt", "NeoForge": "neoforge"}
        if loader in loader_ids:
            params["loaders"] = json.dumps([loader_ids[loader]])
    response = requests.get(
        f"{API}/project/{project_id}/version",
        params=params,
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    versions = response.json()
    return versions if isinstance(versions, list) else []


ICON_CACHE_DIR = paths.writable_dir() / "cache" / "neolauncher" / "icons"


def cached_icon_path(project_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", project_id)[:64]
    return ICON_CACHE_DIR / f"{safe}.png"


def fetch_project_icon_cached(project_id: str, url: str) -> bytes:
    """Fetch a project icon with on-disk caching (returns PNG bytes)."""
    target = cached_icon_path(project_id)
    junction_check = getattr(target, "is_junction", None)
    if target.is_symlink() or (callable(junction_check) and junction_check()):
        raise ValueError("Icon cache entry is a symlink.")
    if target.is_file() and target.stat().st_size > 0:
        try:
            return target.read_bytes()
        except OSError:
            pass
    data = fetch_project_icon(url)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_bytes(data)
        temporary.replace(target)
    except OSError as exc:
        logger.warning("Failed to cache icon %s: %s", project_id, exc)
    return data


def fetch_project_icon(url: str) -> bytes:
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (hostname == "modrinth.com" or hostname.endswith(".modrinth.com")):
        raise ValueError("Icon must come from a secure Modrinth domain.")
    with requests.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=(8, 15)) as response:
        response.raise_for_status()
        final = urlparse(response.url)
        final_host = (final.hostname or "").lower()
        if final.scheme != "https" or not (final_host == "modrinth.com" or final_host.endswith(".modrinth.com")):
            raise ValueError("Modrinth redirected the image request to a third-party domain.")
        data = bytearray()
        for chunk in response.iter_content(64 * 1024):
            if chunk:
                data.extend(chunk)
                if len(data) > 5 * 1024 * 1024:
                    raise ValueError("Image exceeds the 5 MB limit.")
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.format not in {"PNG", "JPEG", "WEBP", "GIF"} or max(image.size) > 4096:
                    raise ValueError("Image format or size is not supported.")
                image.seek(0)
                normalized = image.convert("RGBA")
                output = io.BytesIO()
                normalized.thumbnail((256, 256), Image.Resampling.LANCZOS)
                normalized.save(output, format="PNG")
                return output.getvalue()
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            raise ValueError(f"Failed to safely read cover image: {exc}") from exc


def install_mod(
    project_id: str,
    game_version: str,
    loader: str,
    game_dir: str | Path,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    logger.info("Installing mod: project=%s version=%s loader=%s game_dir=%s",
                project_id, game_version, loader, game_dir)
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", project_id):
        raise ValueError("Invalid Modrinth mod identifier.")
    loader_ids = {"Fabric": "fabric", "Forge": "forge", "Quilt": "quilt", "NeoForge": "neoforge"}
    if loader not in loader_ids:
        raise ValueError("Mods are available only for modified profiles.")
    response = requests.get(
        f"{API}/project/{project_id}/version",
        params={
            "game_versions": json.dumps([game_version]),
            "loaders": json.dumps([loader_ids[loader]]),
        },
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    versions = response.json()
    if not versions:
        raise RuntimeError("Modrinth has no file for this mod for the selected version and loader.")
    files = versions[0].get("files", [])
    file_info = next((item for item in files if item.get("primary")), files[0] if files else None)
    if not file_info or not file_info.get("url"):
        raise RuntimeError("Modrinth did not provide a file for download.")
    hashes = file_info.get("hashes", {})
    if not isinstance(hashes, dict) or not any(isinstance(hashes.get(name), str) for name in ("sha512", "sha1")):
        raise RuntimeError("Mod file has no SHA-1/SHA-512 checksum; installation rejected.")
    filename = Path(urlparse(file_info["url"]).path).name
    if not filename.lower().endswith(".jar"):
        raise RuntimeError("Modrinth returned a file that is not a JAR mod.")
    filename = re.sub(r"[^A-Za-z0-9._ -]", "_", filename)
    destination = mods_directory(game_dir) / filename
    if destination.exists():
        if destination.is_symlink() or destination.resolve().parent != destination.parent.resolve():
            raise ValueError("Existing mod file is a symlink or exits the instance.")
        if hashes_match(destination, hashes):
            return destination
        destination.unlink()
    return download_file(file_info["url"], destination, hashes, progress=progress)


def list_mods(game_dir: str | Path) -> list[Path]:
    directory = mods_directory(game_dir, create=False)
    if not directory.is_dir():
        return []
    return sorted(
        (
            path for path in directory.iterdir()
            if not path.is_symlink()
            and path.is_file()
            and (path.suffix.lower() == ".jar" or path.name.lower().endswith(".jar.disabled"))
        ),
        key=lambda path: path.name.lower(),
    )


def _validate_mod_path(path: str | Path, game_dir: str | Path | None = None) -> Path:
    raw_source = Path(path).expanduser()
    junction_check = getattr(raw_source, "is_junction", None)
    if raw_source.is_symlink() or (callable(junction_check) and junction_check()):
        raise ValueError("Symbolic links in mods are forbidden.")
    source = raw_source.resolve()
    if source.parent.name.lower() != "mods" or not source.is_file():
        raise ValueError("Only files from the mods folder can be managed.")
    if game_dir is not None:
        expected = (Path(game_dir).expanduser().resolve() / "mods").resolve()
        if source.parent != expected:
            raise ValueError("Mod does not belong to the active instance.")
    if source.suffix.lower() != ".jar" and not source.name.lower().endswith(".jar.disabled"):
        raise ValueError("Unsupported mod file.")
    return source


def toggle_mod(path: str | Path, game_dir: str | Path | None = None) -> Path:
    source = _validate_mod_path(path, game_dir)
    destination = source.with_name(source.name[:-9]) if source.name.lower().endswith(".jar.disabled") else source.with_name(source.name + ".disabled")
    if destination.exists():
        raise FileExistsError(f"File already exists: {destination.name}")
    source.rename(destination)
    return destination


def delete_mod(path: str | Path, game_dir: str | Path | None = None) -> None:
    _validate_mod_path(path, game_dir).unlink()
