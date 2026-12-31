"""Secure installation of Modrinth modpacks (mrpack format)."""

from __future__ import annotations

import json
import logging
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse

import requests

import instance_manager
import launcher_core
from mod_manager import API, USER_AGENT, download_file


logger = logging.getLogger("modpack_manager")

MAX_ARCHIVE_BYTES = 1024 * 1024 * 1024
MAX_EXPANDED_BYTES = 3 * 1024 * 1024 * 1024
MAX_PACK_FILES = 50_000
MAX_SINGLE_FILE_BYTES = 2 * 1024 * 1024 * 1024
MAX_TOTAL_DOWNLOAD_BYTES = 8 * 1024 * 1024 * 1024


def search_modpacks(query: str, limit: int = 20, index: str = "relevance", offset: int = 0) -> list[dict]:
    if index not in {"relevance", "downloads", "follows", "newest", "updated"}:
        index = "relevance"
    response = requests.get(
        f"{API}/search",
        params={
            "query": query.strip(),
            "facets": json.dumps([["project_type:modpack"]]),
            "limit": min(max(limit, 1), 50),
            "index": index,
            "offset": max(offset, 0),
        },
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    hits = response.json().get("hits", [])
    return [hit for hit in hits if isinstance(hit, dict) and int(hit.get("downloads", 0)) > 0]


def list_pack_versions(project_id: str) -> list[dict]:
    response = requests.get(
        f"{API}/project/{project_id}/version",
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    return response.json()


def _fetch_latest_pack_version(project_id: str, version_id: str = "") -> tuple[dict, dict]:
    response = requests.get(
        f"{API}/project/{project_id}/version",
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    versions = response.json()
    if not versions:
        raise RuntimeError("Modrinth has no published versions for this modpack.")
    version = next((v for v in versions if v.get("id") == version_id), None) if version_id else versions[0]
    if version is None:
        raise RuntimeError("That modpack version is no longer published.")
    files = version.get("files", [])
    pack_file = next(
        (file for file in files if str(file.get("filename", "")).lower().endswith(".mrpack")),
        None,
    )
    if not pack_file or not pack_file.get("url"):
        raise RuntimeError("Modrinth did not provide a .mrpack archive for this modpack.")
    return version, pack_file


def _safe_relative_path(raw_path: str) -> PurePosixPath:
    normalized = raw_path.replace("\\", "/")
    path = PurePosixPath(normalized)
    if (
        not normalized
        or path.is_absolute()
        or not path.parts
        or ".." in path.parts
        or ":" in normalized
        or "\x00" in normalized
        or any(part in {"", "."} for part in path.parts)
        or any(any(character in part for character in '<>"|?*') or part.endswith((".", " ")) for part in path.parts)
        or any(part.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))} for part in path.parts)
    ):
        raise ValueError(f"Unsafe path in modpack: {raw_path!r}")
    return path


def _inside(base: Path, relative: PurePosixPath) -> Path:
    destination = base.joinpath(*relative.parts).resolve()
    try:
        destination.relative_to(base.resolve())
    except ValueError as exc:
        raise ValueError("Archive path goes beyond the profile directory.") from exc
    return destination


def _read_manifest(archive: zipfile.ZipFile) -> dict:
    try:
        info = archive.getinfo("modrinth.index.json")
    except KeyError as exc:
        raise ValueError("Archive does not contain modrinth.index.json.") from exc
    if info.file_size > 1024 * 1024:
        raise ValueError("Modpack manifest exceeds size limit.")
    try:
        manifest = json.loads(archive.read(info).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Modpack manifest is corrupted.") from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("formatVersion") != 1
        or manifest.get("game") != "minecraft"
        or not isinstance(manifest.get("dependencies"), dict)
    ):
        raise ValueError("Manifest is not a supported Minecraft modpack.")
    files = manifest.get("files", [])
    if not isinstance(files, list) or len(files) > MAX_PACK_FILES:
        raise ValueError("Incorrect or too large file list in modpack.")
    return manifest


def _ensure_child_directory(parent: Path, name: str) -> Path:
    child = parent / name
    junction_check = getattr(child, "is_junction", None)
    if child.is_symlink() or (callable(junction_check) and junction_check()):
        raise RuntimeError(f"Refusing to use symlink in cache: {child}")
    if child.exists():
        if not child.is_dir() or child.resolve().parent != parent.resolve():
            raise RuntimeError(f"Incorrect cache directory: {child}")
    else:
        child.mkdir()
    return child


def _pack_runtime(manifest: dict) -> tuple[str, str, str | None]:
    dependencies = manifest["dependencies"]
    game_version = dependencies.get("minecraft")
    if not isinstance(game_version, str) or not game_version:
        raise ValueError("Modpack does not specify a Minecraft version.")
    if isinstance(dependencies.get("fabric-loader"), str):
        return game_version, "Fabric", dependencies["fabric-loader"]
    if isinstance(dependencies.get("forge"), str):
        return game_version, "Forge", dependencies["forge"]
    if isinstance(dependencies.get("neoforge"), str):
        return game_version, "NeoForge", dependencies["neoforge"]
    if isinstance(dependencies.get("quilt-loader"), str):
        return game_version, "Quilt", dependencies["quilt-loader"]
    return game_version, "Vanilla", None


def _extract_overrides(archive: zipfile.ZipFile, staging: Path) -> int:
    members = archive.infolist()
    if len(members) > MAX_PACK_FILES:
        raise ValueError("Archive contains too many elements.")
    expanded = sum(member.file_size for member in members)
    if expanded > MAX_EXPANDED_BYTES:
        raise ValueError("Unpacked archive exceeds 3 GB limit.")
    seen: set[str] = set()
    replaced: set[str] = set()
    directories: set[str] = set()
    copied = 0
    members.sort(key=lambda item: 1 if item.filename.replace("\\", "/").startswith("client-overrides/") else 0)
    for member in members:
        normalized = member.filename.replace("\\", "/")
        if not (normalized.startswith("overrides/") or normalized.startswith("client-overrides/")):
            continue
        relative = _safe_relative_path(normalized)
        if relative.parts[0] not in {"overrides", "client-overrides"}:
            raise ValueError("Incorrect overrides path in modpack.")
        output_relative = PurePosixPath(*relative.parts[1:])
        if not output_relative.parts:
            continue
        target = _inside(staging, output_relative)
        output_key = output_relative.as_posix().casefold()
        if member.is_dir():
            if output_key in seen:
                raise ValueError(f"Modpack contains a conflicting file/path: {member.filename}")
            directories.add(output_key)
            target.mkdir(parents=True, exist_ok=True)
            continue
        mode = member.external_attr >> 16
        file_type = stat.S_IFMT(mode)
        if stat.S_ISLNK(mode) or file_type not in {0, stat.S_IFREG}:
            raise ValueError(f"Modpack contains a symlink or special file: {member.filename}")
        if output_key in directories or any(
            output_key.startswith(directory + "/") or directory.startswith(output_key + "/")
            for directory in directories
        ):
            raise ValueError(f"Modpack contains a file/directory conflict: {member.filename}")
        key = output_key
        # client-overrides are meant to replace files from overrides
        client = relative.parts[0] == "client-overrides"
        if key in seen and not (client and key not in replaced):
            raise ValueError(f"Modpack contains a duplicate path: {member.filename}")
        if client:
            replaced.add(key)
        seen.add(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source, target.open("wb") as output:
            shutil.copyfileobj(source, output, length=256 * 1024)
        copied += member.file_size
    return copied


def _download_manifest_files(manifest: dict, staging: Path, progress=None) -> int:
    files = manifest.get("files", [])
    total = 0
    seen_paths: set[str] = set()
    for index, file_record in enumerate(files, 1):
        if not isinstance(file_record, dict):
            raise ValueError("Manifest contains an invalid file record.")
        environment = file_record.get("env", {}).get("client", "required")
        if not isinstance(environment, str):
            raise ValueError(f"Invalid client environment for file: {file_record.get('path')}")
        if environment == "unsupported":
            continue
        raw_path = file_record.get("path")
        relative = _safe_relative_path(raw_path if isinstance(raw_path, str) else "")
        path_key = relative.as_posix().casefold()
        if path_key in seen_paths or any(
            path_key.startswith(existing + "/") or existing.startswith(path_key + "/") for existing in seen_paths
        ):
            raise ValueError(f"Manifest has duplicate or conflicting path: {raw_path}")
        seen_paths.add(path_key)
        target = _inside(staging, relative)
        size = file_record.get("fileSize", 0)
        if not isinstance(size, int) or size < 0 or size > MAX_SINGLE_FILE_BYTES:
            raise ValueError(f"Invalid modpack file size: {raw_path}")
        total += size
        if total > MAX_TOTAL_DOWNLOAD_BYTES:
            raise ValueError("Total modpack file size exceeds 8 GB limit.")
        urls = file_record.get("downloads", [])
        hashes = file_record.get("hashes", {})
        if not isinstance(hashes, dict) or not any(isinstance(hashes.get(name), str) for name in ("sha512", "sha1")):
            raise ValueError(f"No supported checksum for file {raw_path}.")
        if not isinstance(urls, list) or not urls:
            raise ValueError(f"No download URLs for file {raw_path}.")
        if any(not isinstance(url, str) for url in urls):
            raise ValueError(f"Manifest has invalid address for {raw_path}.")
        target.parent.mkdir(parents=True, exist_ok=True)
        last_error = None
        found_url = False
        for url in urls:
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.hostname:
                last_error = ValueError("only HTTPS URLs are allowed")
                continue
            try:
                byte_progress = None
                if progress:
                    byte_progress = lambda current, total, filename=Path(raw_path).name: progress(
                        f"Downloading {filename}", current, total or size,
                    )
                download_file(
                    url,
                    target,
                    hashes,
                    max_bytes=min(MAX_SINGLE_FILE_BYTES, max(size, 1) + 1024 * 1024),
                    progress=byte_progress,
                )
                if target.stat().st_size != size:
                    target.unlink(missing_ok=True)
                    raise ValueError(f"Actual size does not match manifest: {raw_path}")
                last_error = None
                found_url = True
                break
            except (requests.RequestException, OSError, RuntimeError, ValueError) as exc:
                target.unlink(missing_ok=True)
                last_error = exc
        if not found_url:
            raise RuntimeError(f"Failed to safely download {raw_path}: {last_error}")
        if progress:
            progress(f"Downloading pack files ({index}/{len(files)})", index, len(files))
    return total


def _install_archive(archive_path: Path, root: Path, project_id: str, version_id: str, pack_name: str, progress=None) -> dict:
    if not archive_path.is_file() or archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError(".mrpack archive is missing or exceeds 1 GB limit.")
    root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        manifest = _read_manifest(archive)
        game_version, loader, loader_version = _pack_runtime(manifest)
        pack_name = str(manifest.get("name") or pack_name or project_id)[:120]
        profile_id = instance_manager.pack_instance_id(project_id, version_id)
        instance_manager.ensure_pack_id_available(root, profile_id)
        profile_dir = launcher_core.profile_directory(root, profile_id)
        if profile_dir.exists():
            raise FileExistsError(f"Instance directory already exists: {profile_dir.name}")
        if progress:
            progress(f"Installing Minecraft {game_version} ({loader})", 0, 0)
        runtime_profile = launcher_core.install_profile(
            game_version,
            loader,
            root,
            progress,
            loader_version=loader_version,
        )
        staging = profile_dir.parent / f".staging-{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=False)
        registered = False
        try:
            if progress:
                progress("Verifying pack files", 0, max(1, len(manifest.get("files", []))))
            _download_manifest_files(manifest, staging, progress)
            _extract_overrides(archive, staging)
            staging.replace(profile_dir)
            instance_manager.register_pack(
                root,
                pack_name,
                runtime_profile,
                game_version,
                loader,
                project_id,
                version_id,
            )
            registered = True
        except Exception as exc:
            logger.error("Modpack installation failed and staging cleanup will run: %s", exc)
            for candidate in (staging, profile_dir):
                if not registered and candidate.exists():
                    try:
                        if candidate == profile_dir:
                            instance_manager.discard_unregistered_instance(root, profile_id)
                        else:
                            instance_manager._remove_owned_directory(root, candidate, profile_dir.parent)
                    except (OSError, RuntimeError, ValueError) as cleanup_exc:
                        logger.error("Failed to clean modpack candidate %s: %s", candidate, cleanup_exc)
            raise
    return {
        "id": profile_id,
        "name": pack_name,
        "version": runtime_profile,
        "game_version": game_version,
        "loader": loader,
    }


def install_modpack(project_id: str, game_dir: str | Path, progress=None, version_id: str = "") -> dict:
    logger.info("Installing modpack: project=%s game_dir=%s", project_id, game_dir)
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,64}", project_id):
        raise ValueError("Invalid Modrinth identifier.")
    root = Path(game_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    pack_version, pack_file = _fetch_latest_pack_version(project_id, version_id)
    version_id = str(pack_version.get("id", ""))
    pack_name = str(pack_version.get("name") or pack_version.get("version_number") or project_id)[:120]
    if not version_id:
        raise ValueError("Modrinth did not return a modpack version identifier.")
    if not isinstance(pack_file.get("hashes"), dict) or not any(
        isinstance(pack_file["hashes"].get(name), str) for name in ("sha512", "sha1")
    ):
        raise ValueError("Modpack archive has no checksum; download rejected.")
    cache_root = _ensure_child_directory(root, "cache")
    cache_dir = _ensure_child_directory(cache_root, "neolauncher")
    with tempfile.TemporaryDirectory(prefix="pack-", dir=cache_dir) as temp_dir:
        archive_path = Path(temp_dir) / "pack.mrpack"
        download_file(
            pack_file["url"], archive_path, pack_file.get("hashes"), MAX_ARCHIVE_BYTES,
            (lambda current, total: progress("Downloading .mrpack archive", current, total)) if progress else None,
        )
        return _install_archive(archive_path, root, project_id, version_id, pack_name, progress)


def install_local_modpack(archive_path: str | Path, game_dir: str | Path, progress=None) -> dict:
    logger.info("Installing local modpack: archive=%s game_dir=%s", archive_path, game_dir)
    source = Path(archive_path).expanduser().resolve()
    if source.suffix.lower() != ".mrpack" or not source.is_file() or source.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Select an existing .mrpack archive up to 1 GB.")
    import hashlib

    digest = hashlib.sha256()
    with source.open("rb") as archive:
        for chunk in iter(lambda: archive.read(1024 * 1024), b""):
            digest.update(chunk)
    fingerprint = digest.hexdigest()
    root = Path(game_dir).expanduser().resolve()
    return _install_archive(source, root, f"local-{fingerprint[:32]}", f"import-{fingerprint[:20]}", source.stem, progress)
